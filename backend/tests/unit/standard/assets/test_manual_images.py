"""Real PNGs and business services; object storage is the in-memory Storage double."""

import asyncio
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.pool import StaticPool

from short_drama.api.dependencies.session import get_session
from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    AIModelConfig,
    Asset,
    AssetImageCandidate,
    AsyncTask,
    ImageGroup,
    ImageGroupItem,
    MediaAsset,
    MediaFile,
    MediaRecycleBin,
    ShotImage,
    ShotScript,
)
from short_drama.main import create_app
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.media.image_tools.operations import ImageOperationService
from short_drama.storage.models import ObjectLocation, StoredObject
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench
from tests.unit.standard.assets.test_image_groups import Storage, pixels


@pytest.fixture
def manual():
    session = generation_session(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    settings = Settings(_env_file=None, auth_enabled=False, agent_enabled=False)
    storage = Storage()
    project = new_workbench(session)
    asset = new_asset(session, project, name="庭院", kind="scene")
    episode = new_episode(session, project)
    shot = new_shot(session, project, episode, script="雨夜")
    app = create_app(settings)
    app.state.storage = storage
    app.dependency_overrides[get_session] = lambda: session
    scope = f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}"
    try:
        yield SimpleNamespace(
            session=session,
            settings=settings,
            storage=storage,
            project=project,
            asset=asset,
            episode=episode,
            shot=shot,
            app=app,
            asset_path=f"{scope}/assets/{asset.id}",
            shot_path=f"{scope}/episodes/{episode.id}/shots/{shot.id}",
        )
    finally:
        session.close()
        session.get_bind().dispose()


def client(manual):
    return httpx.AsyncClient(transport=httpx.ASGITransport(manual.app), base_url="http://test")


def two_pngs():
    return [
        ("files", ("one.png", pixels(), "application/octet-stream")),
        ("files", ("two.png", pixels((9, 7)), "image/png")),
    ]


