"""Director plan and human approval boundary, independent of a chat run's lifetime."""

from copy import deepcopy

from sqlalchemy import select

from short_drama.agent.task.director import (
    draft_undo,
    edit_drafts,
    edit_shot,
    invalidate_steps,
    plan_row,
    references_for,
    save_plan,
    scene_values,
    selected_shots,
    shot_values,
)
from short_drama.agent.task.events import task_event
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.domain import AIModelConfig, MediaFile
from short_drama.schemas.assistant.tasks.director import (
    DirectorEditSelection,
    DirectorPlanRead,
    DirectorShotEdit,
)
from short_drama.service.assistant.context.attachment import attachment_key
from short_drama.service.assistant.operations.authorization import (
    require_assistant_capability_locked,
)
from short_drama.service.assistant.tasks.base import TaskServiceBase
from short_drama.service.assistant.tasks.director_targets import (
    adopt,
    apply_bound_edits,
    build,
    current_results,
    generation_states,
    result_status,
    target_versions,
    video_support,
    workspace_references,
)
from short_drama.service.assistant.tasks.policy import generation_policy_locked
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.media.files.storage import StorageService
from short_drama.utils.json_digest import digest
from short_drama.utils.snowflake import next_id


def bind_director_start(session, conversation, inputs):
    target = inputs.execution_target
    if conversation.project_id is None or target is None:
        raise WorkflowError("director_target", "请在短剧项目或画布中启动导演执导", 422)
    if target.mode != "standard" or target.episode_id is not None:
        return inputs

    workspace = require_workspace(session, target.project_id, target.workspace_id, writable=True)
    episodes = EpisodeService(session)
    existing = episodes.dao.ordered_for_update(workspace.id)
    if len(existing) > 1:
        raise WorkflowError("director_episode_required", "请选择要执导的分集", 422)
    if existing:
        episode_id = existing[0].id
    else:
        require_assistant_capability_locked(session, conversation.owner_user_id, "workbench_write")
        created = episodes.create_locked(
            workspace,
            {
                "episodes_version": workspace.episodes_version,
                "title": "",
                "outline": "",
                "script": "",
            },
        )
        episode_id = created.episode.id
    return inputs.model_copy(
        update={"execution_target": target.model_copy(update={"episode_id": episode_id})}
    )


def validate_director_message(session, conversation, task, inputs):
    if inputs.director:
        return bind_director_start(session, conversation, inputs), None
    if task is None or not task.effective_state.get("director"):
        if inputs.director_edit:
            raise NotFound("拍摄计划不存在")
        return inputs, None
    if "skills" in inputs.model_fields_set:
        raise WorkflowError("director_method_frozen", "导演方法已固定，请新建任务后切换")
    if task.status not in {"succeeded", "stopped", "paused_error", "paused_budget"}:
        raise WorkflowError("director_run_active", "请等当前导演回复结束再修改")
    row = plan_row(session, task, lock=True)
    if row is None:
        if inputs.director_edit:
            raise NotFound("拍摄计划不存在")
        return inputs, None
    explicit = inputs.director_edit is not None
    if not explicit:
        selection = DirectorEditSelection.model_validate(
            {
                "shots": [
                    {"shot_id": shot["id"], "revision": shot["revision"]}
                    for shot in row.document["shots"]
                ],
            }
        )
        inputs = inputs.model_copy(update={"director_edit": selection})
    proposal = row.document.get("proposal")
    if proposal and not proposal.get("decision"):
        raise WorkflowError("director_review_pending", "请先应用或取消上一次导演建议")
    shots = selected_shots(row.document, inputs.director_edit.shots)
    return inputs, target_versions(
        session, task, conversation.owner_user_id, shots, skip_missing=not explicit
    )


def _models(session, owner, target):
    policy = generation_policy_locked(session, owner, execution_target=target)
    return session.scalars(
        select(AIModelConfig)
        .where(
            AIModelConfig.owner_user_id == owner,
            AIModelConfig.enabled == 1,
            AIModelConfig.is_deleted == 0,
            AIModelConfig.service_type.in_(set(policy.available_media) & {"image", "video"}),
        )
        .order_by(AIModelConfig.name, AIModelConfig.id)
    ).all()


