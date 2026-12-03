import unicodedata
from pathlib import PurePath

from pydantic import TypeAdapter
from sqlalchemy import select

from short_drama.agent.context.attachments import validate_attachment_budget
from short_drama.agent.context.capabilities import input_capabilities, require_resource_modality
from short_drama.agent.context.media import MAX_DURATION_MS, MAX_INPUT_BYTES
from short_drama.agent.tools.registry import get_spec
from short_drama.core.exceptions import WorkflowError
from short_drama.core.identity import require_actor
from short_drama.dao.canvas.document.canvas import CanvasDAO
from short_drama.dao.media.library.assets import MediaAssetDAO
from short_drama.dao.projects.management.project import ProjectDAO
from short_drama.domain import AgentConversation, AgentMessage, AIModelConfig, MediaAsset, MediaFile
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.canvas.document.canvas import CanvasNode
from short_drama.schemas.assistant.tasks.task import AssistantTaskMessage, TaskExecutionTarget
from short_drama.schemas.creation.writing.text import writing_text
from short_drama.schemas.projects.management.prompt import (
    PromptAgentReceipt,
    PromptDramaReceipt,
    PromptMediaReference,
    PromptNodeReceipt,
    PromptProjectReceipt,
)
from short_drama.service.assistant.context.attachment import attachment_key
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.service.base import utcnow
from short_drama.service.canvas.generation.direct_media import direct_media_adapter
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.media.files.upload_cleanup import cleanup_unreferenced_uploads
from short_drama.service.projects.management.project import ProjectService
from short_drama.service.projects.management.prompt_canvas import (
    initialize_media_node,
    validate_canvas_inputs,
)
from short_drama.service.projects.management.prompt_uploads import PromptUploads
from short_drama.service.skills.catalog.versions import freeze_skills
from short_drama.utils.json_digest import digest
from short_drama.utils.snowflake import next_id

receipt_type = TypeAdapter(PromptProjectReceipt)


