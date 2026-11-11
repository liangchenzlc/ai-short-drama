from io import BytesIO
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import Asset, AssetVersion, MediaFile
from short_drama.schemas.creation.assets.management.assets import AssetCreate, AssetPatch
from short_drama.schemas.creation.assets.management.library import AssetLibraryCreate
from short_drama.service.base import utcnow
from short_drama.service.creation.assets.images.image import AssetImageService
from short_drama.service.creation.assets.images.image_context import (
    asset_image_content,
    asset_image_content_hash,
    asset_image_stale_reason,
)
from short_drama.service.creation.assets.management.assets import AssetService
from short_drama.service.creation.assets.management.library import (
    AssetLibraryService,
    creation_fingerprint,
)
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.projects.management.project import ProjectService
from short_drama.utils.snowflake import next_id
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_subject, new_workbench


def test_assets_accept_optional_subject_binding_and_reject_retired_fields():
    created = AssetCreate(kind="character", name="  雨衣  ", subject_id="3")
    assert created.name == "雨衣" and created.subject_id == 3
    assert AssetCreate(kind="prop", name="红伞").subject_id is None
    assert AssetPatch(row_version="3", subject_id=None).subject_id is None
    for field, value in {
        "description": "old",
        "profile": {},
        "label": "old",
        "tags": [],
        "scene_time": "night",
        "state": "confirmed",
    }.items():
        with pytest.raises(ValidationError):
            AssetCreate.model_validate({"kind": "character", "name": "雨衣", field: value})
        with pytest.raises(ValidationError):
            AssetPatch.model_validate({"row_version": "1", field: value})
    for payload in ({"name": "new"}, {"row_version": "3"}, {"row_version": "3", "kind": "invalid"}):
        with pytest.raises(ValidationError):
            AssetPatch.model_validate(payload)


@pytest.mark.parametrize("field", ["model_id", "media_id", "state", "row_version"])
def test_public_asset_creation_rejects_server_owned_fields_even_when_null(field):
    with pytest.raises(ValidationError):
        AssetLibraryCreate.model_validate({"kind": "prop", "name": "umbrella", field: None})


def test_creation_fingerprint_includes_project_workspace_and_normalized_payload():
    payload = AssetCreate(kind="prop", name=" 红伞 ")
    digest = creation_fingerprint(7, 9, payload)
    assert digest == creation_fingerprint(7, 9, AssetCreate(kind="prop", name="红伞"))
    assert digest != creation_fingerprint(8, 9, payload)
    assert digest != creation_fingerprint(7, 10, payload)


def test_asset_fields_reject_retired_shared_confirmation():
    with pytest.raises(ValidationError):
        AssetPatch(row_version=1, prompt="portrait", confirm_shared=True)


def test_project_creation_replay_does_not_restore_removed_asset():
    with generation_session() as session:
        project = ProjectService(session).create_project({"name": "Work"})
        service = AssetLibraryService(session)
        payload = {"kind": "prop", "name": "umbrella"}
        first, created = service.create(
            project.id, project.active_workspace_id, payload, idempotency_key="first"
        )
        replay, again = service.create(
            project.id, project.active_workspace_id, payload, idempotency_key="first"
        )
        assert created and not again and replay.id == first.id
        second, _ = service.create(
            project.id, project.active_workspace_id, payload, idempotency_key="second"
        )
        assert second.id != first.id
        service.delete(project.id, project.active_workspace_id, first.id, first.row_version)
        with pytest.raises(WorkflowError) as removed:
            service.create(
                project.id, project.active_workspace_id, payload, idempotency_key="first"
            )
        assert removed.value.code == "asset_creation_removed"
        assert [
            item.id for item in service.list(project.id, project.active_workspace_id)["items"]
        ] == [second.id]
        with pytest.raises(NotFound):
            service.get(project.id, project.active_workspace_id, first.id)


