"""Reuse the native storyboard, canvas versions, and generation admission/selection."""

from copy import deepcopy
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy import select

from short_drama.agent.task.director import invalidate_steps, plan_row, references_for, save_plan
from short_drama.ai import GenerationError, select_adapter
from short_drama.ai.adapters.video.input_capabilities import video_input_capabilities
from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
from short_drama.dao.canvas.document.canvas import CanvasDAO
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO
from short_drama.dao.creation.storyboard.management.storyboard import advance_shot_version
from short_drama.domain import (
    AgentDirectorPlan,
    AIGenerationRecord,
    AIModelConfig,
    AsyncTask,
    MediaFile,
    Project,
    ProjectCanvas,
    ShotImage,
    ShotVideo,
)
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.tasks.task import AgentTask
from short_drama.domain.canvas.document.canvas import CanvasNode
from short_drama.domain.media.image_groups.groups import ImageGroupItem
from short_drama.schemas.assistant.operations.media import (
    AssistantCanvasMediaRequest,
    AssistantShotVideoRequest,
)
from short_drama.schemas.assistant.tasks.director import DirectorGenerationStep
from short_drama.schemas.canvas.document.canvas import CanvasDocument
from short_drama.schemas.generations.admission.generation import DirectorShotImageCreate
from short_drama.service.ai_config.management.assistant_models import model_snapshot
from short_drama.service.assistant.operations.authorization import (
    require_assistant_capability_locked,
)
from short_drama.service.assistant.operations.canvas import (
    CANVAS_NODE_SPECS,
    AssistantCanvasService,
)
from short_drama.service.assistant.operations.canvas_media import (
    _canvas,
    _node_state,
    canvas_media_actor,
    prepare_canvas_media_locked,
)
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocation,
    BusinessInvocationService,
    InvocationScope,
)
from short_drama.service.assistant.operations.media import admit_prepared_media_locked
from short_drama.service.assistant.operations.shot_video import prepare_shot_video_locked
from short_drama.service.assistant.tasks.base import TaskServiceBase
from short_drama.service.base import utcnow
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.canvas.generation.tasks.task import CanvasTaskService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.videos.video import ShotVideoService
from short_drama.service.generations.admission.context import GenerationContextService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.tasks.runtime.state import TERMINAL
from short_drama.utils.canvas_document import resource_identifier

SUBMIT_TOOL = "workbench__submit_generation_batch"


def _native_shot(session, target, shot, *, settings=None):
    return ShotVideoService(session, settings).scoped_target(
        target["project_id"],
        target["workspace_id"],
        target["episode_id"],
        shot["target_id"],
        writable=True,
    )[1]


def video_support(model, mode):
    options = {"first_frame": False, "reference_images": False}
    if model.service_type != "video":
        return options
    snapshot = model_snapshot(model)
    try:
        adapter = select_adapter(snapshot)
    except GenerationError:
        return options
    capabilities = video_input_capabilities(snapshot, adapter)
    options["first_frame"] = capabilities.get("first_frame", False)
    options["reference_images"] = capabilities.get("reference_images", False)
    if mode == "standard" and adapter not in {"ark_video.v1", "modelhub_video.v1"}:
        options["reference_images"] = False
    return options


def workspace_references(session, target):
    project_id = int(target["project_id"])
    if target["mode"] == "standard":
        rows, _ = AssetLibraryDAO(session).links(project_id, target["workspace_id"], limit=None)
        return {
            str(media.id): {
                "id": str(media.id),
                "name": asset.name,
                "asset_id": str(asset.id),
                "node_id": None,
            }
            for asset, _, media in rows
            if media and media.format_code.startswith("image/") and media.project_id == project_id
        }
    dao = CanvasDAO(session)
    canvas = dao.source_canvas(target["canvas_id"])
    if canvas is None or canvas.project_id != project_id:
        return {}
    references = {}
    for node in dao.children(CanvasNode, canvas.id, active=True):
        if node.kind != "image":
            continue
        media_id = resource_identifier(node.content_json.get("metadata", {}).get("storageKey"))
        if media_id is not None:
            references[str(media_id)] = {
                "id": str(media_id),
                "name": node.content_json.get("title") or "画布图片",
                "asset_id": None,
                "node_id": node.node_key,
            }
    return references


