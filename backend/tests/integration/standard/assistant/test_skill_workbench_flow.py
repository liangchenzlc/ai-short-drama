"""Production runtime/native services; model replay and generated pixels are test doubles."""

import json
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.ai.prompts.registry import PROMPT_VERSIONS
from short_drama.domain import Asset, AsyncTask, ShotScript
from short_drama.domain.assistant.conversations.models import AgentEvent
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput
from short_drama.domain.creation.drafts.drafts import UserCreationDraft
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from tests.integration.standard.assets.test_asset_image_generation import drain
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_assistant_skills import _Storage, create_skill
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    _workspace,
    task_service,
)
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result

pytestmark = pytest.mark.integration
READ = "workbench__read_standard_workspace"
PATCH = "workbench__apply_standard_patch"
SUBMIT = "workbench__submit_generation_batch"
STATUS = "workbench__get_generation_status"
TOOLS = [READ, PATCH, SUBMIT, STATUS, "runtime__describe_creation_target"]


def plan(index):
    return (
        f"plan-{index}",
        "runtime__update_plan",
        {
            "steps": [
                {
                    "title": title,
                    "status": "done" if i < index else "in_progress" if i == index else "pending",
                }
                for i, title in enumerate(("剧本", "主体/素材", "素材图", "分镜", "分镜图"))
            ]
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
    flow.skill = create_skill(
        flow.skill_workspace,
        instructions="先完成一集剧本，再依据剧本制作素材和镜头。文件只作中间材料。",
        resources=[
            {
                "path": "assets/result.json",
                "kind": "template",
                "content": '{"title":"雨夜来信","script":"林晚在旧站拆信","seconds":3}',
            }
        ],
    )
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        flow.accepted = service.send_task_message(
            conversation.id,
            {
                "content": getattr(
                    request,
                    "param",
                    (
                        f"按所选方法完成本集雨夜来信：保存剧本、角色素材、分镜，"
                        f"每个素材和镜头各生成并采用1张图，使用图片模型{flow.config.id}。"
                    ),
                ),
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(flow.project.id),
                    "workspace_id": str(flow.project.active_workspace_id),
                    "episode_id": str(flow.episode.id),
                },
                "skills": [{"id": flow.skill.id, "content_version": flow.skill.content_version}],
            },
            uuid4().hex,
        )
    return flow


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
                object_id=saved["costume"],
            )
        )

    def submit_image(body, *, kind, key, settings_call):
        config = tool_result(body, settings_call)["generation_settings"]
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
                plan(0),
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
            *([calls(("enable-rest", "runtime__enable_tools", {"names": TOOLS}))] if stop else []),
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
                    object_id=saved["departure"],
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
        assert run.status == "waiting_generation", run.error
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
    )
    with factory() as session:
        version = session.get(AgentRun, accepted.run.id).message_version
    runtime_for(factory, settings, final).execute(accepted.run.id, version)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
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
        failed = tool_result(body, "invalid-units")
        assert failed["error"] and "duration_ms" in json.dumps(failed)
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
    with factory() as session:
        run = session.get(AgentRun, flow.accepted.run.id)
        assert run.status == "succeeded", run.error
        assert session.get(ShotScript, int(source["id"])).duration_ms == 3000
        assert session.scalars(select(AsyncTask)).all() == []
        assert session.scalars(select(Asset)).all() == []
        assert len(session.scalars(select(ShotScript)).all()) == 1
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
            calls(read(flow, "episode", "episode", episode_id=str(flow.episode.id))),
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
                read(
                    flow,
                    "retained",
                    kind,
                    **(
                        {"shot_id": saved["id"], "episode_id": str(flow.episode.id)}
                        if kind == "shot"
                        else {"object_id": saved["id"], "purpose": "storyboard_image"}
                    ),
                )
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
