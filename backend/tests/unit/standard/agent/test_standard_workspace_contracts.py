import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError


def test_bad_read_tool_arguments_are_field_level_not_echoed():
    from short_drama.agent.tools.langchain import invoke_business_tool
    from short_drama.agent.tools.registry import get_spec
    from short_drama.core.exceptions import WorkflowError

    spec = get_spec("workbench__read_standard_workspace")
    with pytest.raises(WorkflowError) as caught:
        asyncio.run(
            invoke_business_tool(
                spec,
                {
                    "project_id": "不要回显的原始参数",
                    "workspace_id": "201",
                    "query": {"kind": "asset"},
                },
                None,
                "read",
            )
        )
    assert caught.value.code == "invalid_tool_arguments"
    assert "project_id" in str(caught.value.details)
    assert "不要回显的原始参数" not in str(caught.value.details)


@pytest.mark.parametrize("code", ["invalid_tool_arguments", "tool_execution_failed"])
def test_saved_failed_tool_trace_exposes_only_readable_error(code):
    from short_drama.agent.core.events import public_event_payload

    payload = {
        "error": {
            "code": code,
            "message": "input_value=原始批次",
            "details": {},
        },
        "channels": {"input": {"preview": "原始参数"}, "output": {"preview": "原始批次"}},
        "resources": [{"name": "input"}, {"name": "output"}],
    }
    for event_type in ("trace.block", "step.finished"):
        public = public_event_payload(event_type, payload)
        assert "原始批次" not in str(public)
        assert "原始参数" not in str(public)
        assert public["resources"] == []
        assert public["error"]["code"] == code


def test_workspace_read_is_a_closed_query():
    from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace

    values = {"project_id": "101", "workspace_id": "201"}
    value = ReadStandardWorkspace.model_validate(
        values | {"query": {"kind": "episode", "episode_id": "301"}}
    )
    assert value.query.kind == "episode"
    for query in (
        {"kind": "raw_sql", "sql": "select 1"},
        {"kind": "workspace_context", "path": "/anything"},
        {"kind": "episode", "episode_id": "301", "extra": True},
        {"kind": "generation_settings", "purpose": "canvas_video", "object_ids": ["401"]},
    ):
        with pytest.raises(ValidationError):
            ReadStandardWorkspace.model_validate(values | {"query": query})


def test_standard_tools_accept_shot_source_and_independent_video_settings():
    from short_drama.schemas.assistant.operations.standard_generation import (
        SaveStandardGenerationSettings,
    )
    from short_drama.schemas.assistant.operations.standard_storyboard import EditStandardStoryboard
    from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace

    scope = {"project_id": "1", "workspace_id": "2"}
    shots = EditStandardStoryboard.model_validate(
        {
            **scope,
            "episode_id": "3",
            "shots_version": "1",
            "actions": [
                {
                    "action": "create_shot",
                    "key": "arrival",
                    "values": {"script": "镜头正文", "source_excerpt": "分集原文"},
                }
            ],
        }
    )
    assert shots.actions[0].values.source_excerpt == "分集原文"
    video = SaveStandardGenerationSettings.model_validate(
        {
            **scope,
            "episode_id": "3",
            "items": [
                {
                    "purpose": "storyboard_video",
                    "object_id": "4",
                    "values": {"input_text": "缓慢推近"},
                }
            ],
        }
    )
    assert video.items[0].purpose == "storyboard_video"
    query = {"kind": "generation_settings", "purpose": "storyboard_video", "object_ids": ["4"]}
    assert ReadStandardWorkspace.model_validate({**scope, "query": query}).query.purpose == (
        "storyboard_video"
    )
    with pytest.raises(ValidationError):
        SaveStandardGenerationSettings.model_validate(
            {**scope, "items": [video.items[0].model_dump(mode="json")]}
        )