class DirectorOperations(TaskServiceBase):
    def director_plan(self, identifier):
        from short_drama.dao.assistant.tasks.task import AgentTaskDAO

        with self._transaction(read_only=True):
            task = AgentTaskDAO(self.session).task(identifier)
            if task is None or not task.effective_state.get("director"):
                raise NotFound("拍摄计划不存在")
            conversation = self._conversation(task.conversation_id)
            row = plan_row(self.session, task)
            return self._read_director(conversation, task, row) if row else None

    def director_change(self, identifier, action, values, key=None):
        with self._transaction():
            conversation, task = self._task(identifier)
            row = plan_row(self.session, task, lock=True)
            if row is None:
                raise NotFound("拍摄计划不存在")
            document = deepcopy(row.document)
            owner = conversation.owner_user_id
            if action == "edit":
                (shot,) = selected_shots(document, [values])
                catalog = _reference_catalog(self.session, task, document)
                updated = shot_values(values.values, catalog)
                used = updated["reference_ids"] + (
                    [updated["first_frame_id"]] if updated["first_frame_id"] else []
                )
                document["references"].update(
                    {identifier: catalog[identifier] for identifier in used}
                )
                if shot.get("target_id"):
                    require_assistant_capability_locked(self.session, owner, "workbench_write")
                    versions = target_versions(self.session, task, owner, [shot])
                    apply_bound_edits(
                        self.session, task, owner, [(shot, updated)], versions, document
                    )
                    edit_shot(shot, updated)
                else:
                    edit_drafts(document, [(shot, updated)], next_id())
            elif action == "scene":
                _edit_scene(self.session, task, document, values)
            elif action == "proposal" and values.decision == "undo":
                undo = draft_undo(document)
                if not undo or undo["id"] != str(values.proposal_id):
                    raise Conflict("草稿已变化，不能撤销这次修改")
                shots = {shot["id"]: shot for shot in document["shots"]}
                for item in undo["shots"]:
                    edit_shot(shots[item["shot_id"]], item["values"])
                document.pop("draft_undo")
            elif action == "proposal":
                proposal = document.get("proposal")
                if not proposal or proposal["id"] != str(values.proposal_id):
                    raise Conflict("导演建议已变化，请重新核对")
                if proposal.get("decision") == values.decision:
                    return self._read_director(conversation, task, row)
                if proposal.get("decision"):
                    raise Conflict("导演建议已处理")
                if values.decision == "apply":
                    edits = [DirectorShotEdit.model_validate(edit) for edit in proposal["edits"]]
                    affected = selected_shots(document, edits)
                    if any(shot.get("target_id") for shot in affected):
                        require_assistant_capability_locked(self.session, owner, "workbench_write")
                    references = references_for(task, document)
                    updates = [
                        (shot, shot_values(edit.values, references))
                        for shot, edit in zip(affected, edits, strict=True)
                    ]
                    apply_bound_edits(
                        self.session, task, owner, updates, proposal["targets"], document
                    )
                    for shot, updated in updates:
                        edit_shot(shot, updated)
                proposal["decision"] = values.decision
            elif action == "manual":
                if document["mode"] == "automatic":
                    document["mode"] = "manual"
                    for shot in document["shots"]:
                        shot.pop("tickets", None)
            elif action == "build":
                require_assistant_capability_locked(self.session, owner, "workbench_write")
                for shot in selected_shots(document, values.shots):
                    build(self.session, task, owner, shot, document)
            elif action == "approve":
                key = attachment_key(key)
                fingerprint = digest(values.model_dump(mode="json"))
                if key in document["approvals"]:
                    if document["approvals"][key] != fingerprint:
                        raise Conflict("此确认已用于其他申请")
                    return self._read_director(conversation, task, row)
                _approve(self.session, task, owner, document, values)
                document["approvals"][key] = fingerprint
            elif action == "adopt":
                require_assistant_capability_locked(self.session, owner, "workbench_write")
                shot = next(
                    (shot for shot in document["shots"] if shot["id"] == str(values.shot_id)), None
                )
                result = next(
                    (
                        result
                        for result in (shot or {}).get("results", [])
                        if result["generation_id"] == str(values.generation_id)
                    ),
                    None,
                )
                if result is None:
                    raise NotFound("该镜头没有此生成结果")
                adopt(self.session, task, owner, shot, result, self.settings)
            save_plan(row, document)
            task_event(self.session, conversation, task, "director.plan.changed")
            return self._read_director(conversation, task, row)

    def _read_director(self, conversation, task, row):
        document = row.document
        tasks, outputs, unknown = generation_states(self.session, document["shots"])
        references = _reference_catalog(self.session, task, document, (tasks, outputs, unknown))
        current = current_results(self.session, task, document["shots"])
        media_ids = {int(identifier) for identifier in references}
        media_ids.update(media_id for _, media_id in current.values() if media_id is not None)
        media_ids.update(int(item["media_id"]) for items in outputs.values() for item in items)
        files = (
            {
                media.id: media
                for media in self.session.scalars(
                    select(MediaFile).where(
                        MediaFile.id.in_(media_ids),
                        MediaFile.project_id == int(task.execution_target["project_id"]),
                    )
                )
            }
            if media_ids
            else {}
        )
        storage = (
            StorageService(self._storage, self.settings) if self._storage is not None else None
        )

        def preview(identifier):
            media = files.get(identifier)
            return storage.download_url(media.storage_locator) if storage and media else None

        shots = []
        for shot in document["shots"]:
            results = []
            latest = {item["kind"]: item["generation_id"] for item in shot["results"]}
            for item in shot["results"]:
                identifier, kind = item["generation_id"], item["kind"]
                native = tasks.get(identifier)
                status = result_status(native, unknown)
                output = next(iter(outputs.get(int(identifier), [])), None)
                media_id = int(output["media_id"]) if output else None
                results.append(
                    {
                        **{
                            key: item[key]
                            for key in (
                                "generation_id",
                                "kind",
                                "destination_id",
                                "version",
                                "revision",
                            )
                        },
                        "status": status,
                        "media_id": media_id,
                        "preview_url": preview(media_id) if media_id else None,
                        "duration_ms": files[media_id].duration_ms if media_id in files else None,
                        "adopted": current.get((shot["target_id"], kind))
                        == (item["destination_id"], media_id)
                        or current.get((shot["target_id"], kind)) == (None, media_id)
                        and media_id is not None,
                        "can_redo": status in {"succeeded", "failed"}
                        and latest[kind] == identifier
                        and kind not in shot.get("tickets", {}),
                        "error": "受理结果待核实，请查询原任务"
                        if status == "unknown"
                        else "生成失败"
                        if status == "failed"
                        else None,
                    }
                )
            adopted = current.get((shot.get("target_id"), "video"))
            errors = shot.get("errors", {})
            steps = [
                {
                    "kind": kind,
                    "status": "waiting" if ticket["step"]["after_image_shot_id"] else "queued",
                }
                for kind, ticket in shot.get("tickets", {}).items()
            ] + [
                {"kind": kind, "status": "blocked", "message": message}
                for kind, message in errors.items()
            ]
            shots.append(
                {
                    **shot["values"],
                    "id": shot["id"],
                    "revision": shot["revision"],
                    "built": bool(shot.get("target_id")),
                    "target_id": shot.get("target_id"),
                    "pending": bool(shot.get("tickets")),
                    "steps": steps,
                    "error": next(iter(errors.values()), None),
                    "results": results,
                    "adopted_video": {
                        "destination_id": adopted[0] or shot["target_id"],
                        "media_id": adopted[1],
                        "preview_url": preview(adopted[1]),
                        "duration_ms": files[adopted[1]].duration_ms
                        if adopted[1] in files
                        else None,
                    }
                    if adopted and adopted[1] is not None
                    else None,
                }
            )
        proposal = document.get("proposal")
        undo = draft_undo(document)
        return DirectorPlanRead(
            revision=document["revision"],
            mode=document["mode"],
            skill=document["skill"],
            proposal={
                "id": proposal["id"],
                "edits": proposal["edits"],
                "before": proposal["before"],
            }
            if proposal and not proposal.get("decision")
            else None,
            draft_undo={
                "id": undo["id"],
                "shots": [
                    {"shot_id": item["shot_id"], "revision": item["revision"]}
                    for item in undo["shots"]
                ],
            }
            if undo
            else None,
            scene=scene_values(document),
            shots=shots,
            pending=row.queued_at is not None,
            references=[
                {**ref, "preview_url": preview(int(ref["id"]))} for ref in references.values()
            ],
            models=[
                {
                    "id": model.id,
                    "name": model.name,
                    "revision": model.row_version,
                    "kind": model.service_type,
                    **video_support(model, task.execution_target["mode"]),
                }
                for model in _models(
                    self.session, conversation.owner_user_id, task.execution_target
                )
            ],
        )


