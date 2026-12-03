"""Service-independent shooting plan state and the model's narrowly scoped proposal."""

from copy import deepcopy

from sqlalchemy import select

from short_drama.agent.task.events import task_event
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.domain.assistant.tasks.director import AgentDirectorPlan
from short_drama.domain.assistant.tasks.task import AgentTaskInput
from short_drama.service.base import utcnow
from short_drama.utils.snowflake import next_id

DIRECTOR_PROPOSAL_TOOL = "runtime__propose_director_plan"
DEFAULT_DIRECTOR = {"id": "default-director", "name": "默认拍法", "content_version": "1"}
DEFAULT_DIRECTION = (
    "按剧本的事件、表演和信息揭示节拍拆镜，景别与运镜要服务动作。"
    "保留剧本的角色、动作方向、道具细节与揭示顺序；每镜的静帧和视频提示词都能独立使用。"
    "没有指定镜数时按场景节奏决定，不要加剧情。"
    "若消息引用分集或画布剧本节点，先用 runtime__read_selected_subjects 读取剧本；"
    "优先使用本次消息明确给出的剧本或指示。没有剧本时请用户补充，不要凭空编造计划。"
)


def _creative_tool_allowed(route, name):
    from short_drama.agent.tools.contracts import STANDARD_TOOL

    action = (route or {}).get("action")
    if (route or {}).get("response"):
        return False
    if name == STANDARD_TOOL:
        return action in {None, "write"}
    if name == "runtime__propose_director_plan":
        return action in {None, "director"}
    if name == "runtime__propose_subjects":
        return action in {None, "subjects"}
    return name in {
        "runtime__load_skill",
        "runtime__read_skill_resource",
        "runtime__enable_tools",
        "runtime__read_selected_subjects",
        "runtime__read_resource",
        "runtime__describe_creation_target",
        "runtime__update_plan",
        "runtime__ask_user",
        "runtime__read_task_results",
        "workbench__read_standard_workspace",
        "workbench__read_image_content",
    }


def task_allows_tool(task, tool_name: str) -> bool:
    state = getattr(task, "effective_state", None) or {}
    if state.get("creative_turn"):
        return _creative_tool_allowed(state.get("creative_route"), tool_name)
    director = state.get("director")
    if not director:
        return tool_name not in {DIRECTOR_PROPOSAL_TOOL, "runtime__propose_subjects"}
    return tool_name in {
        DIRECTOR_PROPOSAL_TOOL,
        "runtime__load_skill",
        "runtime__read_skill_resource",
        "runtime__enable_tools",
        "runtime__read_selected_subjects",
        "runtime__read_resource",
        "runtime__describe_creation_target",
        "workbench__read_standard_workspace",
        "workbench__read_image_content",
    }


def plan_row(session, task, *, lock=False):
    return session.get(AgentDirectorPlan, task.id, with_for_update=lock, populate_existing=True)


def selected_shots(document, versions):
    by_id = {shot["id"]: shot for shot in document["shots"]}
    shots = []
    for version in versions:
        shot = by_id.get(str(version.shot_id))
        if shot is None or shot["revision"] != str(version.revision):
            raise Conflict("所选镜头已变化，请核对新版本")
        shots.append(shot)
    return shots


def scene_values(document):
    return document.get("scene", {"revision": "1", "reference_ids": [], "direction": ""})


def references_for(task, document=None):
    by_media = dict((document or {}).get("references", {}))
    for subject in (task.context_snapshot or {}).get("subjects", []):
        for media in subject.get("media", []):
            if media["kind"] == "image":
                by_media[media["media_id"]] = {
                    "id": media["media_id"],
                    "name": subject["name"],
                    "node_id": subject["id"] if subject["kind"] == "node" else None,
                    "asset_id": subject["id"] if subject["kind"] == "asset" else None,
                }
    return by_media


def edit_input(session, task, revision):
    if task.effective_state.get("creative_turn") and revision == task.applied_input_revision:
        return {"director_edit": task.effective_state.get("director_edit")}
    return (
        session.scalar(
            select(AgentTaskInput.payload).where(
                AgentTaskInput.task_id == task.id, AgentTaskInput.input_revision == revision
            )
        )
        or {}
    )


