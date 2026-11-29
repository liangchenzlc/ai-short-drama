"""Exercise current prompt entry points via HTTP + MySQL + controlled generation.

No paid provider is called. These tests verify transport, snapshots, execution,
JSON projection and image archival; they do not judge model creativity.
"""

import asyncio
import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from short_drama.ai import GenerationResult
from short_drama.ai.prompts.registry import asset_prompt_presets
from short_drama.api.dependencies.session import get_session
from short_drama.domain import AIGenerationRecord
from short_drama.main import create_app
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.generations.execution.execution import GenerationExecutionService
from tests.integration.standard.assets.test_asset_image_generation import (
    ImageProvider,
    create_asset,
    drain,
    groups,
)
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import new_episode, new_shot, saved_image_request

pytestmark = pytest.mark.integration

SCRIPT = "## SC001 内 · 老宅客厅 · 日\n林晚拿起红伞。"
SHOT = (
    "场景：老宅客厅，日。\n画面：中景，平视。\n起点：林晚右手空置，红伞在桌上。"
    "\n动作：右手握住伞柄并拿起。\n终点：红伞在右手。\n声音：无对白。"
    "\n冻结首帧：中式写实，林晚站在桌边，右手空置，红伞平放桌上。"
)
ASSET_PROMPTS = {
    "character": "[骨相] 宽额、柔和下颌。\n[服装] 灰色长衫。\n[四视图版式] 面部特写及全身三视图。",
    "scene": (
        "[空间布局] 入口朝向木桌，窗在桌右。\n[光源] 日光从右窗照入。\n[用途] 一张完整场景图。"
    ),
    "prop": "[整体形制] 收拢的长柄伞。\n[材质] 红色织物与木柄。\n[四视图版式] 正侧背面与细节。",
}


class BusinessProvider(ImageProvider):
    def submit(self, snapshot, request, *args, **kwargs):
        scene = request["source"]["scene"]
        if scene in {"asset_image", "shot_image"}:
            return super().submit(snapshot, request, *args, **kwargs)
        self.calls.append(deepcopy(request))
        content = json.dumps(
            {
                "shots": [
                    {
                        "title": "拿起红伞",
                        "source_excerpt": "林晚拿起红伞。",
                        "story_beat": "红伞从桌上转移到林晚手中。",
                        "script": SHOT,
                        "duration_ms": 3000,
                        "asset_ids": [],
                    }
                ]
            },
            ensure_ascii=False,
        )
        return GenerationResult(
            status="succeeded", adapter="openai_chat.v1", text=content, finish_reason="stop"
        )


def submit_through_http(flow, kind, body):
    """Use real routes/services with isolated DB sessions, then execute the queued work."""
    provider = BusinessProvider()
    flow.provider = provider
    flow.executor = GenerationExecutionService(flow.factory, flow.settings, provider, flow.storage)

    async def run():
        app = create_app(flow.settings)
        app.state.settings = flow.settings
        app.state.storage = flow.storage
        app.state.session_factory = flow.factory

        def session():
            with flow.factory() as database:
                database.info["actor"] = flow.session.info["actor"]
                yield database

        app.dependency_overrides[get_session] = session
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://testserver"
        ) as client:
            path = f"/api/v1/ai/generations/{kind}"
            headers = {"Idempotency-Key": str(uuid4())}
            created = await client.post(path, json=body, headers=headers)
            assert created.status_code == 202, created.text
            task_id = created.json()["generation_id"]
            replay = await client.post(path, json=body, headers=headers)
            assert replay.status_code == 200, replay.text
            assert replay.json()["generation_id"] == task_id
            assert drain(flow, task_id) == "succeeded"
            detail = await client.get(f"/api/v1/ai/generations/{task_id}")
            assert detail.status_code == 200, detail.text
            assert detail.json()["status"] == "succeeded"
            return task_id, detail.json()

    task_id, detail = asyncio.run(run())
    assert len(provider.calls) == 1
    with flow.factory() as session:
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(task_id))
        )
        return deepcopy(record.request_data), deepcopy(record.response_data), detail


