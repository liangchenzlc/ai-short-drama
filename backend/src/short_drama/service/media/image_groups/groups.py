"""图片组归档与主图更新；可在 Worker 的既有事务中幂等执行。"""

import json

from sqlalchemy import func, or_, select

from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
from short_drama.dao.base import BaseDAO
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO
from short_drama.dao.creation.storyboard.management.storyboard import (
    ProjectStoryboardDAO,
    advance_shot_version,
)
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.dao.generations.runtime.lifecycle import latest_record
from short_drama.dao.media.image_groups.groups import ImageGroupDAO
from short_drama.db.access.identity import set_scope
from short_drama.db.access.policies.image_adoption_access import _proof_context
from short_drama.db.scope.resource_scope import require_project, scope_of
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AsyncTask,
    ImageGroup,
    ImageGroupItem,
    ImageOperation,
    MediaAsset,
    MediaFile,
    Project,
    ShotImage,
    ShotScript,
)
from short_drama.schemas.base import UINT64_MAX, parse_identifier
from short_drama.schemas.media.image_groups.groups import CurrentImageSet, ImagePrimarySet
from short_drama.service.assistant.operations.authorization import require_receipt_capability_locked
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.assets.images.image_context import (
    asset_image_content,
    asset_image_content_hash,
)
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.generations.admission.task_policy import generation_result_needs_review
from short_drama.service.media.files.publication import publish
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.image_tools.adoption import (
    image_adoption_state,
    media_target_identity,
    shot_transition,
)


def output_status(ready, total):
    return "completed" if ready == total else "partial" if ready else "failed"