def model_context(session, task):
    row = plan_row(session, task)
    access = edit_input(session, task, task.applied_input_revision).get("director_edit")
    allowed = {item["shot_id"] for item in access["shots"]} if access else set()
    read_only = (task.effective_state.get("creative_route") or {}).get("action") == "read"
    skill = task.selected_skills[0] if task.selected_skills else DEFAULT_DIRECTOR
    direction = (
        "先调用 runtime__load_skill 读取选定的方法版本。"
        if task.selected_skills
        else DEFAULT_DIRECTION
    )
    return {
        "instruction": direction
        + "首次调用 runtime__propose_director_plan 保存初稿，每镜写明拆镜理由。"
        "已有计划后，只有用户明确要求修改时才提交 edits，不要再提交 shots；"
        "镜号按 shots 顺序从 1 开始，只改用户要求的镜头和字段。纯讨论直接回复。"
        "edit_scope.review_edits 为 true 或镜头已写入工作台时，先保存待审建议，不声称已修改。"
        "其他草稿修改立即保存，可撤销。"
        "不得实际创建分镜或生成媒体。",
        "skill": {key: skill[key] for key in ("id", "name", "content_version")},
        "references": list(references_for(task, row.document if row else None).values()),
        "scene": scene_values(row.document) if row else None,
        "edit_scope": access,
        "shots": [
            {"shot_id": shot["id"], "revision": shot["revision"], "values": shot["values"]}
            if read_only or shot["id"] in allowed
            else {"shot_id": shot["id"], "title": shot["values"]["title"]}
            for shot in row.document["shots"]
        ]
        if row
        else [],
        **({"proposal": row.document.get("proposal")} if row and read_only else {}),
    }


