import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from short_drama.schemas.generations.admission.generation import (
    ImageGenerationCreate,
    TextGenerationCreate,
)


def episode_source():
    return {
        "scene": "script_shots",
        "project_id": "12",
        "workspace_id": "13",
        "episode_id": "14",
        "row_version": "3",
    }


@pytest.mark.parametrize("project_bound", [False, True])
@pytest.mark.parametrize("owner", [False, True])
def test_submission_proxy_without_async_task_id_preserves_owner_checks(project_bound, owner):
    from short_drama.domain.identity.accounts.user import User
    from short_drama.service.base import utcnow
    from short_drama.service.generations.runtime.access import may_submit
    from short_drama.service.projects.management.project import ProjectService
    from tests.support.generation_fixtures import generation_session

    with generation_session() as session:
        project = ProjectService(session).create_project({"name": "render submission"})
        session.add(
            User(
                id=2,
                username="other_owner",
                display_name="Other",
                email="other@example.test",
                password_hash="test-only",
                status="active",
                email_verified_at=utcnow(),
                created_at=utcnow(),
            )
        )
        session.commit()
        task = SimpleNamespace(
            initiated_by=1 if owner else 2,
            project_id=project.id if project_bound else None,
            scope_user_id=None if project_bound else 1,
        )
        assert may_submit(session, task) is owner


@pytest.mark.parametrize("placement", ["request", "source"])
def test_script_source_policy_cannot_be_supplied_by_clients(placement):
    request = {"source": episode_source()}
    target = request if placement == "request" else request["source"]
    target["script_source_policy"] = "current_saved_v1"
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(request)


def test_business_text_accepts_saved_source_without_client_messages():
    parsed = TextGenerationCreate.model_validate(
        {
            "source": episode_source(),
            "instructions": "Keep dialogue",
        }
    )
    assert parsed.source.project_id == 12
    assert parsed.source.workspace_id == 13 and parsed.source.episode_id == 14
    assert parsed.input is None
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                **parsed.model_dump(mode="json"),
                "input": {"messages": [{"role": "user", "content": "wrong source"}]},
            }
        )


def test_storyboard_options_default_validate_bounds_and_belong_only_to_script_shots():
    source = episode_source()
    parsed = TextGenerationCreate.model_validate({"source": source})
    assert parsed.storyboard.average_shot_duration_ms == 3000
    assert (
        TextGenerationCreate.model_validate(
            {"source": source, "storyboard": {"average_shot_duration_ms": 5000}}
        ).storyboard.average_shot_duration_ms
        == 5000
    )
    for invalid in (999, 10001, 3000.5):
        with pytest.raises(ValidationError):
            TextGenerationCreate.model_validate(
                {"source": source, "storyboard": {"average_shot_duration_ms": invalid}}
            )
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                "source": {**source, "scene": "script_assets"},
                "storyboard": {"average_shot_duration_ms": 5000},
            }
        )


def test_omitted_and_explicit_default_storyboard_options_have_the_same_idempotency_intent():
    source = episode_source()
    omitted = TextGenerationCreate.model_validate({"source": source})
    explicit = TextGenerationCreate.model_validate(
        {"source": source, "storyboard": {"average_shot_duration_ms": 3000}}
    )

    assert omitted.model_dump(mode="json", exclude_unset=True) == explicit.model_dump(
        mode="json", exclude_unset=True
    )


def test_generic_text_still_requires_messages_and_forbids_business_instructions():
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate({})
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                "input": {"messages": [{"role": "user", "content": "hello"}]},
                "instructions": "override",
            }
        )


def test_saved_image_accepts_prompt_from_private_draft_and_requires_context_tokens():
    body = {
        "input": {"prompt": ""},
        "source": {
            "scene": "shot_image",
            "project_id": "12",
            "workspace_id": "13",
            "episode_id": "14",
            "shot_id": "11",
            "layout": "single",
            "context_mode": "saved",
            "row_version": "2",
            "context_hash": "a" * 64,
            "draft_id": "15",
            "draft_version": "3",
        },
    }
    assert ImageGenerationCreate.model_validate(body).input.prompt == ""
    for key in ("row_version", "context_hash", "draft_id", "draft_version"):
        without_required_field = {**body, "source": {**body["source"]}}
        del without_required_field["source"][key]
        with pytest.raises(ValidationError):
            ImageGenerationCreate.model_validate(without_required_field)
    with pytest.raises(ValidationError):
        ImageGenerationCreate.model_validate({"input": {"prompt": ""}})


