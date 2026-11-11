import threading
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain import Asset, AssetImageCandidate, MediaFile, Project, Subject
from short_drama.service.creation.assets.images.image import AssetImageService
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.storyboard.management.script import ShotScriptService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.projects.management.project import ProjectService
from tests.support.integration.identity import actor as fixture_actor
from tests.support.workbench_fixtures import new_asset, new_subject, new_workbench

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
        {"kind": "prop", "name": "umbrella", "prompt": "red umbrella"},
        idempotency_key="asset-key",
    )
    assert created is True
    replay, created = libraries.create(
        first_project.id,
        first_project.active_workspace_id,
        {"kind": "prop", "name": "umbrella", "prompt": "red umbrella"},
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

    shot = ShotScriptService(db_session).create({"project_id": first_project.id, "position": 1})
    ShotAssetService(db_session).create(
        {"shot_id": shot.id, "project_id": first_project.id, "asset_id": item.id}
    )
    with pytest.raises(WorkflowError) as error:
        libraries.delete(
            first_project.id, first_project.active_workspace_id, item.id, item.row_version
        )
    assert error.value.code == "asset_in_use"
    assert error.value.details == {"references": [str(shot.id)]}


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


def test_concurrent_identical_upload_keeps_one_candidate_and_compensates_loser(
    mysql_engine, db_session
):
    project = ProjectService(db_session).create_project({"name": "upload"})
    item, _ = AssetLibraryService(db_session).create(
        project.id,
        project.active_workspace_id,
        {"kind": "prop", "name": "umbrella", "prompt": "red umbrella"},
        idempotency_key="upload-key",
    )
    data = png_bytes()
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    state = {"next": 0, "deleted": []}

    class Storage:
        def upload(self, _stream, *, length, content_type):
            with lock:
                state["next"] += 1
                number = state["next"]
            barrier.wait(timeout=10)
            return SimpleNamespace(
                storage_locator=f"minio://image/concurrent-{number}.png",
                size=length,
                content_type=content_type,
                version_id=f"v{number}",
            )

        def delete(self, locator, *, version_id=None):
            with lock:
                state["deleted"].append((locator, version_id))

        def download_url(self, locator):
            return f"https://signed.test/{locator.rsplit('/', 1)[-1]}"

    results = []
    errors = []

    def upload():
        try:
            with Session(
                mysql_engine,
                expire_on_commit=False,
                autoflush=False,
                info={"actor": fixture_actor()},
            ) as session:
                result, created = AssetImageService(session, SimpleNamespace(), Storage()).upload(
                    item.id, BytesIO(data), len(data), "same.png", "image/png"
                )
                with lock:
                    results.append((result.id, created))
        except Exception as error:
            with lock:
                errors.append(error)

    threads = [threading.Thread(target=upload) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not errors
    assert len(results) == 2
    assert {created for _, created in results} == {False, True}
    assert len({identifier for identifier, _ in results}) == 1
    assert len(state["deleted"]) == 1
    with Session(mysql_engine) as session:
        assert session.scalar(select(func.count()).select_from(AssetImageCandidate)) == 1
        assert session.scalar(select(func.count()).select_from(MediaFile)) == 1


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
