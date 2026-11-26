"""Production runtime/native services; model replay and generated pixels are test doubles."""

import json
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.ai.prompts.registry import PROMPT_VERSIONS
from short_drama.domain import Asset, AsyncTask, ShotScript
from short_drama.domain.assistant.conversations.models import AgentEvent, AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput
from short_drama.domain.creation.drafts.drafts import UserCreationDraft
from short_drama.service.assistant.execution.run import AgentRunService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.integration.standard.assets.test_asset_image_generation import create_asset, drain
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.integration.standard.assistant.test_agent_runtime import expire, runtime_for
from tests.integration.standard.assistant.test_assistant_skills import _Storage, create_skill
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    _workspace,
    task_service,
)
from tests.support.assistant_runtime import RuntimeTransport, WorkerLost, calls, tool_result
from tests.support.workbench_fixtures import new_shot

pytestmark = pytest.mark.integration
READ = "workbench__read_standard_workspace"
PATCH = "workbench__apply_standard_patch"
SUBMIT = "workbench__submit_generation_batch"
STATUS = "workbench__get_generation_status"
TOOLS = [READ, PATCH, SUBMIT, STATUS, "runtime__describe_creation_target"]


def plan(index, delivery=None):
    return (
        f"plan-{index}",
        "runtime__update_plan",
        {
            **({"delivery": delivery} if delivery else {}),
            "steps": [
                {
                    "title": title,
                    "status": "done" if i < index else "in_progress" if i == index else "pending",
                }
                for i, title in enumerate(("剧本", "主体/素材", "素材图", "分镜", "分镜图"))
            ],
        },
    )


def read(flow, call_id, kind, **query):
    return (
        call_id,
        READ,
        {
            "project_id": str(flow.project.id),
            "workspace_id": str(flow.project.active_workspace_id),
            "query": {"kind": kind, **query},
        },
    )


def patch(flow, call_id, actions, **versions):
    return (
        call_id,
        PATCH,
        {
            "project_id": str(flow.project.id),
            "workspace_id": str(flow.project.active_workspace_id),
            "actions": actions,
            **versions,
        },
    )


def image_settings(flow, kind, target, prompt, *, references=()):
    return {
        "action": "save_generation_settings",
        "purpose": "asset_image" if kind == "asset" else "storyboard_image",
        "object": target,
        "values": {
            "row_version": None,
            "input_text": prompt,
            "model_config_id": str(flow.config.id),
            "reference_media_ids": list(references),
            "image_settings": {"count": 1, "layout": "single"},
        },
    }


@pytest.fixture
def workbench_flow(flow, monkeypatch, request):
    import short_drama.agent.skill.runtime as skill_runtime
    from short_drama.agent.tools.registry import get_spec
    from short_drama.service.skills.catalog.skill import AgentSkillService

    factory, settings, model = _workspace(flow.session)
    settings.minio_image_bucket = "fixture-skill-text"
    storage = _Storage(factory)
    monkeypatch.setattr(
        skill_runtime,
        "read_resource_bytes",
        lambda configured, manifest: AgentSkillService(
            None, configured, storage, tool_lookup=get_spec
        )._resource_bytes(manifest),
    )
    flow.workspace = factory, settings, model
    flow.skill_workspace = factory, settings, model, storage
    scenario = getattr(request, "param", None)
    flow.skill = create_skill(
        flow.skill_workspace,
        instructions="先完成一集剧本，再依据剧本制作素材和镜头。文件只作中间材料。",
        resources=[]
        if isinstance(scenario, dict) and scenario.get("metadata_only")
        else [
            {
                "path": "assets/result.json",
                "kind": "template",
                "content": '{"title":"雨夜来信","script":"林晚在旧站拆信","seconds":3}',
            }
        ],
    )
    selected = not isinstance(scenario, dict)
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        flow.accepted = service.send_task_message(
            conversation.id,
            {
                "content": (scenario["content"] if isinstance(scenario, dict) else scenario)
                or (
                    f"按所选方法完成本集雨夜来信：保存剧本、角色素材、分镜，"
                    f"每个素材和镜头各生成并采用1张图，使用图片模型{flow.config.id}。"
                ),
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(flow.project.id),
                    "workspace_id": str(flow.project.active_workspace_id),
                    "episode_id": str(flow.episode.id),
                },
                "skills": [{"id": flow.skill.id, "content_version": flow.skill.content_version}]
                if selected
                else [],
            },
            uuid4().hex,
        )
    return flow


@pytest.mark.parametrize("workbench_flow", [{"content": "换一个剧本并保存到本集。"}], indirect=True)
def test_same_turn_delivery_registration_precedes_script_write(workbench_flow):
    from short_drama.domain.creation.writing.episodes.episode import Episode
    from short_drama.service.assistant.execution.delivery import DELIVERY_STEP

    flow = workbench_flow
    factory, settings, _ = flow.workspace
    episode_id = str(flow.episode.id)
    script = "林晚跑上末班车，发现司机正是二十年后的自己。"
    work = {"title": "写入剧本", "status": "in_progress"}
    done = {**work, "status": "done"}
    verification = {"title": DELIVERY_STEP, "status": "done"}
    plan_tool = "runtime__update_plan"

    def save(body):
        current = tool_result(body, "before")["episode"]
        return calls(
            patch(
                flow,
                "save",
                [
                    {
                        "action": "update_episode",
                        "episode_id": current["id"],
                        "patch": {"row_version": current["row_version"], "script": script},
                    }
                ],
            ),
            ("register", plan_tool, {"steps": [work], "delivery": {"episode_script": "written"}}),
        )

    def close_plan(body):
        assert "error" not in tool_result(body, "save")
        assert tool_result(body, "register")["steps"] == [work]
        pinned = next(
            json.loads(message["content"])["task_plan"]
            for message in body["messages"]
            if isinstance(message.get("content"), str)
            and message["content"].startswith('{"task_plan":')
        )
        assert pinned["steps"] == [work]
        return calls(("close-plan", plan_tool, {"steps": [done, verification]}))

    def finish(body):
        assert tool_result(body, "close-plan")["steps"] == [done]
        return {"text": "新剧本已保存。"}

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(read(flow, "before", "episode", episode_id=episode_id)),
            save,
            close_plan,
            finish,
        ],
        title_reply={"text": "换新剧本"},
    )
    run_id = flow.accepted.run.id
    runtime_for(factory, settings, transport).execute(run_id, 1)
    with factory() as session:
        assert session.get(AgentRun, run_id).status == "succeeded"
        assert session.get(Episode, flow.episode.id).script == script
        assert session.get(AgentTask, flow.accepted.task.id).plan["steps"] == [done, verification]
        operations = session.execute(
            select(AgentOperation.tool_name, AgentOperation.status)
            .where(
                AgentOperation.run_id == run_id,
                AgentOperation.tool_name.in_((PATCH, plan_tool)),
            )
            .order_by(AgentOperation.item_seq)
        ).all()
        assert operations == [
            (plan_tool, "succeeded"),
            (PATCH, "succeeded"),
            (plan_tool, "succeeded"),
        ]
        reply = session.scalar(
            select(AgentMessage.content).where(
                AgentMessage.task_id == flow.accepted.task.id,
                AgentMessage.role == "assistant",
                AgentMessage.kind == "reply",
            )
        )
        assert reply == "新剧本已保存。"


