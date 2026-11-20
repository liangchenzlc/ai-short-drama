import threading
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain import Asset, Project, Subject
from short_drama.service.creation.assets.management.assets import AssetService
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.projects.management.project import ProjectService
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    new_workbench,
)

pytestmark = pytest.mark.integration


def png_bytes():
    output = BytesIO()
    Image.new("RGB", (3, 2), "red").save(output, format="PNG")
    return output.getvalue()


def test_library_idempotency_sharing_boundaries_and_in_use_removal(db_session):
    projects = ProjectService(db_session)
    first_project = projects.create_project({"name": "first"})
    other_project = projects.create_project({"name": "other"})
    libraries = AssetLibraryService(db_session)
    item, created = libraries.create(
        first_project.id,
        first_project.active_workspace_id,
        {"kind": "prop", "name": "umbrella"},
        idempotency_key="asset-key",
    )
    assert created is True
    replay, created = libraries.create(
        first_project.id,
        first_project.active_workspace_id,
        {"kind": "prop", "name": "umbrella"},
        idempotency_key="asset-key",
    )
    assert (created, replay.id) == (False, item.id)
    with pytest.raises(WorkflowError) as error:
        libraries.create(
            first_project.id,
            first_project.active_workspace_id,
            {"kind": "prop", "name": "changed"},
            idempotency_key="asset-key",
        )
    assert error.value.code == "idempotency_conflict"
    assert libraries.list(other_project.id, other_project.active_workspace_id)["total"] == 0

    episode = new_episode(db_session, first_project)
    shot = new_shot(db_session, first_project, episode, asset_ids=[item.id])
    libraries.delete(first_project.id, first_project.active_workspace_id, item.id, item.row_version)
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    after = ProjectStoryboardService(db_session).get(
        first_project.id, first_project.active_workspace_id, episode.id, shot.id
    )
    assert after.asset_ids == [] and after.row_version == shot.row_version + 1


def test_unnamed_asset_is_persisted_and_retried_without_duplication(db_session):
    p = new_workbench(db_session)
    service = AssetLibraryService(db_session)
    first, created = service.create(
        p.id, p.active_workspace_id, {"kind": "scene"}, idempotency_key="unnamed"
    )
    replay, repeated = service.create(
        p.id, p.active_workspace_id, {"kind": "scene"}, idempotency_key="unnamed"
    )
    assert created and not repeated and first.id == replay.id
    assert service.get(p.id, p.active_workspace_id, first.id).name == "未命名资产"
    assert service.list(p.id, p.active_workspace_id)["total"] == 1


def test_native_asset_create_persists_schema_default_name(db_session):
    p = new_workbench(db_session)
    asset = AssetService(db_session).create({"kind": "scene"}, project_id=p.id)
    saved = AssetLibraryService(db_session).get(p.id, p.active_workspace_id, asset.id)
    assert saved.name == "未命名资产" and saved.kind == "scene"


def test_deleted_asset_creation_key_remains_reserved_for_the_owner(db_session):
    project = ProjectService(db_session).create_project({"name": "replay"})
    service = AssetLibraryService(db_session)
    payload = {"kind": "prop", "name": "umbrella"}
    asset, _ = service.create(
        project.id, project.active_workspace_id, payload, idempotency_key="same-key"
    )
    service.delete(project.id, project.active_workspace_id, asset.id, asset.row_version)
    with pytest.raises(WorkflowError) as removed:
        service.create(project.id, project.active_workspace_id, payload, idempotency_key="same-key")
    assert removed.value.code == "asset_creation_removed"
    with pytest.raises(WorkflowError) as changed:
        service.create(
            project.id,
            project.active_workspace_id,
            {**payload, "name": "changed"},
            idempotency_key="same-key",
        )
    assert changed.value.code == "idempotency_conflict"
    replacement, created = service.create(
        project.id, project.active_workspace_id, payload, idempotency_key="new-key"
    )
    assert created and replacement.id != asset.id


