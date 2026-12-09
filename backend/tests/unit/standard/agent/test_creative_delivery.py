from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from short_drama.agent.task.director import task_allows_tool
from short_drama.agent.tools.context.propose_subjects import SubjectCandidates
from short_drama.agent.tools.contracts import validate_tool_arguments
from short_drama.agent.tools.registry import default_tool_names, get_spec
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.assistant.operations.standard_assets import UpdateStandardSubject
from short_drama.schemas.assistant.operations.standard_generation import (
    SaveStandardGenerationSettings,
)
from short_drama.schemas.assistant.operations.standard_writing import (
    EditStandardWriting,
    UpdateStandardEpisode,
    UpdateStoryDocument,
)
from short_drama.service.assistant.operations.media_settlement import _settle_media
from short_drama.service.assistant.operations.standard import StandardPatchExecutor


def test_missing_native_media_keeps_reservation_for_reconciliation():
    intent = SimpleNamespace(
        id=42, generation_task_id=12, status="submitted", reservation_state="reserved"
    )
    _settle_media(Mock(scalar=Mock(return_value=None)), 1, None, intent, None)
    assert intent.status == "unknown" and intent.reservation_state == "reserved"
    assert intent.error["code"] == "assistant_media_record_missing"


def test_validate_tool_arguments_includes_message_without_echoing_raw_secret():
    spec = get_spec("workbench__edit_standard_writing")
    with pytest.raises(WorkflowError) as caught:
        validate_tool_arguments(
            spec.args_schema,
            {
                "project_id": "secret-token-value",
                "workspace_id": "2",
                "actions": [],
            },
        )
    assert caught.value.code == "invalid_tool_arguments"
    fields = caught.value.details["fields"]
    assert fields and all(item.get("message") for item in fields)
    assert "secret-token-value" not in str(caught.value.details)


def test_writing_guard_blocks_accidental_non_empty_clear_and_supports_partial_edit():
    parsed = EditStandardWriting.model_validate(
        {
            "project_id": "1",
            "workspace_id": "2",
            "actions": [
                {
                    "action": "edit_episode_text",
                    "episode_id": "3",
                    "row_version": "4",
                    "field": "script",
                    "old_text": "林晚走进雨里。",
                    "new_text": "林晚撑伞走进暴雨里。",
                }
            ],
        }
    )
    assert parsed.actions[0].action == "edit_episode_text"

    with pytest.raises(WorkflowError) as caught:
        StandardPatchExecutor._guard_non_empty_clear(
            {"script": "已有完整剧本正文"},
            {"script": "   "},
            allow_clear=False,
            text_fields=("outline", "script"),
        )
    assert caught.value.code == "text_clear_confirmation_required"
    StandardPatchExecutor._guard_non_empty_clear(
        {"script": "已有完整剧本正文"},
        {"script": ""},
        allow_clear=True,
        text_fields=("outline", "script"),
    )


def test_generation_settings_defaults_to_preserving_existing_prompt():
    parsed = SaveStandardGenerationSettings.model_validate(
        {
            "project_id": "1",
            "workspace_id": "2",
            "items": [
                {
                    "purpose": "asset_image",
                    "object_id": "10",
                    "values": {"input_text": "雨夜透明雨衣"},
                }
            ],
        }
    )
    assert parsed.items[0].overwrite_prompt is False
    with pytest.raises(ValidationError):
        SaveStandardGenerationSettings.model_validate(
            {
                "project_id": "1",
                "workspace_id": "2",
                "items": [
                    {
                        "purpose": "storyboard_image",
                        "object_id": "10",
                        "values": {"input_text": "缺少 episode_id"},
                    }
                ],
            }
        )


def test_standard_mode_allows_subject_and_director_proposals_without_router_state():
    standard_task = SimpleNamespace(execution_target={"mode": "standard"}, effective_state={})
    canvas_task = SimpleNamespace(execution_target={"mode": "infinite_canvas"}, effective_state={})
    exclusive_director = SimpleNamespace(
        execution_target={"mode": "standard"},
        effective_state={"director": True, "director_exclusive": True},
    )
    assert task_allows_tool(standard_task, "runtime__propose_subjects")
    assert task_allows_tool(standard_task, "runtime__propose_director_plan")
    assert not task_allows_tool(canvas_task, "runtime__propose_subjects")
    assert not task_allows_tool(canvas_task, "runtime__propose_director_plan")
    assert task_allows_tool(exclusive_director, "runtime__propose_director_plan")
    assert not task_allows_tool(exclusive_director, "workbench__edit_standard_writing")
    assert SubjectCandidates(candidates=[]).candidates == []


def test_mode_aware_default_tool_sets_stay_compact():
    assert default_tool_names(None) == frozenset(
        {
            "runtime__ask_user",
            "runtime__update_plan",
            "runtime__load_skill",
            "runtime__read_skill_resource",
            "runtime__read_memory",
            "runtime__manage_memory",
            "task",
        }
    )
    assert len(default_tool_names("standard")) == 10
    assert "workbench__read_standard_workspace" in default_tool_names("standard")
    assert "workbench__edit_standard_writing" in default_tool_names("standard")
    assert len(default_tool_names("infinite_canvas")) == 10
    assert "workbench__apply_canvas_patch" in default_tool_names("infinite_canvas")


def test_patch_actions_place_optional_flags_before_patch_to_avoid_trailing_siblings():
    for model in (UpdateStoryDocument, UpdateStandardEpisode, UpdateStandardSubject):
        keys = list(model.model_json_schema()["properties"].keys())
        assert keys[-1] == "patch", (model.__name__, keys)