@pytest.mark.parametrize(
    "workbench_flow",
    [{"content": "重做分镜和素材，分镜从原文拆解并保存图片和视频两种提示词。"}],
    indirect=True,
)
def test_replacement_keeps_previous_assets_and_shots_until_native_check_passes(workbench_flow):
    flow = workbench_flow
    factory, settings, _ = flow.workspace
    pid, wid, eid = flow.project.id, flow.project.active_workspace_id, flow.episode.id
    EpisodeService(flow.session).patch(
        pid, wid, eid, {"row_version": flow.episode.row_version, "script": "她踮脚查看。"}
    )
    old_asset = create_asset(flow)
    old_shot = new_shot(flow.session, flow.project, flow.episode, script="旧镜头")
    deletes = [
        {
            "action": "delete_shot",
            "shot": str(old_shot.id),
            "row_version": str(old_shot.row_version),
        },
        {
            "action": "delete_asset",
            "asset": str(old_asset.id),
            "row_version": str(old_asset.row_version),
        },
    ]
    delivery = {
        "asset_names": ["新场景"],
        "shots": {
            "count": 1,
            "script": "written",
            "from_episode_script": True,
            "image_prompt": "written",
            "video_prompt": "written",
        },
    }
    versions = {"episode_id": str(eid)}

    def early(body):
        versions["shots_version"] = tool_result(body, "source")["episode"]["shots_version"]
        return calls(patch(flow, "early", deletes, **versions))

    def rejected(body, call_id):
        error = tool_result(body, call_id)["error"]
        assert error["code"] == "standard_replacement_incomplete"
        with factory() as session:
            assert session.get(Asset, old_asset.id).deleted_at is None
            assert session.get(ShotScript, old_shot.id).deleted_at is None
            assert session.scalar(select(ShotScript.id).where(ShotScript.id != old_shot.id)) is None
        return error["details"]["issues"]

    def replacement(call_id, excerpt, *, complete):
        actions = [
            {
                "action": "create_asset",
                "key": "place",
                "values": {"name": "新场景", "kind": "scene"},
            },
            {
                "action": "create_shot",
                "key": "new",
                "values": {
                    "script": "她从门缝窥看。",
                    "source_excerpt": excerpt,
                    "duration_ms": 3000,
                },
            },
            image_settings(flow, "shot", "$new", "门缝透光，人物眼部近景"),
        ]
        if complete:
            actions.append(
                {
                    "action": "save_generation_settings",
                    "purpose": "storyboard_video",
                    "object": "$new",
                    "values": {"input_text": "缓慢推进，人物抬眼"},
                }
            )
        return calls(patch(flow, call_id, [*actions, *deletes], **versions))

    def invalid(body):
        rejected(body, "early")
        return replacement("bad", "她跏脚查看。", complete=False)

    def valid(body):
        issues = rejected(body, "bad")
        assert any("原文" in issue for issue in issues)
        assert any("视频提示词" in issue for issue in issues)
        return replacement("verified", "她踮脚查看。", complete=True)

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(plan(0, delivery), read(flow, "source", "episode", episode_id=str(eid))),
            early,
            invalid,
            valid,
            {"text": "新稿已完成。"},
        ],
        title_reply={"text": "替换分镜"},
    )
    runtime_for(factory, settings, transport).execute(flow.accepted.run.id, 1)
    assert "error" not in tool_result(transport.main_requests[-1], "verified")
    with factory() as session:
        assert session.get(AgentRun, flow.accepted.run.id).status == "succeeded"
        assert session.get(Asset, old_asset.id).deleted_at is not None
        assert session.get(ShotScript, old_shot.id).deleted_at is not None


def test_native_delivery_contract_is_in_the_frozen_host_prompt(workbench_flow):
    flow = workbench_flow
    factory, _settings, _model = flow.workspace
    with factory() as session:
        snapshot = session.get(AgentRun, flow.accepted.run.id).config_snapshot["assistant_settings"]
    prompt = snapshot["system_prompt"]
    assert "正式稿以最新原生数据为准" in prompt
    assert "标准项目的剧本正文、素材和分镜结构写入能力尚未提供" not in prompt
    assert snapshot["prompt_versions"]["assistant"] == PROMPT_VERSIONS["assistant"]
    assert flow.skill.instructions == "先完成一集剧本，再依据剧本制作素材和镜头。文件只作中间材料。"


