"""A standard turn reads freely, but can write only the fields authorized before the agent runs."""

from typing import Literal

from pydantic import Field
from sqlalchemy import select

from short_drama.agent.context.attachments import readable_attachments, text_attachment_keys
from short_drama.agent.context.subjects import (
    eligible_snapshot,
    subject_catalog,
    subject_memory_keys,
)
from short_drama.agent.core.access import LeaseLost, lock_run, may_decide
from short_drama.agent.core.fence import owns_execution
from short_drama.agent.memory.context import history_projection_locked
from short_drama.agent.memory.sources import restricted_messages
from short_drama.agent.task.director import plan_row
from short_drama.agent.task.queries import task_for_run
from short_drama.agent.task.state import effective_task_input, pending_task_locked
from short_drama.core.exceptions import BusinessError, Conflict
from short_drama.dao.assistant.context.context import AssistantContextDAO
from short_drama.domain import Episode, StoryDocument, Subject, WorkspaceSettings
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentTaskInput
from short_drama.schemas.assistant.tasks.director import DirectorEditSelection, DirectorShotValues
from short_drama.schemas.base import InputModel
from short_drama.service.assistant.context.subject import freeze_subject
from short_drama.service.creation.workspaces.access import require_workspace


class WriteIntent(InputModel):
    field: Literal["synopsis", "global_outline", "outline", "script", "description"]
    episode: int | None = Field(default=None, ge=1, le=100)
    subject_id: str | None = None
    mode: Literal["fill", "edit", "rewrite", "selection"] = "fill"
    passage: str | None = Field(default=None, min_length=1, max_length=2000)


class CreativeIntent(InputModel):
    action: Literal["read", "write", "director", "subjects", "clarify"] = "read"
    writes: list[WriteIntent] = Field(default_factory=list, max_length=10)
    episode_count: int | None = Field(default=None, ge=1, le=100)
    split: bool = False
    episode: int | None = Field(default=None, ge=1, le=100)
    shots: list[int] = Field(default_factory=list, max_length=16)
    shot_fields: list[str] = Field(default_factory=list, max_length=12)
    review_edits: bool = False
    idea: str | None = Field(default=None, max_length=32000)


def creative_basis(session, owner, target, active, launch):
    workspace = require_workspace(session, target.project_id, target.workspace_id)
    settings = session.get(WorkspaceSettings, workspace.id)
    story = session.get(StoryDocument, workspace.id)
    episodes = session.execute(
        select(
            Episode.id,
            Episode.position,
            Episode.title,
            Episode.row_version,
            (Episode.outline != "").label("has_outline"),
            (Episode.script != "").label("has_script"),
        )
        .where(Episode.workspace_id == workspace.id, Episode.deleted_at.is_(None))
        .order_by(Episode.position)
    ).mappings()
    subjects = session.execute(
        select(Subject.id, Subject.kind, Subject.name, Subject.row_version)
        .where(Subject.workspace_id == workspace.id, Subject.archived_at.is_(None))
        .order_by(Subject.id)
    ).mappings()
    active_item = (
        freeze_subject(AssistantContextDAO(session), owner, active, latest_field=True)
        if active
        else None
    )
    return {
        "active": subject_catalog({"subjects": [active_item]})[0] if active_item else None,
        "episodes": [
            dict(row) | {"id": str(row.id), "row_version": str(row.row_version)} for row in episodes
        ],
        "subjects": [
            dict(row) | {"id": str(row.id), "row_version": str(row.row_version)} for row in subjects
        ],
        "story_version": str(story.row_version),
        "settings_version": str(settings.row_version),
        "episodes_version": str(workspace.episodes_version),
        "has_synopsis": bool(story.synopsis.strip()),
        "has_global_outline": bool(story.global_outline.strip()),
        "format": settings.format,
        "planned_count": settings.planned_episode_count,
        "has_source": bool(settings.source_text.strip()),
        "launch": launch,
        "bound_episode_id": str(target.episode_id) if target.episode_id else None,
    }


def _bound_input(session, claim):
    rows = lock_run(session, claim.run_id)
    if rows is None:
        raise LeaseLost()
    project, conversation, run = rows
    if not owns_execution(run, claim.fence) or not may_decide(session, project, conversation, run):
        raise LeaseLost()
    task = task_for_run(session, run)
    row = session.scalar(
        select(AgentTaskInput).where(
            AgentTaskInput.task_id == task.id,
            AgentTaskInput.message_id == run.trigger_message_id,
        )
    )
    return conversation, task, run, row