def _reference_catalog(session, task, document, states=None):
    tasks, outputs, unknown = states or generation_states(session, document["shots"])
    target = task.execution_target
    native = workspace_references(session, target)
    saved = references_for(task, document)
    catalog = {
        identifier: ref
        for identifier, ref in saved.items()
        if not ref["asset_id"] and not ref["node_id"] or identifier in native
    }
    catalog.update(native)
    canvas = target["mode"] == "infinite_canvas"
    for shot in document["shots"]:
        for result in shot["results"]:
            if (
                result["kind"] != "image"
                or result_status(tasks.get(result["generation_id"]), unknown) != "succeeded"
            ):
                continue
            output = next(
                (
                    output
                    for output in outputs.get(int(result["generation_id"]), [])
                    if output["kind"] == "image"
                ),
                None,
            )
            if output is not None and not canvas:
                identifier = output["media_id"]
                catalog.setdefault(
                    identifier,
                    {
                        "id": identifier,
                        "name": f"{shot['values']['title']} · 候选图 {result['version']}",
                        "node_id": None,
                        "asset_id": None,
                    },
                )
    return (
        {
            str(media.id): catalog[str(media.id)]
            for media in session.scalars(
                select(MediaFile).where(
                    MediaFile.id.in_([int(identifier) for identifier in catalog]),
                    MediaFile.project_id == int(target["project_id"]),
                    MediaFile.format_code.startswith("image/"),
                    MediaFile.storage_locator.startswith("minio://"),
                )
            )
        }
        if catalog
        else {}
    )


