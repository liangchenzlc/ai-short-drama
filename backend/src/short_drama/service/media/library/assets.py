"""持久媒体、显式采用及标准分镜视频完成后的自动确定。"""

from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, Conflict, WorkflowError
from short_drama.dao.media.library.assets import MediaAssetDAO
from short_drama.domain import (
    AIGenerationRecord,
    AsyncTask,
    MediaAsset,
    MediaFile,
    Project,
    ShotImage,
    ShotScript,
    ShotVideo,
)
from short_drama.schemas.media.library.assets import MediaAssetApply, MediaAssetRename
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.storyboard.videos.video import ShotVideoService
from short_drama.service.creation.storyboard.videos.video_context import video_source_changed
from short_drama.service.media.files.publication import public_voice_context
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.image_tools.adoption import shot_transition


class MediaAssetService(BaseService):
    model = MediaAsset

    def __init__(self, session, settings, storage):
        super().__init__(session)
        self.settings = settings
        self.storage = storage
        self.dao = MediaAssetDAO(session)

    def _dto(self, asset, record=None, media=None):
        if record is None and asset.record_id is not None:
            record = self.session.scalar(
                select(AIGenerationRecord).where(AIGenerationRecord.id == asset.record_id)
            )
        media = media or self._require(MediaFile, asset.media_id, for_update=False)
        url = (
            StorageService(self.storage, self.settings).download_url(media.storage_locator)
            if self.storage is not None
            else None
        )
        return {
            "asset_id": str(asset.id),
            "id": str(asset.id),
            "record_id": str(record.id) if record else None,
            "generation_id": str(record.task_id) if record else None,
            "media_id": str(media.id),
            "project_id": str(media.project_id) if media.project_id else None,
            "scope_user_id": str(media.scope_user_id) if media.scope_user_id else None,
            "media_type": asset.media_type,
            "name": asset.name,
            "row_version": str(asset.row_version),
            "url": url,
            "source": record.request_data.get("source") if record else None,
            "width": media.width,
            "height": media.height,
            "duration_ms": media.duration_ms,
            "native_quality": (media.video_metadata or {}).get("native_quality"),
            "byte_size": str(media.byte_size) if media.byte_size is not None else None,
            "created_at": asset.created_at,
            "updated_at": asset.updated_at,
        }

    def list(self, offset=0, limit=20, filters=None):
        if not 1 <= limit <= 100 or offset < 0:
            raise BusinessError("Invalid pagination")
        with self._transaction(read_only=True):
            rows, total = self.dao.history(filters or {}, offset, limit)
            return {
                "items": [self._dto(*row) for row in rows],
                "total": total,
                "offset": offset,
                "limit": limit,
            }

    def detail(self, identifier):
        with self._transaction(read_only=True):
            return self._dto(self._require(MediaAsset, identifier, for_update=False))

    get = detail

    def original_url(self, identifier):
        with self._transaction(read_only=True):
            asset = self._require(MediaAsset, identifier, for_update=False)
            media = self._require(MediaFile, asset.media_id, for_update=False)
            return StorageService(self.storage, self.settings).download_url(
                media.storage_locator, filename=media.original_name or asset.name
            )

    def rename(self, identifier, payload):
        parsed = MediaAssetRename.model_validate(payload)
        with self._transaction():
            asset = self._require(MediaAsset, identifier)
            if asset.row_version != parsed.row_version:
                raise Conflict("Asset version is stale")
            if asset.name != parsed.name:
                if asset.row_version == 2**64 - 1:
                    raise Conflict("Asset version is exhausted")
                asset.name = parsed.name
                asset.row_version += 1
                asset.updated_at = utcnow()
                self.session.flush()
            return self._dto(asset)

    def apply(self, identifier, payload):
        parsed = MediaAssetApply.model_validate(payload)
        # Resolve only immutable ownership, then start the mutation with Project locked.
        # The second transaction rechecks the actual target and all mutable source state.
        with self._transaction(read_only=True):
            target = (
                self._require(ShotScript, parsed.target.id, for_update=False)
                if parsed.target.type == "shot_video"
                else None
            )
            project_id = target.project_id if target else None
        with self._transaction():
            if project_id is not None:
                self._require(Project, project_id)
            return self.apply_locked(identifier, parsed)

    def apply_locked(self, identifier, payload):
        """Caller owns the project lock and transaction; adoption and receipt are atomic."""
        from short_drama.core.exceptions import BusinessError

        if not self.session.in_transaction():
            raise BusinessError("Native adoption requires an active transaction")
        parsed = MediaAssetApply.model_validate(payload)
        if parsed.target.type in {"asset_image", "shot_image"}:
            raise WorkflowError(
                "image_group_adoption_required", "请通过图片组和图位的版本统一采用图片", 422
            )
        asset = self._require(MediaAsset, identifier)
        record = (
            self._require(AIGenerationRecord, asset.record_id)
            if asset.record_id is not None
            else None
        )
        kind = "video" if parsed.target.type == "shot_video" else "image"
        if asset.media_type != kind:
            raise BusinessError("Asset type does not match the target")
        if parsed.target.type == "shot_video":
            return self._apply_shot_video(asset, record, parsed)

    def confirm_generated_shot_video_locked(
        self, task: AsyncTask, record: AIGenerationRecord
    ) -> dict[str, object] | None:
        """项目锁与完成事务由调用方持有；历史任务也可在受控事务内幂等补全。"""
        request = record.request_data
        if (
            task.service_type != "video"
            or (request.get("source") or {}).get("scene") != "shot_video"
            or "canvas_request" in request
            or record.config_snapshot.get("agent_managed")
        ):
            return None
        if not self.session.in_transaction():
            raise BusinessError("Video completion requires an active transaction")
        data = record.response_data or {}
        receipt = data.get("shot_video_auto_apply")
        if receipt is not None:
            return receipt
        entries = data.get("media_manifest", [])
        if (
            record.status != "succeeded"
            or data.get("expected_count", 1) != 1
            or len(entries) != 1
            or not entries[0].get("saved")
            or entries[0].get("ignored")
        ):
            return None
        try:
            # Preserve a valid target's result even if freshness subsequently prevents
            # automatic selection. Archived/discarded/deleted owners receive no write.
            with self.session.begin_nested():
                self._register_generated_video(task, record)
            if (record.config_snapshot.get("business_media") or {}).get("candidate_only"):
                receipt = {"status": "candidate"}
            else:
                with self.session.begin_nested():
                    result = self._confirm_generated_shot_video(task, record)
                receipt = {
                    "status": "applied",
                    **result,
                    "source_row_version": request["source_snapshot"]["source_row_version"],
                }
        except BusinessError as error:
            # 业务来源失效不丢弃已付费产物；数据库异常继续由任务恢复处理。
            receipt = {"status": "skipped", "code": error.code}
        record.response_data = {**data, "shot_video_auto_apply": receipt}
        record.updated_at = utcnow()
        self.session.flush()
        return receipt

    def _register_generated_video(self, task, record):
        from short_drama.service.generations.runtime.access import may_submit

        candidate = (record.config_snapshot.get("business_media") or {}).get("candidate_only")
        if candidate:
            from short_drama.service.assistant.operations.authorization import (
                require_receipt_capability_locked,
            )

            receipt = self.session.info.get("business_media_receipts", {}).get(task.id)
            if receipt is None or not any(
                ref["kind"] == "generation" and ref["id"] == str(task.id)
                for ref in receipt.result_refs
            ):
                raise WorkflowError("generation_access_revoked", "生成者已无权更新此分镜")
            require_receipt_capability_locked(self.session, receipt, "workbench_write")
        elif not may_submit(self.session, task, required_capability="workbench_write"):
            raise WorkflowError("generation_access_revoked", "生成者已无权更新此分镜")
        source = record.request_data.get("source") or {}
        if record.task_id != task.id or str(task.project_id) != str(source.get("project_id")):
            raise WorkflowError("source_mismatch", "视频结果与任务不属于同一项目", 422)
        if not all(
            source.get(key) is not None for key in ("workspace_id", "episode_id", "shot_id")
        ):
            raise WorkflowError("source_mismatch", "视频来源缺少稳定工作台或分集身份", 422)
        videos = ShotVideoService(self.session, self.settings, self.storage)
        _project, shot = videos.scoped_target(
            task.project_id,
            source["workspace_id"],
            source["episode_id"],
            source["shot_id"],
            writable=True,
        )
        asset = self.dao.for_record_output(record.id, 1)
        if asset is None or asset.media_type != "video":
            raise WorkflowError("video_not_ready", "生成视频尚未完整保存")
        return videos.record_result_locked(shot, asset.media_id)

    def _confirm_generated_shot_video(
        self, task: AsyncTask, record: AIGenerationRecord
    ) -> dict[str, object]:
        from short_drama.service.creation.storyboard.videos.video_context import video_context_hash
        from short_drama.service.generations.admission.context import GenerationContextService
        from short_drama.service.generations.runtime.access import may_submit

        if task.cancel_requested:
            raise WorkflowError("generation_cancelled", "任务已取消，生成视频仅保留在历史中")
        if not may_submit(self.session, task, required_capability="workbench_write"):
            raise WorkflowError("generation_access_revoked", "生成者已无权更新此分镜")
        source = record.request_data.get("source") or {}
        captured = record.request_data.get("source_snapshot") or {}
        creation, shot, _assets, _snapshot, shot_hash = GenerationContextService(
            self.session
        ).locked_shot_context(source["shot_id"])
        if (
            record.task_id != task.id
            or creation.id != task.project_id
            or str(creation.id) != str(source.get("project_id"))
        ):
            raise WorkflowError("source_mismatch", "生成视频与当前分镜不属于同一项目")
        image = self.session.scalar(
            select(ShotImage).where(ShotImage.shot_id == shot.id).with_for_update()
        )
        current = self.session.scalar(
            select(ShotVideo)
            .where(ShotVideo.shot_id == shot.id, ShotVideo.active_slot == 1)
            .with_for_update()
        )
        digest = video_context_hash(
            shot_hash,
            image.media_id if image else None,
            session=self.session,
            shot=shot,
        )
        if captured.get("context_hash") != source.get("context_hash") or video_source_changed(
            self.session, captured, shot_hash, shot, image, creation.id
        ):
            raise WorkflowError("shot_version_conflict", "分镜、参考图或声音已变化，保留原确定视频")
        if source.get("row_version") != captured.get("source_row_version"):
            raise WorkflowError("shot_version_conflict", "分镜版本已变化，保留原确定视频")
        previous_record = (
            self.session.scalar(
                select(AIGenerationRecord)
                .join(MediaAsset, MediaAsset.record_id == AIGenerationRecord.id)
                .where(MediaAsset.media_id == current.media_id)
            )
            if current
            else None
        )
        previous_task = (
            self.session.get(AsyncTask, previous_record.task_id) if previous_record else None
        )
        if previous_task and (previous_task.created_at, previous_task.id) > (
            task.created_at,
            task.id,
        ):
            raise WorkflowError("shot_video_superseded", "已有更新生成的视频，旧任务仅保留历史")
        current_video_id = str(current.media_id) if current else None
        if captured["confirmed_video_media_id"] != current_video_id:
            previous_receipt = (
                (previous_record.response_data or {}).get("shot_video_auto_apply", {})
                if previous_record
                else {}
            )
            previous_source = (
                (previous_record.request_data.get("source_snapshot") or {})
                if previous_record
                else {}
            )
            same_automatic_source = (
                previous_receipt.get("status") == "applied"
                and previous_receipt.get("media_id") == current_video_id
                and previous_source.get("confirmed_video_media_id")
                == captured["confirmed_video_media_id"]
                and previous_source.get("generation_context_hash")
                == captured["generation_context_hash"]
                and previous_source.get("reference_media_ids") == captured["reference_media_ids"]
            )
            if not same_automatic_source:
                raise WorkflowError("shot_version_conflict", "分镜版本已变化，保留原确定视频")
        asset = self.session.scalar(
            select(MediaAsset).where(
                MediaAsset.record_id == record.id, MediaAsset.output_index == 1
            )
        )
        if asset is None or asset.media_type != "video":
            raise WorkflowError("video_not_ready", "生成视频尚未完整保存")
        media = self._require(MediaFile, asset.media_id, for_update=False)
        if (
            media.project_id != task.project_id
            or media.scope_user_id is not None
            or media.created_by != task.initiated_by
        ):
            raise WorkflowError("source_mismatch", "生成视频的归属与任务不一致")
        parsed = MediaAssetApply.model_validate(
            {
                "target": {"type": "shot_video", "id": str(shot.id)},
                "expected_media_id": str(current.media_id) if current else None,
                "expected_row_version": str(shot.row_version),
                "expected_context_hash": digest,
            }
        )
        return self._apply_shot_video(asset, record, parsed)

    def _apply_shot_video(self, asset, record, parsed):
        from short_drama.service.creation.storyboard.videos.video_admission import _video_state
        from short_drama.service.creation.storyboard.videos.video_context import video_context_hash
        from short_drama.service.generations.admission.context import GenerationContextService

        request = record.request_data if record else {}
        native = (request.get("source_snapshot") or {}).get("native_speech")
        if native is not None:
            media = self._require(MediaFile, asset.media_id, for_update=False)
            if not (media.video_metadata or {}).get("native_quality", {}).get("technical_pass"):
                raise WorkflowError(
                    "native_audio_invalid", "原生视频缺少有效对白音轨，不能采用；请核对候选", 422
                )

        target = self._require(ShotScript, parsed.target.id)
        videos = ShotVideoService(self.session, self.settings, self.storage)
        videos.scoped_target(
            target.project_id, target.workspace_id, target.episode_id, target.id, writable=True
        )
        creation, shot, _assets, _snapshot, shot_hash = GenerationContextService(
            self.session
        ).locked_shot_context(parsed.target.id)
        image = self.session.scalar(
            select(ShotImage).where(ShotImage.shot_id == shot.id).with_for_update()
        )
        current = self.session.scalar(
            select(ShotVideo)
            .where(ShotVideo.shot_id == shot.id, ShotVideo.active_slot == 1)
            .with_for_update()
        )
        digest = video_context_hash(
            shot_hash,
            image.media_id if image else None,
            session=self.session,
            shot=shot,
        )

        # Legacy generic adoption also uses this path; context tokens are now required
        # at all entry points, rather than silently bypassing source/version checks.
        if (
            parsed.expected_row_version != shot.row_version
            or parsed.expected_context_hash != digest
        ):
            raise WorkflowError(
                "shot_version_conflict", "分镜、提示词或参考图已变化，请重新核对后采用"
            )
        if (current.media_id if current else None) != parsed.expected_media_id:
            raise WorkflowError("shot_version_conflict", "当前视频已变化，请重新选择")
        source, captured = request.get("source") or {}, request.get("source_snapshot") or {}
        if source.get("scene") == "shot_video":
            if any(
                str(source.get(key)) != str(value)
                for key, value in (
                    ("shot_id", shot.id),
                    ("workspace_id", shot.workspace_id),
                    ("episode_id", shot.episode_id),
                    ("project_id", shot.project_id),
                )
            ):
                raise WorkflowError("source_mismatch", "视频候选不属于当前分镜", 422)
            if not parsed.acknowledge_stale_source and video_source_changed(
                self.session, captured, shot_hash, shot, image, creation.id
            ):
                raise WorkflowError("shot_video_source_changed", "视频来源已变化，请核对后再采用")
        media = self._require(MediaFile, asset.media_id, for_update=False)
        before = _video_state(self.session, shot)
        video = videos.record_result_locked(shot, asset.media_id)
        videos.select_current_locked(shot, video.id, row_version=parsed.expected_row_version)
        if captured.get("native_speech") is not None:
            media.video_metadata = {
                **(media.video_metadata or {}),
                "adopted_native_speech": public_voice_context(captured["native_speech"]),
            }
        self.session.flush()
        return {
            "target": parsed.target.model_dump(mode="json"),
            "media_id": str(asset.media_id),
            "video_id": str(video.id),
            "row_version": str(shot.row_version),
            "context_hash": digest,
            "assistant_adoption_before": before,
            "assistant_adoption_snapshot": _video_state(self.session, shot),
            "assistant_shot_transition": shot_transition(shot, before["row_version"]),
        }