def selection(group, index=0):
    item = group["items"][index]
    return {
        "group_id": group["id"],
        "item_id": item["id"],
        "expected_target_version": group["target_version"],
        "expected_primary_version": group["primary_version"],
        "expected_item_version": item["item_version"],
    }


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_upload_without_model_then_adopt_and_withdraw_retains_history(manual, kind):
    path = getattr(manual, f"{kind}_path")

    async def run():
        async with client(manual) as http:
            response = await http.post(f"{path}/images", files=two_pngs())
            assert response.status_code == 201, response.text
            group = response.json()
            assert (group["kind"], group["status"], group["is_current"]) == (
                "upload",
                "completed",
                False,
            )
            assert group["task_id"] is None and len(group["items"]) == 2
            assert group["primary_index"] is None
            assert all(item["status"] == "ready" for item in group["items"])
            assert all(item["prompt"] is None for item in group["items"])
            assert all(
                isinstance(group[key], str)
                for key in ("id", "target_id", "target_version", "primary_version")
            )
            with manual.session.begin():
                target = manual.session.get(
                    Asset if kind == "asset" else ShotScript, int(group["target_id"])
                )
                assert target.row_version == 1
                if kind == "asset":
                    assert target.media_id is None
                else:
                    assert manual.session.scalar(select(ShotImage)) is None
                assert len(manual.session.scalars(select(MediaAsset)).all()) == 2
                assert all(
                    row.record_id is None for row in manual.session.scalars(select(MediaAsset))
                )
                for model in (
                    AIModelConfig,
                    AsyncTask,
                    AIGenerationRecord,
                    AssetImageCandidate,
                    MediaRecycleBin,
                ):
                    assert manual.session.scalar(select(func.count()).select_from(model)) == 0
            chosen = await http.put(f"{path}/current-image", json=selection(group, 1))
            assert chosen.status_code == 200, chosen.text
            adopted = chosen.json()
            assert adopted["is_current"] and adopted["primary_index"] == 2
            assert int(adopted["target_version"]) == 2
            with manual.session.begin():
                target = manual.session.get(
                    Asset if kind == "asset" else ShotScript, int(group["target_id"])
                )
                projection = target if kind == "asset" else manual.session.scalar(select(ShotImage))
                assert str(projection.media_id) == group["items"][1]["media_id"]
                if kind == "shot":
                    assert projection.layout is projection.resolution is projection.prompt is None
                    assert "state" not in ShotImage.__table__.c
            removed = await http.delete(
                f"{path}/current-image", params={"row_version": adopted["target_version"]}
            )
            assert removed.status_code == 204 and not removed.content
            page = (await http.get(f"{path}/images")).json()
            old = page["items"][0]
            assert page["total"] == 1 and not old["is_current"]
            assert (
                old["primary_index"] == 2 and old["primary_version"] == adopted["primary_version"]
            )
            assert [item["item_version"] for item in old["items"]] == [
                item["item_version"] for item in group["items"]
            ]
            assert int(old["target_version"]) == 3
            repeated = await http.delete(
                f"{path}/current-image", params={"row_version": old["target_version"]}
            )
            assert repeated.status_code == 204
            assert (await http.get(f"{path}/images")).json()["items"][0]["target_version"] == old[
                "target_version"
            ]
            with manual.session.begin():
                assert manual.session.scalar(select(func.count()).select_from(ImageGroupItem)) == 2
                assert manual.session.scalar(select(func.count()).select_from(MediaFile)) == 2
                assert manual.session.scalar(select(func.count()).select_from(MediaRecycleBin)) == 0
                if kind == "asset":
                    assert manual.session.get(Asset, manual.asset.id).media_id is None
                else:
                    assert manual.session.scalar(select(ShotImage)) is None

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["asset", "shot"])
@pytest.mark.parametrize(
    "invalid,status",
    [(b"broken PNG", 422), (b"x" * (20 * 1024**2 + 1), 413)],
    ids=["corrupt", "oversized"],
)
def test_invalid_second_file_never_creates_a_partial_group(manual, kind, invalid, status):
    async def run():
        async with client(manual) as http:
            files = [two_pngs()[0], ("files", ("bad.png", invalid, "image/png"))]
            response = await http.post(f"{getattr(manual, f'{kind}_path')}/images", files=files)
            assert response.status_code == status, response.text
        with manual.session.begin():
            for model in (
                MediaFile,
                MediaAsset,
                ImageGroup,
                ImageGroupItem,
                AsyncTask,
                AIGenerationRecord,
            ):
                assert manual.session.scalar(select(func.count()).select_from(model)) == 0
        assert manual.storage.objects == {}

    asyncio.run(run())


def test_manual_media_library_reads_and_renames_without_a_generation_record(manual):
    async def run():
        async with client(manual) as http:
            uploaded = await http.post(f"{manual.asset_path}/images", files=two_pngs())
            assert uploaded.status_code == 201, uploaded.text
            response = await http.get(
                "/api/v1/media-library/items", params={"project_id": str(manual.project.id)}
            )
            assert response.status_code == 200, response.text
            page = response.json()
            assert page["total"] == 2
            row = page["items"][0]
            assert row["record_id"] is row["generation_id"] is row["source"] is None
            assert row["project_id"] == str(manual.project.id)
            assert row["url"] and (row["width"], row["height"]) == (9, 7)
            detail = await http.get(f"/api/v1/media-library/items/{row['id']}")
            assert detail.status_code == 200 and detail.json() == row
            renamed = await http.patch(
                f"/api/v1/media-library/items/{row['id']}",
                json={"name": "原图", "row_version": row["row_version"]},
            )
            assert renamed.status_code == 200, renamed.text
            assert renamed.json()["name"] == "原图" and renamed.json()["row_version"] == "2"

    asyncio.run(run())