def test_workspace_read_is_progressive_standard_assistant_only():
    from short_drama.agent.tools.registry import available_specs, get_spec

    spec = get_spec("workbench__read_standard_workspace")
    assert spec.is_default_for("standard") and not spec.is_default_for("infinite_canvas")
    assert spec.child_allowed and not spec.expose_mcp
    for mode, present in (("standard", True), ("infinite_canvas", False), (None, False)):
        task = SimpleNamespace(execution_target={"mode": mode} if mode else None)
        assert (spec in available_specs(task, media_enabled=True)) == present
    example = next(
        line.removeprefix("调用示例：")
        for line in spec.description.splitlines()
        if line.startswith("调用示例：")
    )
    spec.args_schema.model_validate(json.loads(example))


def test_mcp_assets_require_explicit_workspace_and_native_filters():
    from short_drama.agent.tools.registry import get_spec

    schema = get_spec("workbench__read_assets").args_schema
    with pytest.raises(ValidationError):
        schema.model_validate({"project_id": "101"})
    values = schema.model_validate(
        {
            "project_id": "101",
            "workspace_id": "201",
            "kind": "character",
            "subject_id": "301",
            "q": "雨",
        }
    )
    assert values.workspace_id == 201 and values.kind == "character" and values.q == "雨"


def test_standard_write_tools_split_domain_closed_native_actions():
    from short_drama.agent.tools.registry import available_specs, get_spec

    expected_action_counts = {
        "workbench__edit_standard_writing": 7,
        "workbench__edit_standard_assets": 6,
        "workbench__edit_standard_storyboard": 6,
    }
    canvas_specs = available_specs(
        SimpleNamespace(execution_target={"mode": "infinite_canvas"}), media_enabled=True
    )
    for name in (
        *expected_action_counts,
        "workbench__save_generation_settings",
    ):
        spec = get_spec(name)
        assert spec.effect == "write" and spec.required_capability == "workbench_write"
        assert spec.child_allowed and not spec.expose_mcp
        assert spec not in canvas_specs
        schema = spec.args_schema.model_json_schema()
        if name in expected_action_counts:
            mapping = schema["properties"]["actions"]["items"]["discriminator"]["mapping"]
            assert len(mapping) == expected_action_counts[name], name
        else:
            assert "items" in schema["properties"]
        example = next(
            line.removeprefix("调用示例：")
            for line in spec.description.splitlines()
            if line.startswith("调用示例：")
        )
        spec.args_schema.model_validate(json.loads(example))

    storyboard_schema = get_spec("workbench__edit_standard_storyboard").args_schema
    gen_schema = get_spec("workbench__save_generation_settings").args_schema
    base = {"project_id": "1", "workspace_id": "2", "episode_id": "3", "shots_version": "1"}
    for action in (
        {"action": "create_shot", "key": "shot", "values": {"shot_size": "invalid"}},
        {"action": "create_shot", "key": "shot", "values": {"duration_ms": 3}},
        {
            "action": "clear_current_image",
            "target_kind": "shot",
            "target": "$later",
            "row_version": "1",
        },
    ):
        with pytest.raises(ValidationError):
            storyboard_schema.model_validate(base | {"actions": [action]})
    with pytest.raises(ValidationError):
        gen_schema.model_validate(
            {
                "project_id": "1",
                "workspace_id": "2",
                "episode_id": "3",
                "items": [
                    {
                        "purpose": "storyboard_image",
                        "object_id": "4",
                        "values": {"image_settings": {"count": 3}},
                    }
                ],
            }
        )
    with pytest.raises(ValidationError):
        storyboard_schema.model_validate(
            {
                "project_id": "1",
                "workspace_id": "2",
                "actions": [
                    {
                        "action": "update_shot",
                        "shot": "4",
                        "patch": {"row_version": "1", "title": "不能跨集"},
                    }
                ],
            }
        )


def test_model_projection_hides_authority_snapshots_but_keeps_native_data():
    from langchain_core.messages import ToolMessage

    from short_drama.agent.context.tool_results import project_tool_result

    output = project_tool_result(
        ToolMessage(
            content=json.dumps(
                {
                    "items": [{"id": "1", "name": "林晚"}],
                    "scope_subjects": [{"fields": {"description": "private authority snapshot"}}],
                }
            ),
            tool_call_id="read",
        ),
        operation_id=1,
        tool_name="workbench__read_standard_workspace",
        snapshot={"context_window_tokens": 200000, "max_output_tokens": 4096},
        wait_state=None,
    )
    assert json.loads(output.content) == {"items": [{"id": "1", "name": "林晚"}]}


