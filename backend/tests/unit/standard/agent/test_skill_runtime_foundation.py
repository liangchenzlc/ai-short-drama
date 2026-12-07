"""Phase 1 skill foundation checks: bundling, discovery, delivery, scripts and homeSkill."""

import asyncio
import hashlib
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.runtime import Runtime
from pydantic import SecretStr

from short_drama.agent.runtime.middleware import SkillToolsMiddleware
from short_drama.agent.sandbox.workspace import sandbox_configured
from short_drama.agent.skill import runtime as skill_runtime
from short_drama.agent.skill.contracts import ReadSkillResource
from short_drama.agent.skill.packages import builtin_skill_packages
from short_drama.agent.task.director import task_allows_tool
from short_drama.agent.tools.contracts import TOOL_VERSION, ToolSpec
from short_drama.agent.tools.langchain import _invoke_business_tool
from short_drama.agent.tools.registry import (
    SANDBOX_TOOL_NAMES,
    SCRIPT_RUNNER_TOOLS,
    available_specs,
    default_tool_names,
    get_spec,
)
from short_drama.core.exceptions import WorkflowError
from short_drama.service.canvas.generation.home_skill import apply_home_skill
from short_drama.service.skills.packages.skill_package import mode_tool_issues


def test_builtin_packager_collects_nested_references_templates_and_scripts(tmp_path):
    (tmp_path / "catalog.json").write_text(
        json.dumps(
            [
                {
                    "key": "studio.v1",
                    "content_version": 1,
                    "capability": "pipeline",
                    "directory": "studio",
                }
            ]
        ),
        encoding="utf-8",
    )
    pkg = tmp_path / "studio"
    (pkg / "references" / "stages").mkdir(parents=True)
    (pkg / "assets").mkdir(parents=True)
    (pkg / "scripts").mkdir(parents=True)
    (pkg / "__pycache__").mkdir(parents=True)
    (pkg / "__pycache__" / "ignored.pyc").write_bytes(b"ignored")
    (pkg / ".hidden.md").write_text("ignored", encoding="utf-8")
    (pkg / "SKILL.md").write_text(
        "---\n"
        "name: drama-studio-pipeline\n"
        "description: 一体化短剧全流程创作方法。\n"
        "metadata:\n"
        "  short-drama-display-name: 短剧全流程导演\n"
        "  short-drama-modes: standard,infinite_canvas\n"
        "  short-drama-required-tools: [runtime__read_skill_resource]\n"
        "---\n"
        "# 短剧全流程导演\n\n"
        "按需读取[剧本手册](references/stages/script.md)、[模板](assets/shot-sheet.md)"
        "与[质检脚本](scripts/check.py)。\n",
        encoding="utf-8",
    )
    (pkg / "references" / "stages" / "script.md").write_text("# 剧本阶段规范\n", encoding="utf-8")
    (pkg / "assets" / "shot-sheet.md").write_text("# 分镜表模板\n", encoding="utf-8")
    (pkg / "scripts" / "check.py").write_text("print('ok')\n", encoding="utf-8")

    packages = builtin_skill_packages(root=tmp_path)
    assert len(packages) == 1
    content = packages[0].content
    resources = {item.path: item for item in content.resources}
    assert set(resources) == {
        "references/stages/script.md",
        "assets/shot-sheet.md",
        "scripts/check.py",
    }
    assert resources["references/stages/script.md"].kind == "reference"
    assert resources["assets/shot-sheet.md"].kind == "template"
    assert resources["scripts/check.py"].kind == "script"
    assert content.required_tools == ["runtime__read_skill_resource"]