def routing_request(factory, claim):
    with factory.begin() as session:
        conversation, task, run, row = _bound_input(session, claim)
        if (
            row is None
            or not row.payload.get("creative")
            or "creative_route" in effective_task_input(row, run)
        ):
            return None
        message = session.get(AgentMessage, row.message_id)
        restricted, _ = restricted_messages(session, conversation.id)
        history = session.scalars(
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id == conversation.id,
                AgentMessage.seq < message.seq,
                AgentMessage.id.not_in(restricted),
                AgentMessage.role.in_(("user", "assistant")),
            )
            .order_by(AgentMessage.seq.desc())
            .limit(6)
        ).all()
        basis = row.payload["creative"]
        eligible = _routing_history_ids(session, conversation, task, run, history, restricted)
        plan = plan_row(session, task) if task.effective_state.get("director") else None
        return {
            "request": message.content,
            "history": [
                {
                    "role": item.role,
                    "content": item.content[:1600],
                    "references": [
                        {k: ref[k] for k in ("id", "kind", "field", "name") if k in ref}
                        for ref in item.references
                        if ref.get("type") == "subject"
                    ],
                }
                for item in reversed(history)
                if str(item.id) in eligible
            ],
            "references": subject_catalog(row.payload.get("context_snapshot")),
            "workbench": {**basis, "subjects": basis["subjects"][:100]},
            "plan": [
                {"number": index, "title": shot["values"]["title"]}
                for index, shot in enumerate(plan.document["shots"], 1)
            ]
            if plan
            else [],
            "selected_shots": (row.payload.get("director_edit") or {}).get("shots", []),
        }


def _routing_history_ids(session, conversation, task, run, history, restricted):
    if not history:
        return set()
    task_view = pending_task_locked(session, task, run)
    keys = subject_memory_keys(eligible_snapshot(task_view.context_snapshot, restricted))
    keys.update(
        text_attachment_keys(
            readable_attachments(session, conversation, task_view, restricted_ids=restricted)
        )
    )
    page = history_projection_locked(
        session,
        conversation,
        task_view,
        history[-1].seq,
        history[0].seq,
        limit=len(history),
        allowed_subject_keys=keys,
        message_ids=[item.id for item in history],
    )
    return {item["id"] for item in page["items"] if not item["source_restricted"]}


def _persist_binding(run, row, updates):
    # AgentTaskInput is an immutable admission receipt. Bind the worker decision to this run.
    run.checkpoint = {
        **run.checkpoint,
        "creative_binding": {
            "input_revision": row.input_revision,
            "updates": updates,
        },
    }


def bind_count_decision(session, conversation, now, decision):
    latest = session.scalar(
        select(AgentMessage)
        .where(AgentMessage.conversation_id == conversation.id)
        .order_by(AgentMessage.seq.desc())
        .limit(1)
    )
    reference = {"type": "count_confirmation", "request_id": str(decision.request_id)}
    restricted, _ = restricted_messages(session, conversation.id)
    if (
        latest is None
        or reference not in latest.references
        or int(decision.request_id) in restricted
        or latest.id in restricted
    ):
        raise Conflict("分集确认已失效，请重新发送完整要求。")
    previous = session.scalar(
        select(AgentTaskInput).where(AgentTaskInput.message_id == decision.request_id)
    )
    previous_run = session.scalar(
        select(AgentRun)
        .where(AgentRun.trigger_message_id == decision.request_id, AgentRun.status == "succeeded")
        .order_by(AgentRun.id.desc())
        .limit(1)
    )
    before = effective_task_input(previous, previous_run)
    pending = before["creative_route"]["count_confirmation"]
    if decision.choice == "keep":
        response = "已保留现有分集规格和稿件。"
        route = {**_clarify(response), "response": response}
    elif before["execution_target"]["workspace_id"] != now["execution_target"][
        "workspace_id"
    ] or any(
        before["creative"][key] != now["creative"][key]
        for key in ("story_version", "settings_version", "episodes_version", "episodes", "subjects")
    ):
        response = "工作台内容已变化，未调整分集。请核对后重新发送完整要求。"
        route = {**_clarify(response), "response": response}
    else:
        route = bind_creative_route(
            session,
            before["creative"],
            subject_catalog(before.get("context_snapshot")),
            CreativeIntent.model_validate(pending),
            confirmed_count=True,
        )
        route["confirmed_request"] = session.get(AgentMessage, previous.message_id).content
    return route


def _focus(basis, references):
    select = next((ref for ref in references if ref.get("selection")), None)
    return (
        select
        or (references[0] if len(references) == 1 else None)
        or (basis["active"] if not references else None)
    )


def _clarify(text):
    return {"action": "clarify", "instruction": text}


def _script_passage(session, episode, passage):
    row = session.get(Episode, int(episode["id"]))
    if row is None or str(row.row_version) != episode["row_version"]:
        return None
    source = row.script
    body = source.strip()
    if not body or not passage:
        return None
    if passage == "opening":
        text = body.splitlines()[0].rstrip()
        start = source.index(text)
    elif passage == "ending":
        text = body.splitlines()[-1].lstrip()
        start = source.rindex(text)
    else:
        text = passage
        start = source.find(text)
        if start < 0 or source.find(text, start + 1) >= 0:
            return None
    if not text.strip() or text.strip() == body:
        return None
    return {"start": start, "end": start + len(text), "text": text}


