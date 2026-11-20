"""Native video speech: project characters, reviewed dialogue and immutable voice references."""

from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AsyncTask,
    Episode,
    MediaAsset,
    MediaFile,
    Project,
    ShotAsset,
    ShotScript,
)
from short_drama.domain.creation.sound.voices.voices import (
    CharacterVoice,
    ProjectSoundMode,
    ShotDialogue,
)
from short_drama.schemas.base import UINT64_MAX
from short_drama.schemas.creation.sound.voices.voices import (
    NativeDialogueEdit,
    NativeVoiceRead,
    SoundModeEdit,
    VoiceAdopt,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.sound.voices.context import (
    native_context as native_context,
)
from short_drama.service.creation.sound.voices.context import (
    native_contexts as native_contexts,
)
from short_drama.service.creation.sound.voices.context import (
    native_prompt as native_prompt,
)
from short_drama.service.creation.sound.voices.context import (
    project_mode as project_mode,
)
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.media.files.publication import public_voice_context, publish
from short_drama.service.media.files.storage import StorageService
from short_drama.utils.json_digest import digest


class NativeVoiceService(BaseService):
    model = CharacterVoice

    def __init__(self, session, settings, storage=None):
        super().__init__(session)
        self.settings, self.storage = settings, storage

    def _project(self, pid, *, for_update=True):
        if not self.settings.native_video_enabled or not self.settings.audio_production_enabled:
            raise NotFound("角色声音与原生有声视频功能尚未启用")
        return self._require(Project, pid, for_update=for_update)

    def _character(self, pid, workspace_id, cid, *, for_update=True):
        self._project(pid, for_update=for_update)
        require_workspace(self.session, int(pid), int(workspace_id))
        asset = self._require(Asset, cid, for_update=for_update)
        if (
            asset.kind != "character"
            or asset.project_id != int(pid)
            or asset.workspace_id != int(workspace_id)
            or asset.deleted_at is not None
        ):
            raise NotFound("角色不属于当前项目")
        if for_update:
            require_workspace(self.session, int(pid), asset.workspace_id, writable=True)
        return asset

    def _mode(self, workspace_id):
        row = self.session.get(ProjectSoundMode, int(workspace_id))
        return {"mode": row.mode if row else "legacy", "row_version": row.row_version if row else 0}

    def mode(self, pid, workspace_id):
        with self._transaction(read_only=True):
            self._project(pid, for_update=False)
            require_workspace(self.session, int(pid), int(workspace_id))
            return self._mode(workspace_id)

    def set_mode(self, pid, workspace_id, payload):
        data = SoundModeEdit.model_validate(payload)
        with self._transaction():
            self._project(pid)
            require_workspace(self.session, int(pid), int(workspace_id), writable=True)
            row = self.session.get(ProjectSoundMode, int(workspace_id), with_for_update=True)
            if row and row.mode == data.mode:
                return self._mode(workspace_id)
            if data.row_version != (row.row_version if row else 0):
                raise Conflict("制作模式已变化，请刷新")
            if row is None:
                row = ProjectSoundMode(
                    project_id=int(pid),
                    workspace_id=int(workspace_id),
                    mode=data.mode,
                    row_version=1,
                )
                self.session.add(row)
            else:
                row.mode, row.row_version = data.mode, row.row_version + 1
            self.session.flush()
            return self._mode(workspace_id)

    def _records(self, pid, workspace_id, cid):
        return self.session.execute(
            select(AIGenerationRecord, AsyncTask)
            .join(AsyncTask, AsyncTask.id == AIGenerationRecord.task_id)
            .where(
                AIGenerationRecord.request_data["source"]["scene"].as_string()
                == "character_voice_design",
                AIGenerationRecord.request_data["source"]["project_id"].as_string() == str(pid),
                AIGenerationRecord.request_data["source"]["workspace_id"].as_string()
                == str(workspace_id),
                AIGenerationRecord.request_data["source"]["asset_id"].as_string() == str(cid),
            )
            .order_by(AIGenerationRecord.id.desc())
            .limit(100)
        ).all()

    def prepare_design(self, payload):
        source = payload["source"]
        character = self._character(
            source["project_id"], source["workspace_id"], source["asset_id"]
        )
        if character.row_version != int(source["row_version"]):
            raise Conflict("角色已变化，请刷新后生成音色")
        from short_drama.service.generations.admission.task_policy import resume_action

        if any(
            task.status in {"queued", "running"}
            or record.status in {"sent", "unknown"}
            or resume_action(task, record)
            for record, task in self._records(
                source["project_id"], source["workspace_id"], character.id
            )
        ):
            raise WorkflowError(
                "voice_design_active", "该角色已有活动或待恢复音色任务，请先处理原任务", 409
            )
        if not source["voice_prompt"].strip() or not source["preview_text"].strip():
            raise WorkflowError("voice_description_required", "请填写声音描述和试音文本", 422)
        payload["input"] = {
            "voice_prompt": source["voice_prompt"],
            "preview_text": source["preview_text"],
        }
        if "speaker_id" in source:
            payload["input"]["speaker_id"] = source["speaker_id"]
        payload["parameters"] = {}
        payload["source_snapshot"] = {
            "project_id": str(character.project_id),
            "workspace_id": str(character.workspace_id),
            "source_row_version": str(character.row_version),
            "character_id": str(character.id),
            "name": character.name,
        }
        return payload

    def _voices(self, pid, workspace_id, cid):
        from short_drama.service.generations.admission.task_policy import resume_action, safe_error

        binding = self.session.get(CharacterVoice, (int(pid), int(cid)))
        character = self.session.get(Asset, int(cid))
        candidates = []
        for record, task in self._records(pid, workspace_id, cid):
            media = self.session.scalar(
                select(MediaFile)
                .join(MediaAsset, MediaAsset.media_id == MediaFile.id)
                .where(MediaAsset.record_id == record.id)
            )
            voice = (record.response_data or {}).get("voice") or {}
            candidates.append(
                {
                    "record_id": str(record.id),
                    "task_id": str(task.id),
                    "status": task.status,
                    "can_resume": bool(resume_action(task, record)),
                    "error": safe_error(task.error),
                    "voice_id": voice.get("voice_id"),
                    "description": record.request_data["input"]["voice_prompt"],
                    "preview_text": record.request_data["input"]["preview_text"],
                    "media_id": str(media.id) if media else None,
                    "duration_ms": media.duration_ms if media else None,
                    "url": StorageService(self.storage, self.settings).download_url(
                        media.storage_locator
                    )
                    if media and self.storage
                    else None,
                    "adoptable": bool(
                        task.status == "succeeded"
                        and (record.request_data.get("source_snapshot") or {}).get(
                            "source_row_version"
                        )
                        == str(character.row_version)
                        and media
                        and media.checksum_sha256
                        and media.byte_size
                        and media.byte_size <= 10 * 1024**2
                        and voice.get("voice_id")
                        and media.duration_ms
                        and 3000 <= media.duration_ms <= 7500
                    ),
                }
            )
        current_media = (
            self.session.get(MediaFile, binding.media_id) if binding and binding.media_id else None
        )
        own_record = (
            self.session.get(AIGenerationRecord, binding.record_id)
            if binding and binding.record_id
            else None
        )
        return NativeVoiceRead.model_validate(
            {
                "row_version": binding.row_version if binding else 0,
                "record_id": str(binding.record_id) if own_record else None,
                "current_voice": {
                    "media_id": str(current_media.id),
                    "url": StorageService(self.storage, self.settings).download_url(
                        current_media.storage_locator
                    )
                    if self.storage
                    else None,
                    "duration_ms": current_media.duration_ms,
                    "row_version": binding.row_version,
                }
                if current_media
                else None,
                "candidates": candidates,
            }
        ).model_dump()

    def voices(self, pid, workspace_id, cid):
        with self._transaction(read_only=True):
            self._character(pid, workspace_id, cid, for_update=False)
            return self._voices(pid, workspace_id, cid)

    def adopt(self, pid, workspace_id, cid, payload):
        with self._transaction():
            return self.adopt_locked(pid, workspace_id, cid, payload)

    def adopt_locked(self, pid, workspace_id, cid, payload):
        if not self.session.in_transaction():
            raise BusinessError("Voice adoption requires the caller's transaction")
        data = VoiceAdopt.model_validate(payload)
        self._character(pid, workspace_id, cid)
        row = self.session.get(CharacterVoice, (int(pid), int(cid)), with_for_update=True)
        current = self._voices(pid, workspace_id, cid)
        candidate = next(
            (c for c in current["candidates"] if c["record_id"] == str(data.record_id)), None
        )
        if not candidate or not candidate["adoptable"]:
            raise Conflict("请采用当前角色已归档的 3～7.5 秒声音候选")
        if current["record_id"] == data.record_id:
            return current
        if current["row_version"] != data.row_version:
            raise Conflict("角色音色已变化，请刷新后采用")
        if current["row_version"] == UINT64_MAX:
            raise Conflict("角色音色版本已达到上限，无法采用新音色")
        if row is None:
            row = CharacterVoice(project_id=int(pid), asset_id=int(cid), row_version=0)
            self.session.add(row)
        row.record_id, row.media_id = int(data.record_id), int(candidate["media_id"])
        publish(self._require(MediaFile, row.media_id))
        row.row_version += 1
        self.session.flush()
        return self._voices(pid, workspace_id, cid)

    def _shot(self, pid, workspace_id, sid, *, for_update=True):
        creation = self._project(pid, for_update=for_update)
        require_workspace(self.session, creation.id, int(workspace_id))
        shot = self._require(ShotScript, sid, for_update=for_update)
        episode = self.session.get(Episode, shot.episode_id)
        if (
            shot.project_id != creation.id
            or shot.workspace_id != int(workspace_id)
            or shot.deleted_at
            or episode is None
            or episode.deleted_at
        ):
            raise NotFound("分镜不属于当前项目分集")
        if for_update:
            require_workspace(self.session, creation.id, shot.workspace_id, writable=True)
        return shot

    def _dialogue(self, shot):
        row = self.session.get(ShotDialogue, shot.id)
        context = public_voice_context(native_context(self.session, shot, settings=self.settings))
        characters = list(
            self.session.scalars(
                select(Asset)
                .join(ShotAsset, ShotAsset.asset_id == Asset.id)
                .where(
                    ShotAsset.shot_id == shot.id,
                    Asset.kind == "character",
                    Asset.deleted_at.is_(None),
                )
            )
        )
        return {
            "mode": project_mode(self.session, shot.workspace_id, self.settings),
            "row_version": row.row_version if row else 0,
            "document": row.document if row else {"lines": [], "reviewed": False},
            "characters": [{"id": str(a.id), "name": a.name} for a in characters],
            "voices": [{**v, "url": self._voice_url(v)} for v in (context or {}).get("voices", [])],
        }

    def _voice_url(self, voice):
        media = (
            self.session.get(MediaFile, int(voice["media_id"])) if voice.get("media_id") else None
        )
        return (
            StorageService(self.storage, self.settings).download_url(media.storage_locator)
            if media and self.storage
            else None
        )

    def dialogue(self, pid, workspace_id, sid):
        with self._transaction(read_only=True):
            return self._dialogue(self._shot(pid, workspace_id, sid, for_update=False))

    def save_dialogue(self, pid, workspace_id, sid, payload):
        data = NativeDialogueEdit.model_validate(payload)
        with self._transaction():
            row = self.save_dialogue_locked(pid, workspace_id, sid, data)
            return self._dialogue(self.session.get(ShotScript, row.shot_id))

    def save_dialogue_locked(self, pid, workspace_id, sid, payload, *, skip_unchanged=False):
        """调用者持有事务；保留功能准入、本人范围、角色关联及原生对白版本规则。"""
        if not self.session.in_transaction():
            raise BusinessError("Dialogue save requires the caller's transaction")
        data = NativeDialogueEdit.model_validate(payload)
        shot = self._shot(pid, workspace_id, sid)
        row = self.session.get(ShotDialogue, shot.id, with_for_update=True)
        receipt = {"id": data.request_id, "hash": digest(data.model_dump(mode="json"))}
        if row and (row.receipt or {}).get("id") == data.request_id:
            if row.receipt != receipt:
                raise Conflict("保存标识已用于其他对白")
            return row
        if data.row_version != (row.row_version if row else 0):
            raise Conflict("对白已变化，请刷新")
        for line in data.document.lines:
            self._character(pid, workspace_id, line.character_id)
            if not self.session.scalar(
                select(ShotAsset.id).where(
                    ShotAsset.shot_id == shot.id, ShotAsset.asset_id == int(line.character_id)
                )
            ):
                raise Conflict("说话角色必须关联到当前分镜")
        document = data.document.model_dump(mode="json")
        if row is not None and skip_unchanged and row.document == document:
            return row
        if row is not None and row.row_version >= UINT64_MAX:
            raise Conflict("Dialogue version exhausted")
        if row is None:
            row = ShotDialogue(shot_id=shot.id, row_version=0)
            self.session.add(row)
        row.document, row.receipt = document, receipt
        row.row_version += 1
        from short_drama.dao.creation.storyboard.management.storyboard import (
            advance_shot_version,
        )

        advance_shot_version(shot)
        shot.updated_at = utcnow()
        self.session.flush()
        return row