def test_mysql_composite_subject_and_workspace_foreign_keys(db_session):
    p, other = new_workbench(db_session), new_workbench(db_session)
    person = new_subject(db_session, p, kind="character", name="Person")
    scene = new_subject(db_session, p, kind="scene", name="Cafe")
    foreign = new_subject(db_session, other, kind="character", name="Other")
    asset = new_asset(db_session, p, kind="character", name="Costume", subject_id=person.id)
    for changes in (
        {"subject_id": foreign.id},
        {"subject_id": scene.id},
        {"subject_id": None, "workspace_id": other.active_workspace_id},
    ):
        with pytest.raises(IntegrityError) as error, db_session.get_bind().begin() as connection:
            connection.execute(
                update(Asset.__table__).where(Asset.id == asset.id).values(**changes)
            )
        assert error.value.orig.args[0] == 1452
    library = AssetLibraryService(db_session)
    for target, code in ((foreign, "not_found"), (scene, "subject_kind_mismatch")):
        with pytest.raises(BusinessError) as error:
            library.patch(
                p.id, p.active_workspace_id, asset.id, {"row_version": 1, "subject_id": target.id}
            )
        assert error.value.code == code
    assert library.get(p.id, p.active_workspace_id, asset.id).subject.id == person.id


def test_mysql_live_subject_usage_snapshot_and_insert_order(db_session):
    p = new_workbench(db_session)
    subject = new_subject(db_session, p, kind="character", name="Person", description="old")
    a = new_asset(db_session, p, kind="character", name="Coat", subject_id=subject.id)
    b = new_asset(db_session, p, kind="character", name="Shirt", subject_id=subject.id)
    loose = new_asset(db_session, p, kind="prop", name="Umbrella")
    assert (a.position, b.position, loose.position) == (1, 2, 3)
    subjects, library = SubjectService(db_session), AssetLibraryService(db_session)
    assert subjects.usage(p.id, p.active_workspace_id, subject.id).bound_asset_count == 2
    subjects.patch(
        p.id,
        p.active_workspace_id,
        subject.id,
        {"row_version": 1, "description": "new", "archived": True},
    )
    page = library.list(p.id, p.active_workspace_id, subject_id=subject.id)
    assert page["total"] == 2
    assert all(
        item.subject.description == "new" and item.subject.archived for item in page["items"]
    )
    with db_session.begin():
        from short_drama.service.creation.assets.management.version import AssetVersionService

        snapshot = AssetVersionService(db_session).current_snapshot_locked(
            db_session.get(Asset, a.id)
        )
        assert snapshot["subject"]["description"] == "old"
    with pytest.raises(WorkflowError) as error:
        new_asset(db_session, p, kind="character", name="Third", subject_id=subject.id)
    assert error.value.code == "subject_archived"
    library.delete(p.id, p.active_workspace_id, b.id, b.row_version)
    assert subjects.usage(p.id, p.active_workspace_id, subject.id).bound_asset_count == 1
    library.delete(p.id, p.active_workspace_id, loose.id, loose.row_version)
    assert new_asset(db_session, p, kind="prop", name="New umbrella").position == 4


def test_mysql_waiting_creation_reads_subject_after_project_lock(mysql_engine, db_session):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import event

    from tests.support.integration.identity import session_factory

    p = new_workbench(db_session)
    subject = new_subject(db_session, p, kind="character", name="Person")
    factory = session_factory(mysql_engine)
    waiting = threading.Event()

    def creating():
        with factory() as session:
            session.info["request_project"] = p.id

            def before(state):
                statement = str(state.statement)
                if "projects" in statement and "FOR UPDATE" in statement.upper():
                    waiting.set()

            event.listen(session, "do_orm_execute", before)
            try:
                return new_asset(session, p, kind="character", name="Late", subject_id=subject.id)
            except WorkflowError as error:
                return error

    with factory() as blocker, ThreadPoolExecutor(max_workers=1) as workers:
        with blocker.begin():
            blocker.scalar(select(Project).where(Project.id == p.id).with_for_update())
            future = workers.submit(creating)
            assert waiting.wait(10)
            row = blocker.scalar(select(Subject).where(Subject.id == subject.id).with_for_update())
            from short_drama.service.base import utcnow

            row.archived_at = utcnow()
        result = future.result(timeout=15)
    assert isinstance(result, WorkflowError) and result.code == "subject_archived"