class ImageGroupService(BaseService):
    model = ImageGroup

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.settings, self.storage = settings, storage
        self.groups = ImageGroupDAO(session)

    def target(self, kind, identifier, *, lock=True, allow_archived=False):
        if kind not in {"asset", "shot"}:
            raise NotFound("图片所属内容不存在")
        model = Asset if kind == "asset" else ShotScript
        if lock and self.groups.lock_project_for(model, parse_identifier(identifier)) is None:
            raise NotFound("图片所属作品不存在")
        row = self._require(model, identifier, for_update=lock)
        if row.deleted_at is not None and not allow_archived:
            raise NotFound("素材已删除" if kind == "asset" else "镜头已归档")
        scope = scope_of(self.session, row)
        if (
            kind == "shot"
            and EpisodeDAO(self.session).for_workspace(
                row.workspace_id, row.episode_id, with_text=False
            )
            is None
        ):
            raise NotFound("分集不存在或已删除")
        require_workspace(
            self.session, row.project_id, row.workspace_id, writable=lock and not allow_archived
        )
        if kind == "asset" and lock and row.subject_id is not None:
            SubjectDAO(self.session).for_workspace(
                row.workspace_id, row.subject_id, for_update=True
            )
        set_scope(self.session, scope)
        return row, scope

    def scoped_target(
        self, kind, project_id, workspace_id, identifier, *, episode_id=None, writable=False
    ):
        project_id, workspace_id, identifier = map(
            parse_identifier, (project_id, workspace_id, identifier)
        )
        self._require(Project, project_id, for_update=writable)
        require_workspace(self.session, project_id, workspace_id)
        if kind == "asset":
            row = AssetLibraryDAO(self.session).link(
                project_id, workspace_id, identifier, for_update=writable
            )
            if row is None:
                raise NotFound("素材不存在或不属于此工作台")
        else:
            episode_id = parse_identifier(episode_id)
            if (
                EpisodeDAO(self.session).for_workspace(workspace_id, episode_id, with_text=False)
                is None
            ):
                raise NotFound("分集不存在或不属于此工作台")
            row = ProjectStoryboardDAO(self.session).scoped_shot(
                project_id, workspace_id, episode_id, identifier, for_update=writable
            )
        if writable:
            require_workspace(self.session, project_id, workspace_id, writable=True)
        scope = (None, project_id)
        set_scope(self.session, scope)
        return row, scope

    def context(self, kind, row):
        if kind == "asset":
            return asset_image_content_hash(asset_image_content(row))
        from short_drama.service.generations.admission.context import GenerationContextService

        return GenerationContextService(self.session).locked_shot_context(row.id)[4]

    def current_media(self, kind, row):
        if kind == "asset":
            return row.media_id
        current = self.session.scalar(
            select(ShotImage).where(ShotImage.shot_id == row.id).with_for_update()
        )
        return current.media_id if current else None

    def new_group(
        self,
        kind,
        row,
        scope,
        count,
        group_kind,
        *,
        task_id=None,
        origin=None,
        activate=True,
        source_context=None,
    ):
        previous = (
            list(self.groups.for_target(kind, row.id, current=True, lock=True)) if activate else []
        )
        for old in previous:
            old.active_slot = None
        self.session.flush()
        group = self.groups.create(
            {
                "asset_id": row.id if kind == "asset" else None,
                "shot_id": row.id if kind == "shot" else None,
                "scope_user_id": scope[0],
                "project_id": scope[1],
                "active_slot": 1 if activate else None,
                "kind": group_kind,
                "status": "generating",
                "expected_count": count,
                "task_id": task_id,
                "primary_index": None,
                "primary_mode": "pending",
                "primary_version": 1,
                "source_context": source_context
                or {
                    "hash": self.context(kind, row),
                    "media_id": str(self.current_media(kind, row))
                    if self.current_media(kind, row)
                    else None,
                },
                "created_by": getattr(self.session.info.get("actor"), "user_id", None),
                "created_at": utcnow(),
            }
        )
        for index in range(1, count + 1):
            BaseDAO(self.session, ImageGroupItem).create(
                {
                    "group_id": group.id,
                    "output_index": index,
                    "media_id": None,
                    "item_version": 1,
                    "origin": origin or {},
                    "created_at": utcnow(),
                }
            )
        return group

    def admit(self, task, record, *, assistant_managed=False):
        request = dict(record.request_data)
        source = request.get("source") or {}
        if task.service_type != "image" or source.get("scene") not in {"asset_image", "shot_image"}:
            return
        kind = "asset" if source["scene"] == "asset_image" else "shot"
        row, scope = self.target(kind, source[f"{kind}_id"])
        parameters = request.get("parameters") or {}
        origin = {
            "layout": source.get("layout", "single"),
            "aspect": parameters.get("aspect"),
            "resolution": parameters.get("resolution") or "2K",
            "context_hash": self.context(kind, row),
        }
        group = self.new_group(
            kind,
            row,
            scope,
            parameters.get("count", 1),
            "generation",
            task_id=task.id,
            origin=origin,
            activate=not assistant_managed
            and not record.config_snapshot.get("agent_managed", False),
            source_context={
                **media_target_identity(row, kind),
                "hash": self.context(kind, row),
                "media_id": str(self.current_media(kind, row))
                if self.current_media(kind, row)
                else None,
                "target_version": str(row.row_version),
            }
            if assistant_managed
            else None,
        )
        group.created_by = task.initiated_by
        request["image_group_id"] = str(group.id)
        record.request_data = request
        self.session.flush()

    def write_primary(self, group, item, *, manual=False):
        """生成完成即成为当前主图；`manual` 表示用户在界面上明确设置。"""
        kind = "asset" if group.asset_id else "shot"
        row, _scope = self.target(kind, group.asset_id or group.shot_id, allow_archived=not manual)
        if row.deleted_at is not None:
            label = "素材已删除" if kind == "asset" else "分镜已归档"
            group.notice = f"{label}，生成图片已保存，未更新主图。"
            return False
        if item.media_id is None:
            raise WorkflowError("image_not_ready", "图片尚未保存完成", 409)
        media = self._validate_media(item.media_id, "image")
        if scope_of(self.session, media) != scope_of(self.session, row):
            raise NotFound("图片不属于目标作品")
        if not manual and (
            group.primary_mode == "manual"
            or not self._auto_adoption_allowed(group)
            or self._outdated(group, kind, row)
        ):
            return False
        if not manual and (group.primary_version == UINT64_MAX or row.row_version == UINT64_MAX):
            group.notice = "图片或作品版本已达到上限，结果已保存，未更新主图。"
            return False
        if manual and (group.primary_version == UINT64_MAX or row.row_version == UINT64_MAX):
            raise Conflict("图片或作品版本已达到上限")
        current_hash = self.context(kind, row)
        if not manual and group.source_context.get("hash") != current_hash:
            group.notice = "来源内容已变化，生成图片已保存，未更新主图。"
            return False
        before = (
            image_adoption_state(self.session, row, kind)
            if not manual and group.source_context.get("target_version") is not None
            else None
        )
        if group.active_slot != 1:
            for previous in self.groups.for_target(kind, row.id, current=True, lock=True):
                previous.active_slot = None
            self.session.flush()
            group.active_slot = 1
        publish(media)
        if self.current_media(kind, row) != media.id or kind == "shot":
            if kind == "asset":
                from short_drama.service.creation.assets.management.version import (
                    AssetVersionService,
                )

                row.media_id = media.id
                row.row_version += 1
                row.updated_at = utcnow()
                self.session.flush()
                AssetVersionService(self.session).append_locked(row)
            else:
                from short_drama.service.creation.storyboard.images.image import ShotImageService

                existing = self.session.scalar(
                    select(ShotImage).where(ShotImage.shot_id == row.id).with_for_update()
                )
                metadata = item.origin or {}
                values = {
                    "project_id": row.project_id,
                    "shot_id": row.id,
                    "media_id": media.id,
                    "model_id": None,
                    "prompt": metadata.get("prompt"),
                    "layout": metadata.get("layout"),
                    "aspect": metadata.get("aspect"),
                    "resolution": metadata.get("resolution"),
                    "context_hash": current_hash
                    if manual
                    else metadata.get("context_hash") or current_hash,
                }
                ShotImageService(self.session)._write_confirmed(values, row, existing=existing)
        group.primary_index = item.output_index
        group.primary_mode = "manual" if manual else "auto"
        group.primary_version += 1
        group.notice = None
        self.session.flush()
        if before is not None:
            self._record_adoption_proof(
                group,
                {
                    "assistant_adoption_before": before,
                    "assistant_adoption_snapshot": image_adoption_state(self.session, row, kind),
                    **(
                        {"assistant_shot_transition": shot_transition(row, before["row_version"])}
                        if kind == "shot"
                        else {}
                    ),
                },
            )
        if manual:
            self._record_adoption_proof(
                group,
                {
                    "manual_adoption": {
                        "target_version": str(row.row_version),
                        "context_hash": current_hash,
                    }
                },
            )
        return True

    def _record_adoption_proof(self, group, proof):
        with _proof_context(self.session, group.id):
            group.source_context = {**group.source_context, **proof}
            self.session.flush()

    def _auto_adoption_allowed(self, group):
        if group.task_id is None:
            return True
        record = latest_record(self.session, group.task_id)
        if (record.config_snapshot.get("business_media") or {}).get("candidate_only"):
            return False
        receipt_id = record.config_snapshot.get("business_invocation_id")
        if receipt_id is None:
            return True
        dao = BusinessInvocationDAO(self.session)
        dao.account(group.created_by, lock=True)
        receipt = dao.media_receipt(int(receipt_id), group.created_by)
        if receipt is None:
            group.notice = "原生媒体受理已不可采用，结果已保存，未更新主图。"
            return False
        try:
            require_receipt_capability_locked(self.session, receipt, "workbench_write")
        except BusinessError as error:
            group.notice = f"{error.message}，结果已保存，未更新主图。"
            return False
        return True

    def _outdated(self, group, kind, row):
        """已有更新生成写入时，旧任务晚到的结果不再覆盖。"""
        if group.task_id is None:
            return False
        task = self.session.get(AsyncTask, group.task_id)
        current = self.current_media(kind, row)
        if task is None or current is None:
            return False
        target = ImageGroup.asset_id if kind == "asset" else ImageGroup.shot_id
        current_group = self.session.scalar(
            select(ImageGroup)
            .join(ImageGroupItem, ImageGroupItem.group_id == ImageGroup.id)
            .where(
                target == row.id,
                ImageGroupItem.media_id == current,
                ImageGroupItem.output_index == ImageGroup.primary_index,
            )
            .order_by(ImageGroup.created_at.desc(), ImageGroup.id.desc())
            .limit(1)
        )
        while current_group is not None and current_group.task_id is None:
            parent_id = self.session.scalar(
                select(ImageGroupItem.group_id)
                .join(ImageOperation, ImageOperation.item_id == ImageGroupItem.id)
                .where(ImageOperation.result_group_id == current_group.id)
                .limit(1)
            )
            current_group = self.session.get(ImageGroup, parent_id) if parent_id else None
        previous_task_id = current_group.task_id if current_group else None
        if previous_task_id is None:
            previous_task_id = self.session.scalar(
                select(AIGenerationRecord.task_id)
                .join(MediaAsset, MediaAsset.record_id == AIGenerationRecord.id)
                .where(MediaAsset.media_id == current)
            )
        previous_task = self.session.get(AsyncTask, previous_task_id) if previous_task_id else None
        return previous_task is not None and (previous_task.created_at, previous_task.id) > (
            task.created_at,
            task.id,
        )

    def attach(self, task, record, media_id, index):
        identifier = record.request_data.get("image_group_id")
        if not identifier:
            return
        if not self._accepted_target_available(task, record):
            return
        initial = self._require(ImageGroup, identifier, for_update=False)
        kind = "asset" if initial.asset_id else "shot"
        row, _scope = self.target(
            kind,
            initial.asset_id or initial.shot_id,
            allow_archived=True,
        )
        group = self._require(ImageGroup, identifier)
        items = self.groups.items(group.id, lock=True)
        item = next((entry for entry in items if entry.output_index == index), None)
        if item is None:
            return
        if item.media_id is None:
            snapshot = group.source_context.get("assistant_adoption_snapshot")
            extends_adoption = (
                snapshot is not None and image_adoption_state(self.session, row, kind) == snapshot
            )
            item.media_id = media_id
            item.item_version += 1
            publish(self._validate_media(media_id, "image"))
            self.session.flush()
            if extends_adoption:
                self._record_adoption_proof(
                    group,
                    {"assistant_adoption_snapshot": image_adoption_state(self.session, row, kind)},
                )
        elif item.media_id != media_id:
            raise WorkflowError("image_output_conflict", "图片位置已有不同的结果", 409)
        if index == 1:
            self.write_primary(group, item)

    def task_state(self, task):
        if task.status in {"queued", "running"}:
            group = self.session.scalar(
                select(ImageGroup).where(ImageGroup.task_id == task.id).with_for_update()
            )
            if group:
                group.status = "generating"
            from short_drama.domain import ImageOperation

            operation = self.session.scalar(
                select(ImageOperation).where(ImageOperation.task_id == task.id).with_for_update()
            )
            if operation and operation.status == "failed":
                operation.status = "running"
        else:
            self.finalize(task.id)

    def finalize(self, task_id):
        record = latest_record(self.session, task_id)
        task = self.session.get(AsyncTask, task_id)
        if record is not None and not self._accepted_target_available(task, record):
            return
        group = self.session.scalar(select(ImageGroup).where(ImageGroup.task_id == task_id))
        if group is None:
            from short_drama.domain import ImageOperation

            operation = self.session.scalar(
                select(ImageOperation).where(ImageOperation.task_id == task_id)
            )
            task = self.session.get(AsyncTask, task_id)
            if operation and task and operation.status not in {"completed", "conflict"}:
                operation.status = "completed" if task.status == "succeeded" else "failed"
            return
        self.target(
            "asset" if group.asset_id else "shot",
            group.asset_id or group.shot_id,
            allow_archived=True,
        )
        group = self._require(ImageGroup, group.id)
        items = self.groups.items(group.id, lock=True)
        if group.source_context.get("target_version") is not None:
            record = self.session.scalar(
                select(AIGenerationRecord)
                .where(
                    AIGenerationRecord.task_id == task_id,
                )
                .order_by(AIGenerationRecord.call_no.desc())
                .limit(1)
            )
            if record is not None and record.status in {"sent", "unknown"}:
                group.status = "generating"
                return
        ready = [item for item in items if item.media_id]
        group.status = output_status(len(ready), len(items))
        # The adoption proof re-reads the locked group with populate_existing.
        self.session.flush()
        if ready and group.primary_mode == "pending":
            self.write_primary(group, ready[0])

    def _accepted_target_available(self, task, record):
        from short_drama.service.generations.admission.project_scope import (
            require_generation_source,
        )

        source = record.request_data.get("source") or {}
        if source.get("scene") not in {"asset_image", "shot_image"}:
            return True
        try:
            project, _target = require_generation_source(self.session, source)
            return (
                project.id == task.project_id
                and record.task_id == task.id
                and (task.initiated_by is None or project.owner_user_id == task.initiated_by)
            )
        except BusinessError:
            return False

    def _target_version(self, group):
        if not group.asset_id:
            return self._require(ShotScript, group.shot_id, for_update=False).row_version

        # The normal Asset scope hides deleted assets. A completed image group
        # still needs its target version, so authorize the project and read only
        # the version of the asset linked to this scoped group.
        if not group.project_id:
            raise NotFound("图片组所属作品不存在")
        require_project(self.session, group.project_id, lock=False)
        assets = Asset.__table__
        result = self.session.execute(
            select(ImageGroup.id, assets.c.row_version)
            .join(
                assets,
                (assets.c.id == ImageGroup.asset_id)
                & (assets.c.project_id == ImageGroup.project_id),
            )
            .where(ImageGroup.id == group.id)
        ).one_or_none()
        if result is None:
            raise NotFound("图片组所属素材不存在")
        return result.row_version

    def read_group(self, group):
        task = self.session.get(AsyncTask, group.task_id) if group.task_id else None
        actor = self.session.info.get("actor")
        record = latest_record(self.session, task.id) if task else None
        status = group.status
        items = self.groups.items(group.id)
        if task and generation_result_needs_review(task, record):
            status = "needs_review"
        elif task and task.status in {"succeeded", "failed", "cancelled"}:
            status = output_status(sum(item.media_id is not None for item in items), len(items))
        empty_status = status if status in {"generating", "needs_review"} else "failed"
        manifest = (record.response_data or {}).get("media_manifest", []) if record else []
        result = []
        for item in items:
            media = self.session.get(MediaFile, item.media_id) if item.media_id else None
            entry = next((e for e in manifest if e["output_index"] == item.output_index), {})
            result.append(
                {
                    "id": str(item.id),
                    "output_index": item.output_index,
                    "media_id": str(media.id) if media else None,
                    "url": StorageService(self.storage, self.settings).download_url(
                        media.storage_locator
                    )
                    if media and self.storage
                    else None,
                    "width": media.width if media else None,
                    "height": media.height if media else None,
                    "item_version": str(item.item_version),
                    "status": "ready" if media else empty_status,
                    "error": (entry.get("save_error") or {}).get("message") if not media else None,
                    "history": [
                        self.media_read(identifier)
                        for identifier in (item.origin or {}).get("history", [])
                    ],
                    "prompt": self.private_prompt(item),
                }
            )
        return {
            "id": str(group.id),
            "kind": group.kind,
            "is_current": group.active_slot == 1,
            "target_kind": "asset" if group.asset_id else "shot",
            "target_id": str(group.asset_id or group.shot_id),
            "expected_count": group.expected_count,
            "primary_index": group.primary_index,
            "primary_version": str(group.primary_version),
            "notice": "图片结果待核实，请查看原任务，暂勿重复生成。"
            if status == "needs_review"
            else group.notice,
            "created_at": group.created_at,
            "status": status,
            "target_version": str(self._target_version(group)),
            "task_id": str(group.task_id)
            if group.task_id and (not actor or group.created_by == actor.user_id)
            else None,
            "items": result,
        }

    def media_read(self, identifier):
        media = self._validate_media(identifier, "image", for_update=False)
        return {
            "media_id": str(media.id),
            "width": media.width,
            "height": media.height,
            "url": StorageService(self.storage, self.settings).download_url(media.storage_locator)
            if self.storage
            else None,
        }

    def private_prompt(self, item):
        identifier = (item.origin or {}).get("prompt_media_id") or item.media_id
        if not identifier:
            return None
        # 关联的生成记录与私人提示词仅向发起账号提供。
        record = self.session.scalar(
            select(AIGenerationRecord)
            .join(MediaAsset, MediaAsset.record_id == AIGenerationRecord.id)
            .where(MediaAsset.media_id == int(identifier))
            .limit(1)
        )
        return (record.request_data.get("input") or {}).get("prompt") if record else None

    def current(self, kind, identifier):
        with self._transaction(read_only=True):
            row, _scope = self.target(kind, identifier, lock=False)
            group = self.groups.for_target(kind, row.id, current=True).first()
            return self.read_group(group) if group else None

    def history(self, kind, identifier, offset=0, limit=20):
        self.groups.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            row, _scope = self.target(kind, identifier, lock=False)
            return self._history_locked(kind, row.id, offset, limit)

    def _history_locked(self, kind, identifier, offset, limit):
        groups, total = self.groups.page_for_target(kind, identifier, offset, limit)
        return {
            "items": [self.read_group(group) for group in groups],
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    def history_for_scope(
        self, kind, project_id, workspace_id, identifier, *, episode_id=None, offset=0, limit=20
    ):
        self.groups.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            row, _scope = self.scoped_target(
                kind, project_id, workspace_id, identifier, episode_id=episode_id
            )
            return self._history_locked(kind, row.id, offset, limit)

    def detail(self, identifier):
        with self._transaction(read_only=True):
            group = self._require(ImageGroup, identifier, for_update=False)
            self.target(
                "asset" if group.asset_id else "shot", group.asset_id or group.shot_id, lock=False
            )
            return self.read_group(group)

    def primary_for_scope(
        self, kind, project_id, workspace_id, identifier, payload, *, episode_id=None
    ):
        parsed = CurrentImageSet.model_validate(self._payload(CurrentImageSet, payload))
        with self._transaction():
            self._require(Project, project_id)
            row, _scope = self.scoped_target(
                kind, project_id, workspace_id, identifier, episode_id=episode_id
            )
            group = self._require(ImageGroup, parsed.group_id, for_update=False)
            if (group.asset_id if kind == "asset" else group.shot_id) != row.id:
                raise NotFound("图片组不属于此目标")
            payload = parsed.model_dump(exclude={"group_id"})
            return self.read_group(self.primary_locked(group.id, payload))

    def remove_current(
        self, kind, project_id, workspace_id, identifier, *, row_version, episode_id=None
    ):
        with self._transaction():
            row, _scope = self.scoped_target(
                kind, project_id, workspace_id, identifier, episode_id=episode_id, writable=True
            )
            self.remove_current_locked(kind, row, row_version=row_version)

    def remove_current_locked(self, kind, row, *, row_version):
        self.scoped_target(
            kind,
            row.project_id,
            row.workspace_id,
            row.id,
            episode_id=row.episode_id if kind == "shot" else None,
            writable=True,
        )
        if row.row_version != parse_identifier(row_version):
            raise WorkflowError("image_version_conflict", "当前图片已变化，请刷新核对", 409)
        groups = list(self.groups.for_target(kind, row.id, current=True, lock=True))
        current = self.current_media(kind, row)
        if current is None and not groups:
            return
        if row.row_version == UINT64_MAX:
            raise Conflict("作品版本已达到上限")
        for group in groups:
            group.active_slot = None
        if kind == "asset":
            from short_drama.service.creation.assets.management.version import AssetVersionService

            row.media_id = None
            row.row_version += 1
            row.updated_at = utcnow()
            row.updated_by = getattr(self.session.info.get("actor"), "user_id", None)
            self.session.flush()
            AssetVersionService(self.session).append_locked(row)
        else:
            image = self.session.scalar(select(ShotImage).where(ShotImage.shot_id == row.id))
            if image is not None:
                self.session.delete(image)
            advance_shot_version(row)
            row.updated_at = utcnow()
            row.updated_by = getattr(self.session.info.get("actor"), "user_id", None)
            self.session.flush()

    def primary(self, identifier, payload):
        parsed = ImagePrimarySet.model_validate(payload)
        with self._transaction():
            group = self.primary_locked(identifier, parsed)
            return self.read_group(group)

    def primary_locked(self, identifier, payload):
        """Caller owns the transaction; avoid the public DTO's private prompt/URL projection."""
        if not self.session.in_transaction():
            raise WorkflowError("transaction_required", "主图写入需要已有事务", 500)
        parsed = ImagePrimarySet.model_validate(self._payload(ImagePrimarySet, payload))
        if self.groups.lock_project_for(ImageGroup, parse_identifier(identifier)) is None:
            raise NotFound("图片组不存在")
        group = self._require(ImageGroup, identifier, for_update=False)
        item = self._require(ImageGroupItem, parsed.item_id)
        if item.group_id != group.id:
            raise NotFound("图片不属于该组")
        kind = "asset" if group.asset_id else "shot"
        row, _scope = self.target(kind, group.asset_id or group.shot_id)
        if group.task_id is not None:
            task = self._require(AsyncTask, group.task_id, for_update=False)
            record = latest_record(self.session, task.id)
            source = record.request_data.get("source") or {}
            if not self._accepted_target_available(task, record) or str(
                source.get(f"{kind}_id")
            ) != str(row.id):
                raise WorkflowError(
                    "source_mismatch", "生成来源已不可采用，请基于当前目标重新生成", 409
                )
        group = self._require(ImageGroup, identifier)
        if (
            group.primary_version != parsed.expected_primary_version
            or item.item_version != parsed.expected_item_version
            or row.row_version != parsed.expected_target_version
        ):
            raise WorkflowError("image_version_conflict", "主图或图片已变化，请刷新核对", 409)
        self.write_primary(group, item, manual=True)
        return group

    def source(self, identifier):
        with self._transaction(read_only=True):
            media = self._validate_media(parse_identifier(identifier), "image", for_update=False)
            items = self.session.scalars(
                select(ImageGroupItem).where(
                    or_(
                        ImageGroupItem.media_id == media.id,
                        func.json_contains(
                            ImageGroupItem.origin, json.dumps(str(media.id)), "$.history"
                        )
                        == 1,
                    )
                )
            )
            for item in items:
                group = self._require(ImageGroup, item.group_id, for_update=False)
                try:
                    _row, scope = self.target(
                        "asset" if group.asset_id else "shot",
                        group.asset_id or group.shot_id,
                        lock=False,
                    )
                except NotFound:
                    continue
                if scope_of(self.session, media) == scope:
                    return media.storage_locator, media.format_code
            raise NotFound("图片不属于可访问的图片组")