def _effective_reference_ids(shot, scene):
    values = shot["values"]
    inherited = scene["reference_ids"] if values.get("inherit_scene_references", True) else []
    return list(dict.fromkeys(values["reference_ids"] + inherited))


def _edit_scene(session, task, document, values):
    current = scene_values(document)
    if current["revision"] != str(values.revision):
        raise Conflict("本场参考已变化，请核对后再保存")
    updated = values.model_dump(mode="json")
    updated["reference_ids"] = list(dict.fromkeys(updated["reference_ids"]))
    catalog = _reference_catalog(session, task, document)
    if not set(updated["reference_ids"]).issubset(catalog):
        raise WorkflowError("director_reference_scope", "请选择当前任务中的参考图片", 422)
    if updated == current:
        return
    updated["revision"] = str(values.revision + 1)
    document["scene"] = updated
    document["references"].update(
        {identifier: catalog[identifier] for identifier in updated["reference_ids"]}
    )
    for shot in document["shots"]:
        if current["direction"] != updated["direction"] or _effective_reference_ids(
            shot, current
        ) != _effective_reference_ids(shot, updated):
            invalidate_steps(shot, {"image", "video"}, "本场参考已变化，请重新确认")


def _ticket_input(shot, scene, step, catalog, model, mode):
    values = shot["values"]
    prompt = values[f"{step.kind}_prompt"].strip()
    if not prompt:
        raise WorkflowError(
            "director_prompt_required",
            f"「{values['title']}」尚未填写{('视频' if step.kind == 'video' else '图片')}提示词",
            422,
        )
    if scene["direction"]:
        prompt = f"{prompt}\n本场拍摄约束：{scene['direction']}"
    identifiers = _effective_reference_ids(shot, scene)
    first = values.get("first_frame_id") if step.kind == "video" else None
    if step.kind == "video":
        support = video_support(model, mode)
        if first and step.after_image_shot_id:
            raise Conflict(f"「{values['title']}」已指定首帧，请只选一种首帧来源")
        if first:
            identifiers = [identifier for identifier in identifiers if identifier != first]
        if first or step.after_image_shot_id:
            if not support["first_frame"] or identifiers:
                raise Conflict(f"「{values['title']}」的模型不支持首帧与当前参考组合，请核对输入")
        elif identifiers and not support["reference_images"]:
            raise Conflict(f"「{values['title']}」的模型不支持普通参考，请更换模型或明确选择首帧")
    if len(prompt) > 4000 or len(identifiers) > 9:
        raise WorkflowError(
            "director_input_limits", f"「{values['title']}」的提示词或参考素材超过上限", 422
        )
    required = identifiers + ([first] if first else [])
    if not set(required).issubset(catalog):
        raise Conflict(f"「{values['title']}」的参考素材已变化，请重新选择")
    return {
        "prompt": prompt,
        "references": [catalog[identifier] for identifier in required],
        "first_frame": first,
    }


