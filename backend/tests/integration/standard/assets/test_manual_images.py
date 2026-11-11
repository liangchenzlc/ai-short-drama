"""Real MySQL transactions/FKs/RR; storage remains the explicit in-memory double."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select

from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AsyncTask,
    ImageGroup,
    ImageGroupItem,
    ImageOperation,
    MediaAsset,
    MediaFile,
    Project,
    ProjectWorkspace,
    ShotImage,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.media.image_tools.operations import ImageOperationService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    new_workbench,
)
from tests.unit.standard.assets.test_manual_images import VersionedStorage, selection, upload_files

pytestmark = pytest.mark.integration


def settings():
    return Settings(_env_file=None, auth_enabled=False, agent_enabled=False)


def primary_body(group):
    return {
        key: value
        for key, value in selection(group.model_dump(mode="json")).items()
        if key != "group_id"
    }


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_mysql_upload_without_generation_and_current_projection_history(db_session, kind):
    p = new_workbench(db_session)
    asset = new_asset(db_session, p, name="庭院", kind="scene")
    episode = new_episode(db_session, p)
    shot = new_shot(db_session, p, episode)
    storage = VersionedStorage()
    uploads = ImageUploadService(db_session, settings(), storage)
    group = (
        uploads.upload_asset(p.id, p.active_workspace_id, asset.id, upload_files())
        if kind == "asset"
        else uploads.upload_shot(p.id, p.active_workspace_id, episode.id, shot.id, upload_files())
    )
    assert group.kind == "upload" and group.status == "completed" and group.task_id is None
    assert all(item.status == "ready" for item in group.items)
    with db_session.begin():
        for model in (AsyncTask, AIGenerationRecord):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0
        assert all(row.record_id is None for row in db_session.scalars(select(MediaAsset)))
        assert db_session.get(Asset, asset.id).media_id is None
        assert db_session.scalar(select(ShotImage)) is None
    selected = uploads.primary(group.id, primary_body(group))
    assert selected["primary_index"] == 1 and selected["target_version"] == "2"
    with db_session.begin():
        if kind == "shot":
            image = db_session.scalar(select(ShotImage))
            assert image.prompt is image.layout is image.resolution is None
        else:
            assert db_session.get(Asset, asset.id).media_id == group.items[0].media_id
    uploads.remove_current(
        kind,
        p.id,
        p.active_workspace_id,
        asset.id if kind == "asset" else shot.id,
        episode_id=episode.id if kind == "shot" else None,
        row_version=2,
    )
    old = uploads.detail(group.id)
    assert not old["is_current"] and old["target_version"] == "3"
    assert old["primary_version"] == selected["primary_version"]
    assert all(item["item_version"] == "1" for item in old["items"])
    with session_factory(db_session.get_bind())() as other:
        assert len(other.scalars(select(MediaFile)).all()) == 2
        assert other.scalar(select(func.count()).select_from(ImageGroupItem)) == 2


@pytest.mark.parametrize("discard", [False, True])
def test_mysql_workspace_switch_during_storage_rolls_back_all_registration(db_session, discard):
    p = new_workbench(db_session)
    asset = new_asset(db_session, p, name="庭院", kind="scene")
    storage = VersionedStorage()
    factory = session_factory(db_session.get_bind())
    put, stored_count = storage.put, 0

    def switch_during_store(*args):
        nonlocal stored_count
        assert not db_session.in_transaction()
        result = put(*args)
        stored_count += 1
        if stored_count == 2:
            # Task12 owns the lifecycle service; simulate its committed, Project-locked
            # final state here to prove the uploader rechecks after storage I/O.
            with factory() as other, other.begin():
                project = other.get(Project, p.id, with_for_update=True)
                old = other.get(ProjectWorkspace, p.active_workspace_id)
                old.deleted_at = utcnow() if discard else None
                old.archived_at = None if discard else utcnow()
                audit = {
                    "created_at": utcnow(),
                    "updated_at": utcnow(),
                    "created_by": 1,
                    "updated_by": 1,
                }
                dao = WorkspaceDAO(other)
                current = dao.create({"project_id": p.id, "sequence": 2, **audit})
                project.active_workspace_id = current.id
                project.row_version += 1
                other.flush()
                dao.create_settings(current.id, audit)
                dao.create_story_document(current.id, audit)
        return result

    storage.put = switch_during_store
    service = ImageUploadService(db_session, settings(), storage)
    with pytest.raises(NotFound if discard else WorkflowError) as rejected:
        service.upload_asset(p.id, p.active_workspace_id, asset.id, upload_files())
    if not discard:
        assert rejected.value.code == "workspace_archived"
    with factory() as verification:
        for model in (MediaFile, MediaAsset, ImageGroup, ImageGroupItem):
            assert verification.scalar(select(func.count()).select_from(model)) == 0
        assert verification.get(Project, p.id).active_workspace_id != p.active_workspace_id
    assert not storage.objects and len(storage.deleted) == 2
    assert all(version == "test-version" for _locator, version in storage.deleted)


def test_mysql_uncertain_commit_retains_independently_visible_references(db_session, monkeypatch):
    p = new_workbench(db_session)
    asset = new_asset(db_session, p, name="庭院", kind="scene")
    storage = VersionedStorage()
    service = ImageUploadService(db_session, settings(), storage)
    transaction, calls = service._transaction, 0

    @contextmanager
    def acknowledgement_lost(**kwargs):
        nonlocal calls
        calls += 1
        with transaction(**kwargs):
            yield
        if calls == 2:
            raise RuntimeError("commit acknowledgement lost")

    monkeypatch.setattr(service, "_transaction", acknowledgement_lost)
    with pytest.raises(RuntimeError, match="acknowledgement"):
        service.upload_asset(p.id, p.active_workspace_id, asset.id, upload_files())
    with session_factory(db_session.get_bind())() as verification:
        assert verification.scalar(select(func.count()).select_from(MediaFile)) == 2
        assert verification.scalar(select(func.count()).select_from(MediaAsset)) == 2
        assert verification.scalar(select(func.count()).select_from(ImageGroupItem)) == 2
    assert len(storage.objects) == 2 and not storage.deleted


@pytest.mark.parametrize("request_context", [False, True])
def test_mysql_operation_locks_project_before_ordinary_snapshot(db_session, request_context):
    p = new_workbench(db_session)
    subject = new_subject(db_session, p, kind="scene", name="庭院", summary="晴天")
    asset = new_asset(db_session, p, name="庭院", kind="scene", subject_id=subject.id)
    storage, config = VersionedStorage(), settings()
    uploads = ImageUploadService(db_session, config, storage)
    group = uploads.upload_asset(p.id, p.active_workspace_id, asset.id, upload_files(1))
    uploads.primary(group.id, primary_body(group))
    factory = session_factory(db_session.get_bind())
    writer_ready, waiter_attempting_lock = Event(), Event()

    def writer():
        with factory() as session:

            def pause_before_flush(_session, _context, _instances):
                if not writer_ready.is_set():
                    writer_ready.set()
                    assert waiter_attempting_lock.wait(timeout=15)

            event.listen(session, "before_flush", pause_before_flush)
            return SubjectService(session).patch(
                p.id, p.active_workspace_id, subject.id, {"row_version": 1, "summary": "暴雨"}
            )

    def waiter():
        with factory() as session:
            if request_context:
                session.info.update(request_project=p.id, resource_scope=(None, p.id))

            def before_project_lock(state):
                if (
                    not waiter_attempting_lock.is_set()
                    and state.is_select
                    and state.statement._for_update_arg is not None
                    and state.bind_mapper.class_ is Project
                ):
                    waiter_attempting_lock.set()

            event.listen(session, "do_orm_execute", before_project_lock)
            result = ImageOperationService(session, config, storage).create_operation(
                {
                    "item_id": group.items[0].id,
                    "expected_item_version": group.items[0].item_version,
                    "operation_type": "crop",
                    "parameters": {"width": 0.5},
                },
                str(uuid4()),
            )
            with session.begin():
                return session.get(ImageOperation, int(result["id"])).prepared_data["source_hash"]

    with ThreadPoolExecutor(max_workers=2) as workers:
        writing = workers.submit(writer)
        assert writer_ready.wait(timeout=15)
        waiting = workers.submit(waiter)
        digest = waiting.result(timeout=20)
        assert writing.result(timeout=20).summary == "暴雨"
    with factory() as verification, verification.begin():
        row = verification.get(Asset, asset.id)
        assert digest == ImageGroupService(verification).context("asset", row)