def _references(session, task, references):
    target = task.execution_target
    project_id = int(target["project_id"])
    for ref in references:
        media = session.get(MediaFile, int(ref["id"]), with_for_update=True)
        if (
            media is None
            or media.project_id != project_id
            or not media.format_code.startswith("image/")
            or not media.storage_locator.startswith("minio://")
        ):
            raise Conflict("参考图片已不可用，请重新选择")
        if ref["asset_id"]:
            asset = AssetLibraryDAO(session).link(
                project_id, target["workspace_id"], int(ref["asset_id"]), for_update=True
            )
            if asset is None or asset.media_id != media.id:
                raise Conflict("参考素材已变化，请重新选择")
        if ref["node_id"]:
            dao = CanvasDAO(session)
            canvas = dao.source_canvas(target["canvas_id"], lock=True)
            node = dao.active_node(canvas.id, ref["node_id"], lock=True) if canvas else None
            if (
                node is None
                or resource_identifier(node.content_json.get("metadata", {}).get("storageKey"))
                != media.id
            ):
                raise Conflict("参考节点已变化，请重新选择")
    return references


def target_versions(session, task, owner, shots, *, skip_missing=False):
    target = task.execution_target
    versions = dict.fromkeys(shot["id"] for shot in shots)
    bound = [shot for shot in shots if shot.get("target_id")]
    if not bound:
        return versions
    if target["mode"] == "standard":
        for shot in bound:
            try:
                row = _native_shot(session, target, shot)
            except NotFound:
                if not skip_missing:
                    raise
                continue
            versions[shot["id"]] = {"id": str(row.id), "row_version": str(row.row_version)}
    else:
        canvas, native, _ = _canvas_context(session, owner, target)
        nodes = AssistantCanvasService(session)._versions(native, canvas)
        for shot in bound:
            key = shot["target_id"]
            if key not in nodes:
                if skip_missing:
                    continue
                raise Conflict(f"「{shot['values']['title']}」的原镜头节点已删除")
            versions[shot["id"]] = {"id": key, **nodes[key]}
    return versions


def apply_bound_edits(session, task, owner, updates, expected, document):
    actual = target_versions(session, task, owner, [shot for shot, _ in updates])
    for shot, _ in updates:
        if actual[shot["id"]] != expected[shot["id"]]:
            raise Conflict(f"「{shot['values']['title']}」已在工作台中修改，请重新选择后发送")
    target = task.execution_target
    updates = [(shot, values) for shot, values in updates if shot.get("target_id")]
    if not updates:
        return
    if target["mode"] == "standard":
        service = ProjectStoryboardService(session)
        for shot, values in updates:
            row = _native_shot(session, target, shot)
            old = shot["values"]
            fields = _storyboard_fields(values)
            patch = {
                field: fields[field]
                for key, field in (
                    ("title", "title"),
                    ("action", "script"),
                    ("shot_size", "shot_size"),
                    ("duration_seconds", "duration_ms"),
                )
                if old[key] != values[key]
            }
            if old["camera"] != values["camera"]:
                details = dict(row.details or {})
                if values["camera"]:
                    details["camera_movement"] = values["camera"]
                else:
                    details.pop("camera_movement", None)
                patch["details"] = details
            service.apply_patch_locked(
                row, patch, row_version=int(expected[shot["id"]]["row_version"])
            )
            if old["reference_ids"] != values["reference_ids"]:
                catalog = references_for(task, document)
                previous = {
                    int(catalog[i]["asset_id"])
                    for i in old["reference_ids"]
                    if i in catalog and catalog[i]["asset_id"]
                }
                assets = _asset_ids(
                    _references(session, task, [catalog[i] for i in values["reference_ids"]])
                )
                retained = [
                    item.id for item in service.dao.assets(row.id) if item.id not in previous
                ]
                _save_assets(service, row, list(dict.fromkeys(retained + assets)))
    else:
        canvas, native, original = _canvas_context(session, owner, target)
        document = deepcopy(original)
        nodes = {node["id"]: node for node in document["nodes"]}
        for shot, values in updates:
            node = nodes[shot["target_id"]]
            old = shot["values"]
            if old["title"] != values["title"]:
                node["title"] = values["title"]
            if any(old[key] != values[key] for key in ("action", "camera", "duration_seconds")):
                if node["metadata"]["content"] != _anchor_text(old):
                    raise Conflict(f"「{old['title']}」的节点内容已单独修改，不能覆盖")
                node["metadata"]["content"] = _anchor_text(values)
        if original != document:
            _apply_canvas(session, native, canvas, original, document)


