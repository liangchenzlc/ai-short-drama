from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage

from short_drama.agent.context.graph import _restore_skill_bodies


@pytest.mark.parametrize(
    ("status", "content"),
    [
        ("error", "Error invoking tool: name is required"),
        ("success", "not a JSON receipt"),
        ("success", '"not an object"'),
        ("success", [{"type": "text", "text": "no skill body"}]),
    ],
)
def test_failed_or_non_receipt_skill_results_do_not_break_context_restore(status, content):
    build = SimpleNamespace(
        state={
            "messages": [
                ToolMessage(
                    content=content,
                    name="runtime__load_skill",
                    tool_call_id="bad-skill",
                    status=status,
                )
            ]
        },
        update={"messages": [], "skill_activations": []},
    )
    _restore_skill_bodies(build)
    assert build.update["skill_body_operations"] == []


def test_external_tool_and_runtime_declarations_do_not_block_text_methods_or_grant_tools():
    from short_drama.agent.tools.registry import get_spec
    from short_drama.service.skills.packages.skill_package import (
        markdown_parts,
        package_markdown,
        parse_skill_import,
    )

    source = (
        "---\nname: copy-method\ndescription: Write copy\n"
        "allowed-tools: Bash Read mcp__vendor__render\n"
        "compatibility: Optional scripts require proprietary-render and missing_python_package\n"
        "---\nWrite the copy without running optional scripts.\n"
    )
    unit = parse_skill_import(source.encode(), "SKILL.md", tool_lookup=get_spec).units[0]
    assert unit.compatible and unit.issues == []
    assert unit.draft.required_tools == []
    metadata = unit.draft.model_dump(exclude={"instructions", "resources", "enabled"})
    assert package_markdown(metadata, unit.draft.instructions, []) == source
    metadata["required_tools"] = ["runtime__describe_creation_target"]
    exported = package_markdown(metadata, unit.draft.instructions, [])
    header, _body = markdown_parts(exported)
    assert header["allowed-tools"] == "Bash Read mcp__vendor__render"
    assert header["compatibility"] == (
        "Optional scripts require proprietary-render and missing_python_package"
    )
    assert header["metadata"]["short-drama-required-tools"] == ["runtime__describe_creation_target"]
    restored = parse_skill_import(exported.encode(), "SKILL.md", tool_lookup=get_spec).units[0]
    assert restored.compatible
    assert restored.draft.required_tools == ["runtime__describe_creation_target"]


def test_explicit_platform_tools_keep_registry_validation():
    from short_drama.agent.tools.registry import get_spec
    from short_drama.service.skills.packages.skill_package import parse_skill_import

    source = (
        "---\nname: render\ndescription: Render\nallowed-tools: Bash\n"
        "metadata:\n  short-drama-required-tools: [mcp__vendor__render]\n---\nRender."
    )
    unit = parse_skill_import(source.encode(), "SKILL.md", tool_lookup=get_spec).units[0]
    assert not unit.compatible
    assert unit.draft.required_tools == ["mcp__vendor__render"]
    assert any("mcp__vendor__render" in issue for issue in unit.issues)


@pytest.mark.parametrize(
    ("declaration", "field"),
    [
        ("allowed-tools: [Read, 2026-11-18]", "allowed-tools"),
        ("compatibility: 2026-11-18", "compatibility"),
    ],
)
def test_source_declarations_reject_yaml_objects_that_cannot_enter_tool_receipts(
    declaration, field
):
    from short_drama.agent.tools.registry import get_spec
    from short_drama.service.skills.packages.skill_package import parse_skill_import

    source = f"---\nname: copy\ndescription: Copy\n{declaration}\n---\nWrite copy."
    unit = parse_skill_import(source.encode(), "SKILL.md", tool_lookup=get_spec).units[0]
    assert not unit.compatible and unit.draft is None
    assert field in unit.issues[0]


def test_dollar_method_search_reports_missing_and_duplicate_names_without_loading_bodies():
    from short_drama.agent.skill.progressive import catalog_locked

    run = SimpleNamespace(
        config_snapshot={
            "skill_catalog": [
                {"id": "1", "name": "方法", "slug": "sibling", "content_version": "1"},
                {"id": "2", "name": "方法", "slug": "other", "content_version": "1"},
            ]
        }
    )
    found = catalog_locked(None, 1, None, state={}, run=run, query="$sibling", search=True)
    assert [item["id"] for item in found["items"]] == ["1"]
    assert "instructions" not in found["items"][0]
    missing = catalog_locked(None, 1, None, state={}, run=run, query="$absent", search=True)
    assert missing["total"] == 0 and "absent" in missing["issues"][0]
    duplicate = catalog_locked(None, 1, None, state={}, run=run, query="$方法", search=True)
    assert duplicate["total"] == 2 and "id" in duplicate["issues"][0]