@pytest.mark.parametrize("stop", [False, True], ids=["worker-restart", "stop-and-continue"])
def test_episode_stages_use_native_edits_and_resume_without_repeating_images(workbench_flow, stop):
    from short_drama.agent.coordinator.media_runtime import collect_media_results

    flow = workbench_flow
    factory, settings, _model = flow.workspace
    accepted = flow.accepted
    saved, generations = {}, []

    def save_script(body):
        target = tool_result(body, "target")
        assert target["write_authorized"] and target["target"]["mode"] == "standard"
        current = tool_result(body, "episode")["episode"]
        return calls(
            patch(
                flow,
                "script",
                [
                    {
                        "action": "update_episode",
                        "episode_id": current["id"],
                        "patch": {
                            "row_version": current["row_version"],
                            "script": "林晚在旧站拆信",
                        },
                    }
                ],
            ),
            plan(1),
        )

    def create_cards(body):
        assert tool_result(body, "script")["result_refs"]
        return calls(
            read(flow, "saved-script", "episode", episode_id=str(flow.episode.id)),
            patch(
                flow,
                "cards",
                [
                    {
                        "action": "create_subject",
                        "key": "person",
                        "values": {
                            "kind": "character",
                            "name": "林晚",
                            "description": "雨夜旅人",
                        },
                    },
                    {
                        "action": "create_asset",
                        "key": "costume",
                        "values": {
                            "kind": "character",
                            "name": "雨衣",
                            "subject_id": "$person",
                        },
                    },
                ],
            ),
        )

    def fill_card(body):
        assert tool_result(body, "saved-script")["episode"]["script"] == "林晚在旧站拆信"
        saved.update(tool_result(body, "cards")["temporary_ids"])
        with factory() as session:
            assert session.get(AgentRun, accepted.run.id).status == "running"
            assert session.get(Asset, int(saved["costume"])).name == "雨衣"
            events = session.scalars(
                select(AgentEvent).where(
                    AgentEvent.conversation_id == accepted.task.conversation_id,
                    AgentEvent.event_type == "step.finished",
                )
            ).all()
            assert any(
                any(
                    item["kind"] == "asset"
                    for item in (event.payload.get("workbench_change") or {}).get("resources", [])
                )
                for event in events
            )
        return calls(
            patch(
                flow,
                "asset-settings",
                [image_settings(flow, "asset", saved["costume"], "林晚，雨衣")],
            ),
            plan(2),
        )

    def submit_asset(_body):
        return calls(
            read(
                flow,
                "asset-config",
                "generation_settings",
                purpose="asset_image",
                object_ids=[saved["costume"]],
            )
        )

    def submit_image(body, *, kind, key, settings_call):
        config = tool_result(body, settings_call)["generation_settings"][saved[key]]
        return calls(
            (
                f"submit-{kind}",
                SUBMIT,
                {
                    "project_id": str(flow.project.id),
                    "requests": [
                        {
                            "target_kind": kind,
                            "target_id": saved[key],
                            "expected_settings_version": config["settings_version"],
                        }
                    ],
                },
            )
        )

    def wait_image(body, *, kind):
        receipt = tool_result(body, f"submit-{kind}")
        assert receipt["admitted"] and not receipt["settled"]
        generations.append(receipt["items"][0]["generation_id"])
        return calls(
            (f"wait-{kind}", "runtime__wait_generation", {"generation_ids": [generations[-1]]})
        )

    first = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": TOOLS})),
            calls(
                (
                    "load",
                    "runtime__load_skill",
                    {
                        "name": flow.skill.id,
                        "content_version": flow.skill.content_version,
                        "purpose": "完成本集",
                    },
                ),
                plan(
                    0,
                    {
                        "episode_script": "present",
                        "asset_names": ["雨衣"],
                        "asset_image_prompt": "written",
                        "shots": {
                            "count": 1,
                            "duration_ms": 3000,
                            "script": "written",
                            "from_episode_script": True,
                            "image_prompt": "written",
                        },
                    },
                ),
            ),
            calls(
                ("target", "runtime__describe_creation_target", {}),
                read(flow, "episode", "episode", episode_id=str(flow.episode.id)),
            ),
            save_script,
            create_cards,
            fill_card,
            submit_asset,
            lambda body: submit_image(
                body, kind="asset", key="costume", settings_call="asset-config"
            ),
            lambda body: wait_image(body, kind="asset"),
        ],
        title_reply={"text": "雨夜来信"},
    )
    runtime_for(factory, settings, first).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "waiting_generation", run.error
        assert len(session.scalars(select(AsyncTask)).all()) == 1
    assert len(flow.provider.calls) == 0
    if stop:
        with factory() as session:
            task_service(session, settings).control_task(
                accepted.task.id, {"kind": "stop"}, uuid4().hex
            )
    assert drain(flow, int(generations[0])) == "succeeded"
    assert collect_media_results(factory, settings) == int(not stop)
    with factory() as session:
        task_service(session, settings)
        episodes = EpisodeService(session)
        current = episodes.get(flow.project.id, flow.project.active_workspace_id, flow.episode.id)
        episodes.patch(
            flow.project.id,
            flow.project.active_workspace_id,
            flow.episode.id,
            {"row_version": current.row_version, "script": "林晚收起信，离开旧站"},
        )
    if stop:
        idle = RuntimeTransport([], title_reply={"text": "雨夜来信"})
        runtime_for(factory, settings, idle).execute(accepted.run.id, 1)
        assert idle.main_requests == []
        with factory() as session:
            assert session.get(AgentRun, accepted.run.id).status == "cancelled"
            assert len(session.scalars(select(AsyncTask)).all()) == 1
            session.rollback()
            accepted = task_service(session, settings).send_task_message(
                accepted.task.conversation_id,
                {
                    "task_id": accepted.task.id,
                    "content": "继续本集，复用成功素材图，按最新剧本完成分镜及1张分镜图",
                },
                uuid4().hex,
            )

    def create_shot(body):
        episode = tool_result(body, "latest")["episode"]
        asset = tool_result(body, "asset")["asset"]
        status = tool_result(body, "asset-status")["items"][0]
        assert episode["script"] == "林晚收起信，离开旧站"
        assert status["generation_status"] == "succeeded" and status["status"] == "adopted"
        saved["reference"] = asset["media_id"]
        assert saved["reference"]
        return calls(
            patch(
                flow,
                "shot-card",
                [
                    {
                        "action": "create_shot",
                        "key": "departure",
                        "values": {
                            "title": "离站",
                            "script": episode["script"],
                            "source_excerpt": episode["script"],
                            "duration_ms": 3000,
                            "shot_size": "wide_shot",
                            "asset_ids": [saved["costume"]],
                        },
                    }
                ],
                episode_id=episode["id"],
                shots_version=episode["shots_version"],
            ),
            plan(3),
        )

    def fill_shot(body):
        saved.update(tool_result(body, "shot-card")["temporary_ids"])
        return calls(
            patch(
                flow,
                "shot-settings",
                [
                    image_settings(
                        flow,
                        "shot",
                        saved["departure"],
                        "雨夜离开旧站",
                        references=[saved["reference"]],
                    )
                ],
                episode_id=str(flow.episode.id),
            ),
            plan(4),
        )

    continuation = RuntimeTransport(
        [
            *(
                [
                    calls(("enable-rest", "runtime__enable_tools", {"names": TOOLS})),
                    calls(
                        (
                            "load-rest",
                            "runtime__load_skill",
                            {
                                "name": flow.skill.id,
                                "content_version": flow.skill.content_version,
                                "purpose": "完成剩余的分镜",
                            },
                        ),
                        plan(
                            2,
                            {
                                "episode_script": "present",
                                "asset_names": ["雨衣"],
                                "asset_image_prompt": "present",
                                "shots": {
                                    "count": 1,
                                    "duration_ms": 3000,
                                    "script": "written",
                                    "from_episode_script": True,
                                    "image_prompt": "written",
                                },
                            },
                        ),
                    ),
                ]
                if stop
                else []
            ),
            calls(
                read(flow, "latest", "episode", episode_id=str(flow.episode.id)),
                read(flow, "asset", "asset", asset_id=saved["costume"]),
                (
                    "asset-status",
                    STATUS,
                    {"project_id": str(flow.project.id), "generation_ids": generations[:]},
                ),
            ),
            create_shot,
            fill_shot,
            lambda _body: calls(
                read(
                    flow,
                    "shot-config",
                    "generation_settings",
                    purpose="storyboard_image",
                    object_ids=[saved["departure"]],
                )
            ),
            lambda body: submit_image(
                body, kind="shot", key="departure", settings_call="shot-config"
            ),
            lambda body: wait_image(body, kind="shot"),
        ],
        title_reply={"text": "雨夜来信"},
    )
    with factory() as session:
        version = session.get(AgentRun, accepted.run.id).message_version
    runtime_for(factory, settings, continuation).execute(accepted.run.id, version)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "waiting_generation", (
            run.error,
            [
                (row.tool_name, row.error)
                for row in session.scalars(
                    select(AgentOperation).where(
                        AgentOperation.run_id == run.id, AgentOperation.error.is_not(None)
                    )
                )
            ],
        )
    assert len(flow.provider.calls) == 1
    assert drain(flow, int(generations[1])) == "succeeded"
    assert collect_media_results(factory, settings) == 1

    def finish(body):
        assert all(
            item["status"] == "adopted" and item["result_refs"]
            for item in tool_result(body, "final-status")["items"]
        )
        assert tool_result(body, "shots")["items"][0]["id"] == saved["departure"]
        return calls(plan(5))

    final = RuntimeTransport(
        [
            calls(
                (
                    "final-status",
                    STATUS,
                    {"project_id": str(flow.project.id), "generation_ids": generations},
                ),
                read(flow, "shots", "shots", episode_id=str(flow.episode.id)),
            ),
            finish,
            {"text": "本集已保存，素材图与分镜图均已采用。"},
        ],
        title_reply={"text": "雨夜来信"},
        summary_reply={"text": "已保留原生剧本、素材、分镜和两次生成的回执。等待读回核实。"},
    )
    with factory() as session:
        version = session.get(AgentRun, accepted.run.id).message_version
    runtime_for(factory, settings, final).execute(accepted.run.id, version)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", (
            run.error,
            session.get(AgentTask, accepted.task.id).plan,
            [
                (
                    len(body.get("tools", [])),
                    [str(msg.get("content"))[:400] for msg in body["messages"][-3:]],
                )
                for body in final.main_requests
            ],
            [
                (row.tool_name, row.error)
                for row in session.scalars(
                    select(AgentOperation).where(
                        AgentOperation.run_id == run.id, AgentOperation.error.is_not(None)
                    )
                )
            ],
        )
        assert session.get(Asset, int(saved["costume"])).media_id
        shot = session.get(ShotScript, int(saved["departure"]))
        assert shot.script == "林晚收起信，离开旧站" and shot.duration_ms == 3000
        assert len(session.scalars(select(AsyncTask)).all()) == 2
        operations = session.scalars(
            select(AgentOperation).where(AgentOperation.task_id == accepted.task.id)
        ).all()
        assert all(
            item.status == "succeeded" or (stop and item.tool_name == "runtime__wait_generation")
            for item in operations
        ), [
            (item.tool_name, item.status, item.error)
            for item in operations
            if item.status != "succeeded"
        ]
        assert sum(item.tool_name == SUBMIT for item in operations) == 2
        for item in [row for row in operations if row.tool_name == PATCH]:
            (proof,) = item.result["skill_deliveries"]
            assert proof["skill_id"] == flow.skill.id
            assert proof["content_version"] == str(flow.skill.content_version)
            assert proof["body_checksum"] == sha256(flow.skill.instructions.encode()).hexdigest()
            assert proof["turn_id"] == str(session.get(AgentToolCall, item.tool_call_id).turn_id)
        assert all(
            item["status"] == "done"
            for item in session.get(AgentTask, accepted.task.id).plan["steps"]
        )
    assert len(flow.provider.calls) == 2