def _storyboard_fields(values):
    return {
        "title": values["title"],
        "script": values["action"],
        "shot_size": values["shot_size"],
        "duration_ms": values["duration_seconds"] * 1000,
        "details": {"camera_movement": values["camera"]} if values["camera"] else {},
    }


def _anchor_text(values):
    return "\n".join(
        filter(None, (values["action"], values["camera"], f"{values['duration_seconds']} 秒"))
    )


def _asset_ids(references):
    return list(dict.fromkeys(int(ref["asset_id"]) for ref in references if ref["asset_id"]))


def _save_assets(service, row, assets):
    service.dao.require_workspace_assets(row.workspace_id, assets)
    if [item.id for item in service.dao.assets(row.id)] != assets:
        advance_shot_version(row)
        service.dao.replace_assets(row, assets, utcnow())


def build(session, task, owner, shot, document):
    if shot.get("target_id"):
        return
    target, values = task.execution_target, shot["values"]
    catalog = references_for(task, document)
    if not set(values["reference_ids"]).issubset(catalog):
        raise Conflict("参考素材已移除，请重新选择")
    references = _references(session, task, [catalog[i] for i in values["reference_ids"]])
    if target["mode"] == "standard":
        service = ProjectStoryboardService(session)
        project = session.get(Project, int(target["project_id"]))
        (row,) = service.create_generated_locked(
            project, target["workspace_id"], target["episode_id"], [_storyboard_fields(values)]
        )
        shot["target_id"] = str(row.id)
        _save_assets(service, row, _asset_ids(references))
    else:
        canvas, native, original = _canvas_context(session, owner, target)
        document = deepcopy(original)
        key = f"director-shot-{shot['id']}"
        nodes = document["nodes"]
        bottom = max((node["position"]["y"] + node["height"] for node in nodes), default=-64)
        anchor = _node(key, "text", values["title"], 0, bottom + 64)
        anchor["metadata"]["content"] = _anchor_text(values)
        nodes.append(anchor)
        _apply_canvas(session, native, canvas, original, document)
        shot["target_id"] = key
    session.flush()


def _node(key, kind, title, x, y):
    spec = CANVAS_NODE_SPECS[kind]
    return {
        "id": key,
        "type": kind,
        "title": title,
        "position": {"x": x, "y": y},
        "width": spec["width"],
        "height": spec["height"],
        "metadata": {"content": "", "status": "idle"},
    }


def _canvas_context(session, owner, target):
    canvas, native = _canvas(session, owner, target), CanvasService(session)
    return canvas, native, native._document(canvas, private=True, lock=True)


def _apply_canvas(session, native, canvas, original, document):
    AssistantCanvasService(session)._check_version_ceiling(native, canvas, original, document)
    native._apply_document(canvas, CanvasDocument.model_validate(document))