@pytest.mark.parametrize("target_type", ["asset_image", "shot_image"])
def test_media_library_old_image_apply_requires_group_and_item_versions(manual, target_type):
    async def run():
        async with client(manual) as http:
            uploaded = await http.post(f"{manual.asset_path}/images", files=two_pngs())
            assert uploaded.status_code == 201, uploaded.text
            with manual.session.begin():
                media_asset_id = manual.session.scalars(select(MediaAsset.id)).first()
            response = await http.post(
                f"/api/v1/media-library/items/{media_asset_id}/apply",
                json={
                    "target": {
                        "type": target_type,
                        "id": str(
                            manual.asset.id if target_type == "asset_image" else manual.shot.id
                        ),
                    },
                    "expected_media_id": None,
                    "expected_row_version": "1",
                    **({"expected_context_hash": "a" * 64} if target_type == "shot_image" else {}),
                },
            )
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "image_group_adoption_required"

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_nested_target_group_item_and_three_versions_are_checked(manual, kind):
    other_asset = new_asset(manual.session, manual.project, name="伞", kind="prop")
    other_episode = new_episode(manual.session, manual.project)
    other = f"{manual.asset_path.rsplit('/', 1)[0]}/{other_asset.id}"
    path = getattr(manual, f"{kind}_path")

    async def run():
        async with client(manual) as http:
            group = (await http.post(f"{path}/images", files=two_pngs())).json()
            alien = (await http.post(f"{other}/images", files=two_pngs())).json()
            payload = selection(group)
            wrong_group = await http.put(f"{path}/current-image", json=selection(alien))
            assert wrong_group.status_code == 404
            wrong_item = await http.put(
                f"{path}/current-image", json={**payload, "item_id": alien["items"][0]["id"]}
            )
            assert wrong_item.status_code == 404
            for token in (
                "expected_target_version",
                "expected_primary_version",
                "expected_item_version",
            ):
                stale = await http.put(f"{path}/current-image", json={**payload, token: "2"})
                assert stale.status_code == 409, stale.text
                missing = await http.put(
                    f"{path}/current-image",
                    json={key: value for key, value in payload.items() if key != token},
                )
                assert missing.status_code == 422
            if kind == "shot":
                invalid_path = path.replace(
                    f"/episodes/{manual.episode.id}/", f"/episodes/{other_episode.id}/"
                )
                for method in ("get", "post"):
                    response = await getattr(http, method)(
                        f"{invalid_path}/images",
                        **({"files": two_pngs()} if method == "post" else {}),
                    )
                    assert response.status_code == 404
                assert (
                    await http.put(f"{invalid_path}/current-image", json=payload)
                ).status_code == 404
                assert (
                    await http.delete(f"{invalid_path}/current-image", params={"row_version": "1"})
                ).status_code == 404
            chosen = await http.put(f"{path}/current-image", json=payload)
            assert chosen.status_code == 200, chosen.text
            assert (await http.put(f"{path}/current-image", json=payload)).status_code == 409
            assert (
                await http.delete(f"{path}/current-image", params={"row_version": "1"})
            ).status_code == 409

    asyncio.run(run())


