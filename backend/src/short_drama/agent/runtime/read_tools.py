from sqlalchemy import select

from short_drama.agent.context.attachments import attachment_keys, readable_attachments
from short_drama.agent.context.canvas_scope import canvas_result_keys
from short_drama.agent.context.delegation import scope_snapshot_locked
from short_drama.agent.context.standard_scope import standard_result_keys, task_execution_target
from short_drama.agent.context.subjects import (
    eligible_snapshot,
    snapshot_subjects,
    subject_memory_keys,
)
from short_drama.agent.core.fence import owns_execution as owns_execution
from short_drama.agent.memory.context import history_projection_locked
from short_drama.agent.memory.sources import restricted_messages
from short_drama.agent.tools.contracts import MEMORY_READ_LIMIT as MEMORY_READ_LIMIT
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import AIModelConfig, Project, ProjectCanvas
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.schemas.assistant.operations.tool_inputs import DescribeTarget as DescribeTarget
from short_drama.schemas.assistant.operations.tool_inputs import MemoryCatalog as MemoryCatalog
from short_drama.schemas.assistant.operations.tool_inputs import ReadHistory as ReadHistory
from short_drama.schemas.assistant.operations.tool_inputs import ReadMemory as ReadMemory
from short_drama.schemas.assistant.operations.tool_inputs import ReadReceipt as ReadReceipt
from short_drama.schemas.assistant.operations.tool_inputs import (
    ReadSelectedSubjects as ReadSelectedSubjects,
)
from short_drama.schemas.assistant.operations.tool_inputs import SearchMemory as SearchMemory
from short_drama.service.assistant.context.subject import read_selected_snapshot, selection_metadata
from short_drama.service.assistant.operations.canvas import CANVAS_NODE_SPECS


def _describe(session, conversation, task, operation, values):
    frozen_target = task_execution_target(task.execution_target)
    if frozen_target is None:
        return {"target": None, "write_authorized": False}
    target = frozen_target.model_dump(mode="json", exclude_none=True)
    project = session.scalar(
        select(Project).where(
            Project.id == int(target["project_id"]),
            Project.owner_user_id == conversation.owner_user_id,
            Project.archived_at.is_(None),
            Project.workspace_mode == target["mode"],
        )
    )
    if project is None:
        raise NotFound("目标作品不存在或无权访问")
    result = {
        "target": target,
        "name": project.name,
    }
    if target["mode"] == "standard":
        models = session.scalars(
            select(AIModelConfig)
            .where(
                AIModelConfig.owner_user_id == conversation.owner_user_id,
                AIModelConfig.service_type == "image",
                AIModelConfig.enabled == 1,
                AIModelConfig.is_deleted == 0,
            )
            .order_by(AIModelConfig.id)
            .offset(values.model_offset)
            .limit(values.model_limit + 1)
        ).all()
        result["image_models"] = [
            {
                "id": str(model.id),
                "name": model.name,
                "model_key": model.model_key,
                "row_version": str(model.row_version),
            }
            for model in models[: values.model_limit]
        ]
        result["next_model_offset"] = (
            values.model_offset + values.model_limit if len(models) > values.model_limit else None
        )
        video_models = session.scalars(
            select(AIModelConfig)
            .where(
                AIModelConfig.owner_user_id == conversation.owner_user_id,
                AIModelConfig.service_type == "video",
                AIModelConfig.enabled == 1,
                AIModelConfig.is_deleted == 0,
            )
            .order_by(AIModelConfig.id)
            .offset(values.model_offset)
            .limit(values.model_limit + 1)
        ).all()
        result["video_models"] = [
            {
                "id": str(model.id),
                "name": model.name,
                "model_key": model.model_key,
                "row_version": str(model.row_version),
            }
            for model in video_models[: values.model_limit]
        ]
        result["next_video_model_offset"] = (
            values.model_offset + values.model_limit
            if len(video_models) > values.model_limit
            else None
        )
        audio_models = session.scalars(
            select(AIModelConfig)
            .where(
                AIModelConfig.owner_user_id == conversation.owner_user_id,
                AIModelConfig.service_type == "audio",
                AIModelConfig.enabled == 1,
                AIModelConfig.is_deleted == 0,
            )
            .order_by(AIModelConfig.id)
            .offset(values.model_offset)
            .limit(values.model_limit + 1)
        ).all()
        result["audio_models"] = [
            {
                "id": str(model.id),
                "name": model.name,
                "model_key": model.model_key,
                "row_version": str(model.row_version),
            }
            for model in audio_models[: values.model_limit]
        ]
        result["next_audio_model_offset"] = (
            values.model_offset + values.model_limit
            if len(audio_models) > values.model_limit
            else None
        )
    if target.get("canvas_id"):
        canvas = session.scalar(
            select(ProjectCanvas).where(
                ProjectCanvas.project_id == project.id,
                ProjectCanvas.source_key == target["canvas_id"],
                ProjectCanvas.archived_at.is_(None),
            )
        )
        if canvas is None:
            raise NotFound("目标画布不存在或无权访问")
        result["canvas_revision"] = str(canvas.row_version)
        result["node_specs"] = {"version": 1, "types": CANVAS_NODE_SPECS}
        models = session.scalars(
            select(AIModelConfig)
            .where(
                AIModelConfig.owner_user_id == conversation.owner_user_id,
                AIModelConfig.service_type.in_({"text", "image", "video", "audio"}),
                AIModelConfig.enabled == 1,
                AIModelConfig.is_deleted == 0,
            )
            .order_by(AIModelConfig.id)
            .offset(values.model_offset)
            .limit(values.model_limit + 1)
        ).all()
        result["models"] = []
        for model in models[: values.model_limit]:
            profile = model.runtime_profile or {}
            specs = profile.get("logical_capability_profiles") or [
                profile.get("logical_capability_spec")
            ]
            capability = (profile.get("capability_config") or {}).get(model.service_type)
            references = capability.get("references") if isinstance(capability, dict) else None
            result["models"].append(
                {
                    "id": str(model.id),
                    "name": model.name,
                    "type": model.service_type,
                    "model_key": model.model_key,
                    "row_version": str(model.row_version),
                    "references": {
                        field: value
                        for field, value in (references or {}).items()
                        if field in {"maxImages", "maxVideos", "maxAudios"}
                        and type(value) is int
                        and 0 <= value <= 100
                    }
                    if isinstance(references, dict)
                    else {},
                    "input_profiles": [
                        {
                            "capability": spec.get("capability"),
                            "inputs": {
                                kind: {
                                    field: bounds[field]
                                    for field in ("min", "max")
                                    if type(bounds.get(field)) is int and 0 <= bounds[field] <= 100
                                }
                                for kind, bounds in (
                                    spec["inputs"] if isinstance(spec.get("inputs"), dict) else {}
                                ).items()
                                if kind in {"text", "image", "video", "audio"}
                                and isinstance(bounds, dict)
                            },
                        }
                        for spec in specs[:32]
                        if isinstance(spec, dict)
                    ],
                    "profiles_truncated": len(specs) > 32,
                }
            )
        result["next_model_offset"] = (
            values.model_offset + values.model_limit if len(models) > values.model_limit else None
        )
    from short_drama.agent.context.tool_scope import describe_scope
    from short_drama.agent.tools.results import result_sources_locked

    result.update(describe_scope(session, conversation, task, operation))
    result["result_sources"] = result_sources_locked(
        session,
        task,
        before_id=values.result_before_id,
        limit=values.result_limit,
        operation=operation,
    )
    call = session.get(AgentToolCall, operation.tool_call_id)
    result["available_tools"] = (
        (call.result or {}).get("source_context", {}).get("permitted_tool_names", [])
    )
    writer = (
        "workbench__apply_standard_patch"
        if target["mode"] == "standard"
        else "workbench__apply_canvas_patch"
    )
    result["write_authorized"] = writer in result["available_tools"]
    return result


