"""Production worker and native writes; only the text provider is replaced."""

import json

import pytest
from sqlalchemy import func, select

from short_drama.core.exceptions import Conflict
from short_drama.domain import AgentDirectorPlan, AIGenerationRecord, Episode, ShotScript, Subject
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun, AgentTurn
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.domain.creation.writing.episodes.revisions import EpisodeScriptRevision
from short_drama.schemas.assistant.tasks.director import (
    DirectorProposalDecision,
    DirectorSelection,
    DirectorShotValues,
)
from short_drama.service.assistant.tasks.subject_adoption import adopt
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.episodes.revisions import EpisodeRevisionService
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_service,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result
from tests.support.workbench_fixtures import new_episode, new_workbench

pytestmark = pytest.mark.integration
PATCH = "workbench__apply_standard_patch"
PROPOSE = "runtime__propose_director_plan"
READ_WORKSPACE = "workbench__read_standard_workspace"
SUBJECTS = "runtime__propose_subjects"


def script_ref(project, episode):
    return {
        "source_kind": "project",
        "source_id": str(project.id),
        "project_id": project.id,
        "workspace_id": project.active_workspace_id,
        "episode_id": episode.id,
        "kind": "episode",
        "id": str(episode.id),
        "field": "script",
        "revision": episode.row_version,
    }


def send(flow, project, conversation, key, text, *, refs=(), active=None, task=None, **kwargs):
    factory, settings, model = flow
    with factory() as session:
        return task_service(session, settings).send_task_message(
            conversation.id,
            {
                "content": text,
                "model_config_id": model,
                "creative": True,
                **(
                    {"task_id": task.id}
                    if task
                    else {
                        "new_task": True,
                        "execution_target": {
                            "mode": "standard",
                            "project_id": project.id,
                            "workspace_id": project.active_workspace_id,
                        },
                    }
                ),
                "subject_selection": {
                    "expected_input_revision": task.input_revision if task else 0,
                    "subjects": refs,
                },
                "active_subject": active,
                **kwargs,
            },
            key,
        )


def execute(flow, accepted, decision, *replies, status="succeeded"):
    factory, settings, _ = flow
    transport = RuntimeTransport(
        [
            {"text": json.dumps(decision, ensure_ascii=False)},
            *replies,
        ],
        title_reply={"text": "创作讨论"},
    )
    with factory() as session:
        version = session.get(AgentRun, accepted.run.id).message_version
    worker = runtime_for(factory, settings, transport)
    worker.execute(accepted.run.id, version)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == status, run.error
        assert (
            len(
                [
                    turn
                    for turn in session.scalars(
                        select(AgentTurn).where(
                            AgentTurn.run_id == run.id,
                        )
                    )
                    if turn.usage.get("source") == "creative_intent"
                ]
            )
            == 1
        )
    worker.execute(accepted.run.id, version)
    assert len(transport.main_requests) == len(replies) + 1
    return transport


def setup_episodes(flow, *, script="旧稿：药剂师收到明天的处方。"):
    factory, settings, _ = flow
    with factory() as session:
        service = task_service(session, settings)
        project = new_workbench(session)
        first = new_episode(
            session,
            project,
            title="药房",
            outline="保留原大纲",
            script=script,
        )
        second = new_episode(session, project, title="车站", script="第二集伏笔。")
        conversation = service.create_global_conversation(
            {"project_id": project.id}, "creative-thread"
        )
    return project, first, second, conversation