@pytest.mark.parametrize(
    "workbench_flow",
    ["仅预览所选方法，将文件里的镜头保存到本集；不生成图片。"],
    indirect=True,
    ids=["file-result"],
)
def test_file_result_uses_the_same_native_schema_and_corrects_tool_error(workbench_flow):
    from short_drama.agent.tools.registry import get_spec
    from short_drama.service.skills.catalog.skill import AgentSkillService

    flow = workbench_flow
    factory, settings, _model = flow.workspace
    source = {}
    with factory() as session:
        task_service(session, settings)
        preview = AgentSkillService(
            session, settings, flow.skill_workspace[3], tool_lookup=get_spec
        ).preview_import(
            BytesIO(b"---\nname: preview-only\ndescription: preview\n---\nRead only."), "SKILL.md"
        )
        assert preview.units
        assert session.scalars(select(AsyncTask)).all() == []

    def read_file(body):
        source["episode"] = tool_result(body, "episode")["episode"]
        return calls(
            (
                "file",
                "runtime__read_skill_resource",
                {
                    "activation_id": tool_result(body, "load")["activation_id"],
                    "path": "assets/result.json",
                },
            )
        )

    def save_file(body):
        source.update(json.loads(tool_result(body, "file")["content"]))
        with factory() as session:
            assert session.scalars(select(AsyncTask)).all() == []
            assert session.scalars(select(ShotScript)).all() == []
        return calls(
            patch(
                flow,
                "invalid-units",
                [
                    {
                        "action": "create_shot",
                        "key": "fileShot",
                        "duration_ms": source["seconds"],
                        "values": {
                            "title": source["title"],
                            "script": source["script"],
                            "duration_ms": source["seconds"],
                        },
                    }
                ],
                episode_id=source["episode"]["id"],
                shots_version=source["episode"]["shots_version"],
            )
        )

    def correct_units(body):
        source["validation_error"] = tool_result(body, "invalid-units")["error"]
        with factory() as session:
            source["shots_before_correction"] = session.scalars(select(ShotScript.id)).all()
        return calls(
            patch(
                flow,
                "save-file",
                [
                    {
                        "action": "create_shot",
                        "key": "fileShot",
                        "values": {
                            "title": source["title"],
                            "script": source["script"],
                            "duration_ms": source["seconds"] * 1000,
                            "shot_size": "wide_shot",
                        },
                    }
                ],
                episode_id=source["episode"]["id"],
                shots_version=source["episode"]["shots_version"],
            )
        )

    def read_saved(body):
        source["id"] = tool_result(body, "save-file")["temporary_ids"]["fileShot"]
        return calls(
            read(
                flow, "saved-file", "shot", episode_id=source["episode"]["id"], shot_id=source["id"]
            )
        )

    def finish(body):
        saved = tool_result(body, "saved-file")["shot"]
        assert saved["script"] == source["script"] and saved["duration_ms"] == 3000
        return {"text": "文件中的镜头已保存，未生成图片。"}

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(
                (
                    "load",
                    "runtime__load_skill",
                    {
                        "name": flow.skill.id,
                        "content_version": flow.skill.content_version,
                        "purpose": "预览文件并保存镜头",
                    },
                ),
                read(flow, "episode", "episode", episode_id=str(flow.episode.id)),
                plan(0, {"shots": {"count": 1, "script": "written"}}),
            ),
            read_file,
            save_file,
            correct_units,
            read_saved,
            finish,
        ],
        title_reply={"text": "文件保存"},
    )
    runtime_for(factory, settings, transport).execute(flow.accepted.run.id, 1)
    from short_drama.agent.core.events import public_event_payload
    from short_drama.dao.assistant.execution.trace import AssistantTraceDAO

    failure = source["validation_error"]
    assert failure["code"] == "invalid_tool_arguments"
    assert {field["path"] for field in failure["details"]["fields"]} >= {
        "actions.0.create_shot.duration_ms",
        "actions.0.create_shot.values.duration_ms",
    }
    assert source["shots_before_correction"] == []
    with factory() as session:
        run = session.get(AgentRun, flow.accepted.run.id)
        assert run.status == "succeeded", run.error
        assert session.get(ShotScript, int(source["id"])).duration_ms == 3000
        operation_id = session.scalar(
            select(AgentOperation.id).where(
                AgentOperation.run_id == run.id,
                AgentOperation.error["code"].as_string() == failure["code"],
            )
        )
        dao = AssistantTraceDAO(session)
        saved = dao.latest(run.conversation_id, run.id, operation_id, 2**63 - 1)
        public = public_event_payload("trace.block", saved.payload)
        history = dao.block(saved, [])
        assert session.scalars(select(AsyncTask)).all() == []
        assert session.scalars(select(Asset)).all() == []
        assert len(session.scalars(select(ShotScript)).all()) == 1
    with factory() as session:
        detail = task_service(session, settings).operation_detail(operation_id)
    expected = {"code": failure["code"], "message": "这一步的内容格式有误，没有保存。"}
    assert detail.error == detail.result["error"] == public["error"] == history.error == expected
    assert not {"input", "output"} & public["channels"].keys()
    assert flow.provider.calls == []