def bind_creative_route(session, basis, references, intent, *, confirmed_count=False):
    focus = _focus(basis, references)
    episodes = {row["position"]: row for row in basis["episodes"]}
    by_id = {row["id"]: row for row in basis["episodes"]}
    focused_episode = by_id.get(focus.get("episode_id")) if focus else None
    anchor = (
        {k: focus[k] for k in ("kind", "id", "field", "episode_id", "name") if k in focus}
        if focus
        else None
    )
    route = {"action": intent.action, "focus": anchor}
    if intent.action == "clarify":
        return _clarify("请核对本次要处理的对象、字段或剧集范围。不要写入。")
    if intent.action == "director":
        episode = (
            episodes.get(intent.episode)
            if intent.episode
            else focused_episode or by_id.get(basis.get("bound_episode_id"))
        )
        if episode is None and intent.episode is None and len(episodes) == 1:
            episode = next(iter(episodes.values()))
        if not episode or not episode["has_script"]:
            return _clarify("请明确要拆镜的剧集，并先保存该集正文。")
        return {**route, "episode_id": episode["id"], "script_version": episode["row_version"]}
    if intent.action != "write":
        return route
    launch = basis["launch"] or {}
    count = intent.episode_count or basis["planned_count"] or max(1, len(episodes))
    if intent.split:
        current_count = basis["planned_count"] or max(1, len(episodes))
        conflict = (
            launch.get("count_explicit")
            and count != current_count
            or launch.get("format_explicit")
            and (count == 1) != (basis["format"] == "single")
            or not basis["launch"]
            and intent.episode_count is not None
            and count != current_count
        )
        if count < len(episodes) or any(number > count for number in episodes):
            return _clarify(
                f"作品已有 {len(episodes)} 集。不要删除或重排；请用户先决定如何处理已有剧集。"
            )
        if conflict and not confirmed_count:
            response = (
                f"当前规格为 {current_count} 集，这次请求为 {count} 集。已有剧集不会删除或覆盖。"
                "是否按本次请求调整？"
            )
            return {
                **_clarify(response),
                "response": response,
                "count_confirmation": intent.model_dump(mode="json"),
            }
        route["split"] = {
            "count": count,
            "existing": len(episodes),
            "version": basis["episodes_version"],
            "settings_version": basis["settings_version"],
        }
    grants = {}
    for item in intent.writes:
        field, mode = item.field, item.mode
        if field in {"synopsis", "global_outline"}:
            key, version = field, basis["story_version"]
            if mode == "fill" and basis["has_" + field]:
                return _clarify(f"{field}已有内容，先问用户要保留还是明确修改。")
        elif field == "description":
            identifier = item.subject_id or (
                focus["id"] if focus and focus["kind"] == "subject" else None
            )
            subject = next((row for row in basis["subjects"] if row["id"] == identifier), None)
            if not subject:
                return _clarify("请明确要修改哪个主体。")
            key, version = f"description:{identifier}", subject["row_version"]
        else:
            number = item.episode or (focused_episode or {}).get("position")
            if number is None and len(episodes) == 1:
                number = next(iter(episodes))
            episode = episodes.get(number)
            if not episode and (not intent.split or number is None or number > count):
                return _clarify("请明确本次要写哪一集。")
            key, version = f"{field}:{number}", episode["row_version"] if episode else None
            if episode and mode == "fill" and episode["has_" + field]:
                return _clarify(
                    f"第 {number} 集已有{'正文' if field == 'script' else '大纲'}。"
                    "请先核对是否要修改。"
                )
        span, entity_id = None, None
        if field in {"outline", "script"} and episode:
            entity_id = episode["id"]
        if field == "script" and focus and focus.get("selection"):
            if not episode or episode["id"] != focus["id"]:
                return _clarify("选中的正文与要修改的分集不一致，请用户核对范围。")
            span, mode = focus["selection"], "selection"
        if (
            field == "script"
            and episode
            and episode["has_script"]
            and mode in {"selection", "edit"}
            and not span
        ):
            span = _script_passage(session, episode, item.passage)
            if span is None:
                return _clarify("无法定位要修改的正文，请选中段落或引用准确原文。")
            mode = "selection"
        if mode == "selection" and not span:
            return _clarify("请先选中要替换的正文片段。")
        grants[key] = {
            "version": version,
            "mode": mode,
            "entity_id": entity_id,
            **({"span": span} if span else {}),
        }
    if intent.split:
        for number in range(1, count + 1):
            saved = episodes.get(number)
            if not saved or not saved["has_outline"]:
                grants.setdefault(
                    f"outline:{number}",
                    {
                        "version": saved["row_version"] if saved else None,
                        "entity_id": saved["id"] if saved else None,
                        "mode": "fill",
                    },
                )
    if not grants:
        return _clarify("请核对本次要写哪一份内容。")
    route["grants"] = grants
    return route