def propose_locked(session, conversation, task, operation, proposal, state):
    if not task.effective_state.get("director"):
        raise NotFound("拍摄计划不存在")
    route = task.effective_state.get("creative_route") or {}
    if route.get("action") == "director":
        from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
        from short_drama.service.assistant.operations.workspace import read_current_episode

        target = task.execution_target
        episode = EpisodeDAO(session).for_workspace(
            int(target["workspace_id"]), int(route["episode_id"]), for_update=True
        )
        if episode is None or str(episode.row_version) != route["script_version"]:
            raise Conflict("分集正文已变化，请核对后重新发送")
        if proposal.shots is not None and not read_current_episode(
            session, operation, episode, "script"
        ):
            raise Conflict("请先读取当前版本的本集正文，再保存拍摄计划")
    skill = task.selected_skills[0] if task.selected_skills else DEFAULT_DIRECTOR
    if task.selected_skills and not any(
        item.get("active") and item["skill"].get("version_id") == skill["version_id"]
        for item in state.get("skill_activations", [])
    ):
        raise Conflict("请先读取用户选定的导演方法版本")
    row = plan_row(session, task, lock=True)
    references = references_for(task, row.document if row else None)
    requires_review = False
    if proposal.shots is not None:
        if row is not None:
            raise Conflict("初版已保存；请只修改用户选中的镜头")
        shots = []
        for values in proposal.shots:
            identity = str(next_id())
            shots.append(
                {
                    "id": identity,
                    "revision": "1",
                    "values": shot_values(values, references),
                    "results": [],
                }
            )
        document = {
            "revision": "1",
            "skill": {key: skill[key] for key in ("id", "name", "content_version")},
            "mode": "manual",
            "shots": shots,
            "approvals": {},
            "references": references,
        }
        row = AgentDirectorPlan(task_id=task.id, document=document)
        session.add(row)
    else:
        raw = edit_input(session, task, operation.input_revision).get("director_edit")
        if row is None or not raw:
            raise Conflict("用户还没有指定要修改的镜头")
        pending = row.document.get("proposal")
        if pending and not pending.get("decision"):
            raise Conflict("请先应用或取消上一份待审修改")
        authorized = {(item["shot_id"], item["revision"]) for item in raw["shots"]}
        edits = proposal.edits
        if len({edit.shot_id for edit in edits}) != len(edits) or any(
            (str(edit.shot_id), str(edit.revision)) not in authorized for edit in edits
        ):
            raise Conflict("只能修改用户选中的镜头和版本")
        document = deepcopy(row.document)
        shots = selected_shots(document, edits)
        updates = []
        for shot, edit in zip(shots, edits, strict=True):
            values = shot_values(edit.values, references)
            if raw.get("fields") and any(
                shot["values"][key] != value
                for key, value in values.items()
                if key not in raw["fields"]
            ):
                raise Conflict("只能修改本次点名的镜头字段")
            if raw.get("prompts_only") and any(
                shot["values"][key] != value
                for key, value in values.items()
                if key not in {"image_prompt", "video_prompt"}
            ):
                raise Conflict("这次只允许修改图片和视频提示词")
            if values != shot["values"]:
                updates.append((shot, values))
        if not updates:
            raise Conflict("没有镜头发生变化")
        if any(shot.get("target_id") and not raw["targets"][shot["id"]] for shot, _ in updates):
            raise Conflict("所修改的镜头已从工作台删除，请先核对")
        document["references"] = references
        requires_review = raw.get("review_edits") or any(
            shot.get("target_id") for shot, _ in updates
        )
        if requires_review:
            document["proposal"] = {
                "id": str(operation.id),
                "edits": [
                    {"shot_id": shot["id"], "revision": shot["revision"], "values": values}
                    for shot, values in updates
                ],
                "before": {shot["id"]: shot["values"] for shot, _ in updates},
                "targets": raw["targets"],
            }
        else:
            edit_drafts(document, updates, operation.id)
        save_plan(row, document)
    target = task.execution_target or {}
    summary = (
        {
            "workbench_change": {
                "account_id": str(conversation.owner_user_id),
                "project_id": target["project_id"],
                "workspace_id": target["workspace_id"],
                "source": {"kind": "operation", "id": str(operation.id)},
                "resources": [],
                "collections": [{"kind": "episodes"}],
            }
        }
        if target.get("mode") == "standard" and proposal.shots is not None
        else {}
    )
    task_event(session, conversation, task, "director.plan.changed", **summary)
    return {
        **summary,
        "saved": True,
        "requires_review": requires_review,
        "shots": [{"shot_id": shot["id"], "revision": shot["revision"]} for shot in shots],
    }


def shot_values(values, references):
    data = values.model_dump(mode="json")
    ids = set(data["reference_ids"])
    if data["first_frame_id"] is not None:
        ids.add(data["first_frame_id"])
    if not ids.issubset(references):
        raise WorkflowError("director_reference_scope", "只能使用当前任务已选的参考图片", 422)
    return data


def edit_drafts(document, updates, identifier):
    edits = []
    for shot, values in updates:
        before = shot["values"]
        edit_shot(shot, values)
        if before != values:
            edits.append({"shot_id": shot["id"], "revision": shot["revision"], "values": before})
    if edits:
        document["draft_undo"] = {"id": str(identifier), "shots": edits}


def draft_undo(document):
    undo = document.get("draft_undo")
    current = {shot["id"]: shot for shot in document["shots"] if not shot.get("target_id")}
    if undo and all(
        current.get(item["shot_id"], {}).get("revision") == item["revision"]
        for item in undo["shots"]
    ):
        return undo
    return None


def edit_shot(shot, values):
    if shot["values"] != values:
        shot["values"] = values
        shot["revision"] = str(int(shot["revision"]) + 1)
        invalidate_steps(shot, {"image", "video"}, "镜头已修改，请重新确认")


def invalidate_steps(shot, kinds, message):
    tickets = shot.get("tickets", {})
    for kind in kinds.intersection(tickets):
        tickets.pop(kind)
        shot.setdefault("errors", {})[kind] = message


def save_plan(row, document, *, next_check=None):
    document["revision"] = str(int(document["revision"]) + 1)
    row.document = document
    row.queued_at = (
        next_check or utcnow() if any(shot.get("tickets") for shot in document["shots"]) else None
    )
    if row.queued_at is None:
        document["mode"] = "manual"