def _candidate(session, owner, target, shot, kind, prompt, references, first_frame, version):
    canvas, native, original = _canvas_context(session, owner, target)
    document = deepcopy(original)
    nodes = {node["id"]: node for node in document["nodes"]}
    anchor = nodes.get(shot["target_id"])
    if anchor is None:
        raise NotFound("镜头节点已删除")
    values = shot["values"]
    key = f"director-{kind}-{shot['id']}-{version}"
    root = _version_root(shot, kind)
    x = anchor["position"]["x"] + anchor["width"] + 96
    y = anchor["position"]["y"]
    siblings = [node for node in nodes.values() if node["metadata"].get("versionOfNodeId") == root]
    if siblings:
        x = max(node["position"]["x"] + node["width"] for node in siblings) + 64
    elif kind == "video":
        x += CANVAS_NODE_SPECS["image"]["width"] + 64
    candidate = _node(key, kind, values["title"], x, y)
    candidate["metadata"].update(
        {
            "nodeRole": "generator",
            "generatedFromNodeId": anchor["id"],
            "versionOfNodeId": root,
            "versionLabel": version_label(version),
            "versionPrimary": False,
            "prompt": prompt,
            **({"seconds": str(values["duration_seconds"])} if kind == "video" else {}),
        }
    )
    document["nodes"].append(candidate)
    sources = [anchor["id"]]
    for ref in references:
        source = nodes.get(ref["node_id"])
        if (
            source is None
            or source["type"] != "image"
            or not any(
                resource_identifier(source["metadata"].get(field)) == int(ref["id"])
                for field in ("storageKey", "content")
            )
        ):
            raise Conflict("画布参考图片已变化，请重新选择")
        sources.append(source["id"])
        if ref["id"] == first_frame:
            candidate["metadata"]["videoStartFrameNodeId"] = source["id"]
    for index, source in enumerate(dict.fromkeys(sources)):
        document["connections"].append(
            {"id": f"{key}-ref-{index}", "fromNodeId": source, "toNodeId": key}
        )
    _apply_canvas(session, native, canvas, original, document)
    state = _node_state(session, native, canvas, key, document)
    return key, {field: state[field] for field in ("row_version", "private_revision")}


def _version_root(shot, kind):
    return f"director-{kind}-{shot['id']}-1"


def version_label(index):
    label = ""
    while index:
        index, letter = divmod(index - 1, 26)
        label = chr(65 + letter) + label
    return label


def _prepare(session, task, owner, shot, ticket, model, settings):
    target, values = task.execution_target, shot["values"]
    kind, prompt, first_frame = ticket["step"]["kind"], ticket["prompt"], ticket["first_frame"]
    references = _references(session, task, ticket["references"])
    media_ids = [item["id"] for item in references]
    version = 1 + sum(item["kind"] == kind for item in shot["results"])
    if target["mode"] == "infinite_canvas":
        key, state = _candidate(
            session, owner, target, shot, kind, prompt, references, first_frame, version
        )
        request = AssistantCanvasMediaRequest(
            target_kind="node",
            target_id=key,
            **state,
            media_kind=kind,
            model_config_id=model.id,
            model_version=model.row_version,
            prompt=prompt,
            reference_media_ids=media_ids,
        )
        payload, provenance = prepare_canvas_media_locked(session, owner, target, request, state)
        metadata = payload["input"]["metadata"]
        metadata["source_node_id"] = shot["target_id"]
        if kind == "video" and first_frame:
            metadata["videoStartFrameNodeId"] = first_frame
        elif kind == "video" and media_ids:
            payload["operation"] = "reference_to_video"
        return "node", payload, provenance, key, version
    native = _native_shot(session, target, shot, settings=settings)
    if kind == "video":
        request = AssistantShotVideoRequest(
            target_kind="shot_video",
            target_id=native.id,
            media_kind="video",
            row_version=native.row_version,
            model_config_id=model.id,
            model_version=model.row_version,
            prompt=prompt,
            reference_media_ids=[] if first_frame else media_ids,
        )
        payload, provenance = prepare_shot_video_locked(
            session,
            owner,
            target["project_id"],
            request,
            native.row_version,
            settings=settings,
        )
        payload["parameters"]["duration_ms"] = values["duration_seconds"] * 1000
        if first_frame:
            provenance["provider_input"]["first_frame_media_id"] = first_frame
        return "shot_video", payload, provenance, str(native.id), version
    source = {
        "scene": "shot_image",
        "project_id": target["project_id"],
        "workspace_id": target["workspace_id"],
        "episode_id": target["episode_id"],
        "shot_id": str(native.id),
        "row_version": str(native.row_version),
        "layout": "single",
        "context_mode": "saved",
        "context_hash": GenerationContextService(session).locked_shot_context(native.id)[4],
    }
    payload = DirectorShotImageCreate.model_validate(
        {
            "project_id": target["project_id"],
            "config_id": str(model.id),
            "source": source,
            "input": {"prompt": prompt, "reference_media_ids": media_ids},
            "parameters": {"count": 1},
        }
    )
    provenance = {"kind": "shot", "id": str(native.id), **source}
    return "shot", payload, provenance, str(native.id), version


