"""Real MySQL Project locks and lifecycle services; provider/storage remain explicit doubles."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import func, select

from short_drama.core.exceptions import BusinessError
from short_drama.domain import ImageGroupItem, ScriptShotRecord, ShotScript
from short_drama.service.generations.admission.business import GenerationBusinessService
from short_drama.service.generations.admission.generation import AIGenerationService
from tests.support.generation_fixtures import config, settings
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_asset, new_episode, new_workbench
from tests.unit.shared.generation.test_workspace_sources import (
    finish_image,
    storyboard_task,
    switch_workspace,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("archive", [True, False])
@pytest.mark.parametrize("with_actor", [True, False])
def test_mysql_storyboard_adoption_waits_for_real_switch_and_refuses_original_scope(
    db_session, monkeypatch, archive, with_actor
):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO

    config(db_session, "text")
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="林晚展开信纸。")
    generation_id = storyboard_task(db_session, project, episode)
    factory = session_factory(db_session.get_bind())
    locked, release, adopting = Event(), Event(), Event()
    original = WorkspaceDAO.create

    def hold_switch(dao, *args, **kwargs):
        workspace = original(dao, *args, **kwargs)
        locked.set()
        assert release.wait(15)
        return workspace

    monkeypatch.setattr(WorkspaceDAO, "create", hold_switch)

    def switch():
        with factory() as session:
            return switch_workspace(session, project, archive=archive)

    def adopt():
        with factory() as session:
            if not with_actor:
                session.info.pop("actor", None)
            adopting.set()
            try:
                GenerationBusinessService(session).apply_storyboard(
                    project.id,
                    generation_id,
                    {"mode": "append", "row_version": 1, "shots_version": 1},
                )
            except BusinessError as error:
                return error.status_code
            return 200

    with ThreadPoolExecutor(max_workers=2) as pool:
        switching = pool.submit(switch)
        assert locked.wait(15)
        adoption = pool.submit(adopt)
        assert adopting.wait(15)
        release.set()
        switched = switching.result(timeout=20)
        assert adoption.result(timeout=20) in {404, 409}
    assert switched.project.active_workspace_id != project.active_workspace_id
    with db_session.get_bind().connect() as raw:
        assert raw.scalar(select(func.count()).select_from(ShotScript)) == 0
        assert raw.scalar(select(func.count()).select_from(ScriptShotRecord)) == 0


@pytest.mark.parametrize("archive", [True, False])
@pytest.mark.parametrize("with_actor", [True, False])
def test_mysql_late_image_retains_paid_output_without_business_registration(
    db_session, archive, with_actor
):
    from short_drama.domain import Asset, MediaAsset

    config(db_session)
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="prop", name="信纸")
    task, _ = AIGenerationService(db_session, settings).create(
        "image",
        {
            "source": {
                "scene": "asset_image",
                "project_id": project.id,
                "workspace_id": project.active_workspace_id,
                "asset_id": asset.id,
                "row_version": asset.row_version,
            },
            "input": {"prompt": "暖光"},
        },
        "mysql-late-image",
    )
    switch_workspace(db_session, project, archive=archive)
    detail, storage = finish_image(db_session, task, with_actor=with_actor)
    assert detail["status"] == "succeeded" and len(storage.objects) == 1
    with db_session.get_bind().connect() as raw:
        assert raw.scalar(select(func.count()).select_from(MediaAsset)) == 1
        assert raw.scalar(select(Asset.media_id).where(Asset.id == asset.id)) is None
        assert raw.scalar(select(ImageGroupItem.media_id)) is None


@pytest.mark.parametrize("archive", [True, False])
def test_mysql_adoption_commits_in_original_episode_before_waiting_switch(
    db_session, monkeypatch, archive
):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.service.creation.storyboard.management.records import ScriptShotRecordService

    config(db_session, "text")
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="林晚展开信纸。")
    generation_id = storyboard_task(db_session, project, episode)
    factory = session_factory(db_session.get_bind())
    adopting, release, switching = Event(), Event(), Event()
    original_record, original_project = ScriptShotRecordService.record_locked, WorkspaceDAO.project

    def hold_adoption(service, *args, **kwargs):
        rows = original_record(service, *args, **kwargs)
        adopting.set()
        assert release.wait(15)
        return rows

    def signal_switch_lock(dao, *args, **kwargs):
        if dao.session.info.get("switching") and kwargs.get("for_update"):
            switching.set()
        return original_project(dao, *args, **kwargs)

    monkeypatch.setattr(ScriptShotRecordService, "record_locked", hold_adoption)
    monkeypatch.setattr(WorkspaceDAO, "project", signal_switch_lock)

    def adopt():
        with factory() as session:
            return GenerationBusinessService(session).apply_storyboard(
                project.id,
                generation_id,
                {"mode": "append", "row_version": episode.row_version, "shots_version": 1},
            )

    def switch():
        with factory() as session:
            session.info["switching"] = True
            return switch_workspace(session, project, archive=archive)

    with ThreadPoolExecutor(max_workers=2) as pool:
        adoption = pool.submit(adopt)
        assert adopting.wait(15)
        change = pool.submit(switch)
        assert switching.wait(15)
        release.set()
        applied, changed = adoption.result(timeout=20), change.result(timeout=20)
    assert applied["workspace_id"] == str(project.active_workspace_id)
    assert applied["episode_id"] == str(episode.id)
    with db_session.get_bind().connect() as raw:
        shot = raw.execute(select(ShotScript.workspace_id, ShotScript.episode_id)).one()
        record = raw.execute(
            select(
                ScriptShotRecord.workspace_id,
                ScriptShotRecord.episode_id,
                ScriptShotRecord.source_row_version,
                ScriptShotRecord.shot_id,
            )
        ).one()
        assert shot.workspace_id == record.workspace_id == project.active_workspace_id
        assert shot.episode_id == record.episode_id == episode.id
        assert record.source_row_version == episode.row_version
        assert str(record.shot_id) == applied["shot_ids"][0]
        assert changed.project.active_workspace_id != shot.workspace_id


def test_mysql_storyboard_provenance_failure_rolls_back_outputs_and_receipt(
    db_session, monkeypatch
):
    from short_drama.domain import AIGenerationRecord, Episode
    from short_drama.service.creation.storyboard.management.records import ScriptShotRecordService

    config(db_session, "text")
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="林晚展开信纸。")
    generation_id = storyboard_task(db_session, project, episode)
    original = ScriptShotRecordService.record_locked

    def fail_after_provenance(service, *args, **kwargs):
        original(service, *args, **kwargs)
        raise BusinessError("provenance write failed")

    monkeypatch.setattr(ScriptShotRecordService, "record_locked", fail_after_provenance)
    with pytest.raises(BusinessError, match="provenance"):
        GenerationBusinessService(db_session).apply_storyboard(
            project.id, generation_id, {"mode": "append", "row_version": 1, "shots_version": 1}
        )
    with db_session.get_bind().connect() as raw:
        assert raw.scalar(select(func.count()).select_from(ShotScript)) == 0
        assert raw.scalar(select(func.count()).select_from(ScriptShotRecord)) == 0
        assert raw.scalar(select(Episode.shots_version).where(Episode.id == episode.id)) == 1
        response = raw.scalar(
            select(AIGenerationRecord.response_data).where(
                AIGenerationRecord.task_id == generation_id
            )
        )
        assert response["business_result"].get("applied") is None


def test_mysql_provenance_keeps_model_reference_and_enforces_workspace_fk(db_session):
    from sqlalchemy.exc import IntegrityError

    from short_drama.service.ai_config.management.models import AIModelConfigService
    from short_drama.service.creation.storyboard.management.records import ScriptShotRecordService
    from short_drama.utils.snowflake import next_id

    model = config(db_session, "text")
    model_id, model_version = model.id, model.row_version
    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="林晚展开信纸。")
    generation_id = storyboard_task(db_session, project, episode)
    GenerationBusinessService(db_session).apply_storyboard(
        project.id, generation_id, {"mode": "append", "row_version": 1, "shots_version": 1}
    )
    record = db_session.scalar(select(ScriptShotRecord))
    record_id, shot_id = record.id, record.shot_id
    db_session.commit()
    AIModelConfigService(db_session).delete(model_id, model_version)
    assert ScriptShotRecordService(db_session).get(record_id).model_id == model_id
    switched = switch_workspace(db_session, project, archive=True)
    with pytest.raises(IntegrityError):
        with db_session.get_bind().begin() as raw:
            raw.execute(
                ScriptShotRecord.__table__.insert().values(
                    id=next_id(),
                    workspace_id=switched.workspace.id,
                    episode_id=episode.id,
                    source_row_version=1,
                    shot_id=shot_id,
                    batch_id=next_id(),
                    model_id=model_id,
                    created_by=1,
                )
            )


def test_mysql_retry_reads_subject_after_waiting_for_project_lock(db_session, monkeypatch):
    from short_drama.dao.base import BaseDAO
    from short_drama.domain import AIGenerationRecord, AsyncTask, Project
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.generations.runtime.lifecycle import finish
    from tests.support.workbench_fixtures import new_subject

    config(db_session)
    project = new_workbench(db_session)
    subject = new_subject(db_session, project, kind="prop", name="信纸", summary="旧文字")
    asset = new_asset(db_session, project, kind="prop", name="信纸", subject_id=subject.id)
    task, _ = AIGenerationService(db_session, settings).create(
        "image",
        {
            "source": {
                "scene": "asset_image",
                "project_id": project.id,
                "workspace_id": project.active_workspace_id,
                "asset_id": asset.id,
                "row_version": asset.row_version,
            },
            "input": {"prompt": "暖光"},
        },
        "mysql-retry-source",
    )
    task_id = int(task["generation_id"])
    finish(db_session.get(AsyncTask, task_id), "failed", {"code": "timeout"})
    db_session.scalar(select(AIGenerationRecord)).status = "failed"
    db_session.commit()
    factory = session_factory(db_session.get_bind())
    changed, release, retrying = Event(), Event(), Event()
    original_update, original_get = SubjectService._apply_update, BaseDAO.get

    def hold_subject_update(service, *args, **kwargs):
        result = original_update(service, *args, **kwargs)
        changed.set()
        assert release.wait(15)
        return result

    def signal_retry_lock(dao, *args, **kwargs):
        if dao.model is Project and dao.session.info.get("retrying") and kwargs.get("for_update"):
            retrying.set()
        return original_get(dao, *args, **kwargs)

    monkeypatch.setattr(SubjectService, "_apply_update", hold_subject_update)
    monkeypatch.setattr(BaseDAO, "get", signal_retry_lock)

    def change_subject():
        with factory() as session:
            return SubjectService(session).patch(
                project.id,
                project.active_workspace_id,
                subject.id,
                {"row_version": subject.row_version, "summary": "新文字"},
            )

    def retry():
        with factory() as session:
            session.info["retrying"] = True
            try:
                AIGenerationService(session, settings).retry(task_id, {}, "mysql-retry-changed")
            except BusinessError as error:
                return getattr(error, "code", None)
            return "accepted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        changing = pool.submit(change_subject)
        assert changed.wait(15)
        retried = pool.submit(retry)
        assert retrying.wait(15)
        release.set()
        changing.result(timeout=20)
        assert retried.result(timeout=20) == "generation_source_changed"