@pytest.mark.parametrize(
    "tool_name",
    [
        "workbench__read_standard_workspace",
        "workbench__read_project",
        "workbench__read_assets",
        "read_file",
        "execute",
        "grep",
    ],
)
def test_native_and_sandbox_reads_are_eligible_working_note_sources(tool_name):
    from short_drama.agent.context.working_set import RecordObservation, _eligible

    source = SimpleNamespace(
        status="succeeded",
        tool_name=tool_name,
        tool_result={
            "source_context": {
                "memory_epoch": 0,
                "subject_keys": [],
                "source_message_ids": ["10"],
                "skill_activation_ids": ["act-1"],
            }
        },
    )
    run = SimpleNamespace(checkpoint={"memory_epoch": 0})
    assert _eligible(source, run, set(), set())
    # 跨 run 续跑不因旧 run 的 epoch / skill_activation_ids 丢失笔记，但仍拦截遗忘消息
    assert _eligible(
        source, SimpleNamespace(checkpoint={"memory_epoch": 2}), set(), set(), cross_run=True
    )
    assert not _eligible(source, run, {10}, set(), cross_run=True)
    parsed = RecordObservation.model_validate({"operation_id": "123", "note": "已核对剧本大纲"})
    assert parsed.source_quote == ""


def test_task_handoff_builds_summary_only_on_resumed_runs():
    from short_drama.agent.context import handoff as handoff_mod

    task = SimpleNamespace(
        id=100, plan={"steps": [{"title": "保存第1集", "status": "in_progress"}]}
    )
    fresh_run = SimpleNamespace(id=1, checkpoint={})
    assert handoff_mod.build_task_handoff_locked(None, task, fresh_run, 10) is None

    resumed_run = SimpleNamespace(id=2, checkpoint={"resume_history": True})
    prev_run = SimpleNamespace(id=1, status="failed", error={"code": "agent_response_timeout"})
    committed_op = SimpleNamespace(
        id=55,
        tool_name="workbench__edit_standard_writing",
        result_refs=[{"kind": "episode", "id": "ep-1"}],
    )
    fake_session = SimpleNamespace(scalar=lambda _stmt: prev_run)
    original = handoff_mod.inherited_business_outputs_locked
    handoff_mod.inherited_business_outputs_locked = lambda _s, _r, _sid: [committed_op]
    try:
        payload = handoff_mod.build_task_handoff_locked(fake_session, task, resumed_run, 10)
    finally:
        handoff_mod.inherited_business_outputs_locked = original
    assert payload is not None
    assert payload["previous_run"] == {
        "run_id": "1",
        "status": "failed",
        "error_code": "agent_response_timeout",
    }
    assert payload["committed_outputs"] == [
        {
            "operation_id": "55",
            "tool_name": "workbench__edit_standard_writing",
            "result_refs": [{"kind": "episode", "id": "ep-1"}],
        }
    ]
    assert payload["plan_steps"] == task.plan["steps"]
    assert "临时沙盒文件已清理" in payload["sandbox_note"]


def test_update_plan_has_no_standard_delivery_gate():
    from short_drama.agent.tools.registry import get_spec

    spec = get_spec("runtime__update_plan")
    assert "delivery" not in spec.args_schema.model_fields
    with pytest.raises(ValidationError):
        spec.args_schema.model_validate(
            {
                "steps": [{"title": "Save script", "status": "in_progress"}],
                "delivery": {"episode_script": "written"},
            }
        )


def test_skill_search_accepts_exact_name_slug_or_id_and_composite_short_terms():
    from short_drama.agent.skill.progressive import catalog_locked

    rhythm = {
        "id": "42",
        "name": "金缮节拍",
        "slug": "kintsugi-beats",
        "description": "用留白调整节拍",
        "content_version": "1",
        "package_checksum": "rhythm",
    }
    blocking = {
        "id": "43",
        "name": "远景的安排",
        "slug": "blocking-scene",
        "description": "安排取景",
        "content_version": "1",
        "package_checksum": "blocking",
    }
    run = SimpleNamespace(config_snapshot={"skill_catalog": [rhythm, blocking]})

    def search(text):
        return catalog_locked(None, 1, None, state={}, run=run, query=text, search=True)

    for term in ("$42", "金缮节拍", "$KINTSUGI_BEATS"):
        assert search(term)["items"][0]["id"] == rhythm["id"]
    assert [item["id"] for item in search("节拍、取景")["items"]] == ["42", "43"]
    assert search("$失效的方法")["issues"] and not search("$失效的方法")["items"]