def _fake_patch_executor(episode, *, action_index=0, action_total=1):
    executor = object.__new__(StandardPatchExecutor)
    executor.episode_id = None
    executor.versions = {}
    executor.changes = []
    executor.refs = {}
    executor.resources = {}
    executor.partial_edits = set()
    executor.action_index = action_index
    executor.action_total = action_total
    executor.values = SimpleNamespace(project_id=1, workspace_id=2)
    executor.workspace = SimpleNamespace(id=2, episodes_version=1)
    executor.episode = Mock(return_value=episode)

    def patch_locked(row, fields, *, row_version, change_source):
        assert row_version == row.row_version
        for key, value in fields.items():
            setattr(row, key, value)
        row.row_version += 1
        return row

    executor.episodes = SimpleNamespace(patch_locked=patch_locked)
    return executor


def test_edit_episode_text_reports_nearest_match_and_batch_index():
    script = (
        "△ 石坪上几只小猴往老槐背后挤，老槐把木杖横在笼门前。\n"
        "老槐（木杖顿在地上｜发颤、压低）：佛爷，三十只，够咱半山的手。\n"
        "△ 他抽出金印，铜柄一转，印面砸进碑心，红印烙上石面，石屑簌簌落下。\n"
    )
    row = SimpleNamespace(id=301, row_version=25, script=script, outline="")
    executor = _fake_patch_executor(row, action_index=3, action_total=16)

    # 1. 多行批量编辑错位：给出动作序号、old_text 预览与最接近的实际原文窗口
    batch_action = SimpleNamespace(
        episode_id=301,
        row_version=25,
        field="script",
        span=None,
        old_text=(
            "△ 石坪上几只小猴往老槐背后挤，老槐把木杖横在笼门前。\n"
            "老槐（喉咙里滚出一声）：一卯三十日。\n"
            "老槐（木杖顿在地上｜发颤、压低）：佛爷，三十只，够咱半山的手。"
        ),
        new_text="替换后",
    )
    with pytest.raises(WorkflowError) as caught:
        executor.edit_episode_text(batch_action)
    assert caught.value.code == "text_not_found"
    assert "第 4/16 个动作" in caught.value.message
    details = caught.value.details
    assert details["action_index"] == 3
    assert details["total_actions"] == 16
    assert "一卯三十日" in details["old_text_preview"]
    assert details["nearest_match"]["line_number"] == 1
    assert "佛爷，三十只" in details["nearest_match"]["actual_text"]

    # 2. 生僻字笔误（短片段内嵌在长行中）：依然精准命中第 3 行原文
    typo_executor = _fake_patch_executor(row, action_index=0, action_total=1)
    typo_action = SimpleNamespace(
        episode_id=301,
        row_version=25,
        field="script",
        span=None,
        old_text="石屑籦籦落下",
        new_text="石屑簌簌落下",
    )
    with pytest.raises(WorkflowError) as caught:
        typo_executor.edit_episode_text(typo_action)
    assert caught.value.code == "text_not_found"
    assert caught.value.details["old_text_preview"] == "石屑籦籦落下"
    assert caught.value.details["nearest_match"]["line_number"] == 3
    assert "石屑簌簌落下" in caught.value.details["nearest_match"]["actual_text"]


def test_edit_episode_text_reports_ambiguous_span_version_and_handles_crlf():
    row = SimpleNamespace(
        id=301,
        row_version=5,
        script="第一句。\r\n重复一句。\r\n中间行。\r\n重复一句。\r\n",
        outline="",
    )
    executor = _fake_patch_executor(row, action_index=1, action_total=3)

    # 1. 多处匹配返回行号与上下文片段
    ambiguous = SimpleNamespace(
        episode_id=301,
        row_version=5,
        field="script",
        span=None,
        old_text="重复一句。",
        new_text="改写一句。",
    )
    with pytest.raises(WorkflowError) as caught:
        executor.edit_episode_text(ambiguous)
    assert caught.value.code == "text_ambiguous"
    assert "第 2/3 个动作" in caught.value.message
    assert caught.value.details["occurrences"] == 2
    assert [item["line_number"] for item in caught.value.details["match_previews"]] == [2, 4]

    # 2. 选区不匹配返回实际文本预览
    span_mismatch = SimpleNamespace(
        episode_id=301,
        row_version=5,
        field="script",
        span=SimpleNamespace(start=0, end=4),
        old_text="错误原文",
        new_text="新内容",
    )
    with pytest.raises(WorkflowError) as caught:
        executor.edit_episode_text(span_mismatch)
    assert caught.value.code == "text_span_mismatch"
    assert caught.value.details["actual_text_preview"].startswith("第一句。")

    # 3. 版本冲突返回动作位置及版本对比
    stale = SimpleNamespace(
        episode_id=301,
        row_version=4,
        field="script",
        span=None,
        old_text="中间行。",
        new_text="新中间行。",
    )
    with pytest.raises(WorkflowError) as caught:
        executor.edit_episode_text(stale)
    assert caught.value.code == "entity_version_conflict"
    assert caught.value.details["supplied_version"] == "4"
    assert caught.value.details["current_version"] == "5"

    # 4. CRLF 文本用 LF old_text 精确匹配并保持 CRLF 换行
    crlf_edit = SimpleNamespace(
        episode_id=301,
        row_version=5,
        field="script",
        span=None,
        old_text="第一句。\n重复一句。",
        new_text="首句。\n改后一句。",
    )
    executor.edit_episode_text(crlf_edit)
    assert row.row_version == 6
    assert row.script.startswith("首句。\r\n改后一句。\r\n")
