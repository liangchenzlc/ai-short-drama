"""HTTP + disposable MySQL + real worker logic; no paid model calls."""

import asyncio
import base64
from copy import deepcopy
from io import BytesIO
from time import monotonic

import httpx
import pytest
from PIL import Image

from short_drama.ai import GenerationResult
from short_drama.api.dependencies.session import get_session
from short_drama.domain import MediaFile
from short_drama.main import create_app
from short_drama.service.ai_config.management.models import AIModelConfigService
from short_drama.service.creation.storyboard.images.image import ShotImageService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.generations.execution.execution import GenerationExecutionService
from tests.integration.standard.assets.test_asset_image_generation import drain
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.support.integration.identity import actor as fixture_actor
from tests.support.workbench_fixtures import new_shot

pytestmark = pytest.mark.integration


class VideoProvider:
    def __init__(self):
        self.calls = []

    def validate(self, *_):
        return {}

    def submit(self, snapshot, request, *_args, reference_loader=None, **_kwargs):
        self.calls.append(deepcopy(request))
        assert reference_loader is not None
        frame = reference_loader(0, 10 * 1024**2, monotonic() + 10)
        with Image.open(BytesIO(frame)) as image:
            assert image.size == (16, 9)
        # Container bytes test archival only; browser playback uses a real fixture.
        data = b"\x00\x00\x00\x18ftypmp42" + b"\0" * 24
        return GenerationResult(
            status="succeeded",
            adapter=_kwargs["adapter"],
            outputs=[{"base64": base64.b64encode(data).decode()}],
        )


def test_text_video_worker_applies_after_an_unselected_image_is_added(flow):
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    class TextVideoProvider(VideoProvider):
        def submit(self, snapshot, request, *_args, **kwargs):
            assert request["input"]["reference_media_ids"] == []
            data = b"\x00\x00\x00\x18ftypmp42" + b"\0" * 24
            return GenerationResult(
                status="succeeded",
                adapter=kwargs["adapter"],
                outputs=[{"base64": base64.b64encode(data).decode()}],
            )

    flow.session.info["actor"] = fixture_actor()
    model = AIModelConfigService(flow.session).create(
        {
            "service_type": "video",
            "name": "controlled text video",
            "provider": "modelhub",
            "model_key": "seedance-2.0-mini",
            "base_url": "https://api.modelhub.cc",
        }
    )
    storyboard = ProjectStoryboardService(flow.session)
    shot = new_shot(
        flow.session, flow.project, flow.episode, script="镜头缓慢推进。", duration_ms=5000
    ).model_dump(mode="json")
    draft = UserCreationDraftService(flow.session).save_for_scope(
        flow.project.id,
        flow.project.active_workspace_id,
        "storyboard_video",
        shot["id"],
        {
            "model_config_id": str(model.id),
            "video_references": [],
        },
    )
    task, _ = flow.generations.create(
        "video",
        {
            "config_id": str(model.id),
            "source": {
                "scene": "shot_video",
                **{key: shot[key] for key in ("project_id", "workspace_id", "episode_id")},
                "shot_id": shot["id"],
                "row_version": shot["row_version"],
                "context_hash": shot["video_context_hash"],
                "draft_id": str(draft.id),
                "draft_version": str(draft.draft_version),
            },
        },
        "text-video-before-image",
    )
    flow.session.add(
        MediaFile(
            id=101,
            project_id=flow.project.id,
            format_code="image/png",
            original_name="",
            storage_locator="minio://images/new-frame.png",
        )
    )
    flow.session.commit()
    ShotImageService(flow.session).create(
        {
            "project_id": flow.project.id,
            "shot_id": shot["id"],
            "media_id": "101",
            "layout": "single",
            "resolution": "2K",
            "context_hash": shot["context_hash"],
        }
    )
    flow.executor = GenerationExecutionService(
        flow.factory, flow.settings, TextVideoProvider(), flow.storage
    )
    assert drain(flow, task["generation_id"]) == "succeeded"
    flow.session.expire_all()
    assert (
        storyboard.get(
            flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot["id"]
        ).video
        is not None
    )