def test_skill_tools_are_default_visible_and_read_resource_covers_large_guides(monkeypatch):
    for mode in (None, "standard", "infinite_canvas"):
        defaults = default_tool_names(mode)
        assert {"runtime__load_skill", "runtime__read_skill_resource"} <= defaults

    guide = "剧" * 9000
    manifest = {
        "kind": "reference",
        "checksum_sha256": hashlib.sha256(guide.encode()).hexdigest(),
        "byte_size": len(guide.encode()),
    }
    operation = SimpleNamespace(status="running", execution_epoch=1)
    session = SimpleNamespace(
        scalar=lambda _: skill_runtime.SKILL_RESOURCE, get=lambda *_: operation
    )
    factory = SimpleNamespace(begin=lambda: nullcontext(session))
    run = SimpleNamespace(message_version=1, lease_token="lease")
    monkeypatch.setattr("short_drama.agent.core.access.lock_run", lambda *_: (None, None, run))
    monkeypatch.setattr("short_drama.agent.core.fence.owns_execution", lambda *_: True)
    monkeypatch.setattr("short_drama.agent.task.queries.task_for_run", lambda *_: None)
    monkeypatch.setattr(skill_runtime, "resource_manifest_locked", lambda *_, **__: manifest)
    monkeypatch.setattr(skill_runtime, "read_resource_bytes", lambda *_: guide)

    values = ReadSkillResource(activation_id="1", path="references/guide.md")
    assert values.limit == 12000
    prepared = skill_runtime.prepare_resource_read(
        factory, None, 1, 2, (1, "lease"), state={}, values=values
    )
    result = skill_runtime.finish_resource_locked(
        session, None, None, SimpleNamespace(tool_version=TOOL_VERSION), values, prepared, state={}
    )
    assert result["content"] == guide
    assert result["total_characters"] == 9000
    assert result["truncated"] is False
    assert result["next_offset"] is None

    partial_values = ReadSkillResource(activation_id="1", path="references/guide.md", limit=5000)
    partial = skill_runtime.prepare_resource_read(
        factory, None, 1, 2, (1, "lease"), state={}, values=partial_values
    )["result"]
    assert partial["total_characters"] == 9000
    assert partial["truncated"] is True
    assert partial["next_offset"] == 5000


def test_infinite_canvas_write_enforces_selected_skill_delivery(monkeypatch):
    selected_skill = {
        "id": "studio.v1",
        "name": "短剧全流程导演",
        "content_version": "1",
        "package_checksum": "a" * 64,
    }
    task = SimpleNamespace(
        execution_target={"mode": "infinite_canvas"},
        selected_skills=[selected_skill],
    )
    run = SimpleNamespace(id=10, config_snapshot={"skill_catalog": [selected_skill]})
    operation = SimpleNamespace(
        business_invocation_id=None,
        scope_id=7,
        tool_call_id=9,
        result_refs=[],
        changes=[],
    )
    call = SimpleNamespace(turn_id=12)
    turn = SimpleNamespace(id=12, run_id=10, scope_id=7, status="succeeded", request_messages=[])
    session = SimpleNamespace(
        info={},
        get=lambda model, identifier: call if identifier == 9 else turn,
    )
    context = SimpleNamespace(
        factory=SimpleNamespace(begin=lambda: nullcontext(session)),
        locked_session=lambda: nullcontext(session),
        settings=None,
    )
    monkeypatch.setattr(
        "short_drama.agent.tools.langchain.execution_locked",
        lambda *_: (None, task, run, operation),
    )
    monkeypatch.setattr(
        "short_drama.agent.tools.langchain.assistant_invocation_locked",
        lambda *_: SimpleNamespace(),
    )
    spec = ToolSpec(
        name="workbench__apply_canvas_patch",
        description="用途：x\n使用规则：y\n返回与恢复：z",
        args_schema=dict,
        handler=lambda *_: {"ok": True},
        effect="write",
    )

    with pytest.raises(WorkflowError) as exc:
        _invoke_business_tool(spec, {}, context, "call-1", {"skill_activations": []})
    assert exc.value.code == "standard_skill_required"
    assert "runtime__load_skill" in exc.value.message