def _admit(session, task, owner, shot, ticket, document, settings):
    values = DirectorGenerationStep.model_validate(ticket["step"])
    model = session.get(
        AIModelConfig, values.model_id, with_for_update=True, populate_existing=True
    )
    if (
        model is None
        or model.owner_user_id != owner
        or model.service_type != values.kind
        or not model.enabled
        or model.is_deleted
        or model.row_version != values.model_revision
    ):
        raise Conflict("模型已变化，请重新确认此镜")
    target = task.execution_target
    actor = session.info["actor"]
    identity = BusinessInvocation(
        actor,
        "assistant",
        f"director:{task.id}:{ticket['id']}:{shot['id']}:{values.kind}",
        InvocationScope(
            frozenset({int(target["project_id"])}),
            frozenset({SUBMIT_TOOL}),
            "selected",
            {},
            execution_target=target,
        ),
    )

    # Same receipt and native admission commit atomically with the plan's original task ID.
    def submit(session, identity, values, receipt_id, settings):
        build(session, task, owner, shot, document)
        target_kind, payload, origin, destination, version = _prepare(
            session, task, owner, shot, ticket, model, settings
        )
        from short_drama.service.assistant.operations.media_reference import (
            business_image_references,
        )

        origin["candidate_only"] = True
        origin["reference_results"] = list(
            business_image_references(
                session,
                owner,
                target["project_id"],
                {int(ref["id"]) for ref in ticket["references"]},
                lock=True,
                check_available=False,
            ).values()
        )
        identifier = str(
            admit_prepared_media_locked(
                session,
                target_kind,
                values.kind,
                payload,
                origin,
                receipt_id,
                1,
                settings,
            )
        )
        return {
            "generation_id": identifier,
            "destination_id": destination,
            "version": version,
            "result_refs": [
                {"kind": "generation", "id": identifier, "project_id": target["project_id"]}
            ],
        }

    receipt = BusinessInvocationService(session, settings).execute_locked(
        identity,
        SUBMIT_TOOL,
        values,
        submit,
        mutating=True,
    )
    shot["results"].append(
        {
            "generation_id": receipt["generation_id"],
            "destination_id": receipt["destination_id"],
            "version": receipt["version"],
            "kind": values.kind,
            "revision": str(values.revision),
            "approval_id": ticket["id"],
            "model_id": str(values.model_id),
            "model_revision": str(values.model_revision),
        }
    )


def dispatch_director_one(factory, settings):
    with factory.begin() as session:
        pending = session.execute(
            select(
                AgentDirectorPlan.task_id,
                AgentConversation.owner_user_id,
            )
            .join(AgentTask, AgentTask.id == AgentDirectorPlan.task_id)
            .join(AgentConversation, AgentConversation.id == AgentTask.conversation_id)
            .where(AgentDirectorPlan.queued_at <= utcnow(), AgentConversation.status == "active")
            .order_by(AgentDirectorPlan.queued_at, AgentDirectorPlan.task_id)
            .limit(1)
        ).first()
        if pending is None:
            return False
        identifier, owner = pending
        try:
            with canvas_media_actor(session, owner):
                conversation, task = TaskServiceBase(session, settings)._task(identifier)
                return _dispatch_locked(session, settings, conversation, task)
        except (NotFound, WorkflowError) as error:
            row = session.get(
                AgentDirectorPlan, identifier, with_for_update=True, populate_existing=True
            )
            if row is None or row.queued_at is None:
                return False
            document = deepcopy(row.document)
            for shot in document["shots"]:
                invalidate_steps(shot, {"image", "video"}, error.message)
            save_plan(row, document)
            return True