@pytest.mark.parametrize(
    ("kind", "interruption"),
    [("shot", "stopped"), ("generation_settings", "paused_error")],
    ids=["new-shot-after-stop", "first-shot-settings-after-pause"],
)
def test_native_result_keeps_episode_location_in_a_new_run(workbench_flow, kind, interruption):
    flow = workbench_flow
    factory, settings, _model = flow.workspace
    saved = {}
    if kind == "generation_settings":
        current = EpisodeService(flow.session).get(
            flow.project.id, flow.project.active_workspace_id, flow.episode.id
        )
        created, _ = ProjectStoryboardService(flow.session).create(
            flow.project.id,
            flow.project.active_workspace_id,
            flow.episode.id,
            {"shots_version": current.shots_version, "script": "停止前的镜头"},
            idempotency_key=uuid4().hex,
        )
        saved["id"] = str(created.shot.id)

    def create_result(body):
        episode = tool_result(body, "episode")["episode"]
        action = (
            {
                "action": "create_shot",
                "key": "retained",
                "values": {"script": "停止前的镜头", "duration_ms": 3000},
            }
            if kind == "shot"
            else image_settings(flow, "shot", saved["id"], "停止前的图片提示")
        )
        return calls(
            patch(
                flow,
                "save",
                [action],
                episode_id=episode["id"],
                **({"shots_version": episode["shots_version"]} if kind == "shot" else {}),
            )
        )

    def interrupt_after_commit(body):
        receipt = tool_result(body, "save")
        assert "error" not in receipt
        if kind == "shot":
            saved["id"] = receipt["temporary_ids"]["retained"]
        if interruption == "paused_error":
            raise RuntimeError("Controlled interruption after the native commit")
        with factory() as session:
            task_service(session, settings).control_task(
                flow.accepted.task.id, {"kind": "stop"}, uuid4().hex
            )
        return {"text": "已停止"}

    first = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(
                read(flow, "episode", "episode", episode_id=str(flow.episode.id)),
                (
                    "load",
                    "runtime__load_skill",
                    {
                        "name": flow.skill.id,
                        "content_version": flow.skill.content_version,
                        "purpose": "完成本轮交付",
                    },
                ),
                plan(
                    0,
                    {
                        "shots": {"count": 1, "script": "written"}
                        if kind == "shot"
                        else {"ids": [saved["id"]], "image_prompt": "written"}
                    },
                ),
            ),
            create_result,
            interrupt_after_commit,
        ],
        title_reply={"text": "恢复原生镜头"},
    )
    runtime_for(factory, settings, first).execute(flow.accepted.run.id, 1)
    with factory() as session:
        previous = session.get(AgentRun, flow.accepted.run.id)
        assert previous.status == ("cancelled" if interruption == "stopped" else "failed")
        assert session.get(AgentTask, flow.accepted.task.id).status == interruption
        original = session.scalar(
            select(AgentOperation).where(
                AgentOperation.run_id == previous.id, AgentOperation.tool_name == PATCH
            )
        )
        assert original.status == "succeeded"
        change = next(item for item in original.changes if item["kind"] == kind)
        assert change["before"] is None and change["episode_id"] == str(flow.episode.id)
        assert "episode_id" not in change["after"]
        operation_id = original.id
        session.rollback()
        continued = task_service(session, settings).send_task_message(
            flow.accepted.task.conversation_id,
            {
                "task_id": flow.accepted.task.id,
                "content": "继续修改刚保存的内容，不要新建",
                "confirm_unknown": True,
            },
            uuid4().hex,
        )
        assert continued.run.id != previous.id and continued.task.id == flow.accepted.task.id
        received = session.scalar(
            select(AgentTaskInput).where(
                AgentTaskInput.task_id == continued.task.id,
                AgentTaskInput.input_revision == continued.task.input_revision,
            )
        )
        frozen = received.payload["context_snapshot"]["subjects"]
        assert len(frozen) == 1
        assert frozen[0]["kind"] == kind and frozen[0]["id"] == saved["id"]
        assert frozen[0]["workspace_id"] == str(flow.project.active_workspace_id)
        assert frozen[0]["episode_id"] == str(flow.episode.id)
        assert frozen[0]["source_location"]["episode_id"] == str(flow.episode.id)

    def update_result(body):
        current = tool_result(body, "retained")[kind]
        if kind == "generation_settings":
            current = current[saved["id"]]
        action = (
            {
                "action": "update_shot",
                "shot": saved["id"],
                "patch": {"row_version": current["row_version"], "script": "继续后的镜头"},
            }
            if kind == "shot"
            else image_settings(flow, "shot", saved["id"], "继续后的图片提示")
        )
        if kind == "generation_settings":
            action["values"]["row_version"] = current["row_version"]
        return calls(patch(flow, "update", [action], episode_id=str(flow.episode.id)))

    second = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(
                (
                    "reload-method",
                    "runtime__load_skill",
                    {
                        "name": flow.skill.id,
                        "content_version": flow.skill.content_version,
                        "purpose": "完成本轮交付",
                    },
                ),
                (
                    "edit-plan",
                    "runtime__update_plan",
                    {
                        "steps": [{"title": "继续修改原成果", "status": "in_progress"}],
                        "delivery": {
                            "shots": {
                                "ids": [saved["id"]],
                                **(
                                    {"script": "written"}
                                    if kind == "shot"
                                    else {"image_prompt": "written"}
                                ),
                            },
                            **(
                                {
                                    "replace_prompts": [
                                        {"purpose": "storyboard_image", "object_id": saved["id"]}
                                    ]
                                }
                                if kind == "generation_settings"
                                else {}
                            ),
                        },
                    },
                ),
                read(
                    flow,
                    "retained",
                    kind,
                    **(
                        {"shot_id": saved["id"], "episode_id": str(flow.episode.id)}
                        if kind == "shot"
                        else {"object_ids": [saved["id"]], "purpose": "storyboard_image"}
                    ),
                ),
            ),
            update_result,
            {"text": "已修改原生成果"},
        ],
        title_reply={"text": "恢复原生镜头"},
    )
    runtime_for(factory, settings, second).execute(continued.run.id, 1)
    assert "error" not in tool_result(second.main_requests[-1], "update")
    with factory() as session:
        run = session.get(AgentRun, continued.run.id)
        assert run.status == "succeeded", run.error
        assert str(operation_id) in run.checkpoint["inherited_business_operation_ids"]
        assert session.get(AgentTask, continued.task.id).context_snapshot["subjects"] == frozen
        shot = session.get(ShotScript, int(saved["id"]))
        assert shot.episode_id == flow.episode.id
        if kind == "shot":
            assert shot.script == "继续后的镜头"
        else:
            draft = session.scalar(select(UserCreationDraft))
            assert draft.object_id == shot.id and draft.input_text == "继续后的图片提示"
        assert len(session.scalars(select(ShotScript)).all()) == 1
        assert session.scalars(select(AsyncTask)).all() == []
    assert flow.provider.calls == []