@pytest.mark.parametrize(
    ("build_first", "decision"),
    [(True, "apply"), (False, "apply"), (False, "dismiss")],
    ids=["built-apply", "draft-apply", "draft-dismiss"],
)
def test_reference_beats_page_for_read_then_hands_off_to_existing_director(
    task_workspace, build_first, decision
):
    factory, settings, _ = task_workspace
    project, first, second, conversation = setup_episodes(task_workspace)
    old_reference = script_ref(project, first)
    with factory() as session:
        task_service(session, settings)
        EpisodeService(session).patch(
            project.id,
            project.active_workspace_id,
            first.id,
            {
                "row_version": first.row_version,
                "script": "最新稿：药剂师藏起处方。",
            },
        )
    active = script_ref(project, second)
    analysis = send(
        task_workspace,
        project,
        conversation,
        "analyze",
        "这集节奏如何？",
        refs=[old_reference],
        active=active,
    )

    read = "runtime__read_selected_subjects"
    transport = execute(
        task_workspace,
        analysis,
        {"action": "read"},
        calls(("read", read, {})),
        {"text": "第一集的开场可以再快一点。"},
    )
    assert len(transport.main_requests) == 3  # classify, read, answer
    observed = json.dumps(tool_result(transport.main_requests[-1], "read"), ensure_ascii=False)
    assert "最新稿：药剂师藏起处方。" in observed
    assert str(first.id) in observed and str(second.id) not in observed
    assert not {PATCH, PROPOSE, "runtime__propose_subjects"} & {
        tool["function"]["name"] for tool in transport.main_requests[-1]["tools"]
    }
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(AgentDirectorPlan)) == 0
        assert set(session.scalars(select(AgentOperation.tool_name))) <= {
            read,
            "runtime__enable_tools",
        }
    director = send(
        task_workspace,
        project,
        conversation,
        "direct",
        "把这一集拆成分镜，不要旁白。",
        refs=[old_reference],
        active=active,
    )
    execute(
        task_workspace,
        director,
        {"action": "director"},
        calls(
            (
                "script",
                READ_WORKSPACE,
                {
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    "query": {"kind": "episode", "episode_id": str(first.id)},
                },
            )
        ),
        calls(
            (
                "plan",
                PROPOSE,
                {
                    "shots": [
                        {
                            "title": "处方特写",
                            "action": "药剂师藏好处方",
                            "duration_seconds": 3,
                            "image_prompt": "桌上的处方",
                            "video_prompt": "缓慢推近桌面",
                        },
                    ]
                },
            )
        ),
        {"text": "第一集拍摄计划已保存。"},
    )
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(AgentDirectorPlan)) == 1
        assert session.get(AgentTask, director.task.id).execution_target["episode_id"] == str(
            first.id
        )
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(ShotScript)) == 0
        assert session.get(Episode, first.id).script == "最新稿：药剂师藏起处方。"
        assert session.get(Episode, second.id).script == second.script
        replies = session.scalars(
            select(AgentMessage.content).where(AgentMessage.role == "assistant")
        ).all()
        assert "第一集的开场可以再快一点。" in replies
        assert not any('"action": "read"' in reply for reply in replies)

    with factory() as session:
        service = task_service(session, settings)
        summary = EpisodeService(session).list(project.id, project.active_workspace_id)
        assert [item.has_storyboard for item in summary.items] == [True, False]
        plan = service.director_plan(director.task.id)
        shot = plan.shots[0]
        selected = {"shot_id": str(shot.id), "revision": str(shot.revision)}
        if build_first:
            plan = service.director_change(
                director.task.id, "build", DirectorSelection(shots=[selected])
            )
        assert plan.shots[0].built == build_first
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(ShotScript)) == int(build_first)

    shot = plan.shots[0]
    selected = {"shot_id": str(shot.id), "revision": str(shot.revision)}
    elapsed = send(
        task_workspace,
        project,
        conversation,
        "change-duration",
        "只把选中的镜头改成 5 秒。"
        if build_first
        else "只把选中的镜头提议改成 5 秒，先给我待审，不要直接改。",
        task=director.task,
        director_edit={"shots": [selected]},
    )
    values = shot.model_dump(mode="json", include=set(DirectorShotValues.model_fields))
    execute(
        task_workspace,
        elapsed,
        {
            "action": "director",
            "shot_fields": ["duration_seconds"],
            **({"review_edits": True} if not build_first else {}),
        },
        calls(
            (
                "edit",
                PROPOSE,
                {"edits": [{**selected, "values": {**values, "duration_seconds": 5}}]},
            )
        ),
        {"text": "已准备修改，请审阅。"},
    )
    with factory() as session:
        service = task_service(session, settings)
        pending = service.director_plan(director.task.id)
        assert pending.shots == plan.shots and pending.draft_undo is None
        assert pending.proposal.before[str(shot.id)].duration_seconds == 3
        assert pending.proposal.edits[0].values.duration_seconds == 5
        assert session.scalar(select(func.count()).select_from(ShotScript)) == int(build_first)

    review = send(
        task_workspace,
        project,
        conversation,
        "ask-plan",
        "刚才为什么建议改成 5 秒？",
        task=elapsed.task,
    )
    execute(task_workspace, review, {"action": "read"}, {"text": "给观众留一点辨认处方的时间。"})
    with factory() as session:
        service = task_service(session, settings)
        current = service.director_plan(director.task.id)
        assert current.proposal == pending.proposal and current.revision == pending.revision
        resolved = service.director_change(
            director.task.id,
            "proposal",
            DirectorProposalDecision(proposal_id=current.proposal.id, decision=decision),
        )
        assert resolved.proposal is None
        assert resolved.shots[0].duration_seconds == (5 if decision == "apply" else 3)
        assert session.scalar(select(func.count()).select_from(ShotScript)) == int(build_first)
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0


