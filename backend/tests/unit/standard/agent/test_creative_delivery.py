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
            "runtime__enable_tools",
            "runtime__load_skill",
            "runtime__read_skill_resource",
            "runtime__read_memory",
            "runtime__manage_memory",
            "task",
        }
    )
    assert len(default_tool_names("standard")) == 11
    assert "workbench__read_standard_workspace" in default_tool_names("standard")
    assert "workbench__edit_standard_writing" in default_tool_names("standard")
    assert len(default_tool_names("infinite_canvas")) == 11
    assert "workbench__apply_canvas_patch" in default_tool_names("infinite_canvas")


def test_patch_actions_place_optional_flags_before_patch_to_avoid_trailing_siblings():
    for model in (UpdateStoryDocument, UpdateStandardEpisode, UpdateStandardSubject):
        keys = list(model.model_json_schema()["properties"].keys())
        assert keys[-1] == "patch", (model.__name__, keys)