class PromptProjectService(ProjectService):
    global_ordered = True

    def __init__(self, session, storage):
        super().__init__(session, storage)
        self.tasks = AssistantTaskService(
            session, storage.settings, storage.storage, tool_lookup=get_spec
        )
        self.uploads = PromptUploads(session, storage)
        self.dao = ProjectDAO(session)

    def prepare_file(self, stream, filename):
        return self.uploads.prepare_file(stream, filename)

    def get_receipt(self, idempotency_key):
        owner_id, key = require_actor(self.session).user_id, attachment_key(idempotency_key)
        with self._transaction(read_only=True):
            receipt = self._receipt(owner_id, key)
            if receipt is None:
                raise WorkflowError("prompt_receipt_missing", "未查到这次提交的受理记录", 404)
            return receipt

    def create_from_prompt(self, payload, idempotency_key):
        owner, key = require_actor(self.session).user_id, attachment_key(idempotency_key)
        request_hash = digest(payload.model_dump(mode="json"))
        copies = []
        try:
            with self._transaction():
                if replay := self._receipt(owner, key, request_hash):
                    return replay
                receipt = self._create_locked(payload, idempotency_key, key, request_hash, copies)
            return receipt
        except BaseException:
            cleanup_unreferenced_uploads(self.session, self.storage, copies)
            raise

    def _receipt(self, owner, key, request_hash=None):
        row = self.dao.prompt_receipt(owner, key)
        if row is None:
            return None
        if request_hash is not None and row.prompt_admission["hash"] != request_hash:
            raise WorkflowError("idempotency_conflict", "此请求键已用于不同的创作内容", 409)
        receipt = receipt_type.validate_python(row.prompt_admission["receipt"])
        if row.archived_at is not None or not self._destination_active(
            receipt, row.active_workspace_id
        ):
            raise WorkflowError(
                "prompt_destination_unavailable", "这次创作已受理，原项目或创作入口已不可打开", 410
            )
        return receipt

    def _destination_active(self, receipt, active_workspace_id):
        if receipt.workspace_mode == "infinite_canvas":
            canvas = CanvasDAO(self.session).source_canvas(receipt.canvas_source_key)
            if canvas is None or canvas.project_id != receipt.project_id:
                return False
            if isinstance(receipt, PromptNodeReceipt):
                return (
                    self.session.scalar(
                        select(CanvasNode.id).where(
                            CanvasNode.canvas_id == canvas.id,
                            CanvasNode.node_key == receipt.node_id,
                            CanvasNode.archived_at.is_(None),
                        )
                    )
                    is not None
                )
        elif receipt.workspace_id != active_workspace_id:
            return False
        return (
            self.session.scalar(
                select(AgentMessage.id)
                .join(
                    AgentConversation,
                    AgentMessage.conversation_id == AgentConversation.id,
                )
                .where(
                    AgentConversation.id == receipt.conversation_id,
                    AgentConversation.status == "active",
                    AgentMessage.id == receipt.message_id,
                )
            )
            is not None
        )

    def _create_locked(self, payload, idempotency_key, key, request_hash, copies):
        owner = require_actor(self.session).user_id
        material_upload_ids = payload.material_upload_ids
        upload_ids = list(dict.fromkeys([*material_upload_ids, *payload.source_upload_ids]))
        uploads = self.uploads.prepared_locked(owner, upload_ids)
        library = self._library_media(payload)
        source_text = self._source_text(payload, uploads)
        media_mode = payload.canvas_kind in {"image", "video", "audio"}
        if media_mode:
            model = self._media_model(payload, owner)
            skill = (
                freeze_skills(
                    self.session,
                    owner,
                    [payload.skill],
                    tool_lookup=get_spec,
                    mode=payload.workspace_mode,
                )[0]
                if payload.skill
                else None
            )
            kinds = [
                (row.format_code.split("/", 1)[0], row.original_name) for row in library.values()
            ]
            kinds.extend(
                (uploads[item].facts["kind"], uploads[item].facts["name"])
                for item in material_upload_ids
            )
            validate_canvas_inputs(payload.canvas_kind, model, kinds, skill, payload.prompt)
        else:
            decision = self.tasks.select_task_model(payload.model_config_id)
            self._validate_agent_media(
                library, [uploads[item].facts for item in material_upload_ids], decision[1]
            )
        title = project_title(payload, uploads)
        settings = payload.settings
        project, destination = self.initialize_locked(
            {"name": title, "workspace_mode": payload.workspace_mode, "prompt_request_key": key},
            workspace_init={"settings": {**settings.model_dump(), "source_text": source_text}}
            if settings
            else None,
            canvas_init={"title": title} if not settings else None,
        )
        originals = self._claim_uploads(project.id, uploads)
        if media_mode:
            materials = self._copy_canvas_media(project.id, library, copies)
            materials.update(originals)
            receipt = initialize_media_node(self.session, destination, payload, model, materials)
        else:
            receipt = self._start_assistant(
                payload,
                project,
                destination,
                originals,
                uploads,
                library,
                decision,
                idempotency_key,
            )
        project.prompt_admission = {
            "hash": request_hash,
            "receipt": receipt.model_dump(mode="json"),
        }
        return receipt

    def _media_model(self, payload, owner):
        model = self.session.scalar(
            select(AIModelConfig)
            .where(
                AIModelConfig.id == payload.model_config_id,
                AIModelConfig.owner_user_id == owner,
                AIModelConfig.service_type == payload.canvas_kind,
                AIModelConfig.is_deleted == 0,
            )
            .with_for_update()
        )
        if model is None or direct_media_adapter(model) is None:
            raise WorkflowError(
                "prompt_model_unavailable", "所选模型不可用于此创作类型，请重新选择或配置模型", 422
            )
        return model

    def _library_media(self, payload):
        ids = list(
            dict.fromkeys(
                [
                    *payload.media_attachment_ids,
                    *(
                        item.media_id
                        for item in payload.media_references
                        if isinstance(item, PromptMediaReference)
                    ),
                ]
            )
        )
        rows = MediaAssetDAO(self.session).reference_files(ids) if ids else {}
        if len(rows) != len(ids):
            raise WorkflowError(
                "prompt_reference_unavailable", "有素材已不可见或已删除，请移除后重试", 422
            )
        return {identifier: rows[identifier] for identifier in ids}

    def _validate_agent_media(self, library, files, snapshot):
        capabilities = input_capabilities(snapshot)
        for media in library.values():
            kind = media.format_code.split("/", 1)[0]
            if (
                kind not in {"image", "video", "audio"}
                or not media.checksum_sha256
                or not 0 < (media.byte_size or 0) <= MAX_INPUT_BYTES[kind]
                or (media.duration_ms or 0) > MAX_DURATION_MS
            ):
                raise WorkflowError(
                    "invalid_agent_attachment",
                    f"「{media.original_name}」缺少校验值或超出助手读取限制",
                    422,
                )
            require_resource_modality(kind, media.video_metadata or {}, capabilities)
        for file in files:
            require_resource_modality(file["kind"], file["metadata"], capabilities)
        validate_attachment_budget(
            {i: {"text_content": file["text"]} for i, file in enumerate(files)}, []
        )

    def _source_text(self, payload, uploads):
        if not payload.has_document_source:
            return payload.source_text
        passages = [payload.source_text] if payload.source_text.strip() else []
        for identifier in payload.source_upload_ids:
            facts = uploads[identifier].facts
            if facts["kind"] != "text":
                raise WorkflowError(
                    "prompt_document_required", f"「{facts['name']}」不是 TXT 或 Markdown 原文", 422
                )
            passages.append(facts["text"])
        source = "\n\n".join(passages)
        if not source.strip():
            raise WorkflowError("missing_source_text", "请载入小说或剧本正文", 422)
        try:
            return writing_text(source)
        except ValueError as error:
            raise WorkflowError("prompt_source_too_large", str(error), 422) from None

    def _claim_uploads(self, project_id, uploads):
        originals = {}
        for key, row in uploads.items():
            facts = row.facts
            metadata = facts["metadata"]
            originals[key] = MediaFile(
                id=next_id(),
                project_id=project_id,
                storage_locator=row.storage_locator,
                format_code=facts["mime"],
                original_name=facts["name"],
                byte_size=facts["size"],
                checksum_sha256=facts["checksum"],
                width=metadata.get("width"),
                height=metadata.get("height"),
                duration_ms=metadata.get("duration_ms"),
                video_metadata=metadata if facts["kind"] == "video" else None,
            )
            self.session.add(originals[key])
            self.session.delete(row)
        self.session.flush()
        for key, file in originals.items():
            kind = uploads[key].facts["kind"]
            self.session.add(
                MediaAsset(
                    id=next_id(),
                    output_index=1,
                    media_id=file.id,
                    media_type="document" if kind == "text" else kind,
                    name=file.original_name,
                )
            )
        self.session.flush()
        return originals

    def _copy_canvas_media(self, project_id, library, copies):
        materials = {}
        for key, media in library.items():
            stored = self.storage.copy_for_upload(media.storage_locator, media.format_code)
            copies.append(stored)
            file = MediaFile(
                id=next_id(),
                project_id=project_id,
                storage_locator=stored.storage_locator,
                original_name=media.original_name,
                format_code=media.format_code,
                byte_size=media.byte_size,
                checksum_sha256=media.checksum_sha256,
                width=media.width,
                height=media.height,
                duration_ms=media.duration_ms,
                video_metadata=media.video_metadata,
            )
            self.session.add(file)
            materials[key] = file
        self.session.flush()
        return materials

    def _start_assistant(
        self, payload, project, destination, originals, uploads, library, decision, key
    ):
        settings = payload.settings
        target = TaskExecutionTarget(
            mode=payload.workspace_mode,
            project_id=project.id,
            **(
                self._initial_episode(destination)
                if settings
                else {"canvas_id": destination.source_key}
            ),
        )
        conversation = self.tasks.initialize_conversation_locked(
            {"project_id": project.id, "title": project.name}, key=None, request_hash=None
        )
        tokens = {item.material_id: item.token for item in payload.media_references}
        files = {
            item: (originals[item], uploads[item].facts["text"], uploads[item].facts["metadata"])
            for item in payload.material_upload_ids
        }
        files.update(
            {
                key: (
                    media,
                    None,
                    {
                        **(media.video_metadata or {}),
                        "source_type": "media",
                        "source_id": str(media.id),
                    },
                )
                for key, media in library.items()
            }
        )
        attachments = self._attach_materials(
            conversation,
            [
                (
                    media,
                    text,
                    {**metadata, "reference_token": tokens[key]} if key in tokens else metadata,
                )
                for key, (media, text, metadata) in files.items()
            ],
        )
        content = payload.prompt
        if payload.has_document_source:
            source_name = "小说" if settings.origin == "novel" else "剧本"
            instruction = "请读取当前工作台设置中的完整创作原文后继续。"
            if content.strip():
                content = f"{source_name}。{instruction}\n\n{content}"
            else:
                filenames = "、".join(
                    uploads[item].facts["name"] for item in payload.source_upload_ids
                )
                source_label = f"{source_name}：{filenames}" if filenames else source_name
                content = f"{source_label}。{instruction}"
        inputs = AssistantTaskMessage(
            content=content,
            model_config_id=payload.model_config_id,
            attachment_ids=attachments,
            skills=[payload.skill] if payload.skill else [],
            execution_target=target,
            creative=bool(settings),
            new_task=True,
        ).model_copy(update={"content": content})
        accepted = self.tasks.send_task_message_locked(
            conversation,
            inputs,
            key,
            decision=decision,
            creative_launch={
                "format_explicit": payload.format_explicit,
                "count_explicit": payload.count_explicit,
            }
            if settings
            else None,
        )
        values = dict(
            project_id=project.id, conversation_id=conversation.id, message_id=accepted.message.id
        )
        if settings:
            return PromptDramaReceipt(workspace_id=destination.id, **values)
        return PromptAgentReceipt(canvas_source_key=destination.source_key, **values)

    def _initial_episode(self, workspace):
        service = EpisodeService(self.session)
        service.create_locked(
            workspace,
            {
                "episodes_version": workspace.episodes_version,
                "title": "第 1 集",
                "outline": "",
                "script": "",
            },
        )
        return {"workspace_id": workspace.id}

    def _attach_materials(self, conversation, files):
        rows = [
            AgentAttachment(
                id=next_id(),
                owner_user_id=conversation.owner_user_id,
                conversation_id=conversation.id,
                kind=media.format_code.split("/", 1)[0],
                name=media.original_name or "媒体附件",
                mime_type=media.format_code,
                media_id=media.id,
                text_content=text,
                checksum_sha256=media.checksum_sha256,
                byte_size=media.byte_size,
                input_metadata=metadata,
                create_key=digest(["home", index]),
                create_hash=media.checksum_sha256,
                created_at=utcnow(),
            )
            for index, (media, text, metadata) in enumerate(files)
        ]
        self.session.add_all(rows)
        self.session.flush()
        return [row.id for row in rows]


def project_title(payload, uploads):
    text = payload.source_text or (
        "" if payload.has_document_source else payload.prompt_without_references()
    )
    name = "".join(c for c in text if not unicodedata.category(c).startswith("P"))
    if not name.strip() and payload.source_upload_ids:
        name = PurePath(uploads[payload.source_upload_ids[0]].facts["name"]).stem
    return " ".join(name.split())[:16] or ("未命名短剧" if payload.settings else "未命名画布")
