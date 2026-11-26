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


def task_allows_tool(task, tool_name: str) -> bool:
    director = (getattr(task, "effective_state", None) or {}).get("director")
    if not director:
        return tool_name != DIRECTOR_PROPOSAL_TOOL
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
    return {
        "instruction": "只使用选定的导演方法。先调用 runtime__load_skill 读取所选版本，再调用 "
        "runtime__propose_director_plan 保存初稿或局部修改建议。镜头修订须等用户应用。"
        "首次给每镜写明拆镜理由。不得实际创建分镜或生成媒体。",
        "skill": {key: task.selected_skills[0][key] for key in ("id", "name", "content_version")},
        "references": list(references_for(task, row.document if row else None).values()),
        "scene": scene_values(row.document) if row else None,
        "edit_scope": access,
        "shots": [
            {"shot_id": shot["id"], "revision": shot["revision"], "values": shot["values"]}
            if shot["id"] in allowed
            else {"shot_id": shot["id"], "title": shot["values"]["title"]}
            for shot in row.document["shots"]
        ]
        if row
        else [],
    }


def propose_locked(session, conversation, task, operation, proposal, state):
    if not task.effective_state.get("director"):
        raise NotFound("拍摄计划不存在")
    skill = task.selected_skills[0]
    if not any(
        item.get("active") and item["skill"].get("version_id") == skill["version_id"]
        for item in state.get("skill_activations", [])
    ):
        raise Conflict("请先读取用户选定的导演方法版本")
    row = plan_row(session, task, lock=True)
    references = references_for(task, row.document if row else None)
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
        authorized = {(item["shot_id"], item["revision"]) for item in raw["shots"]}
        edits = proposal.edits
        if len({edit.shot_id for edit in edits}) != len(edits) or any(
            (str(edit.shot_id), str(edit.revision)) not in authorized for edit in edits
        ):
            raise Conflict("只能修改用户选中的镜头和版本")
        document = deepcopy(row.document)
        shots = selected_shots(document, edits)
        proposed, before = [], {}
        for shot, edit in zip(shots, edits, strict=True):
            values = shot_values(edit.values, references)
            if raw.get("prompts_only") and any(
                shot["values"][key] != value
                for key, value in values.items()
                if key not in {"image_prompt", "video_prompt"}
            ):
                raise Conflict("这次只允许修改图片和视频提示词")
            if values != shot["values"]:
                before[shot["id"]] = shot["values"]
                proposed.append(
                    {"shot_id": shot["id"], "revision": shot["revision"], "values": values}
                )
        if not proposed:
            raise Conflict("没有镜头发生变化")
        document["references"] = references
        document["proposal"] = {
            "id": str(operation.id),
            "edits": proposed,
            "before": before,
            "targets": raw["targets"],
        }
        save_plan(row, document)
    task_event(session, conversation, task, "director.plan.changed")
    return {
        "saved": True,
        "requires_review": proposal.edits is not None,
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