def test_sandbox_tools_are_gated_by_config_and_auto_exposed_for_script_skills():
    assert sandbox_configured(None) is False
    assert (
        sandbox_configured(
            SimpleNamespace(agent_sandbox_domain="", agent_sandbox_api_key=SecretStr("k"))
        )
        is False
    )
    assert (
        sandbox_configured(
            SimpleNamespace(
                agent_sandbox_domain="127.0.0.1:18080", agent_sandbox_api_key=SecretStr("")
            )
        )
        is False
    )
    assert (
        sandbox_configured(
            SimpleNamespace(agent_sandbox_domain="127.0.0.1:18080", agent_sandbox_api_key=None)
        )
        is False
    )
    assert (
        sandbox_configured(
            SimpleNamespace(
                agent_sandbox_domain="127.0.0.1:18080", agent_sandbox_api_key=SecretStr("secret")
            )
        )
        is True
    )

    task = SimpleNamespace(execution_target={"mode": "standard"}, effective_state={})
    without_sandbox = {
        spec.name for spec in available_specs(task, media_enabled=True, sandbox_enabled=False)
    }
    with_sandbox = {
        spec.name for spec in available_specs(task, media_enabled=True, sandbox_enabled=True)
    }
    assert without_sandbox.isdisjoint(SANDBOX_TOOL_NAMES)
    assert SANDBOX_TOOL_NAMES <= with_sandbox

    @tool
    def runtime__materialize_skill_resource() -> str:
        """用途：物化脚本。"""
        return "ok"

    @tool
    def execute() -> str:
        """用途：执行脚本。"""
        return "ok"

    @tool
    def other() -> str:
        """用途：其他工具。"""
        return "ok"

    all_tools = [runtime__materialize_skill_resource, execute, other]
    lookup = {item.name: item for item in all_tools}.get
    middleware = SkillToolsMiddleware(all_tools)

    seen_with_sandbox = set()

    async def capture_with_sandbox(actual):
        seen_with_sandbox.update(item.name for item in actual.tools)
        return ModelResponse(result=[AIMessage(content="ok")])

    asyncio.run(
        middleware.awrap_model_call(
            ModelRequest(
                model=SimpleNamespace(),
                tools=[other],
                messages=[],
                state={
                    "permitted_tool_names": [item.name for item in all_tools],
                    "skill_activations": [
                        {"active": True, "has_scripts": True, "skill": {"required_tools": []}}
                    ],
                },
                runtime=Runtime(context=SimpleNamespace(tool_lookup=lookup)),
            ),
            capture_with_sandbox,
        )
    )
    assert set(SCRIPT_RUNNER_TOOLS) <= seen_with_sandbox

    seen_without_sandbox = set()

    async def capture_without_sandbox(actual):
        seen_without_sandbox.update(item.name for item in actual.tools)
        return ModelResponse(result=[AIMessage(content="ok")])

    asyncio.run(
        middleware.awrap_model_call(
            ModelRequest(
                model=SimpleNamespace(),
                tools=[other],
                messages=[],
                state={
                    "permitted_tool_names": ["other"],
                    "skill_activations": [
                        {"active": True, "has_scripts": True, "skill": {"required_tools": []}}
                    ],
                },
                runtime=Runtime(context=SimpleNamespace(tool_lookup=lookup)),
            ),
            capture_without_sandbox,
        )
    )
    assert seen_without_sandbox == {"other"}


def test_home_skill_rejects_agent_tool_skills_while_dual_mode_and_director_accept_them(monkeypatch):
    assert (
        mode_tool_issues(
            ["runtime__read_skill_resource"], ["standard", "infinite_canvas"], get_spec
        )
        == []
    )
    director_task = SimpleNamespace(
        execution_target={"mode": "standard"},
        effective_state={"director": True, "director_exclusive": True},
    )
    assert task_allows_tool(director_task, "runtime__read_skill_resource") is True

    version = SimpleNamespace(
        owner_user_id=1,
        instructions="# 全流程 Skill",
        package_metadata={
            "name": "短剧全流程导演",
            "required_tools": ["runtime__read_skill_resource"],
        },
    )
    monkeypatch.setattr(
        "short_drama.service.canvas.generation.home_skill.current_version",
        lambda *_: version,
    )
    payload = SimpleNamespace(prompt="test", input=SimpleNamespace(mode="image", config={}))
    source = {"metadata": {"homeSkill": {"id": "1001", "content_version": "1"}}}
    with pytest.raises(WorkflowError) as exc:
        apply_home_skill(None, 1, payload, source)
    assert exc.value.code == "prompt_skill_requires_agent"