def test_text_business_prompt_http_execution_and_structured_results(flow):
    config = AIModelConfigService(flow.session).create(
        {
            "service_type": "text",
            "name": "controlled text",
            "model_key": "fixture",
            "provider": "ark",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        }
    )
    episode = new_episode(flow.session, flow.project, script=SCRIPT)
    source = {
        "scene": "script_shots",
        "project_id": str(flow.project.id),
        "workspace_id": str(flow.project.active_workspace_id),
        "episode_id": str(episode.id),
        "row_version": str(episode.row_version),
    }
    body = {"config_id": str(config.id), "source": source, "instructions": "保留红伞"}
    request, response, _ = submit_through_http(flow, "text", body)
    assert request["template_version"] == "script-shots-v2"
    messages = request["input"]["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    assert json.loads(messages[1]["content"])["additional_requirements"] == "保留红伞"
    result = response["business_result"]
    assert result["shots"][0]["script"] == SHOT
    assert result["shots"][0]["source_excerpt"] in SCRIPT
    assert "冻结首帧" in messages[0]["content"]


@pytest.mark.parametrize("kind", ["character", "prop", "scene"])
@pytest.mark.parametrize("include_preset", [False, True])
def test_asset_image_http_execution_preserves_manual_prompt_and_archives_one_sheet(
    flow, kind, include_preset
):
    asset = create_asset(flow, kind)
    manual_prompt = f"{ASSET_PROMPTS[kind]}\n柔和光线"
    token = next(p["token"] for p in asset_prompt_presets() if p["id"] == f"{kind}_four_views")
    prompt = f"{manual_prompt}\n{token}" if include_preset else manual_prompt
    draft = UserCreationDraftService(flow.session).save_for_scope(
        flow.project.id,
        flow.project.active_workspace_id,
        "asset_image",
        asset.id,
        {"input_text": prompt, "model_config_id": flow.config.id},
    )
    request, _, detail = submit_through_http(
        flow,
        "image",
        {
            "config_id": str(flow.config.id),
            "input": {"prompt": ""},
            "parameters": {"count": 1, "aspect": "16:9"},
            "source": {
                "scene": "asset_image",
                "project_id": str(flow.project.id),
                "workspace_id": str(flow.project.active_workspace_id),
                "asset_id": str(asset.id),
                "row_version": str(asset.row_version),
                "draft_id": str(draft.id),
                "draft_version": str(draft.draft_version),
            },
        },
    )
    assert request["source_snapshot"]["template_version"] == "asset-image-v3"
    assert request["source_snapshot"]["asset"]["name"] == asset.name
    assert request["source_snapshot"]["creation_draft"]["input_text"] == prompt
    manual, separator, facts = request["input"]["prompt"].partition("\n素材资料：")
    assert separator and json.loads(facts) == {"name": asset.name}
    if include_preset:
        assert manual.startswith(manual_prompt) and "严格 2×2" in manual and token not in manual
    else:
        assert manual == manual_prompt
    assert request["parameters"]["count"] == 1
    assert request["source_snapshot"]["instructions"] == prompt
    assert len(detail["result"]["assets"]) == 1
    group = groups(flow).current("asset", asset.id)
    assert group["status"] == "completed"
    assert len(group["items"]) == 1
    assert group["items"][0]["status"] == "ready"
    assert group["primary_index"] == 1
    assert (
        str(flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id)
        == group["items"][0]["media_id"]
    )
    assert groups(flow).history("asset", asset.id)["total"] == 1


@pytest.mark.parametrize("layout", ["single", "four", "five", "nine"])
def test_shot_image_http_execution_keeps_script_out_of_manual_prompt(flow, layout):
    episode = new_episode(flow.session, flow.project)
    shot = new_shot(flow.session, flow.project, episode, script=SHOT)
    shot = shot.model_dump(mode="json")
    prompt = f"只画窗边的红伞，布局：{layout}"
    payload = saved_image_request(
        flow.generations,
        {
            "config_id": str(flow.config.id),
            "input": {"prompt": prompt},
            "parameters": {"count": 1, "aspect": "16:9", "resolution": "2K"},
            "source": {
                "scene": "shot_image",
                "project_id": str(flow.project.id),
                "workspace_id": str(flow.project.active_workspace_id),
                "episode_id": str(episode.id),
                "shot_id": shot["id"],
                "layout": layout,
                "context_mode": "saved",
                "row_version": shot["row_version"],
                "context_hash": shot["context_hash"],
            },
        },
    )
    request, _, detail = submit_through_http(flow, "image", payload)
    assert request["template_version"] == "shot-image-v3"
    assert request["source_snapshot"]["shot"]["script"] == SHOT
    assert request["source"]["layout"] == layout
    assert request["input"]["prompt"] == prompt
    assert SHOT not in request["input"]["prompt"]
    assert request["business_intent"]["instructions"] == prompt
    assert len(detail["result"]["assets"]) == 1