@pytest.mark.parametrize(
    "workbench_flow",
    [{"content": "从本集正文拆两镜，共六秒；关联指定素材，保存首帧和素材图提示词，不实际出图。"}],
    indirect=True,
)
@pytest.mark.parametrize("restart", [False, True], ids=["continuous", "repair-dispatch-restart"])
def test_delivery_checks_each_artifact_and_repair_cannot_write_unrelated_fields(
    workbench_flow, restart, monkeypatch
):
    flow = workbench_flow
    factory, settings, _ = flow.workspace
    pid, wid, eid = flow.project.id, flow.project.active_workspace_id, flow.episode.id
    asset = create_asset(flow)
    script = f"看见 {asset.name}。灯光熄灭。"
    EpisodeService(flow.session).patch(
        pid, wid, eid, {"row_version": flow.episode.row_version, "script": script}
    )
    delivery = {
        "asset_ids": [str(asset.id)],
        "asset_image_prompt": "written",
        "shots": {
            "count": 2,
            "duration_ms": 6000,
            "script": "written",
            "from_episode_script": True,
            "image_prompt": "written",
            "assets_by_position": {"1": [str(asset.id)]},
        },
    }
    saved = {}

    def incomplete(body):
        row = tool_result(body, "source")["episode"]
        return calls(
            patch(
                flow,
                "two-shots",
                [
                    {
                        "action": "create_shot",
                        "key": "one",
                        "values": {"script": f"看见 {asset.name}。", "duration_ms": 3000},
                    },
                    {
                        "action": "create_shot",
                        "key": "two",
                        "values": {
                            "script": "灯光熄灭。",
                            "source_excerpt": "不是原文",
                            "duration_ms": 3000,
                        },
                    },
                    image_settings(flow, "shot", "$two", "灯光熄灭。"),
                ],
                episode_id=row["id"],
                shots_version=row["shots_version"],
            )
        )

    def overreach(body):
        saved.update(tool_result(body, "two-shots")["temporary_ids"])
        wants = next(
            message["content"]
            for message in body["messages"]
            if "服务端读回发现以下交付缺项" in str(message.get("content"))
        )
        assert "第 1 镜缺少可定位的连续原文" in wants
        assert "第 1 镜未关联素材" in wants
        assert "第 1 镜图片提示词为空" in wants
        assert "第 2 镜缺少可定位的连续原文" in wants
        assert "第 2 镜图片提示词照抄了原正文" in wants
        assert f"素材「{asset.name}」图片提示词为空" in wants
        return calls(
            patch(
                flow,
                "overreach",
                [
                    {
                        "action": "update_shot",
                        "shot": saved["one"],
                        "patch": {"row_version": "1", "script": "不能改"},
                    },
                ],
                episode_id=str(eid),
            ),
            (
                "cost",
                SUBMIT,
                {
                    "project_id": str(pid),
                    "requests": [
                        {
                            "target_kind": "shot",
                            "target_id": saved["two"],
                            "expected_settings_version": "1",
                        }
                    ],
                },
            ),
        )

    def repair_one(body):
        for key in ("overreach", "cost"):
            assert tool_result(body, key)["error"]["code"] == "standard_delivery_repair_only"
        return calls(
            patch(
                flow,
                "asset-prompt",
                [
                    {
                        "action": "save_generation_settings",
                        "purpose": "asset_image",
                        "object": str(asset.id),
                        "values": {"input_text": "道具特写，灰色缎面与侧光"},
                    },
                ],
            )
        )

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH, SUBMIT]})),
            calls(plan(0, delivery), read(flow, "source", "episode", episode_id=str(eid))),
            incomplete,
            {"text": "已经全部交付。"},
            overreach,
            repair_one,
            {"text": "现在也已全部交付。"},
        ],
        title_reply={"text": "核对每项产物"},
    )
    runtime = runtime_for(factory, settings, transport)
    if restart:
        finish = AgentRunService.finish

        def lose_worker_after_repair_permission(service, *args, **kwargs):
            result = finish(service, *args, **kwargs)
            if isinstance(result, list):
                raise WorkerLost("repair permission committed before dispatch")
            return result

        with monkeypatch.context() as interrupted:
            interrupted.setattr(AgentRunService, "finish", lose_worker_after_repair_permission)
            with pytest.raises(WorkerLost):
                runtime.execute(flow.accepted.run.id, 1)
        runtime.execute(flow.accepted.run.id, expire(flow.workspace, flow.accepted))
    else:
        runtime.execute(flow.accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, flow.accepted.run.id)
        assert run.status == "failed" and run.error["code"] == "standard_delivery_incomplete", (
            run.error
        )
        notice = session.scalar(
            select(AgentMessage.content)
            .where(AgentMessage.conversation_id == run.conversation_id)
            .order_by(AgentMessage.seq.desc())
            .limit(1)
        )
        assert "第 2 镜图片提示词照抄了原正文" in notice
        assert "第 1 镜未关联素材" in notice
        assert not session.scalar(
            select(AgentMessage.id).where(
                AgentMessage.conversation_id == run.conversation_id,
                AgentMessage.content.contains("已全部交付"),
            )
        )
        assert not session.scalar(
            select(AgentEvent.seq).where(
                AgentEvent.run_id == run.id,
                AgentEvent.event_type == "assistant.delta",
                AgentEvent.payload["delta"].as_string().contains("已经全部交付"),
            )
        )
        assert "道具特写" not in notice and f"素材「{asset.name}」图片提示词为空" not in notice
        assert session.scalars(select(AsyncTask)).all() == []
        assert len(session.scalars(select(ShotScript)).all()) == 2
        assert session.get(ShotScript, int(saved["one"])).script == f"看见 {asset.name}。"
        assert (
            session.scalar(
                select(UserCreationDraft).where(UserCreationDraft.purpose == "asset_image")
            ).input_text
            == "道具特写，灰色缎面与侧光"
        )
        assert session.get(AgentTask, run.task_id).plan["steps"][-1] == {
            "title": "核对原生交付",
            "status": "failed",
        }
    assert not flow.provider.calls