def upload_files(count=2):
    return [
        UploadFile(filename=f"{index}.png", file=BytesIO(pixels((12 + index, 8))))
        for index in range(count)
    ]


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_historical_group_can_be_adopted_then_original_position_restored(manual, kind):
    uploads = ImageUploadService(manual.session, manual.settings, manual.storage)
    tools = ImageOperationService(manual.session, manual.settings, manual.storage)
    args = [manual.project.id, manual.project.active_workspace_id]
    args.extend([manual.asset.id] if kind == "asset" else [manual.episode.id, manual.shot.id])
    group = getattr(uploads, f"upload_{kind}")(*args, upload_files()).model_dump(mode="json")
    target_id = manual.asset.id if kind == "asset" else manual.shot.id
    tools.primary(
        group["id"], {key: value for key, value in selection(group).items() if key != "group_id"}
    )

    def operate(current, operation_type, **extra):
        item = current["items"][0]
        operation = tools.create_operation(
            {
                "item_id": item["id"],
                "expected_item_version": item["item_version"],
                "operation_type": operation_type,
                **extra,
            },
            str(uuid4()),
        )
        return tools.execute_operation(operation["id"])

    operate(tools.current(kind, target_id), "crop", parameters={"width": 0.5})
    newer = getattr(uploads, f"upload_{kind}")(*args, upload_files(1)).model_dump(mode="json")
    tools.primary(
        newer["id"], {key: value for key, value in selection(newer).items() if key != "group_id"}
    )
    old = tools.detail(group["id"])
    tools.primary(
        old["id"], {key: value for key, value in selection(old).items() if key != "group_id"}
    )
    old = tools.current(kind, target_id)
    original = group["items"][0]["media_id"]
    assert old["items"][0]["history"][0]["media_id"] == original
    with pytest.raises(NotFound, match="历史"):
        tools.create_operation(
            {
                "item_id": old["items"][0]["id"],
                "expected_item_version": old["items"][0]["item_version"],
                "operation_type": "replace",
                "restore_media_id": group["items"][1]["media_id"],
            },
            str(uuid4()),
        )
    restored = operate(old, "replace", restore_media_id=original)
    current = tools.current(kind, target_id)
    assert restored["result_media_id"] == original
    assert current["id"] == group["id"] and current["primary_index"] == 1
    assert current["items"][0]["id"] == group["items"][0]["id"]
    assert current["items"][0]["item_version"] == "3"
    assert current["items"][0]["media_id"] == original
    with manual.session.begin():
        projection = (
            manual.session.get(Asset, target_id)
            if kind == "asset"
            else manual.session.scalar(select(ShotImage))
        )
        assert str(projection.media_id) == original
        assert manual.session.scalar(select(func.count()).select_from(MediaRecycleBin)) == 0


@pytest.mark.parametrize("with_actor", [True, False])
@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_adoption_rejects_foreign_project_media_with_or_without_actor(manual, with_actor, kind):
    uploads = ImageUploadService(manual.session, manual.settings, manual.storage)
    group = (
        uploads.upload_asset(
            manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files(1)
        )
        if kind == "asset"
        else uploads.upload_shot(
            manual.project.id,
            manual.project.active_workspace_id,
            manual.episode.id,
            manual.shot.id,
            upload_files(1),
        )
    )
    foreign_project = new_workbench(manual.session)
    foreign_asset = new_asset(manual.session, foreign_project, name="他处", kind="scene")
    foreign = uploads.upload_asset(
        foreign_project.id, foreign_project.active_workspace_id, foreign_asset.id, upload_files(1)
    )
    actor = manual.session.info.pop("actor")
    with manual.session.begin():
        # Simulate a persisted malformed link: no global Actor guard may replace
        # the adoption service's same-Project check for internal calls.
        manual.session.get(ImageGroupItem, group.items[0].id).media_id = foreign.items[0].media_id
    if with_actor:
        manual.session.info["actor"] = actor
    body = selection(group.model_dump(mode="json"))
    with pytest.raises(NotFound):
        uploads.primary(group.id, {key: value for key, value in body.items() if key != "group_id"})
    with manual.session.begin():
        assert manual.session.get(ImageGroup, group.id).primary_index is None
        assert (
            manual.session.get(
                Asset if kind == "asset" else ShotScript,
                manual.asset.id if kind == "asset" else manual.shot.id,
            ).row_version
            == 1
        )


class VersionedStorage(Storage):
    def __init__(self):
        super().__init__()
        self.deleted = []

    def stat(self, bucket, key):
        stored = super().stat(bucket, key)
        return StoredObject(**{**stored.__dict__, "version_id": "test-version"})

    def remove(self, bucket, key, **kwargs):
        self.deleted.append((ObjectLocation(bucket, key).locator, kwargs.get("version_id")))
        super().remove(bucket, key, **kwargs)