@pytest.mark.parametrize(
    "layout",
    ["four", "five"],
)
def test_video_http_generation_history_explicit_adoption_and_saved_work(flow, layout):
    model = AIModelConfigService(flow.session).create(
        {
            "service_type": "video",
            "name": "controlled video",
            "provider": "modelhub",
            "model_key": "seedance-2.0-mini",
            "base_url": "https://api.modelhub.cc",
        }
    )
    shot = new_shot(
        flow.session,
        flow.project,
        flow.episode,
        script="人物右手拿起桌上的伞，机位保持固定。",
        duration_ms=5000,
    ).model_dump(mode="json")
    stream = BytesIO()
    Image.new("RGB", (16, 9), "blue").save(stream, "PNG")
    frame = stream.getvalue()
    bucket = flow.settings.minio_image_bucket
    flow.storage.put(bucket, "frame.png", BytesIO(frame), len(frame), "image/png")
    flow.session.add(
        MediaFile(
            id=101,
            project_id=flow.project.id,
            format_code="image/png",
            original_name="",
            storage_locator=f"minio://{bucket}/frame.png",
            width=16,
            height=9,
        )
    )
    flow.session.commit()
    ShotImageService(flow.session).create(
        {
            "project_id": flow.project.id,
            "shot_id": shot["id"],
            "media_id": "101",
            "layout": layout,
            "resolution": "2K",
            "aspect": "16:9",
            "context_hash": shot["context_hash"],
        }
    )
    flow.provider = VideoProvider()
    flow.executor = GenerationExecutionService(
        flow.factory, flow.settings, flow.provider, flow.storage
    )

    async def run():
        app = create_app(flow.settings)
        app.state.settings, app.state.storage = flow.settings, flow.storage

        def session():
            with flow.factory() as database:
                database.info["actor"] = fixture_actor()
                database.info["resource_scope"] = (None, flow.project.id)
                yield database

        app.dependency_overrides[get_session] = session
        scope = f"/api/v1/projects/{flow.project.id}/workspaces/{flow.project.active_workspace_id}"
        root = f"{scope}/episodes/{flow.episode.id}/shots/{shot['id']}"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            latest = (await client.get(root)).json()
            body = {
                "config_id": str(model.id),
                "source": {
                    "scene": "shot_video",
                    **{key: shot[key] for key in ("project_id", "workspace_id", "episode_id")},
                    "shot_id": shot["id"],
                    "row_version": latest["row_version"],
                    "context_hash": latest["video_context_hash"],
                    "reference_media_id": "101",
                },
            }
            headers = {"Idempotency-Key": "video-http"}
            created = await client.post("/api/v1/ai/generations/video", json=body, headers=headers)
            assert created.status_code == 202, created.text
            task_id = created.json()["generation_id"]
            assert (
                await client.post("/api/v1/ai/generations/video", json=body, headers=headers)
            ).status_code == 200
            assert drain(flow, task_id) == "succeeded"
            assert len(flow.provider.calls) == 1
            filters = {"source_scene": "shot_video", "source_id": shot["id"]}
            history = await client.get(
                "/api/v1/ai/generations", params={**filters, "service_type": "video"}
            )
            assert history.status_code == 200 and history.json()["total"] == 1
            candidates = await client.get(
                "/api/v1/media-library/items", params={**filters, "media_type": "video"}
            )
            assert candidates.status_code == 200, candidates.text
            candidate = candidates.json()["items"][0]
            before = (await client.get(root)).json()
            # 生成成功即写入视频槽，不需要再手动采用。
            assert before["video"]["media_id"] == candidate["media_id"]
            assert not before["image"]["is_stale"]
            detail = (await client.get(f"/api/v1/ai/generations/{task_id}")).json()
            assert detail["status"] == "succeeded" and detail["error"] is None
            adopted = await client.post(
                f"/api/v1/media-library/items/{candidate['asset_id']}/apply",
                json={
                    "target": {"type": "shot_video", "id": shot["id"]},
                    "expected_media_id": candidate["media_id"],
                    "expected_row_version": before["row_version"],
                    "expected_context_hash": before["video_context_hash"],
                },
            )
            assert adopted.status_code == 200, adopted.text
            reloaded = (await client.get(root)).json()
            assert reloaded["video"]["media_id"] == candidate["media_id"]
            draft_path = f"{scope}/creation-drafts/storyboard_video/{shot['id']}"
            changed = await client.put(draft_path, json={"input_text": "拿伞时镜头缓慢推近。"})
            assert changed.status_code == 200, changed.text
            assert changed.json()["input_text"] == "拿伞时镜头缓慢推近。"
            assert (await client.get(draft_path)).json() == changed.json()
            after = (await client.get(root)).json()
            assert not after["video"]["is_stale"] and not after["image"]["is_stale"]
            assert after["video"]["media_id"] == candidate["media_id"]
            assert after == reloaded
            assert (await client.get(f"/api/v1/ai/generations/{task_id}")).json()[
                "source_snapshot"
            ] == detail["source_snapshot"]

    asyncio.run(run())