def test_structured_shots_accepts_one_fence_and_rejects_unknown_asset_or_extra_fields():
    from short_drama.schemas.creation.storyboard.management.results import parse_storyboard_result

    source = "林晚走进客厅。她拿起桌上的证据。"
    shot = {
        "title": "进入客厅",
        "source_excerpt": "林晚走进客厅。",
        "story_beat": "主角进入关键地点。",
        "script": "Wide shot",
        "duration_ms": 3000,
        "asset_ids": ["11"],
    }
    text = json.dumps({"shots": [shot]})
    assert parse_storyboard_result("```json\n" + text + "\n```", {11}, source) == {
        "shots": [{**shot, "shot_size": None}]
    }
    with pytest.raises(ValueError):
        parse_storyboard_result(text, {12}, source)
    with pytest.raises(ValueError):
        parse_storyboard_result(
            json.dumps({"shots": [{**shot, "asset_ids": [], "id": "3"}]}), set(), source
        )


def test_structured_shots_reject_unverified_or_reversed_source_and_invalid_duration():
    from short_drama.schemas.creation.storyboard.management.results import parse_storyboard_result

    source = "林晚走进客厅。她拿起桌上的证据。"
    base = {
        "title": "节拍",
        "story_beat": "剧情发生变化。",
        "script": "镜头脚本",
        "duration_ms": 3000,
        "asset_ids": [],
    }
    invalid_batches = [
        [{**base, "source_excerpt": "不存在的原文"}],
        [
            {**base, "source_excerpt": "她拿起桌上的证据。"},
            {**base, "source_excerpt": "林晚走进客厅。"},
        ],
        [{**base, "source_excerpt": "林晚走进客厅。", "duration_ms": 999}],
        [{**base, "source_excerpt": "林晚走进客厅。", "duration_ms": 10001}],
    ]
    for shots in invalid_batches:
        with pytest.raises(ValueError):
            parse_storyboard_result(json.dumps({"shots": shots}), set(), source)


@pytest.mark.parametrize(
    "shots",
    [
        [],
        [
            {
                "title": "x",
                "source_excerpt": "source",
                "story_beat": "beat",
                "script": "",
                "duration_ms": 3000,
                "asset_ids": [],
            }
        ],
        [
            {
                "title": "x",
                "source_excerpt": "source",
                "story_beat": "beat",
                "script": "x",
                "duration_ms": 3000,
                "asset_ids": [],
            }
        ]
        * 101,
        [
            {
                "title": "x",
                "source_excerpt": "source",
                "story_beat": "beat",
                "script": "x",
                "duration_ms": 3000,
                "asset_ids": ["11", "11"],
            }
        ],
    ],
)
def test_structured_shots_rejects_empty_oversize_and_duplicate_refs(shots):
    from short_drama.schemas.creation.storyboard.management.results import parse_storyboard_result

    with pytest.raises(ValueError):
        parse_storyboard_result(json.dumps({"shots": shots}), {11}, "source")


def test_truncated_text_cannot_be_resumed_as_success():
    from types import SimpleNamespace

    from short_drama.service.generations.admission.task_policy import resume_action

    task = SimpleNamespace(
        status="failed", locked_until=None, error={"code": "text_truncated"}, next_action=None
    )
    record = SimpleNamespace(
        status="succeeded", text_content="incomplete", response_data={"finish_reason": "length"}
    )
    assert resume_action(task, record) is None


def test_media_adoption_requires_editor_and_context_tokens():
    from short_drama.schemas.media.library.assets import MediaAssetApply

    with pytest.raises(ValidationError):
        MediaAssetApply.model_validate(
            {"target": {"type": "shot_image", "id": "11"}, "expected_media_id": None}
        )
    parsed = MediaAssetApply.model_validate(
        {
            "target": {"type": "shot_image", "id": "11"},
            "expected_media_id": None,
            "expected_row_version": "2",
            "expected_context_hash": "a" * 64,
        }
    )
    assert parsed.expected_row_version == 2
    assert not parsed.acknowledge_stale_source
    assert (
        MediaAssetApply.model_validate(
            {
                "target": {"type": "shot_video", "id": "11"},
                "expected_media_id": None,
                "expected_row_version": "2",
                "expected_context_hash": "a" * 64,
            }
        ).target.type
        == "shot_video"
    )
