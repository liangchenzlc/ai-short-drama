import asyncio
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import event, select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import ShotAsset, ShotScript
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench


def setup_storyboard(session):
    project = new_workbench(session)
    episode = new_episode(session, project)
    return project.id, project.active_workspace_id, episode.id


def test_storyboard_list_keeps_query_count_bounded_as_shots_grow():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        scope = (project.id, project.active_workspace_id, episode.id)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        service = ProjectStoryboardService(
            session, settings=SimpleNamespace(native_video_enabled=False)
        )
        statements = []

        def count_query(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        engine = session.get_bind()
        counts = []
        for count in (3, 12):
            for index in range(0 if count == 3 else 3, count):
                new_shot(
                    session,
                    project,
                    episode,
                    script=f"shot-{index}",
                    asset_ids=[asset.id] if index == 1 else [],
                )
            statements.clear()
            event.listen(engine, "before_cursor_execute", count_query)
            try:
                page = service.list(*scope)
            finally:
                event.remove(engine, "before_cursor_execute", count_query)
            assert [item.script for item in page.items] == [f"shot-{i}" for i in range(count)]
            assert [item.asset_ids for item in page.items] == [
                [asset.id] if i == 1 else [] for i in range(count)
            ]
            counts.append(len(statements))
        # Scope, page data and personal settings use fixed batch reads for three or twelve shots.
        assert counts[0] == counts[1] <= 11


def test_shot_context_is_canonical_and_ignores_image_settings():
    from short_drama.service.creation.storyboard.management.context import (
        compute_shot_context_hash,
        normalize_shot_context,
    )

    assets = [
        {"id": 9, "kind": "scene", "name": "street", "media_id": 90},
        {"id": 3, "kind": "prop", "name": "umbrella"},
    ]
    values = {
        "shot_id": 7,
        "workspace_id": 5,
        "episode_id": 6,
        "script": "  keep whitespace\n",
        "duration_ms": 5000,
    }
    context = normalize_shot_context(**values, assets=assets)
    assert context == {
        "version": "shot-context-v2",
        "shot_id": "7",
        "workspace_id": "5",
        "episode_id": "6",
        "shot": {"script": "  keep whitespace\n", "duration_ms": 5000},
        "assets": [
            {
                "id": "3",
                "kind": "prop",
                "name": "umbrella",
                "subject_id": None,
                "subject": None,
                "media_id": None,
            },
            {
                "id": "9",
                "kind": "scene",
                "name": "street",
                "subject_id": None,
                "subject": None,
                "media_id": "90",
            },
        ],
    }
    digest = compute_shot_context_hash(**values, assets=assets)
    assert digest == compute_shot_context_hash(**values, assets=reversed(assets))
    assert len(digest) == 64 and digest == digest.lower()
    assert digest != compute_shot_context_hash(**(values | {"episode_id": 8}), assets=assets)


def test_shot_details_are_saved_when_creating_and_participate_in_idempotency():
    with generation_session() as session:
        scope = setup_storyboard(session)
        service = ProjectStoryboardService(session)
        data = {"shots_version": 1, "details": {"camera_angle": "俯视"}}
        created, was_created = service.create(*scope, data, idempotency_key="shot-create-details")
        assert was_created and created.shot.details == {"camera_angle": "俯视"}
        assert service.get(*scope, created.shot.id).details == created.shot.details
        replay, was_created = service.create(*scope, data, idempotency_key="shot-create-details")
        assert not was_created and replay == created
        with pytest.raises(WorkflowError, match="幂等键") as conflict:
            service.create(
                *scope,
                data | {"details": {"camera_angle": "仰视"}},
                idempotency_key="shot-create-details",
            )
        assert conflict.value.code == "idempotency_conflict"


def test_shot_details_are_saved_and_update_the_generation_context():
    with generation_session() as session:
        scope = setup_storyboard(session)
        service = ProjectStoryboardService(session)
        created, _ = service.create(*scope, {"shots_version": 1}, idempotency_key="shot-details")
        shot = created.shot
        details = {"camera_angle": "平视", "camera_movement": "缓慢推进"}
        updated = service.update(
            *scope, shot.id, {"row_version": shot.row_version, "details": details}
        )
        assert updated.details == details and updated.row_version == shot.row_version + 1
        assert updated.context_hash != shot.context_hash
        assert service.get(*scope, shot.id).details == details
        assert service.get_shot_context(scope[0], shot.id)["context"]["shot"]["details"] == details
        assert service.list(*scope).shots_version == created.shots_version


def test_create_replay_update_reorder_and_archive_preserve_versions_and_rows():
    with generation_session() as session:
        scope = setup_storyboard(session)
        service = ProjectStoryboardService(session)
        payload = {"shots_version": 1, "script": "", "asset_ids": []}
        first, created = service.create(*scope, payload, idempotency_key=" create-1 ")
        assert created and first.shots_version == 2
        assert first.shot.row_version == 1 and first.shot.duration_ms == 3000
        assert first.shot.source_excerpt == ""
        replay, created = service.create(*scope, payload, idempotency_key="create-1")
        assert not created and replay == first
        for patch in ({"script": "different"}, {"duration_ms": 5000}):
            with pytest.raises(WorkflowError) as conflict:
                service.create(*scope, payload | patch, idempotency_key="create-1")
            assert conflict.value.code == "idempotency_conflict"

        same = service.update(*scope, first.shot.id, {"row_version": 1, "script": ""})
        assert same == first.shot
        changed = service.update(
            *scope, first.shot.id, {"row_version": 1, "script": "close-up", "duration_ms": 5000}
        )
        assert changed.row_version == 2 and changed.duration_ms == 5000
        assert changed.source_excerpt == "" and service.list(*scope).shots_version == 2
        with pytest.raises(WorkflowError) as delayed:
            service.update(*scope, first.shot.id, {"row_version": 1, "script": "obsolete"})
        assert delayed.value.code == "shot_version_conflict"
        assert service.get(*scope, first.shot.id) == changed

        second, _ = service.create(
            *scope, payload | {"shots_version": 2, "script": "wide"}, idempotency_key="create-2"
        )
        order = {"shots_version": second.shots_version, "shot_ids": [second.shot.id, first.shot.id]}
        ordered = service.reorder(*scope, order)
        assert ordered.ordered_ids == order["shot_ids"] and ordered.shots_version == 4
        assert service.reorder(*scope, order | {"shots_version": 4}) == ordered
        assert [row.row_version for row in service.list(*scope).items] == [1, 2]
        assert service.get(*scope, first.shot.id).context_hash == changed.context_hash
        with session.begin():
            assert session.get(ShotScript, first.shot.id) is not None


def test_assets_must_belong_to_workspace_and_change_context_hash():
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    with generation_session() as session:
        project = new_workbench(session)
        episode, sibling = new_episode(session, project), new_episode(session, project)
        scope = (project.id, project.active_workspace_id, episode.id)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        foreign_project = new_workbench(session)
        foreign = new_asset(session, foreign_project, kind="prop", name="lamp")
        shot = new_shot(session, project, episode, script="rain", asset_ids=[asset.id])
        other_shot = new_shot(session, project, sibling, asset_ids=[asset.id])
        assert other_shot.asset_ids == [asset.id]
        service = ProjectStoryboardService(session)
        assert service.get_shot_context(project.id, shot.id)["context_hash"] == shot.context_hash
        with pytest.raises(NotFound):
            ShotAssetService(session).replace(
                *scope, shot.id, {"row_version": 1, "asset_ids": [foreign.id]}
            )
        assert service.get(*scope, shot.id) == shot
        draft = UserCreationDraftService(session).save_for_scope(
            project.id,
            project.active_workspace_id,
            "storyboard_image",
            shot.id,
            {"image_settings": {"resolution": "4K", "aspect": "1:1", "layout": "nine"}},
        )
        assert draft.image_settings.resolution == "4K"
        with_settings = service.get(*scope, shot.id)
        assert with_settings.model_dump(exclude={"generation_settings"}) == shot.model_dump(
            exclude={"generation_settings"}
        )
        assert with_settings.generation_settings.row_version == draft.row_version
        assert with_settings.generation_settings.settings_version == draft.draft_version
        removed = ShotAssetService(session).replace(
            *scope, shot.id, {"row_version": 1, "asset_ids": []}
        )
        assert removed.context_hash != shot.context_hash and removed.row_version == 2


def test_delete_requires_versions_unlinks_assets_and_blocks_late_writes():
    from short_drama.service.generations.admission.context import GenerationContextService

    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        scope = (project.id, project.active_workspace_id, episode.id)
        other = new_episode(session, project)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        shot = new_shot(session, project, episode, script="keep history", asset_ids=[asset.id])
        service = ProjectStoryboardService(session)
        for row_version, shots_version, code in (
            (1, 1, "collection_version_conflict"),
            (2, 2, "shot_version_conflict"),
        ):
            with pytest.raises(WorkflowError) as stale:
                service.delete(
                    *scope, shot.id, row_version=row_version, shots_version=shots_version
                )
            assert stale.value.code == code
        with pytest.raises(NotFound):
            service.delete(
                project.id,
                project.active_workspace_id,
                other.id,
                shot.id,
                row_version=1,
                shots_version=1,
            )
        assert service.list(*scope).total == 1
        service.delete(*scope, shot.id, row_version=1, shots_version=2)
        page = service.list(*scope)
        assert page.total == 0 and page.shots_version == 3
        with session.get_bind().connect() as raw:
            stored = (
                raw.execute(
                    select(ShotScript.__table__).where(ShotScript.__table__.c.id == shot.id)
                )
                .mappings()
                .one()
            )
            assert stored["deleted_at"] is not None and stored["row_version"] == 2
            assert stored["script"] == "keep history"
            assert (
                raw.scalar(
                    select(ShotAsset.__table__.c.id).where(ShotAsset.__table__.c.shot_id == shot.id)
                )
                is None
            )
        with pytest.raises(NotFound), session.begin():
            GenerationContextService(session).locked_shot_context(shot.id)
        with pytest.raises(NotFound):
            service.update(*scope, shot.id, {"row_version": 1, "script": "late"})
        with pytest.raises(NotFound):
            service.delete(*scope, shot.id, row_version=2, shots_version=3)


def test_delete_rolls_back_versions_and_links_if_unlink_fails(monkeypatch):
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        scope = (project.id, project.active_workspace_id, episode.id)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        shot = new_shot(session, project, episode, asset_ids=[asset.id])
        service = ProjectStoryboardService(session)
        original = service.dao.replace_assets

        def fail_after_unlink(*args):
            original(*args)
            session.flush()
            raise RuntimeError("injected unlink failure")

        monkeypatch.setattr(service.dao, "replace_assets", fail_after_unlink)
        with pytest.raises(RuntimeError, match="injected"):
            service.delete(*scope, shot.id, row_version=1, shots_version=2)
        unchanged = service.get(*scope, shot.id)
        assert unchanged == shot
        assert service.list(*scope).shots_version == 2
        with session.get_bind().connect() as raw:
            assert (
                raw.scalar(
                    select(ShotAsset.__table__.c.asset_id).where(
                        ShotAsset.__table__.c.shot_id == shot.id
                    )
                )
                == asset.id
            )


def test_http_contract_for_storyboard_routes():
    from fastapi import FastAPI

    from short_drama.api.v1.creation.storyboard.management.storyboard import (
        get_storyboard_service,
        router,
    )

    calls = []
    shot = {
        "id": "7",
        "project_id": "2",
        "workspace_id": "3",
        "episode_id": "4",
        "position": 1,
        "script": "",
        "duration_ms": 3000,
        "source_excerpt": "",
        "row_version": "1",
        "asset_ids": [],
        "context_hash": "a" * 64,
        "image": None,
        "has_image": False,
        "has_video": False,
        "deleted_at": None,
    }

    class Service:
        def list(self, project_id, workspace_id, episode_id, **kwargs):
            assert (project_id, workspace_id, episode_id) == (2, 3, 4)
            return {
                "project_id": "2",
                "workspace_id": "3",
                "episode_id": "4",
                "shots_version": "1",
                "items": [],
                "total": 0,
                **kwargs,
            }

        def get(self, project_id, workspace_id, episode_id, shot_id):
            assert (project_id, workspace_id, episode_id, shot_id) == (2, 3, 4, 7)
            return shot

        def create(self, project_id, workspace_id, episode_id, payload, *, idempotency_key):
            assert (project_id, workspace_id, episode_id) == (2, 3, 4)
            calls.append(idempotency_key)
            return {"shot": shot, "shots_version": "2"}, idempotency_key == "new"

        def update(self, project_id, workspace_id, episode_id, shot_id, payload):
            assert (project_id, workspace_id, episode_id, shot_id) == (2, 3, 4, 7)
            assert payload.script == "x" and payload.duration_ms == 5000
            assert payload.source_excerpt == "对应原文"
            return shot

        def reorder(self, project_id, workspace_id, episode_id, payload):
            assert (project_id, workspace_id, episode_id) == (2, 3, 4)
            return {"shots_version": "2", "ordered_ids": ["7"]}

        def delete(self, project_id, workspace_id, episode_id, shot_id, **versions):
            assert (project_id, workspace_id, episode_id, shot_id) == (2, 3, 4, 7)
            calls.append(versions)

    async def run():
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_storyboard_service] = Service
        root = "/api/v1/projects/2/workspaces/3/episodes/4/shots"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            assert (await client.get(root)).status_code == 200
            assert (await client.get(root + "/7")).status_code == 200
            assert (await client.post(root, json={"shots_version": "1"})).status_code == 422
            for key, status in (("new", 201), ("replay", 200)):
                response = await client.post(
                    root, headers={"Idempotency-Key": key}, json={"shots_version": "1"}
                )
                assert response.status_code == status
                assert response.json() == {
                    "shot": shot
                    | {
                        "title": "",
                        "shot_size": None,
                        "details": {},
                        "video_system_prompt": "",
                        "video_context_hash": "",
                        "native_speech": None,
                        "video": None,
                        "generation_settings": None,
                    },
                    "shots_version": "2",
                }
            assert (
                await client.patch(
                    root + "/7",
                    json={
                        "row_version": "1",
                        "script": "x",
                        "duration_ms": 5000,
                        "source_excerpt": "对应原文",
                    },
                )
            ).status_code == 200
            assert (
                await client.patch(root + "/7", json={"row_version": "1", "source_excerpt": []})
            ).status_code == 422
            assert (
                await client.put(root + "/order", json={"shots_version": "1", "shot_ids": ["7"]})
            ).status_code == 200
            assert (await client.delete(root + "/7")).status_code == 422
            assert (
                await client.delete(root + "/7", params={"row_version": "1", "shots_version": "2"})
            ).status_code == 204
        assert calls == ["new", "replay", {"row_version": 1, "shots_version": 2}]

    asyncio.run(run())


