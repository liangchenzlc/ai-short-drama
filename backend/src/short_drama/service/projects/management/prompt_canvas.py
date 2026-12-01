from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.canvas.document.canvas import CanvasDocument
from short_drama.schemas.projects.management.prompt import PromptNodeReceipt
from short_drama.service.assistant.operations.canvas import (
    canvas_model_identity,
    check_canvas_inputs,
    layout_new_nodes,
    new_canvas_node,
)
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.canvas.generation.direct_media import direct_media_profile
from short_drama.service.canvas.generation.home_skill import home_skill_instruction


def validate_canvas_inputs(kind, model, materials, skill, prompt):
    if kind == "audio" and materials:
        raise WorkflowError(
            "prompt_reference_modality", "此音频模型不支持参考音频，请移除参考素材", 422
        )
    validate_reference_types(kind, materials)
    if kind in {"image", "video"}:
        check_canvas_inputs(
            {"type": kind},
            [{"id": str(index), "type": value[0]} for index, value in enumerate(materials)],
            direct_media_profile(model),
        )
    if skill:
        if skill.get("required_tools"):
            raise WorkflowError(
                "prompt_skill_requires_agent",
                f"技能「{skill['name']}」需要助手工具，请切换 Agent 模式或移除技能",
                422,
            )
        home_skill_instruction(kind, skill["instructions"], prompt, {})


def validate_reference_types(kind, materials):
    allowed = {"image": {"image"}, "video": {"image", "video", "audio"}, "audio": {"audio"}}[kind]
    for material_kind, name in materials:
        if material_kind not in allowed:
            raise WorkflowError("prompt_reference_modality", f"「{name}」不适用于当前创作类型", 422)


def initialize_media_node(session, canvas, payload, model, media):
    target = new_canvas_node("home-generation", payload.canvas_kind)
    target["metadata"].update(prompt=payload.prompt, model=canvas_model_identity(model))
    if payload.skill:
        target["metadata"]["homeSkill"] = payload.skill.model_dump(mode="json")
    nodes, connections, node_by_media = {}, [], {}
    for source_id, file in media.items():
        key = f"home-input-{file.id}"
        resource = f"resource:{file.id}"
        source = new_canvas_node(key, file.format_code.split("/", 1)[0])
        source["metadata"].update(
            nodeRole="result",
            resultOrigin="library",
            status="success",
            homePrivateInput=True,
            storageKey=resource,
            content=f"/api/v1/canvas-runtime/resources/{file.id}/file",
            mimeType=file.format_code,
            bytes=file.byte_size,
            durationMs=file.duration_ms,
            naturalWidth=file.width,
            naturalHeight=file.height,
        )
        nodes[key] = source
        node_by_media[source_id] = key
        connections.append({"id": key, "fromNodeId": key, "toNodeId": target["id"]})
    nodes[target["id"]] = target
    if media:
        target["metadata"]["homeInputs"] = {
            "references": {
                item.token: node_by_media[item.material_id] for item in payload.media_references
            },
            "attachments": [
                node_by_media[key] for key in [*payload.media_attachment_ids, *payload.upload_ids]
            ],
        }
    layout_new_nodes(nodes, connections, list(nodes))
    document = CanvasDocument.model_validate(
        {
            "id": canvas.source_key,
            "title": canvas.title,
            "workspaceProjectId": str(canvas.project_id),
            "nodes": list(nodes.values()),
            "connections": connections,
        }
    )
    CanvasService(session)._apply_document(canvas, document)
    return PromptNodeReceipt(
        project_id=canvas.project_id, canvas_source_key=canvas.source_key, node_id=target["id"]
    )
