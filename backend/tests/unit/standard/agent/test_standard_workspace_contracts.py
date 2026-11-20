import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError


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
        {"kind": "generation_settings", "purpose": "storyboard_video", "object_id": "401"},
    ):
        with pytest.raises(ValidationError):
            ReadStandardWorkspace.model_validate(values | {"query": query})


def test_workspace_read_is_progressive_standard_assistant_only():
    from short_drama.agent.tools.registry import available_specs, get_spec

    spec = get_spec("workbench__read_standard_workspace")
    assert not spec.fixed and spec.child_allowed and not spec.expose_mcp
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


def test_standard_patch_registers_eighteen_closed_native_actions():
    from short_drama.agent.tools.registry import available_specs, get_spec

    spec = get_spec("workbench__apply_standard_patch")
    assert spec.effect == "write" and spec.required_capability == "workbench_write"
    assert not spec.fixed and spec.child_allowed and not spec.expose_mcp
    schema = spec.args_schema.model_json_schema()
    assert len(schema["properties"]["actions"]["items"]["discriminator"]["mapping"]) == 18
    assert spec not in available_specs(
        SimpleNamespace(execution_target={"mode": "infinite_canvas"}), media_enabled=True
    )
    base = {"project_id": "1", "workspace_id": "2", "episode_id": "3", "shots_version": "1"}
    for action in (
        {"action": "create_shot", "key": "shot", "values": {"shot_size": "invalid"}},
        {
            "action": "save_generation_settings",
            "purpose": "storyboard_image",
            "object": "4",
            "values": {"image_settings": {"count": 3}},
        },
        {"action": "create_shot", "key": "shot", "values": {"duration_ms": 3}},
        {
            "action": "clear_current_image",
            "target_kind": "shot",
            "target": "$later",
            "row_version": "1",
        },
    ):
        with pytest.raises(ValidationError):
            spec.args_schema.model_validate(base | {"actions": [action]})
    with pytest.raises(ValidationError):
        spec.args_schema.model_validate(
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
    example = next(
        line.removeprefix("调用示例：")
        for line in spec.description.splitlines()
        if line.startswith("调用示例：")
    )
    spec.args_schema.model_validate(json.loads(example))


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
    "payload,quote",
    [
        (
            {"query_kind": "episode", "episode": {"script": "主角在第一场已拿到录音。"}},
            "已拿到录音",
        ),
        (
            {
                "query_kind": "workspace_context",
                "settings": {"source_text": "雨夜的来信"},
                "story": {"synopsis": "她在旧站寻找来信人"},
            },
            "寻找来信人",
        ),
        (
            {"query_kind": "subject", "subject": {"profile": {"identity": "独自调查的记者"}}},
            "独自调查",
        ),
        ({"query_kind": "shots", "items": [{"title": "主角走入旧站"}]}, "走入旧站"),
        (
            {
                "query_kind": "generation_settings",
                "generation_settings": {"input_text": "透明雨衣"},
            },
            "透明雨衣",
        ),
    ],
)
def test_native_reads_are_eligible_working_note_sources_without_internal_snapshots(payload, quote):
    from short_drama.agent.context.working_set import _contents, _eligible

    source = SimpleNamespace(
        status="succeeded",
        tool_name="workbench__read_standard_workspace",
        tool_result={
            "source_context": {
                "memory_epoch": 0,
                "subject_keys": [],
                "source_message_ids": [],
                "skill_activation_ids": [],
            }
        },
    )
    run = SimpleNamespace(checkpoint={"memory_epoch": 0})
    assert _eligible(source, run, set(), set())
    evidence = list(
        _contents(
            payload | {"scope_subjects": [{"fields": {"script": "仅供内部授权的未公开全文"}}]}
        )
    )
    assert any(quote in text for text in evidence)
    assert not any("仅供内部授权" in text for text in evidence)