@pytest.mark.parametrize("operation", ["list", "candidate", "confirm", "upload", "edit"])
def test_removed_asset_rejects_internal_image_and_edit_operations(operation):
    with generation_session() as session:
        project = ProjectService(session).create_project({"name": "Work"})
        library = AssetLibraryService(session)
        item, _ = library.create(
            project.id,
            project.active_workspace_id,
            {"kind": "prop", "name": "umbrella"},
            idempotency_key="removed",
        )
        library.delete(project.id, project.active_workspace_id, item.id, item.row_version)

        def unexpected_upload(*_args, **_kwargs):
            pytest.fail("Removed assets must be rejected before storage I/O")

        images = AssetImageService(
            session, SimpleNamespace(), SimpleNamespace(upload=unexpected_upload)
        )
        with pytest.raises(NotFound):
            if operation == "list":
                images.list(item.id)
            elif operation == "candidate":
                images.add_candidate(item.id, "999")
            elif operation == "confirm":
                images.confirm(
                    item.id,
                    {"row_version": item.row_version, "media_id": "999", "expected_media_id": None},
                )
            elif operation == "upload":
                images.upload(item.id, BytesIO(b""), 0, "image.png")
            else:
                AssetService(session).update(
                    item.id, {"row_version": item.row_version, "name": "new"}
                )


def test_project_patch_keeps_cas_and_immutable_artwork_without_shared_confirmation():
    with generation_session() as session:
        project = ProjectService(session).create_project({"name": "Work"})
        service = AssetLibraryService(session)
        item, _ = service.create(
            project.id,
            project.active_workspace_id,
            {"kind": "character", "name": "Hero"},
            idempotency_key="hero",
        )
        changed = service.patch(
            project.id,
            project.active_workspace_id,
            item.id,
            {"row_version": "1", "name": "changed"},
        )
        assert (changed.row_version, changed.reference_count) == (2, 0)
        with pytest.raises(WorkflowError) as conflict:
            service.patch(
                project.id,
                project.active_workspace_id,
                item.id,
                {"row_version": "1", "name": "stale"},
            )
        assert conflict.value.code == "asset_version_conflict"
        with session.begin():
            history = list(
                session.scalars(
                    select(AssetVersion)
                    .where(AssetVersion.asset_id == int(item.id))
                    .order_by(AssetVersion.version)
                )
            )
            assert [row.version for row in history] == [1, 2]
            assert session.get(Asset, int(item.id)).current_version_id == history[-1].id


def test_unchanged_save_fences_delayed_input_without_artwork_history():
    with generation_session() as session:
        project = ProjectService(session).create_project({"name": "Work"})
        service = AssetLibraryService(session)
        item, _ = service.create(
            project.id,
            project.active_workspace_id,
            {"kind": "character", "name": "Hero"},
            idempotency_key="hero",
        )
        with session.begin():
            stored = session.get(Asset, int(item.id))
            pointer = stored.current_version_id
        saved = service.patch(
            project.id, project.active_workspace_id, item.id, {"row_version": "1", "name": "Hero"}
        )
        assert saved.row_version == 2
        with session.begin():
            assert session.get(Asset, int(item.id)).current_version_id == pointer
            assert len(list(session.scalars(select(AssetVersion)))) == 1