def _dependency(session, task, by_id, ticket):
    upstream = by_id[ticket["step"]["after_image_shot_id"]]
    approved = ticket["id"]
    waiting = upstream.get("tickets", {}).get("image")
    if waiting and waiting["id"] == approved:
        return None, None
    take = next(
        (
            item
            for item in upstream["results"]
            if item["kind"] == "image" and item["approval_id"] == approved
        ),
        None,
    )
    if take is None:
        return None, "前置图片未受理，请重新确认"
    tasks, outputs, unknown = generation_states(session, [upstream])
    generation_id = take["generation_id"]
    status = result_status(tasks.get(generation_id), unknown)
    if status == "failed":
        return None, "前置图片生成失败，请重新确认"
    if status != "succeeded":
        return None, None
    output = next(
        (item for item in outputs.get(int(generation_id), []) if item["kind"] == "image"), None
    )
    if output is None:
        return None, "前置图片没有可用结果，请重新确认"
    return {
        "id": output["media_id"],
        "name": upstream["values"]["title"],
        "asset_id": None,
        "node_id": take["destination_id"]
        if task.execution_target["mode"] == "infinite_canvas"
        else None,
    }, None


def _dispatch_locked(session, settings, conversation, task):
    from short_drama.agent.task.events import task_event

    row = plan_row(session, task, lock=True)
    if row is None or row.queued_at is None or row.queued_at > utcnow():
        return False
    document = deepcopy(row.document)
    by_id = {shot["id"]: shot for shot in document["shots"]}
    for shot in by_id.values():
        for kind, ticket in shot.get("tickets", {}).items():
            first = error = None
            if ticket["step"]["after_image_shot_id"]:
                first, error = _dependency(session, task, by_id, ticket)
                if not first and not error:
                    continue
            shot["tickets"].pop(kind)
            if first:
                ticket["first_frame"] = first["id"]
                ticket["references"].append(first)
            if not error:
                error = _try_admit(session, settings, conversation, task, document, shot, ticket)
            if error:
                shot.setdefault("errors", {})[kind] = error
            save_plan(row, document)
            task_event(session, conversation, task, "director.plan.changed")
            return True
    save_plan(row, document, next_check=utcnow() + timedelta(seconds=3))
    return False


def _try_admit(session, settings, conversation, task, document, shot, ticket):
    backup = deepcopy(shot)
    owner = conversation.owner_user_id
    try:
        with session.begin_nested():
            require_assistant_capability_locked(session, owner, "media_generate")
            _admit(session, task, owner, shot, ticket, document, settings)
    except (BusinessError, ValidationError) as error:
        shot.clear()
        shot.update(backup)
        return error.message if isinstance(error, BusinessError) else "模型不支持本镜的生成参数"
    return None


def generation_states(session, shots):
    ids = [int(item["generation_id"]) for shot in shots for item in shot["results"]]
    if not ids:
        return {}, {}, set()
    tasks = {
        str(row.id): row for row in session.scalars(select(AsyncTask).where(AsyncTask.id.in_(ids)))
    }
    outputs = BusinessInvocationDAO(session).generation_outputs(ids)
    unknown = set(
        session.scalars(
            select(AIGenerationRecord.task_id).where(
                AIGenerationRecord.task_id.in_(ids), AIGenerationRecord.status == "unknown"
            )
        )
    )
    return tasks, outputs, unknown


def result_status(task, unknown):
    if task is None or task.id in unknown:
        return "unknown"
    if task.status == "succeeded":
        return "succeeded"
    return "failed" if task.status in TERMINAL else "generating"