def test_subagent_delegation_context_includes_skill_catalog_and_selected_skills(monkeypatch):
    from short_drama.agent.context import graph as graph_module

    catalog_entry = {
        "id": "studio.v1",
        "name": "短剧全流程导演",
        "slug": "drama-studio",
        "description": "一体化全流程方法",
        "exclusions": "",
        "content_version": "1",
        "version_id": "101",
        "package_checksum": "a" * 64,
        "modes": ["standard", "infinite_canvas"],
        "required_tools": ["runtime__read_skill_resource"],
        "builtin": True,
    }
    project = SimpleNamespace(id=1)
    conversation = SimpleNamespace(id=2, owner_user_id=9)
    run = SimpleNamespace(
        id=3,
        task_id=4,
        cancel_requested=False,
        checkpoint={"memory_epoch": 0},
        config_snapshot={"skill_catalog": [catalog_entry]},
    )
    task = SimpleNamespace(
        id=4,
        execution_target={"mode": "standard"},
        context_snapshot=None,
        effective_state={},
        selected_skills=[catalog_entry],
    )
    child_scope = SimpleNamespace(id=22, parent_scope_id=11)
    session = SimpleNamespace()
    context = SimpleNamespace(
        owner_id=9,
        task_id=4,
        run_id=3,
        root_scope_id=11,
        scope_id=22,
        fence=(1, "lease"),
        settings=None,
        permitted_tool_names=("runtime__load_skill", "runtime__read_skill_resource"),
        factory=SimpleNamespace(begin=lambda: nullcontext(session)),
        tool_lookup=get_spec,
    )
    monkeypatch.setattr(graph_module, "lock_run", lambda *_: (project, conversation, run))
    monkeypatch.setattr(graph_module, "owns_execution", lambda *_: True)
    monkeypatch.setattr(graph_module, "may_decide", lambda *_: True)
    monkeypatch.setattr(graph_module, "task_for_run", lambda *_: task)
    monkeypatch.setattr(graph_module, "pending_task_locked", lambda *_: task)
    monkeypatch.setattr(
        graph_module,
        "AgentExecutionScopeDAO",
        lambda *_, **__: SimpleNamespace(get=lambda **__: child_scope),
    )
    monkeypatch.setattr(graph_module, "restricted_messages", lambda *_: (set(), set()))
    monkeypatch.setattr(graph_module, "eligible_snapshot", lambda snapshot, *_: snapshot)
    monkeypatch.setattr(
        graph_module,
        "delegated_inputs_locked",
        lambda *_: {"memory_epoch": 0, "task_sources": {"summary": "拆第1集分镜"}},
    )
    monkeypatch.setattr(graph_module, "eligible_scope_keys", lambda *_: set())
    monkeypatch.setattr(graph_module, "readable_attachments", lambda *_, **__: {})
    monkeypatch.setattr(
        graph_module,
        "generation_policy_locked",
        lambda *_, **__: SimpleNamespace(
            media_generation_enabled=True, workbench_enabled=True, long_term_memory_enabled=True
        ),
    )
    monkeypatch.setattr(graph_module, "_restore_working_notes", lambda *_: None)
    monkeypatch.setattr(
        graph_module,
        "_user_source_projection",
        lambda *_: {"items": []},
    )

    update = graph_module.scope_context(context, {"messages": [], "scope_id": "22"}, "child:ns")
    delegation_message = next(
        msg for msg in update["messages"] if msg.id == f"delegation-sources:{child_scope.id}"
    )
    payload = json.loads(delegation_message.content)
    assert [item["id"] for item in payload["skill_catalog"]["items"]] == ["studio.v1"]
    assert payload["selected_skills"] == [
        {"id": "studio.v1", "name": "短剧全流程导演", "content_version": "1"}
    ]