@pytest.mark.parametrize(
    "workbench_flow", [{"content": "只写并保存本集剧本，必须使用不存在的审片法。"}], indirect=True
)
def test_unavailable_required_skill_cannot_write_or_finish_delivery(workbench_flow):
    flow = workbench_flow
    factory, settings, _ = flow.workspace
    eid = str(flow.episode.id)
    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [PATCH]})),
            calls(plan(0, {"episode_script": "written", "required_skills": ["不存在的审片法"]})),
            calls(
                patch(
                    flow,
                    "write",
                    [
                        {
                            "action": "update_episode",
                            "episode_id": eid,
                            "patch": {"row_version": "1", "script": "不应保存"},
                        }
                    ],
                )
            ),
            {"text": "已写入剧本。"},
        ],
        title_reply={"text": "未找到方法"},
    )
    runtime_for(factory, settings, transport).execute(flow.accepted.run.id, 1)
    assert (
        tool_result(transport.main_requests[-1], "write")["error"]["code"]
        == "standard_skill_required"
    )
    with factory() as session:
        run = session.get(AgentRun, flow.accepted.run.id)
        assert run.status == "failed" and run.error["code"] == "standard_delivery_incomplete"
    assert (
        not EpisodeService(flow.session)
        .get(flow.project.id, flow.project.active_workspace_id, eid)
        .script
    )