def current_results(session, task, shots):
    if task.execution_target["mode"] == "infinite_canvas":
        canvas = session.scalar(
            select(ProjectCanvas.id).where(
                ProjectCanvas.project_id == int(task.execution_target["project_id"]),
                ProjectCanvas.source_key == task.execution_target["canvas_id"],
                ProjectCanvas.archived_at.is_(None),
            )
        )
        roots = {
            _version_root(shot, kind): shot["target_id"]
            for shot in shots
            if shot.get("target_id")
            for kind in ("image", "video")
        }
        if not roots:
            return {}
        return {
            (roots[metadata["versionOfNodeId"]], row.kind): (
                row.node_key,
                resource_identifier(metadata.get("storageKey")),
            )
            for row in session.scalars(
                select(CanvasNode).where(
                    CanvasNode.canvas_id == canvas,
                    CanvasNode.archived_at.is_(None),
                    CanvasNode.content_json["metadata"]["versionOfNodeId"].as_string().in_(roots),
                )
            )
            if (metadata := row.content_json.get("metadata", {})).get("versionPrimary")
        }
    identifiers = [int(shot["target_id"]) for shot in shots if shot.get("target_id")]
    return (
        {
            (str(row.shot_id), kind): (None, row.media_id)
            for model, kind in ((ShotImage, "image"), (ShotVideo, "video"))
            for row in session.scalars(
                select(model).where(
                    model.shot_id.in_(identifiers),
                    *((model.active_slot == 1,) if kind == "video" else ()),
                )
            )
        }
        if identifiers
        else {}
    )


def adopt(session, task, owner, shot, result, settings):
    identifier = int(result["generation_id"])
    tasks, outputs, unknown = generation_states(session, [shot])
    if result_status(tasks.get(str(identifier)), unknown) != "succeeded" or not outputs.get(
        identifier
    ):
        raise Conflict("生成结果尚未保存")
    media_id = int(outputs[identifier][0]["media_id"])
    target, kind = task.execution_target, result["kind"]
    if target["mode"] == "standard":
        row = _native_shot(session, target, shot, settings=settings)
        if kind == "video":
            videos = ShotVideoService(session, settings)
            history = videos.dao.for_shot(row.id, media_id=media_id)
            if history is None:
                raise NotFound("此视频不在当前分镜历史中")
            videos.select_current_locked(row, history.id, row_version=row.row_version)
        else:
            groups = BusinessInvocationDAO(session).generated_image_groups(
                owner, int(target["project_id"]), {identifier}
            )
            group = next((group for group in groups if group.shot_id == row.id), None)
            item = (
                session.scalar(
                    select(ImageGroupItem).where(
                        ImageGroupItem.group_id == group.id, ImageGroupItem.media_id == media_id
                    )
                )
                if group
                else None
            )
            if item is None:
                raise NotFound("此图片不在当前分镜历史中")
            ImageGroupService(session, settings).primary_locked(
                group.id,
                {
                    "item_id": str(item.id),
                    "expected_primary_version": str(group.primary_version),
                    "expected_item_version": str(item.item_version),
                    "expected_target_version": str(row.row_version),
                },
            )
        return
    canvas, native, original = _canvas_context(session, owner, target)
    document = deepcopy(original)
    service = CanvasTaskService(session)
    key = result["destination_id"]
    binding = service.tasks.binding(identifier)
    if binding is None or binding.node_key != key:
        raise NotFound("该结果未绑定到此镜的候选节点")
    node = next((node for node in document["nodes"] if node["id"] == key), None)
    if node is None or resource_identifier(node["metadata"].get("storageKey")) != media_id:
        raise Conflict("候选节点尚未收片或已被改动")
    root = node["metadata"]["versionOfNodeId"]
    for candidate in document["nodes"]:
        if candidate["metadata"].get("versionOfNodeId") == root:
            candidate["metadata"]["versionPrimary"] = candidate["id"] == key
    _apply_canvas(session, native, canvas, original, document)