def test_native_shot_service_advances_row_versions_and_preserves_deleted_history():
    from short_drama.service.creation.storyboard.management.script import ShotScriptService

    with generation_session() as session:
        scope = setup_storyboard(session)
        shots = ShotScriptService(session)
        created, _ = shots.create(
            *scope, {"shots_version": 1, "script": "one"}, idempotency_key="native-shot"
        )
        changed = shots.update(*scope, created.shot.id, {"row_version": 1, "script": "two"})
        assert changed.row_version == 2 and shots.list(*scope).shots_version == 2
        same = shots.update(*scope, created.shot.id, {"row_version": 2, "script": "two"})
        assert same == changed
        shots.delete(*scope, changed.id, row_version=2, shots_version=2)
        assert shots.list(*scope).total == 0 and shots.list(*scope).shots_version == 3
        with session.get_bind().connect() as raw:
            stored = (
                raw.execute(
                    select(ShotScript.__table__).where(ShotScript.__table__.c.id == changed.id)
                )
                .mappings()
                .one()
            )
            assert stored["deleted_at"] is not None and stored["row_version"] == 3
            assert stored["script"] == "two"


def test_native_asset_and_media_writes_advance_shot_once_without_collection_changes():
    from short_drama.service.creation.storyboard.images.image import ShotImageService
    from short_drama.service.media.files.files import MediaFileService

    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        scope = (project.id, project.active_workspace_id, episode.id)
        shot = new_shot(session, project, episode)
        asset = new_asset(session, project, kind="prop", name="umbrella")
        assets = ShotAssetService(session)
        linked = assets.replace(*scope, shot.id, {"row_version": 1, "asset_ids": [asset.id]})
        assert linked.row_version == 2
        assert (
            assets.replace(*scope, shot.id, {"row_version": 2, "asset_ids": [asset.id]}) == linked
        )
        session.info["resource_scope"] = (None, project.id)
        media = MediaFileService(session).create(
            {
                "format_code": "image/png",
                "storage_locator": "minio://images/storyboard.png",
            }
        )
        images = ShotImageService(session)
        image = images.create(
            {
                "project_id": project.id,
                "shot_id": shot.id,
                "media_id": media.id,
                "aspect": "16:9",
                "context_hash": linked.context_hash,
                "prompt": "",
            }
        )
        board = ProjectStoryboardService(session)
        assert board.get(*scope, shot.id).row_version == 3
        images.update(image.id, {"prompt": ""})
        assert board.get(*scope, shot.id).row_version == 3
        unlinked = assets.replace(*scope, shot.id, {"row_version": 3, "asset_ids": []})
        assert unlinked.row_version == 4 and unlinked.image.media_id == media.id
        assert unlinked.asset_ids == [] and board.list(*scope).shots_version == 2