def finish_routing(factory, claim, intent):
    with factory.begin() as session:
        conversation, task, run, row = _bound_input(session, claim)
        payload = dict(effective_task_input(row, run))
        if "creative_route" in payload:
            return payload["creative_route"].get("response")
        message = session.get(AgentMessage, row.message_id)
        basis = payload["creative"]
        refs = subject_catalog(payload.get("context_snapshot"))
        route = bind_creative_route(session, basis, refs, intent)
        if route["action"] == "director":
            try:
                route = _bind_director(session, conversation, task, payload, route, intent)
            except BusinessError as error:
                route = _clarify(error.message)
        if (
            basis["launch"]
            and not basis["has_source"]
            and intent.idea
            and intent.idea.strip() in message.content
            and intent.idea.strip()
        ):
            from short_drama.service.creation.writing.settings.settings import (
                WorkspaceSettingsService,
            )
            from short_drama.service.identity.authentication.actor import business_actor_locked

            session.info["actor"] = business_actor_locked(
                session, conversation.owner_user_id, str(message.id)
            )
            workspace = task.execution_target["workspace_id"]
            settings = session.get(WorkspaceSettings, int(workspace), with_for_update=True)
            if str(settings.row_version) == basis["settings_version"] and not settings.source_text:
                saved = WorkspaceSettingsService(session).patch_locked(
                    settings, {"source_text": intent.idea.strip()}, row_version=settings.row_version
                )
                basis = {**basis, "settings_version": str(saved.row_version), "has_source": True}
                payload["creative"] = basis
                if route.get("split"):
                    route["split"]["settings_version"] = str(saved.row_version)
                from short_drama.agent.core.events import append_event

                append_event(
                    session,
                    conversation,
                    "workbench.settings_saved",
                    {
                        "workbench_change": {
                            "account_id": str(conversation.owner_user_id),
                            "project_id": task.execution_target["project_id"],
                            "workspace_id": workspace,
                            "source": {"kind": "request", "id": str(message.id)},
                            "resources": [
                                {
                                    "kind": "workspace_settings",
                                    "id": workspace,
                                    "action": "updated",
                                    "row_version": str(saved.row_version),
                                }
                            ],
                            "collections": [],
                        }
                    },
                    run_id=claim.run_id,
                )
        payload["creative_route"] = route
        _persist_binding(
            run,
            row,
            {key: value for key, value in payload.items() if value != row.payload.get(key)},
        )
        return route.get("response")


def _bind_director(session, conversation, task, payload, route, intent):
    from short_drama.service.assistant.tasks.director_targets import target_versions

    destination = str(route["episode_id"])
    target = task.execution_target
    if target.get("episode_id") not in (None, destination):
        return _clarify("当前拍摄计划属于另一集，请选择目标集后重新发送。")
    row = plan_row(session, task, lock=True)
    edit = payload.get("director_edit")
    if row:
        proposal = row.document.get("proposal")
        if proposal and not proposal.get("decision"):
            return _clarify("请先应用或取消上一份待审修改。仍然可以讨论这份方案。")
        shots = row.document["shots"]
        if intent.shots and any(not 1 <= number <= len(shots) for number in intent.shots):
            return _clarify("请核对要修改的镜头编号。")
        versions = (
            [
                {"shot_id": shots[number - 1]["id"], "revision": shots[number - 1]["revision"]}
                for number in dict.fromkeys(intent.shots)
            ]
            if intent.shots
            else (edit or {}).get("shots", [])
        )
        if edit:
            selected = {(value["shot_id"], value["revision"]) for value in edit["shots"]}
            versions = [
                value for value in versions if (value["shot_id"], value["revision"]) in selected
            ]
        fields = set(intent.shot_fields) & set(DirectorShotValues.model_fields)
        if (edit or {}).get("prompts_only"):
            fields &= {"image_prompt", "video_prompt"}
        if not versions or not fields:
            return _clarify("请明确这次要改哪些镜头和字段。")
        bound = DirectorEditSelection.model_validate({"shots": versions})
        from short_drama.agent.task.director import selected_shots

        payload["director_edit"] = {
            **bound.model_dump(mode="json"),
            "fields": sorted(fields),
            "review_edits": intent.review_edits,
            "targets": target_versions(
                session,
                task,
                conversation.owner_user_id,
                selected_shots(row.document, bound.shots),
                skip_missing=False,
            ),
        }
    payload["execution_target"] = {**target, "episode_id": destination}
    return route