def test_shared_subject_is_live_without_changing_production_facts_or_history():
    with generation_session() as session:
        p = new_workbench(session)
        subject = new_subject(
            session,
            p,
            kind="character",
            name="林晚",
            description="black hair",
            profile={"identity": "lead"},
        )
        a = new_asset(
            session, p, kind="character", name="雨衣", subject_id=subject.id, prompt="wet coat"
        )
        b = new_asset(session, p, kind="character", name="便装", subject_id=subject.id)
        loose = new_asset(session, p, kind="prop", name="红伞")
        assert a.subject.id == b.subject.id == subject.id and loose.subject is None
        assert a.media_id is None and loose.media_id is None
        library = AssetLibraryService(session)
        now = utcnow()
        media = MediaFile(
            id=next_id(),
            project_id=p.id,
            format_code="image/png",
            storage_locator=f"minio://image/{next_id()}.png",
            original_name="Raincoat",
            created_at=now,
            updated_at=now,
        )
        with session.begin():
            session.add(media)
        AssetService(session).update(a.id, {"row_version": a.row_version, "media_id": media.id})
        a = library.get(p.id, p.active_workspace_id, a.id)
        with session.begin():
            from short_drama.service.assistant.operations.standard import AssistantStandardService
            from short_drama.service.creation.storyboard.management.storyboard import (
                ProjectStoryboardService,
            )

            saved = AssistantStandardService._snapshot(
                session.get(Asset, a.id), "asset", ProjectStoryboardService(session)
            )
            assert saved["subject_id"] == str(subject.id)
            history = list(session.scalars(select(AssetVersion).order_by(AssetVersion.id)))
            frozen = [(v.id, v.snapshot_json.copy(), v.content_hash) for v in history]
            asset = session.get(Asset, a.id)
            before = asset_image_content(asset)
            request = {
                "source": {"scene": "asset_image", "asset_id": str(a.id)},
                "source_snapshot": {"asset_content_hash": asset_image_content_hash(before)},
            }
        updated = SubjectService(session).patch(
            p.id,
            p.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "name": "Renamed", "description": "white hair"},
        )
        for saved in (a, b):
            current = library.get(p.id, p.active_workspace_id, saved.id)
            assert current.subject.name == updated.name
            assert current.subject.description == "white hair"
            assert (current.name, current.row_version, current.media_id, current.prompt) == (
                saved.name,
                saved.row_version,
                saved.media_id,
                saved.prompt,
            )
        with session.begin():
            from short_drama.schemas.assistant.operations.projects import ReadProjectCollection
            from short_drama.service.assistant.operations.projects import read_assets_locked
            from short_drama.service.creation.assets.management.version import AssetVersionService

            results = read_assets_locked(
                session, None, ReadProjectCollection(project_id=p.id), None, None
            )
            current = next(item for item in results["items"] if item["id"] == str(a.id))
            assert current["subject_id"] == str(subject.id)
            assert current["subject"]["description"] == "white hair"
            asset = session.get(Asset, a.id)
            assert asset_image_stale_reason(asset, request) == "content_changed"
            snapshot = AssetVersionService(session).current_snapshot_locked(asset)
            assert snapshot["subject"]["description"] == "black hair"
            assert [
                (v.id, v.snapshot_json, v.content_hash)
                for v in session.scalars(select(AssetVersion).order_by(AssetVersion.id))
            ] == frozen
        replacement = new_subject(session, p, kind="character", name="Replacement")
        for subject_id in (replacement.id, None):
            a = library.patch(
                p.id,
                p.active_workspace_id,
                a.id,
                {"row_version": a.row_version, "subject_id": subject_id},
            )
            assert a.subject_id == subject_id
            assert (a.name, a.prompt, a.media_id) == ("雨衣", "wet coat", media.id)


def test_archived_subject_keeps_existing_binding_and_usage_counts_only_active_assets():
    with generation_session() as session:
        p = new_workbench(session)
        subject = new_subject(session, p, kind="character", name="林晚")
        a = new_asset(session, p, kind="character", name="雨衣", subject_id=subject.id)
        b = new_asset(session, p, kind="character", name="便装", subject_id=subject.id)
        loose = new_asset(session, p, kind="character", name="无绑定")
        subjects = SubjectService(session)
        subjects.patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 1, "archived": True}
        )
        library = AssetLibraryService(session)
        saved = library.patch(
            p.id,
            p.active_workspace_id,
            a.id,
            {"row_version": 1, "name": "雨衣新", "subject_id": subject.id},
        )
        assert saved.subject.archived
        assert subjects.usage(p.id, p.active_workspace_id, subject.id).bound_asset_count == 2
        for operation in ("create", "replace"):
            with pytest.raises(WorkflowError) as error:
                if operation == "create":
                    new_asset(session, p, kind="character", name="新", subject_id=subject.id)
                else:
                    library.patch(
                        p.id,
                        p.active_workspace_id,
                        loose.id,
                        {"row_version": 1, "subject_id": subject.id},
                    )
            assert error.value.code == "subject_archived" and error.value.status_code == 409
        library.delete(p.id, p.active_workspace_id, b.id, b.row_version)
        assert subjects.usage(p.id, p.active_workspace_id, subject.id).bound_asset_count == 1
        unbound = library.patch(
            p.id,
            p.active_workspace_id,
            a.id,
            {"row_version": saved.row_version, "subject_id": None},
        )
        assert unbound.subject_id is None and unbound.subject is None
        assert subjects.usage(p.id, p.active_workspace_id, subject.id).bound_asset_count == 0
        assert library.list(p.id, p.active_workspace_id, subject_id=subject.id)["total"] == 0


def test_retired_extraction_has_no_admission_or_adoption_route():
    from short_drama.api.v1.creation.storyboard.management.generation import router
    from short_drama.schemas.generations.admission.generation import TextGenerationCreate

    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                "source": {
                    "scene": "script_assets",
                    "project_id": "1",
                    "script_id": "2",
                    "content_version": "1",
                }
            }
        )
    assert all("asset-extraction" not in route.path for route in router.routes)
