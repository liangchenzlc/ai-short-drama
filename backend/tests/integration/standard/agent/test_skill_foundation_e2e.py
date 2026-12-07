"""End-to-end Phase 1 skill runtime verification against real MySQL, MinIO and OpenSandbox."""

import json
import shlex
from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.agent.tools.registry import get_spec
from short_drama.core.config import Settings
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.skills.catalog.skill import AgentSkillVersion
from short_drama.service.media.files.storage import StorageService
from short_drama.service.skills.catalog.skill import AgentSkillService
from short_drama.storage.minio import MinioStorage
from tests.integration.standard.assistant.test_agent_context_compaction import new_task
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace as harness_workspace,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import task_actor
from tests.support.assistant_runtime import RuntimeTransport, calls

pytestmark = pytest.mark.integration


def _tool_result(body, call_id):
    return json.loads(
        next(item["content"] for item in body["messages"] if item.get("tool_call_id") == call_id)
    )


def _tool_names(body):
    return {item["function"]["name"] for item in body.get("tools", [])}


def test_default_load_full_reference_read_and_auto_exposed_script_execution_in_real_sandbox(
    harness_workspace,
):
    factory, _, model = harness_workspace
    settings = Settings(agent_enabled=True, auth_enabled=True)
    configured = (factory, settings, model)
    storage = MinioStorage(settings)
    managed = StorageService(storage, settings)
    long_guide = "【分镜视听手册】" + ("景别动作光影节奏连续性规则。" * 420)
    assert len(long_guide) > 5000

    with factory() as session:
        session.info["actor"] = task_actor()
        skill = AgentSkillService(session, settings, storage, tool_lookup=get_spec).create(
            {
                "name": "全流程导演测试包",
                "slug": "e2e-drama-pipeline",
                "description": "验证默认加载、大段参考读取与脚本自动解锁执行",
                "required_tools": ["runtime__read_skill_resource"],
                "instructions": (
                    "先读取[分镜手册](references/stage_guide.md)，"
                    "再物化[模板](assets/shot_rules.json)与[脚本](scripts/validate.py)执行校验。"
                ),
                "resources": [
                    {
                        "path": "references/stage_guide.md",
                        "kind": "reference",
                        "content": long_guide,
                    },
                    {
                        "path": "assets/shot_rules.json",
                        "kind": "template",
                        "content": '{"min_shots":3,"asset_lock":true}',
                    },
                    {
                        "path": "scripts/validate.py",
                        "kind": "script",
                        "content": (
                            "import json\n"
                            "from pathlib import Path\n"
                            "rules = json.loads((Path(__file__).parent / "
                            "'../assets/shot_rules.json').read_text(encoding='utf-8'))\n"
                            "print(json.dumps({'passed': True, 'rules': rules}))\n"
                        ),
                    },
                ],
            },
            uuid4().hex,
        )

    with factory() as session:
        source_locators = [
            f"minio://{item['bucket']}/{item['object_name']}"
            for version in session.scalars(select(AgentSkillVersion))
            for item in version.resources
        ]

    _, accepted = new_task(configured)
    captured = {}

    def step_load(body):
        names = _tool_names(body)
        assert {"runtime__load_skill", "runtime__read_skill_resource"} <= names
        assert "runtime__materialize_skill_resource" not in names
        assert "execute" not in names
        return calls(
            (
                "load-1",
                "runtime__load_skill",
                {
                    "name": skill.name,
                    "content_version": str(skill.content_version),
                    "purpose": "加载全流程方法并运行脚本校验",
                },
            )
        )

    def step_read_and_materialize(body):
        loaded = _tool_result(body, "load-1")
        assert loaded["has_scripts"] is True
        assert loaded["sandbox_available"] is True
        names = _tool_names(body)
        assert {"runtime__materialize_skill_resource", "execute"} <= names
        captured["activation_id"] = loaded["activation_id"]
        return calls(
            (
                "read-guide",
                "runtime__read_skill_resource",
                {
                    "activation_id": loaded["activation_id"],
                    "path": "references/stage_guide.md",
                    "purpose": "完整读取分镜视听手册",
                },
            ),
            (
                "mat-script",
                "runtime__materialize_skill_resource",
                {
                    "activation_id": loaded["activation_id"],
                    "path": "scripts/validate.py",
                },
            ),
            (
                "mat-rules",
                "runtime__materialize_skill_resource",
                {
                    "activation_id": loaded["activation_id"],
                    "path": "assets/shot_rules.json",
                },
            ),
        )

    def step_execute(body):
        guide_result = _tool_result(body, "read-guide")
        assert guide_result["content"] == long_guide
        assert guide_result["total_characters"] == len(long_guide)
        assert guide_result["truncated"] is False
        assert guide_result["next_offset"] is None
        script_path = _tool_result(body, "mat-script")["path"]
        return calls(("run-check", "execute", {"command": "python3 " + shlex.quote(script_path)}))

    def step_finish(body):
        raw = next(
            item["content"] for item in body["messages"] if item.get("tool_call_id") == "run-check"
        )
        captured["execute_output"] = raw
        assert '"passed": true' in raw and '"min_shots": 3' in raw
        return {"text": "全流程 Skill 加载、手册读取与沙箱脚本校验全部通过"}

    transport = RuntimeTransport(
        [step_load, step_read_and_materialize, step_execute, step_finish],
        title_reply={"text": "Skill 底座实测"},
    )
    try:
        AgentRuntime(factory, settings, transport=transport).execute(accepted.run.id, 1)
        with factory() as session:
            run = session.get(AgentRun, accepted.run.id)
            assert run.status == "succeeded", run.error
        assert '"passed": true' in captured["execute_output"]
    finally:
        for locator in source_locators:
            managed.delete(locator)
        storage.close()