@pytest.mark.parametrize("scenario", ["undo", "author_edit", "archive_failure"])
def test_whole_episode_rewrite_keeps_its_original_and_only_undoes_its_own_version(
    task_workspace, monkeypatch, scenario
):
    factory, settings, _ = task_workspace
    project, first, second, conversation = setup_episodes(task_workspace)
    accepted = send(
        task_workspace,
        project,
        conversation,
        "rewrite",
        "重写整集正文。",
        refs=[script_ref(project, first)],
    )
    patch = {
        "project_id": str(project.id),
        "workspace_id": str(project.active_workspace_id),
        "actions": [
            {
                "action": "update_episode",
                "episode_id": str(first.id),
                "patch": {
                    "row_version": str(first.row_version),
                    "script": "新稿：处方写着她自己的名字。",
                },
            }
        ],
    }
    if scenario == "archive_failure":
        append = EpisodeRevisionService.append_locked

        def fail_archive(self, episode, **kwargs):
            append(self, episode, **kwargs)
            self.session.flush()
            raise Conflict("原稿归档失败")

        monkeypatch.setattr(EpisodeRevisionService, "append_locked", fail_archive)
    execute(
        task_workspace,
        accepted,
        {"action": "write", "writes": [{"field": "script", "mode": "rewrite"}]},
        calls(("patch", PATCH, patch)),
        {"text": "已重写。"},
        status="failed" if scenario == "archive_failure" else "succeeded",
    )
    with factory() as session:
        service = task_service(session, settings)
        if scenario == "archive_failure":
            assert session.get(Episode, first.id).script == first.script
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0
            assert (
                session.get(AgentRun, accepted.run.id).error["code"]
                == "standard_delivery_incomplete"
            )
            assert (
                "已重写。"
                not in session.scalars(
                    select(AgentMessage.content).where(AgentMessage.role == "assistant")
                ).all()
            )
            return
        saved = session.get(Episode, first.id)
        archive = session.scalars(
            select(EpisodeScriptRevision).where(EpisodeScriptRevision.episode_id == first.id)
        ).one()
        operation = session.scalars(
            select(AgentOperation).where(
                AgentOperation.task_id == accepted.task.id,
                AgentOperation.tool_name == PATCH,
            )
        ).one()
        assert saved.script == patch["actions"][0]["patch"]["script"]
        assert saved.title == first.title and saved.outline == first.outline
        assert session.get(Episode, second.id).script == second.script
        assert archive.before_content == first.script and archive.after_content == saved.script
        assert operation.status == "succeeded", operation.error
        assert operation.result["result_refs"][0]["creative_change"]["archive_id"] == str(
            archive.id
        )
        operation_id, archive_id, version = operation.id, archive.id, saved.row_version
        session.rollback()
        preview = service.undo_preview(operation_id)
        assert preview.items and all(item.allowed for item in preview.items)
        if scenario == "undo":
            service.undo_batch(
                operation_id,
                {"preview_hash": preview.preview_hash, "selected_keys": [preview.items[0].key]},
                "undo-rewrite",
            )
            assert session.get(Episode, first.id).script == first.script
            assert session.get(EpisodeScriptRevision, archive_id).before_content == first.script
            return
        EpisodeService(session).patch(
            project.id,
            project.active_workspace_id,
            first.id,
            {
                "row_version": version,
                "script": "手工修改后。",
            },
        )
        changed = service.undo_preview(operation_id)
        assert changed.items and not any(item.allowed for item in changed.items)
        assert session.get(EpisodeScriptRevision, archive_id).before_content == first.script
        assert session.get(Episode, first.id).script == "手工修改后。"