@pytest.mark.parametrize("failure", ["storage", "registration", "workspace"])
def test_batch_failure_compensates_only_uploaded_objects_after_rollback(
    manual, monkeypatch, failure
):
    from short_drama.dao.base import BaseDAO
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.base import utcnow

    storage = VersionedStorage()
    storage.objects[manual.settings.minio_image_bucket, "retained.png"] = pixels(), "image/png"
    uploads = ImageUploadService(manual.session, manual.settings, storage)
    put = storage.put
    calls = 0

    def fail_put(*args):
        nonlocal calls
        assert not manual.session.in_transaction()
        calls += 1
        if failure == "storage" and calls == 2:
            raise RuntimeError("storage unavailable")
        result = put(*args)
        if failure == "workspace" and calls == 2:
            with manual.session.begin():
                manual.session.get(
                    ProjectWorkspace, manual.project.active_workspace_id
                ).archived_at = utcnow()
        return result

    storage.put = fail_put
    create = BaseDAO.create

    def fail_registration(dao, values):
        if failure == "registration" and dao.model is MediaAsset and values["output_index"] == 2:
            raise RuntimeError("registration failed")
        return create(dao, values)

    monkeypatch.setattr(BaseDAO, "create", fail_registration)
    with pytest.raises((RuntimeError, WorkflowError)) as rejected:
        uploads.upload_asset(
            manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files()
        )
    if failure == "workspace":
        assert rejected.value.code == "workspace_archived"
    with manual.session.begin():
        for model in (MediaFile, MediaAsset, ImageGroup, ImageGroupItem):
            assert manual.session.scalar(select(func.count()).select_from(model)) == 0
    assert (
        len(storage.objects) == 1
        and (manual.settings.minio_image_bucket, "retained.png") in storage.objects
    )
    assert len(storage.deleted) == (1 if failure == "storage" else 2)
    assert all(version == "test-version" for _locator, version in storage.deleted)


def test_commit_acknowledgement_failure_preserves_durable_batch(manual, monkeypatch):
    storage = VersionedStorage()
    uploads = ImageUploadService(manual.session, manual.settings, storage)
    transaction = uploads._transaction
    calls = 0

    @contextmanager
    def ambiguous_commit(**kwargs):
        nonlocal calls
        calls += 1
        with transaction(**kwargs):
            yield
        if calls == 2:
            raise RuntimeError("commit acknowledgement lost")

    monkeypatch.setattr(uploads, "_transaction", ambiguous_commit)
    with pytest.raises(RuntimeError, match="acknowledgement"):
        uploads.upload_asset(
            manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files()
        )
    with manual.session.begin():
        assert manual.session.scalar(select(func.count()).select_from(MediaFile)) == 2
        assert manual.session.scalar(select(func.count()).select_from(ImageGroup)) == 1
    assert len(storage.objects) == 2 and storage.deleted == []


def test_image_edit_failure_compensates_exact_version_after_source_changes(manual):
    from short_drama.service.creation.assets.management.library import AssetLibraryService

    storage = VersionedStorage()
    uploads = ImageUploadService(manual.session, manual.settings, storage)
    tools = ImageOperationService(manual.session, manual.settings, storage)
    group = uploads.upload_asset(
        manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files(1)
    ).model_dump(mode="json")
    current = tools.primary(
        group["id"], {key: value for key, value in selection(group).items() if key != "group_id"}
    )
    operation = tools.create_operation(
        {
            "item_id": current["items"][0]["id"],
            "expected_item_version": current["items"][0]["item_version"],
            "operation_type": "crop",
            "parameters": {"width": 0.5},
        },
        str(uuid4()),
    )
    put = storage.put

    def source_changes(*args):
        assert not manual.session.in_transaction()
        stored = put(*args)
        AssetLibraryService(manual.session).patch(
            manual.project.id,
            manual.project.active_workspace_id,
            manual.asset.id,
            {"row_version": current["target_version"], "name": "暴雨庭院"},
        )
        return stored

    storage.put = source_changes
    with pytest.raises(WorkflowError, match="原图保持不变"):
        tools.execute_operation(operation["id"])
    assert len(storage.objects) == 1
    assert len(storage.deleted) == 1 and storage.deleted[0][1] == "test-version"
    assert (
        tools.current("asset", manual.asset.id)["items"][0]["media_id"]
        == group["items"][0]["media_id"]
    )


