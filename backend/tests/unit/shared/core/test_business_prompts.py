import pytest

from short_drama.ai.prompts import load_prompt, system_prompt
from short_drama.ai.prompts.registry import (
    asset_prompt_presets,
    expand_asset_prompt,
    shot_image_system_prompt,
)


def test_single_assistant_prompt_has_no_forced_review_and_supports_user_instructions():
    from short_drama.ai.prompts.registry import assistant_prompt

    prompt = assistant_prompt("先给对白，再给场面调度。")
    assert prompt.startswith("# 角色定位")
    assert "## 个性化指令" in prompt
    assert "先给对白，再给场面调度。" in prompt
    assert "提交不等于交付" in prompt
    assert "需要结果" in prompt
    assert "普通讨论" in prompt
    assert "## 当前工作台创作要点" not in prompt
    for removed in (
        "confirm_requirements",
        "submit_completion_review",
        "completion_feedback",
        "enable_tool_group",
        "独立验收",
        "runtime__update_plan",
        "workbench__apply_standard_patch",
        "workbench__edit_standard_writing",
        "workbench__edit_standard_assets",
        "workbench__edit_standard_storyboard",
        "workbench__save_generation_settings",
        "runtime__manage_memory",
        "subject_key",
        "duration_ms",
        "workbench-inputs",
    ):
        assert removed not in prompt


def test_assistant_prompt_injects_workbench_guidance_by_mode():
    from short_drama.ai.prompts.registry import assistant_prompt

    standard = assistant_prompt("保持节奏紧凑。", mode="standard")
    canvas = assistant_prompt("保持节奏紧凑。", mode="infinite_canvas")

    assert "## 当前工作台创作要点（短剧工作台）" in standard
    assert "## 当前工作台创作要点（画布工作台）" not in standard
    assert "## 当前工作台创作要点（画布工作台）" in canvas
    assert "## 当前工作台创作要点（短剧工作台）" not in canvas
    assert standard.endswith("保持节奏紧凑。")
    assert canvas.endswith("保持节奏紧凑。")


def test_storyboard_prompt_defines_beat_segmentation_and_duration_target():
    prompt = system_prompt("script_shots")

    assert "一句话一个镜头" in prompt
    assert "平均镜头时长" in prompt
    assert "source_excerpt" in prompt


def test_storyboard_prompt_describes_the_full_parser_contract():
    prompt = system_prompt("script_shots")

    for field in (
        "shots",
        "title",
        "source_excerpt",
        "story_beat",
        "script",
        "duration_ms",
        "asset_ids",
    ):
        assert field in prompt
    assert "1000" in prompt and "10000" in prompt
    assert "source.assets" in prompt
    assert "逐字" in prompt


def test_prompt_loader_fails_explicitly_for_missing_template():
    with pytest.raises(RuntimeError, match="Prompt template not found"):
        load_prompt("missing/template.md")


@pytest.mark.parametrize("kind", ["character", "prop", "scene"])
def test_asset_generation_uses_only_the_selected_view_contract(kind):
    preset_id = f"{kind}_four_views"
    token = next(preset["token"] for preset in asset_prompt_presets() if preset["id"] == preset_id)
    generation = expand_asset_prompt(kind, token)
    view = load_prompt(f"asset_views/{kind}.md")
    assert view in generation
    for other in {"character", "prop", "scene"} - {kind}:
        assert load_prompt(f"asset_views/{other}.md") not in generation


@pytest.mark.parametrize("layout", ["single", "four", "five", "nine"])
def test_shot_image_selects_one_layout_without_mixing_start_frame_and_action_sequence(layout):
    prompt = shot_image_system_prompt(layout)
    assert f"## 本次布局：{layout}" in prompt
    assert ("## 多宫格动作规则" in prompt) is (layout != "single")
    if layout != "single":
        assert load_prompt("shot_image/single.md") not in prompt
    else:
        assert "第一格对应起点，最后一格对应终点" not in prompt


def test_invalid_shot_image_layout_cannot_resolve_arbitrary_prompt_resources():
    with pytest.raises(ValueError, match="Unsupported shot image layout"):
        shot_image_system_prompt("three")
