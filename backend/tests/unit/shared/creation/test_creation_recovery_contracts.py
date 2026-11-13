from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from short_drama.agent.core import state
from short_drama.domain import AgentEvent, AgentMessage
from short_drama.schemas.assistant.conversations.engine import ConversationPatch
from short_drama.schemas.assistant.operations.artifacts import ArtifactAdopt
from short_drama.schemas.assistant.operations.questions import AskUserAnswer
from short_drama.schemas.creation.sound.tracks.sound import SoundAdopt, SoundEdit, VoiceDefaultsEdit
from short_drama.service.assistant.operations.artifact import AgentArtifactService


def artifact(*, source_content="原始生成稿"):
    now = datetime(2026, 10, 4)
    return SimpleNamespace(
        id=1,
        project_id=2,
        workspace_id=6,
        episode_id=7,
        kind="script_candidate",
        status="applied",
        row_version=9007199254740993,
        source_content=source_content,
        source_snapshot={
            "project_id": 3,
            "workspace_id": 6,
            "episode_id": 7,
            "source_row_version": 9007199254740993,
        },
        script_id=4,
        parent_script_id=None,
        generation_task_id=None,
        media_asset_id=None,
        media_id=None,
        target_asset_id=None,
        target_shot_id=None,
        created_by=5,
        applied_by=5,
        applied_at=now,
        created_at=now,
        updated_at=now,
        proposed_patch=None,
        metadata_json={},
        apply_receipt={"action": "select_script", "content_version": 9007199254740994},
    )


def test_original_agent_script_uses_the_immutable_snapshot():
    service = AgentArtifactService(None)
    record = artifact()
    projected = service._view(record, detail=True)
    assert projected["content"] == "原始生成稿"
    assert projected["row_version"] == "9007199254740993"
    assert projected["source_snapshot"]["source_row_version"] == "9007199254740993"
    assert projected["workspace_id"] == "6" and projected["episode_id"] == "7"
    assert projected["apply_receipt"]["content_version"] == "9007199254740994"
    record.source_content = None
    without_snapshot = service._view(record, detail=True)
    assert without_snapshot["content"] is None
    assert without_snapshot["preview"] == ""


@pytest.mark.parametrize("version", ["9007199254740993", 9007199254740993])
def test_agent_and_sound_versions_accept_legacy_int_but_serialize_decimal_string(version):
    inputs = [
        ConversationPatch(row_version=version, title="新标题"),
        ArtifactAdopt(
            row_version=version,
            content_version=version,
            storyboard_version=version,
            target_row_version=version,
        ),
        AskUserAnswer(question_version=version, outcome="answered", values={"ending": "团圆"}),
        SoundAdopt(row_version=version, line_id="line", media_id="1"),
        VoiceDefaultsEdit(row_version=version, voices={}),
    ]
    for model in inputs:
        for key, value in model.model_dump(mode="json").items():
            if key.endswith("_version"):
                assert value == "9007199254740993"
    initial = SoundEdit(row_version="0", timeline_hash="a" * 64, request_id="save", document={})
    assert initial.model_dump(mode="json")["row_version"] == "0"
    for invalid in [True, "-1", "18446744073709551616", 1.5]:
        with pytest.raises(ValidationError):
            VoiceDefaultsEdit(row_version=invalid, voices={})


def test_late_results_are_visible_without_resuming_a_stopped_run(monkeypatch):
    conversation = SimpleNamespace(id=1, next_message_seq=9, next_event_seq=10, next_item_seq=1)
    run = SimpleNamespace(id=2, trigger_message_id=3, status="cancelled", next_run_at=None)
    monkeypatch.setattr(
        state,
        "run_artifact_references",
        lambda *_: [
            {"artifact_id": "11", "kind": "image_candidate"},
            {"artifact_id": "12", "kind": "video_candidate"},
        ],
    )
    inserted = []
    state.append_late_artifact_message(
        SimpleNamespace(add=inserted.append, scalars=lambda *_: SimpleNamespace(all=lambda: [])),
        conversation,
        run,
        {"12"},
    )
    message = next(row for row in inserted if isinstance(row, AgentMessage))
    event = next(row for row in inserted if isinstance(row, AgentEvent))
    assert message.artifacts == [{"artifact_id": "12", "kind": "video_candidate"}]
    assert event.payload["artifacts"] == message.artifacts
    assert "不会自动继续" in message.content
    assert run.status == "cancelled" and run.next_run_at is None