@pytest.mark.parametrize("with_actor", [True, False])
def test_archived_history_is_readable_and_discarded_content_is_hidden(manual, with_actor):
    # This file has only this business source. Discarding hides the group source,
    # not MediaFile globally.
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.base import utcnow

    uploads = ImageUploadService(manual.session, manual.settings, manual.storage)
    group = uploads.upload_asset(
        manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files(1)
    )
    uploads.primary(
        group.id,
        {
            key: value
            for key, value in selection(group.model_dump(mode="json")).items()
            if key != "group_id"
        },
    )
    if not with_actor:
        manual.session.info.pop("actor")
    with manual.session.begin():
        manual.session.get(
            ProjectWorkspace, manual.project.active_workspace_id
        ).archived_at = utcnow()
    assert uploads.current("asset", manual.asset.id)["id"] == str(group.id)
    assert uploads.detail(group.id)["items"][0]["media_id"] == str(group.items[0].media_id)
    assert uploads.source(group.items[0].media_id)[1] == "image/png"
    with pytest.raises(WorkflowError) as frozen:
        uploads.upload_asset(
            manual.project.id, manual.project.active_workspace_id, manual.asset.id, upload_files(1)
        )
    assert frozen.value.code == "workspace_archived"
    with manual.session.begin():
        workspace = manual.session.get(ProjectWorkspace, manual.project.active_workspace_id)
        workspace.archived_at, workspace.deleted_at = None, utcnow()
    with pytest.raises(NotFound):
        uploads.detail(group.id)
    with pytest.raises(NotFound):
        uploads.history_for_scope(
            "asset", manual.project.id, manual.project.active_workspace_id, manual.asset.id
        )
    with pytest.raises(NotFound):
        uploads.source(group.items[0].media_id)


def test_old_candidate_confirm_http_is_retired(manual):
    async def run():
        async with client(manual) as http:
            response = await http.post(
                f"/api/v1/assets/{manual.asset.id}/confirm",
                json={
                    "row_version": "1",
                    "media_id": "1",
                    "expected_media_id": None,
                },
            )
            assert response.status_code == 404, response.text

    asyncio.run(run())


@pytest.mark.parametrize("count", [0, 25, 26])
def test_upload_count_boundary_is_one_to_twenty_five(manual, count):
    service = ImageUploadService(manual.session, manual.settings, manual.storage)
    args = (
        manual.project.id,
        manual.project.active_workspace_id,
        manual.asset.id,
        upload_files(count),
    )
    if count == 25:
        group = service.upload_asset(*args)
        assert group.expected_count == 25 and len(group.items) == 25
        assert all(item.status == "ready" for item in group.items)
        assert not group.is_current and group.primary_index is None
    else:
        with pytest.raises(WorkflowError) as invalid:
            service.upload_asset(*args)
        assert invalid.value.status_code == 422 and invalid.value.code == "invalid_image_count"
        assert not manual.storage.objects


def test_character_adoption_and_withdraw_update_immutable_artwork_versions(manual):
    from short_drama.domain import AssetVersion
    from short_drama.service.creation.assets.management.version import AssetVersionService

    asset = new_asset(manual.session, manual.project, kind="character", name="行人")
    service = ImageUploadService(manual.session, manual.settings, manual.storage)
    group = service.upload_asset(
        manual.project.id, manual.project.active_workspace_id, asset.id, upload_files(1)
    )
    current = service.primary(
        group.id,
        {
            key: value
            for key, value in selection(group.model_dump(mode="json")).items()
            if key != "group_id"
        },
    )
    service.primary(
        group.id, {key: value for key, value in selection(current).items() if key != "group_id"}
    )
    with manual.session.begin():
        assert manual.session.scalar(select(func.count()).select_from(AssetVersion)) == 2
    service.remove_current(
        "asset",
        manual.project.id,
        manual.project.active_workspace_id,
        asset.id,
        row_version=current["target_version"],
    )
    with manual.session.begin():
        row = manual.session.get(Asset, asset.id)
        snapshot = AssetVersionService(manual.session).current_snapshot_locked(row)
        assert row.row_version == 3 and snapshot["asset"]["media_id"] is None
        assert snapshot["representations"] == []
        assert manual.session.scalar(select(func.count()).select_from(AssetVersion)) == 3
        assert manual.session.scalar(select(func.count()).select_from(MediaFile)) == 1