@pytest.mark.parametrize(
    "workbench_flow", [{"content": "讨论三个开场切入点，不改项目。"}], indirect=True
)
def test_discussion_does_not_require_a_skill_or_native_checklist(workbench_flow):
    factory, settings, _ = workbench_flow.workspace
    accepted = workbench_flow.accepted
    transport = RuntimeTransport(
        [{"text": "先考虑雨夜车站、空客厅和一封来信。"}], title_reply={"text": "讨论开场"}
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        assert session.get(AgentTask, accepted.task.id).plan == {"steps": []}
        assert session.scalars(select(AgentOperation)).all() == []
        reply = session.scalar(
            select(AgentMessage.content).where(
                AgentMessage.conversation_id == run.conversation_id,
                AgentMessage.role == "assistant",
            )
        )
        assert "未核验工作台交付" in reply and "空客厅" in reply


@pytest.mark.parametrize(
    "workbench_flow",
    [{"content": "先找人物动机的方法，再用它写并保存本集剧本。", "metadata_only": True}],
    indirect=True,
)
def test_discovered_skill_is_loaded_before_standard_write(workbench_flow):
    flow = workbench_flow
    factory, settings, _ = flow.workspace
    accepted = flow.accepted
    eid = str(flow.episode.id)
    search = "runtime__search_skills"

    def write(call_id):
        return patch(
            flow,
            call_id,
            [
                {
                    "action": "update_episode",
                    "episode_id": eid,
                    "patch": {"row_version": "1", "script": "先交代林晚为何拒绝拆信。"},
                }
            ],
        )

    def load(body):
        assert tool_result(body, "early-write")["error"]["code"] == "standard_skill_required"
        skill = tool_result(body, "discover")["items"][0]
        assert tool_result(body, "exact")["items"][0]["id"] == skill["id"] == flow.skill.id
        assert "instructions" not in skill
        return calls(
            (
                "load-discovered",
                "runtime__load_skill",
                {
                    "name": skill["id"],
                    "content_version": skill["content_version"],
                    "purpose": "剧本",
                },
            )
        )

    def save(body):
        assert tool_result(body, "load-discovered")["instructions"] == flow.skill.instructions
        return calls(write("save-discovered"))

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [PATCH]})),
            calls(
                ("discover", search, {"query": "核对 人物动机"}),
                ("exact", search, {"query": "$RAIN_method"}),
                plan(0, {"episode_script": "written", "required_skills": ["rain-method"]}),
            ),
            calls(write("early-write")),
            load,
            save,
            {"text": "已保存剧本。"},
        ],
        title_reply={"text": "人物动机"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        saved = session.scalar(
            select(AgentOperation).where(
                AgentOperation.run_id == run.id,
                AgentOperation.tool_name == PATCH,
                AgentOperation.status == "succeeded",
            )
        )
        assert saved.result["skill_deliveries"][0]["skill_id"] == flow.skill.id
        assert session.get(AgentTask, accepted.task.id).plan["steps"][-1]["status"] == "done"


@pytest.mark.parametrize(
    "workbench_flow", [{"content": "不使用任何方法，只保存两条原创分镜，不出图。"}], indirect=True
)
@pytest.mark.parametrize("corrected", [False, True], ids=["invalid-again", "corrected"])
def test_bad_json_in_second_batch_never_replays_committed_first_batch(workbench_flow, corrected):
    flow = workbench_flow
    factory, settings, _ = flow.workspace
    accepted = flow.accepted
    eid = str(flow.episode.id)

    def first(body):
        episode = tool_result(body, "episode")["episode"]
        return calls(
            patch(
                flow,
                "first",
                [
                    {
                        "action": "create_shot",
                        "key": "first",
                        "values": {"script": "先亮灯", "duration_ms": 3000},
                    }
                ],
                episode_id=eid,
                shots_version=episode["shots_version"],
            )
        )

    def bad_second(body):
        assert tool_result(body, "first")["temporary_ids"]["first"]
        return calls(("invalid-second", PATCH, '{"actions":['))

    def retry_second(body):
        if not corrected:
            return calls(("still-invalid", PATCH, '{"actions":['))
        versions = tool_result(body, "first")["collection_versions"]
        return calls(
            patch(
                flow,
                "second",
                [
                    {
                        "action": "create_shot",
                        "key": "second",
                        "values": {"script": "再关门", "duration_ms": 3000},
                    }
                ],
                episode_id=eid,
                shots_version=versions["shots_version"],
            )
        )

    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": [READ, PATCH]})),
            calls(
                plan(0, {"shots": {"count": 2, "script": "written"}}),
                read(flow, "episode", "episode", episode_id=eid),
            ),
            first,
            bad_second,
            retry_second,
            *([{"text": "两镜已保存。"}] if corrected else []),
        ],
        title_reply={"text": "两批分镜"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        if corrected:
            assert run.status == "succeeded", run.error
        else:
            assert run.status == "failed" and run.error["code"] == "invalid_agent_tool_calls", (
                run.error
            )
        operations = session.scalars(
            select(AgentOperation).where(
                AgentOperation.run_id == run.id, AgentOperation.tool_name == PATCH
            )
        ).all()
        assert len(operations) == (2 if corrected else 1)
        assert all(
            item.status == "succeeded" and item.business_invocation_id for item in operations
        )
        assert [
            shot.script
            for shot in session.scalars(select(ShotScript).order_by(ShotScript.position))
        ] == (["先亮灯", "再关门"] if corrected else ["先亮灯"])
    assert len(transport.main_requests) == (6 if corrected else 5)
    assert any(
        message["role"] == "system" and "不重复已保存批次" in str(message["content"])
        for message in transport.main_requests[4]["messages"]
    )
    assert not flow.provider.calls