@pytest.mark.parametrize("wire", ["chat", "responses", "messages"])
def test_skill_delivery_requires_the_actual_frozen_body_in_the_same_scope(wire):
    from hashlib import sha256

    from short_drama.agent.skill.delivery import skill_delivery

    instructions = "以全景静止下的远处动作承接上一个镜头。"
    checksum = sha256(instructions.encode()).hexdigest()
    skill = {"id": "42", "name": "另一个新方法", "content_version": "1", "package_checksum": "pack"}
    reference = {"metadata": {"body_checksum": checksum}}
    activation = {
        "scope_id": "6",
        "active": True,
        "skill": skill,
        "body_operation_id": "9",
        "reference": reference,
    }

    def turn(content):
        serialized = json.dumps({"skill_ref": reference, "body_operation_id": "9", **content})
        body = {
            "chat": {"messages": [{"role": "tool", "content": serialized}]},
            "responses": {"input": [{"type": "function_call_output", "output": serialized}]},
            "messages": {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "content": [{"type": "text", "text": serialized}],
                            }
                        ],
                    }
                ]
            },
        }[wire]
        return SimpleNamespace(
            request_messages=[{"body": body}], id=7, run_id=5, scope_id=6, status="succeeded"
        )

    run = SimpleNamespace(id=5)
    wanted = {skill["id"]: skill}
    assert not skill_delivery(turn({"description": instructions}), run, 6, wanted, [activation])
    outgoing = turn({"instructions": instructions})
    assert not skill_delivery(outgoing, run, 8, wanted, [activation])
    assert not skill_delivery(
        outgoing, run, 6, {"42": {**skill, "content_version": "2"}}, [activation]
    )
    assert skill_delivery(outgoing, run, 6, wanted, [activation])["42"]["body_checksum"] == checksum


def test_standard_reply_finishes_cleanly_without_delivery_gate(monkeypatch):
    from contextlib import nullcontext

    from short_drama.agent.core import events
    from short_drama.agent.task import queries
    from short_drama.service.assistant.execution import run

    written = []
    emitted = []
    interrupted = []
    task = SimpleNamespace(
        input_revision=1,
        applied_input_revision=1,
        execution_target={"mode": "standard"},
        plan={},
        effective_state={},
    )
    conversation = SimpleNamespace(id=10, next_message_seq=1, next_item_seq=1)
    execution = SimpleNamespace(id=12, task_id=11, lease_token="claimed", checkpoint={})
    service = object.__new__(run.AgentRunService)
    service.session = SimpleNamespace(begin=nullcontext, add=written.append)
    service._cancellation_locked = lambda *_: None
    service._finish_interrupted_locked = lambda *args: interrupted.append(args[-1]) or True
    monkeypatch.setattr(run, "lock_run", lambda *_: (object(), conversation, execution))
    monkeypatch.setattr(run, "owns_execution", lambda *_: True)
    monkeypatch.setattr(queries, "task_for_run", lambda *_: task)
    monkeypatch.setattr(events, "append_event", lambda *args, **_: emitted.append(args[-1]))
    monkeypatch.setattr(run, "text_parts_for_turn", lambda *_: [])
    monkeypatch.setattr(run, "finish_locked", lambda *_: True)
    monkeypatch.setattr(run, "finish_trace_locked", lambda *_: None)
    monkeypatch.setattr(run, "finalize_deletion_locked", lambda *_: None)
    claim = SimpleNamespace(run_id=12, fence=1, discussion_revision=None)

    assert service.finish(claim, status="succeeded", content="收到。")
    assert not interrupted
    assert written[0].content == emitted[0]["content"] == "收到。"