@pytest.mark.parametrize("named_ending", [False, True], ids=["pinned-occurrence", "named-ending"])
def test_selection_changes_only_the_pinned_occurrence_and_rejects_an_overbroad_batch(
    task_workspace, named_ending
):
    factory, _, _ = task_workspace
    prefix = "👩开场保留。\n林夏看向车站。\n  " if named_ending else "👩台词。"
    original = f"{prefix}台词。"
    project, first, second, conversation = setup_episodes(task_workspace, script=original)
    refs = [script_ref(project, second)]
    if named_ending:
        request = "参考第 2 集的伏笔，只改第 1 集结尾。"
        write = {"field": "script", "mode": "selection", "episode": 1, "passage": "ending"}
    else:
        request = "只精简所选的后一句。"
        write = {"field": "script", "mode": "selection"}
        refs.insert(
            0,
            {
                **script_ref(project, first),
                "selection": {"start": len(prefix), "end": len(original), "text": "台词。"},
            },
        )
    accepted = send(
        task_workspace,
        project,
        conversation,
        "selection-only",
        request,
        refs=refs,
        active=script_ref(project, second),
    )
    first_action = {
        "action": "update_episode",
        "episode_id": str(first.id),
        "patch": {"row_version": str(first.row_version), "script": "够了。"},
    }
    prompt = {"project_id": str(project.id), "workspace_id": str(project.active_workspace_id)}
    relayed = execute(
        task_workspace,
        accepted,
        {"action": "write", "writes": [write]},
        calls(
            (
                "too-wide",
                PATCH,
                {
                    **prompt,
                    "actions": [
                        first_action,
                        {
                            "action": "update_episode",
                            "episode_id": str(second.id),
                            "patch": {
                                "row_version": str(second.row_version),
                                "script": "不会应用。",
                            },
                        },
                    ],
                },
            )
        ),
        calls(("in-scope", PATCH, {**prompt, "actions": [first_action]})),
        {"text": "只精简了选中一句。"},
    )
    assert "creative_scope" in json.dumps(tool_result(relayed.main_requests[-2], "too-wide"))
    with factory() as session:
        assert session.get(Episode, first.id).script == f"{prefix}够了。"
        assert session.get(Episode, second.id).script == second.script
        assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 0


def test_adopting_subject_candidates_only_inserts_the_checked_items_once(task_workspace):
    factory, settings, _ = task_workspace
    project, first, _, conversation = setup_episodes(task_workspace)
    accepted = send(
        task_workspace,
        project,
        conversation,
        "subject-candidates",
        "从剧本提取角色、场景和道具。",
    )
    execute(
        task_workspace,
        accepted,
        {"action": "subjects"},
        calls(
            (
                "read",
                READ_WORKSPACE,
                {
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    "query": {"kind": "episode", "episode_id": str(first.id)},
                },
            )
        ),
        calls(
            (
                "candidates",
                SUBJECTS,
                {
                    "candidates": [
                        {
                            "values": {"kind": "character", "name": "林夏"},
                            "source": "第 1 集：药剂师",
                        },
                        {
                            "values": {"kind": "prop", "name": "处方"},
                            "source": "第 1 集：收到明天的处方",
                        },
                    ]
                },
            )
        ),
        {"text": "请选择要加入的主体。"},
    )
    with factory() as session:
        service = task_service(session, settings)
        operation_id = session.scalar(
            select(AgentOperation.id).where(
                AgentOperation.task_id == accepted.task.id,
                AgentOperation.tool_name == SUBJECTS,
            )
        )
        assert session.scalar(select(func.count()).select_from(Subject)) == 0
        session.rollback()
        receipt = adopt(service, operation_id, [1])
        assert receipt["selected"] == [1] and adopt(service, operation_id, [1]) == receipt
        with pytest.raises(Conflict):
            adopt(service, operation_id, [0])
        assert session.scalars(select(Subject.name)).all() == ["处方"]
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0


@pytest.mark.parametrize("submitted", [False, True], ids=["missing-receipt", "no-new-candidates"])
def test_subjects_must_deliver_even_when_empty(task_workspace, submitted):
    factory, _, _ = task_workspace
    project, _, _, conversation = setup_episodes(task_workspace)
    accepted = send(task_workspace, project, conversation, "empty-candidates", "提取主体")
    execute(
        task_workspace,
        accepted,
        {"action": "subjects"},
        *([calls(("candidates", SUBJECTS, {"candidates": []}))] if submitted else []),
        {"text": "没有新候选。"},
        status="succeeded" if submitted else "failed",
    )
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Subject)) == 0
        if not submitted:
            assert (
                session.get(AgentRun, accepted.run.id).error["code"]
                == "standard_delivery_incomplete"
            )