def _read_selected(session, conversation, task, values):
    restricted, _ = restricted_messages(session, conversation.id)
    source = eligible_snapshot(scope_snapshot_locked(session, task), restricted)
    if source is None:
        raise WorkflowError("selection_required", "本任务尚未选入参考主体", 409)
    return read_selected_snapshot(session, conversation.owner_user_id, source, values)


def _read_history(session, conversation, task, values, budget):
    end = min(values.to_seq or conversation.next_message_seq - 1, conversation.next_message_seq - 1)
    if end < values.from_seq:
        return {"items": [], "next": None}
    metadata = selection_metadata(session, conversation.owner_user_id, task.context_snapshot)
    available = {item["subject_key"] for item in metadata if item["availability"] != "unavailable"}
    keys = subject_memory_keys(
        {
            "schema_version": 2,
            "subjects": [
                subject
                for subject in snapshot_subjects(task.context_snapshot)
                if subject["subject_key"] in available
            ],
        }
    )
    restricted_ids, _ = restricted_messages(session, conversation.id)
    keys.update(
        attachment_keys(
            readable_attachments(session, conversation, task, restricted_ids=restricted_ids)
        )
    )
    keys.update(standard_result_keys(session, conversation.owner_user_id, task))
    keys.update(canvas_result_keys(session, conversation.owner_user_id, task))
    page = history_projection_locked(
        session,
        conversation,
        task,
        values.from_seq,
        end,
        limit=values.limit,
        allowed_subject_keys=keys,
    )
    result = {
        "items": [],
        "next": {"from_seq": page["next_seq"], "character_offset": 0} if page["next_seq"] else None,
    }
    sources = set()
    for item in page["items"]:
        sources.update(key for key in item.pop("subject_keys") if key.startswith("attachment:"))
        offset = values.character_offset if item["seq"] == values.from_seq else 0
        content = item["content"][offset : offset + budget]
        result["items"].append(
            {
                **item,
                "content": content,
                "range": {"offset": offset, "length": len(content), "total": len(item["content"])},
            }
        )
        budget -= len(content)
        if offset + len(content) < len(item["content"]):
            result["next"] = {"from_seq": item["seq"], "character_offset": offset + len(content)}
            break
    if sources:
        result["attachment_source_keys"] = sorted(sources)
    return result
