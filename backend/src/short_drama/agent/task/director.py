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


def task_allows_tool(task, tool_name: str) -> bool:
    state = getattr(task, "effective_state", None) or {}
    mode = (getattr(task, "execution_target", None) or {}).get("mode")
    if state.get("director") and state.get("director_exclusive"):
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
    if tool_name in {DIRECTOR_PROPOSAL_TOOL, "runtime__propose_subjects"}:
        return mode == "standard" or bool(state.get("director"))
    return True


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
    read_only = not access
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


def _standard_target_versions(session, target, shots):
    from short_drama.service.creation.storyboard.videos.video import ShotVideoService

    versions = dict.fromkeys(shot["id"] for shot in shots)
    service = ShotVideoService(session)
    for shot in shots:
        if not shot.get("target_id"):
            continue
        row = service.scoped_target(
            target["project_id"],
            target["workspace_id"],
            target["episode_id"],
            shot["target_id"],
            writable=True,
        )[1]
        versions[shot["id"]] = {"id": str(row.id), "row_version": str(row.row_version)}
    return versions


def _bind_standard_episode_locked(session, task, operation, proposal):
    from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
    from short_drama.service.assistant.operations.workspace import read_current_episode

    target = task.execution_target or {}
    workspace_id = int(target["workspace_id"])
    dao = EpisodeDAO(session)
    episode_id = proposal.episode_id or (
        int(target["episode_id"]) if target.get("episode_id") else None
    )
    if episode_id is None:
        rows = dao.ordered_for_update(workspace_id)
        if len(rows) != 1:
            raise Conflict("请明确要拆镜的分集 episode_id，并先读取该集剧本正文")
        episode = rows[0]
    else:
        if target.get("episode_id") not in (None, str(episode_id)):
            raise Conflict("当前拍摄计划已绑定另一分集，请先确认目标分集")
        episode = dao.for_workspace(workspace_id, int(episode_id), for_update=True)
    if episode is None or not (episode.script or "").strip():
        raise Conflict("目标分集不存在或尚无已保存的正文，请先保存剧本")
    if proposal.shots is not None and not read_current_episode(
        session, operation, episode, "script"
    ):
        raise Conflict("请先读取当前版本的本集正文，再保存拍摄计划")
    if target.get("episode_id") != str(episode.id):
        task.execution_target = {**target, "episode_id": str(episode.id)}
    if not task.effective_state.get("director"):
        task.effective_state = {**task.effective_state, "director": True}


def propose_locked(session, conversation, task, operation, proposal, state):
    target = task.execution_target or {}
    if target.get("mode") == "standard":
        _bind_standard_episode_locked(session, task, operation, proposal)
    elif not task.effective_state.get("director"):
        raise NotFound("拍摄计划不存在")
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
            raise Conflict("初版已保存；请只修改指定镜头")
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
        if row is None:
            raise Conflict("拍摄计划尚未创建，请先提交初版 shots")
        if not raw and target.get("mode") != "standard":
            raise Conflict("用户还没有指定要修改的镜头")
        pending = row.document.get("proposal")
        if pending and not pending.get("decision"):
            raise Conflict("请先应用或取消上一份待审修改")
        edits = proposal.edits
        if len({edit.shot_id for edit in edits}) != len(edits):
            raise Conflict("单次提交中镜头不能重复")
        if raw:
            authorized = {(item["shot_id"], item["revision"]) for item in raw["shots"]}
            if any((str(edit.shot_id), str(edit.revision)) not in authorized for edit in edits):
                raise Conflict("只能修改用户选中的镜头和版本")
        document = deepcopy(row.document)
        shots = selected_shots(document, edits)
        updates = []
        for shot, edit in zip(shots, edits, strict=True):
            values = shot_values(edit.values, references)
            if (
                raw
                and raw.get("fields")
                and any(
                    shot["values"][key] != value
                    for key, value in values.items()
                    if key not in raw["fields"]
                )
            ):
                raise Conflict("只能修改本次点名的镜头字段")
            if (
                raw
                and raw.get("prompts_only")
                and any(
                    shot["values"][key] != value
                    for key, value in values.items()
                    if key not in {"image_prompt", "video_prompt"}
                )
            ):
                raise Conflict("这次只允许修改图片和视频提示词")
            if values != shot["values"]:
                updates.append((shot, values))
        if not updates:
            raise Conflict("没有镜头发生变化")
        targets = (raw or {}).get("targets")
        if targets is None:
            targets = _standard_target_versions(session, target, [shot for shot, _ in updates])
        if any(shot.get("target_id") and not targets.get(shot["id"]) for shot, _ in updates):
            raise Conflict("所修改的镜头已从工作台删除，请先核对")
        document["references"] = references
        requires_review = (
            proposal.review_edits
            or (raw or {}).get("review_edits", False)
            or any(shot.get("target_id") for shot, _ in updates)
        )
        if requires_review:
            document["proposal"] = {
                "id": str(operation.id),
                "edits": [
                    {"shot_id": shot["id"], "revision": shot["revision"], "values": values}
                    for shot, values in updates
                ],
                "before": {shot["id"]: shot["values"] for shot, _ in updates},
                "targets": targets,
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
