"""Saved Episode rewrite invariants; no live provider or queue calls."""

import pytest
from sqlalchemy import func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import AIGenerationRecord, AsyncTask, Episode
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.generations.admission.business import GenerationBusinessService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.runtime.lifecycle import finish
from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import new_episode, new_workbench


def admit(session, project, episode, **extra):
    body = {
        "source": {
            "scene": "script_rewrite",
            "project_id": project.id,
            "workspace_id": project.active_workspace_id,
            "episode_id": episode.id,
            "row_version": episode.row_version,
            "start": 0,
            "end": len(episode.script),
            "selected_text": episode.script,
            **extra,
        },
        "instructions": "Keep the character",
    }
    return AIGenerationService(session, settings).create("text", body, "episode-rewrite"), body


def output(session, task_id, content="new body", reason="stop"):
    with session.begin():
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(task_id))
        )
        record.text_content, record.status = content, "succeeded"
        record.response_data = {"finish_reason": reason}
        return record.id


def apply(session, task_id, record_id):
    with session.begin():
        result = GenerationBusinessService(session).save_text_result(int(task_id), record_id)
        finish(session.get(AsyncTask, int(task_id)), "succeeded")
        return result


def test_rewrite_uses_code_points_and_changes_only_selected_occurrence_in_place():
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        original = "\U0001f600opening\nsame line\ntransition\nsame line\nending\U0001f468"
        episode = new_episode(session, project, script=original)
        start = original.rindex("same line")
        (receipt, _), _ = admit(
            session, project, episode, start=start, end=start + 9, selected_text="same line"
        )
        with session.begin():
            frozen = session.scalar(select(AIGenerationRecord)).request_data
            assert frozen["source_snapshot"]["before"] == original[:start]
            assert frozen["source_snapshot"]["after"] == original[start + 9 :]
            assert "outline" not in frozen["source_snapshot"]
            assert frozen["template_version"] == "script-rewrite-v2"
        record_id = output(session, receipt["generation_id"], "  replacement\n")
        apply(session, receipt["generation_id"], record_id)
        current = EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)
        assert current.id == episode.id and current.row_version == 2
        assert current.script == original[:start] + "  replacement\n" + original[start + 9 :]
        with session.begin():
            assert session.scalar(select(func.count()).select_from(Episode)) == 1


@pytest.mark.parametrize(
    "changed,code",
    [
        ({"row_version": 2}, "writing_version_conflict"),
        ({"selected_text": "wrong"}, "writing_selection_changed"),
    ],
)
def test_stable_episode_rewrite_rejects_stale_or_changed_selection_without_a_task(changed, code):
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="old body")
        with pytest.raises(WorkflowError) as caught:
            admit(session, project, episode, **changed)
        assert caught.value.code == code
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0
        session.rollback()


@pytest.mark.parametrize(
    "content,reason,code",
    [
        ("", "stop", "empty_result"),
        ("truncated", "length", "text_truncated"),
        ("\u6c49" * 349526, "stop", "writing_result_too_large"),
    ],
    ids=["empty", "truncated", "oversize"],
)
def test_invalid_output_keeps_previous_document_and_raw_result(content, reason, code):
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="keep me")
        (receipt, _), _ = admit(session, project, episode)
        rid = output(session, receipt["generation_id"], content, reason)
        if code == "writing_result_too_large":
            result = apply(session, receipt["generation_id"], rid)
            assert result["status"] == "skipped" and result["code"] == code
        else:
            with pytest.raises(WorkflowError) as caught:
                apply(session, receipt["generation_id"], rid)
            assert caught.value.code == code
        assert (
            EpisodeService(session).get(project.id, project.active_workspace_id, episode.id).script
            == "keep me"
        )
        with session.begin():
            record = session.get(AIGenerationRecord, rid)
            assert record.status == "succeeded" and record.text_content == content


def test_cancelled_task_and_late_output_cannot_overwrite():
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="old body")
        (receipt, _), _ = admit(session, project, episode)
        AIGenerationService(session, settings).cancel(receipt["generation_id"])
        rid = output(session, receipt["generation_id"])
        with session.begin():
            result = GenerationBusinessService(session).save_text_result(
                int(receipt["generation_id"]), rid
            )
            assert result["status"] == "skipped" and result["code"] == "generation_cancelled"
            assert session.get(AsyncTask, int(receipt["generation_id"])).cancel_requested
            record = session.get(AIGenerationRecord, rid)
            assert record.status == "succeeded" and record.text_content == "new body"
        assert (
            EpisodeService(session).get(project.id, project.active_workspace_id, episode.id).script
            == "old body"
        )


def test_stale_fingerprint_prevents_save_and_resume_without_regeneration():
    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="old body")
        (receipt, _), _ = admit(session, project, episode)
        tid = int(receipt["generation_id"])
        rid = output(session, tid)
        EpisodeService(session).patch(
            project.id,
            project.active_workspace_id,
            episode.id,
            {"row_version": episode.row_version, "script": "new human body"},
        )
        with session.begin():
            finish(session.get(AsyncTask, tid), "failed", {"code": "business_save_failed"})
        with pytest.raises(WorkflowError) as caught:
            AIGenerationService(session, settings).resume(tid)
        assert caught.value.code == "writing_target_changed"
        assert (
            EpisodeService(session).get(project.id, project.active_workspace_id, episode.id).script
            == "new human body"
        )
        with session.begin():
            assert session.get(AIGenerationRecord, rid).text_content == "new body"


def test_failed_atomic_write_resumes_saved_output_without_another_model_call(monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import sessionmaker

    from short_drama.ai.types import GenerationResult
    from short_drama.core.config import Settings
    from short_drama.service.generations.execution.execution import GenerationExecutionService

    with generation_session() as session:
        config(session, "text")
        project = new_workbench(session)
        episode = new_episode(session, project, script="old body")
        (receipt, _), _ = admit(session, project, episode)
        tid = int(receipt["generation_id"])
        factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
        worker = GenerationExecutionService(factory, Settings(_env_file=None), object(), None)
        task, record, token = worker.store.claim_execution(tid, 1)
        worker._store_result(
            task,
            record,
            1,
            token,
            GenerationResult(
                status="succeeded",
                adapter="openai_chat",
                text="saved raw body",
                finish_reason="stop",
            ),
        )
        original = EpisodeService.patch_locked

        def fail_before_commit(*_args, **_kwargs):
            raise SQLAlchemyError("local save failure")

        monkeypatch.setattr(EpisodeService, "patch_locked", fail_before_commit)
        with factory() as reading:
            version = reading.get(AsyncTask, tid).message_version
        worker.execute(tid, version)
        session.expire_all()
        current = EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)
        assert current.script == "old body" and current.row_version == 1
        with session.begin():
            raw = session.get(AIGenerationRecord, record.id)
            assert raw.text_content == "saved raw body"
            assert not (raw.response_data or {}).get("business_result")
            finish(session.get(AsyncTask, tid), "failed", {"code": "business_save_failed"})
        monkeypatch.setattr(EpisodeService, "patch_locked", original)
        api = AIGenerationService(session, settings)
        assert api.detail(tid)["can_resume"]
        api.resume(tid)
        with factory() as reading:
            version = reading.get(AsyncTask, tid).message_version
        worker.execute(tid, version)
        worker.execute(tid, version)
        session.expire_all()
        assert api.detail(tid)["status"] == "succeeded"
        current = EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)
        assert current.script == "saved raw body" and current.row_version == 2
        with session.begin():
            assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 1