def _approve(session, task, owner, document, values):
    require_assistant_capability_locked(session, owner, "media_generate")
    if any(shot.get("tickets") for shot in document["shots"]):
        raise Conflict("请等当前批次提交，或停止尚未提交的镜头")
    shots = selected_shots(document, values.steps)
    proposal = document.get("proposal")
    if (
        proposal
        and not proposal.get("decision")
        and ({edit["shot_id"] for edit in proposal["edits"]} & {shot["id"] for shot in shots})
    ):
        raise Conflict("请先应用或取消这些镜头的导演建议")
    if any(not shot.get("target_id") for shot in shots):
        if values.mode == "manual":
            raise Conflict("手动模式请先创建所选分镜")
        require_assistant_capability_locked(session, owner, "workbench_write")
    tasks, _, unknown = generation_states(session, shots)
    catalog = _reference_catalog(session, task, document)
    scene = scene_values(document)
    if scene["revision"] != str(values.scene_revision):
        raise Conflict("本场参考已变化，请重新确认")
    approved = str(next_id())
    document["mode"] = values.mode
    for shot, step in zip(shots, values.steps, strict=True):
        model = session.get(
            AIModelConfig, step.model_id, with_for_update=True, populate_existing=True
        )
        if (
            model is None
            or model.owner_user_id != owner
            or not model.enabled
            or model.is_deleted
            or model.service_type != step.kind
            or model.row_version != step.model_revision
        ):
            raise Conflict("生成模型已变化，请重新选择")
        previous = next(
            (item for item in reversed(shot["results"]) if item["kind"] == step.kind), None
        )
        if previous:
            if result_status(tasks.get(previous["generation_id"]), unknown) in {
                "generating",
                "unknown",
            }:
                raise Conflict("原任务未结算，请先查询原任务")
            if str(step.redo_generation_id) != previous["generation_id"] and (
                step.redo_generation_id is not None or previous["revision"] == shot["revision"]
            ):
                raise Conflict("此镜已有生成结果，请从对应结果明确重新生成")
        elif step.redo_generation_id is not None:
            raise Conflict("原生成结果已变化，请重新确认")
        shot.setdefault("tickets", {})[step.kind] = {
            "id": approved,
            "step": step.model_dump(mode="json"),
            **_ticket_input(shot, scene, step, catalog, model, task.execution_target["mode"]),
        }
        shot.get("errors", {}).pop(step.kind, None)
