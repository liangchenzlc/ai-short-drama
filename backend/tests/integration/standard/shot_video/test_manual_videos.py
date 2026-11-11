"""Real MySQL slots/FKs/transactions; probe and object storage are explicit doubles."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
from short_drama.domain import (
    AIGenerationRecord,
    AsyncTask,
    MediaAsset,
    MediaFile,
    Project,
    ProjectWorkspace,
    ShotVideo,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer
from short_drama.service.creation.storyboard.videos.uploads import ShotVideoUploadService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench
from tests.unit.standard.assets.test_manual_images import VersionedStorage
from tests.unit.standard.shot_video.test_manual_videos import (
    fake_probe,
    generated_result,
    video_file,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def videos(db_session, monkeypatch):
    monkeypatch.setattr(VideoRenderer, "probe", fake_probe)
    p = new_workbench(db_session)
    episode = new_episode(db_session, p)
    shot = new_shot(db_session, p, episode, duration_ms=7000)
    service = ShotVideoUploadService(
        db_session,
        Settings(_env_file=None, auth_enabled=False, agent_enabled=False),
        VersionedStorage(),
    )
    return p, episode, shot, service


def test_mysql_upload_history_and_unique_current_constraints(videos):
    p, e, s, service = videos
    args = p.id, p.active_workspace_id, e.id, s.id
    one, two = service.upload(*args, video_file()), service.upload(*args, video_file())
    assert not one.is_current and not two.is_current
    chosen = service.select_current(*args, {"row_version": 1, "video_id": one.id})
    assert chosen.video.id == one.id and chosen.duration_ms == 7000
    factory = session_factory(service.session.get_bind())
    # Direct invalid writes demonstrate the database invariant, independent of the Service.
    for invalid_slot, code in ((1, 1062), (2, 3819)):
        with pytest.raises(DBAPIError) as rejected, factory() as other, other.begin():
            other.get(ShotVideo, two.id).active_slot = invalid_slot
            other.flush()
        assert rejected.value.orig.args[0] == code
    with pytest.raises(IntegrityError), factory() as other, other.begin():
        from short_drama.utils.snowflake import next_id

        other.add(ShotVideo(id=next_id(), project_id=p.id, shot_id=s.id, media_id=one.media_id))
        other.flush()
    selected = service.select_current(*args, {"row_version": 2, "video_id": two.id})
    service.withdraw_current(*args, row_version=selected.row_version)
    history = service.list(*args)
    assert history.total == 2 and not any(item.is_current for item in history.items)
    with factory() as other:
        assert other.scalar(select(func.count()).select_from(ShotVideo)) == 2
        assert all(row.record_id is None for row in other.scalars(select(MediaAsset)))
        assert other.scalar(select(func.count()).select_from(AsyncTask)) == 0
        assert other.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0


@pytest.mark.parametrize("request_context", [False, True])
def test_mysql_competing_current_selections_accept_one_version(videos, request_context):
    p, e, s, service = videos
    args = p.id, p.active_workspace_id, e.id, s.id
    results = [service.upload(*args, video_file()) for _ in range(2)]
    factory = session_factory(service.session.get_bind())
    ready = Barrier(2)

    def select_result(result):
        with factory() as other:
            if request_context:
                other.info["request_project"] = p.id
            videos = ShotVideoUploadService(other, service.settings, service.storage)
            ready.wait(timeout=10)
            try:
                chosen = videos.select_current(*args, {"row_version": 1, "video_id": result.id})
                return "selected", chosen.row_version
            except WorkflowError as error:
                return error.code, error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(select_result, results))
    assert sorted(outcome[0] for outcome in outcomes) == ["selected", "shot_version_conflict"]
    assert next(outcome[1] for outcome in outcomes if outcome[0] == "selected") == 2
    history = service.list(*args)
    assert history.total == 2 and sum(item.is_current for item in history.items) == 1


def switch_workspace(session, p, *, discard):
    """Task12 owns the lifecycle command; simulate its committed final state under Project lock."""
    project = session.get(Project, p.id, with_for_update=True)
    old = session.get(ProjectWorkspace, p.active_workspace_id)
    old.deleted_at = utcnow() if discard else None
    old.archived_at = None if discard else utcnow()
    audit = {"created_at": utcnow(), "updated_at": utcnow(), "created_by": 1, "updated_by": 1}
    dao = WorkspaceDAO(session)
    current = dao.create({"project_id": p.id, "sequence": 2, **audit})
    project.active_workspace_id, project.row_version = current.id, project.row_version + 1
    session.flush()
    dao.create_settings(current.id, audit)
    dao.create_story_document(current.id, audit)


@pytest.mark.parametrize("discard", [False, True])
def test_mysql_switch_during_unlocked_storage_rechecks_and_compensates(videos, discard):
    p, e, s, service = videos
    factory = session_factory(service.session.get_bind())
    put = service.storage.put

    def switch_during_put(*args):
        assert not service.session.in_transaction()
        result = put(*args)
        with factory() as other, other.begin():
            switch_workspace(other, p, discard=discard)
        return result

    service.storage.put = switch_during_put
    with pytest.raises(NotFound if discard else WorkflowError) as rejected:
        service.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    if not discard:
        assert rejected.value.code == "workspace_archived"
    with factory() as other:
        for model in (MediaFile, MediaAsset, ShotVideo):
            assert other.scalar(select(func.count()).select_from(model)) == 0
    assert not service.storage.objects
    assert len(service.storage.deleted) == 1 and service.storage.deleted[0][1] == "test-version"


def test_mysql_uncertain_upload_commit_keeps_durable_video(videos, monkeypatch):
    p, e, s, service = videos
    transaction, calls = service._transaction, 0

    @contextmanager
    def lost_acknowledgement(**kwargs):
        nonlocal calls
        calls += 1
        with transaction(**kwargs):
            yield
        if calls == 2:
            raise RuntimeError("commit acknowledgement lost")

    monkeypatch.setattr(service, "_transaction", lost_acknowledgement)
    with pytest.raises(RuntimeError, match="acknowledgement"):
        service.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    with session_factory(service.session.get_bind())() as other:
        for model in (MediaFile, MediaAsset, ShotVideo):
            assert other.scalar(select(func.count()).select_from(model)) == 1
    assert len(service.storage.objects) == 1 and not service.storage.deleted


@pytest.mark.parametrize("discard", [False, True])
def test_mysql_switched_owner_history_visibility_and_late_generation_isolation(videos, discard):
    from short_drama.service.media.library.assets import MediaAssetService

    p, e, s, service = videos
    args = p.id, p.active_workspace_id, e.id, s.id
    uploaded = service.upload(*args, video_file())
    selected = service.select_current(*args, {"row_version": 1, "video_id": uploaded.id})
    task, record, _asset = generated_result(
        SimpleNamespace(
            session=service.session,
            project=p,
            episode=e,
            shot=s,
            settings=service.settings,
        ),
        20,
    )
    factory = session_factory(service.session.get_bind())
    with factory() as other, other.begin():
        switch_workspace(other, p, discard=discard)
    if discard:
        with pytest.raises(NotFound):
            service.list(*args)
    else:
        page = service.list(*args)
        assert page.total == 1 and page.items[0].is_current
    with pytest.raises(NotFound if discard else WorkflowError):
        service.select_current(
            *args, {"row_version": selected.row_version, "video_id": uploaded.id}
        )
    with service.session.begin():
        service.session.get(Project, p.id, with_for_update=True)
        receipt = MediaAssetService(
            service.session, service.settings, None
        ).confirm_generated_shot_video_locked(task, record)
    assert receipt["status"] == "skipped"
    assert receipt["code"] == ("not_found" if discard else "workspace_archived")
    with factory() as other:
        other.info.pop("actor")
        assert other.scalar(select(func.count()).select_from(ShotVideo)) == 1
        assert other.get(ShotVideo, uploaded.id).active_slot == 1
        assert other.scalar(select(func.count()).select_from(MediaFile)) == 2
        assert other.get(AsyncTask, task.id).status == "succeeded"
