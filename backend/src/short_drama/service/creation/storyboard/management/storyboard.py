"""Workspace- and episode-owned storyboard CRUD."""

import hashlib
import json
from collections.abc import Iterable, Mapping

from pydantic import TypeAdapter

from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.dao.creation.storyboard.management.storyboard import (
    ProjectStoryboardDAO,
    advance_shot_version,
    advance_shots_version,
    require_shot_version,
    require_shots_version,
)
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.db.access.identity import scoped_key
from short_drama.domain import ShotScript
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.storyboard.management.storyboard import (
    ShotMutationRead,
    ShotOrderRead,
    ShotPage,
    ShotRead,
    StoryboardCreate,
    StoryboardGeneratedShot,
    StoryboardOrder,
    StoryboardUpdate,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.context import (
    compute_shot_context_hash,
    normalize_shot_context,
)
from short_drama.service.creation.storyboard.videos.video_context import (
    video_context_hash,
    video_source_changed,
)
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.media.files.publication import public_voice_context
from short_drama.service.media.files.storage import StorageService

MAX_ACTIVE_SHOTS = 500
_UNSET = object()


def normalize_creation_key(value: str) -> str:
    key = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(key) <= 128:
        raise BusinessError("Idempotency-Key must contain 1 to 128 characters")
    return key


def storyboard_creation_hash(project_id, workspace_id, episode_id, payload):
    intent = {
        "kind": "shot",
        "project_id": project_id,
        "workspace_id": workspace_id,
        "episode_id": episode_id,
        "payload": payload,
    }
    encoded = json.dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ProjectStoryboardService(BaseService):
    model = ShotScript

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.dao = ProjectStoryboardDAO(session)
        self.settings, self.storage = settings, storage

    def lock_project(self, project_id, *, for_update=True):
        creation = self.dao.scoped_project(parse_identifier(project_id), for_update=for_update)
        return creation

    def list_active_for_update(self, project_id, episode_id):
        return self.dao.list_active_for_update(project_id, episode_id)

    def _scope(self, project_id, workspace_id, episode_id, *, for_update=False):
        project_id, workspace_id, episode_id = map(
            parse_identifier, (project_id, workspace_id, episode_id)
        )
        # Project is the first read in every mutation, including non-HTTP callers.
        creation = self.lock_project(project_id, for_update=for_update)
        require_workspace(self.session, project_id, workspace_id)
        episode = EpisodeDAO(self.session).for_workspace(
            workspace_id, episode_id, for_update=for_update, with_text=False
        )
        if episode is None:
            raise NotFound("分集不存在或已删除")
        return creation, episode

    def _writable(self, creation, episode):
        require_workspace(self.session, creation.id, episode.workspace_id, writable=True)

    def _scoped_shot(self, creation, episode, shot_id, *, for_update=False):
        return self.dao.scoped_shot(
            creation.id,
            episode.workspace_id,
            episode.id,
            parse_identifier(shot_id),
            for_update=for_update,
        )

    def archive_active_locked(self, rows):
        now = utcnow()
        for row in rows:
            row.deleted_at, row.updated_at = now, now
            advance_shot_version(row)
            self.dao.replace_assets(row, [], now)
        self.session.flush()

    def create_generated_locked(self, creation, workspace_id, episode_id, shots: Iterable[Mapping]):
        """Caller holds the Project lock; generation must freeze both stable identities."""
        creation, episode = self._scope(creation.id, workspace_id, episode_id, for_update=True)
        self._writable(creation, episode)
        parsed = TypeAdapter(list[StoryboardGeneratedShot]).validate_python(list(shots))
        if len(parsed) > 100:
            raise WorkflowError("shot_limit_exceeded", "单次最多生成100个分镜", 422)
        active = self.dao.list_active_for_update(creation.id, episode.id)
        if len(active) + len(parsed) > MAX_ACTIVE_SHOTS:
            raise WorkflowError("shot_limit_exceeded", "本集活动分镜最多500个", 422)
        self.dao.require_workspace_assets(
            episode.workspace_id, list({asset_id for item in parsed for asset_id in item.asset_ids})
        )
        rows = [
            self._create_row(creation, episode, len(active) + index, item.model_dump())
            for index, item in enumerate(parsed, 1)
        ]
        if rows:
            advance_shots_version(episode)
            self.session.flush()
        return rows

    def _create_row(self, creation, episode, position, values, *, key=None, digest=None):
        data = {name: values[name] for name in ("script", "title", "shot_size", "duration_ms")}
        row = self.dao.create(
            self._creation_audit(
                data
                | {
                    "project_id": creation.id,
                    "workspace_id": episode.workspace_id,
                    "episode_id": episode.id,
                    "position": position,
                    "details": values.get("details", {}),
                    "source_excerpt": values.get("source_excerpt", ""),
                    "row_version": 1,
                    "creation_key": key,
                    "creation_hash": digest,
                }
            )
        )
        self.dao.replace_assets(row, values["asset_ids"], utcnow())
        self.session.flush()
        return row

    def _context(self, creation, shot, assets=None):
        assets = self.dao.assets(shot.id) if assets is None else assets
        values = {
            "shot_id": shot.id,
            "workspace_id": shot.workspace_id,
            "episode_id": shot.episode_id,
            "script": shot.script,
            "title": shot.title,
            "shot_size": shot.shot_size,
            "details": shot.details,
            "duration_ms": shot.duration_ms,
            "assets": assets,
        }
        return normalize_shot_context(**values), compute_shot_context_hash(**values)

    def get_shot_context(self, project_id, shot_id):
        with self._transaction(read_only=True):
            shot = self._require(ShotScript, shot_id, for_update=False)
            creation, _episode = self._scope(project_id, shot.workspace_id, shot.episode_id)
            context, digest = self._context(creation, shot)
            return {"context": context, "context_hash": digest}

    def _image(self, creation, shot, current_hash, row=_UNSET):
        result = self.dao.image_row(shot.id) if row is _UNSET else row
        if result is None:
            return None
        image, media, media_asset_id = result
        source_hash = image.context_hash
        url = None
        if self.storage is not None and self.settings is not None:
            url = StorageService(self.storage, self.settings).download_url(media.storage_locator)
        return {
            "media_id": str(media.id),
            "media_asset_id": str(media_asset_id) if media_asset_id is not None else None,
            "url": url,
            "width": media.width,
            "height": media.height,
            "layout": image.layout,
            "aspect": image.aspect,
            "resolution": image.resolution,
            "is_stale": source_hash is not None and source_hash != current_hash,
        }

    def _shot(
        self,
        creation,
        shot,
        *,
        assets=None,
        image_row=_UNSET,
        video_row=_UNSET,
        native_speech=_UNSET,
        generation_settings=_UNSET,
        video_generation_settings=_UNSET,
    ):
        from short_drama.ai.prompts.registry import shot_video_system_prompt
        from short_drama.service.creation.sound.voices.context import native_context

        asset_ids = (
            self.dao.asset_ids(shot.id) if assets is None else [asset.id for asset in assets]
        )
        assets = self.dao.assets(shot.id) if assets is None else assets
        _, digest = self._context(creation, shot, assets)
        if image_row is _UNSET:
            image_row = self.dao.image_row(shot.id)
        image = self._image(creation, shot, digest, image_row)
        if native_speech is _UNSET:
            native_speech = native_context(self.session, shot, settings=self.settings)
        video_hash = video_context_hash(
            digest,
            image["media_id"] if image else None,
            session=self.session,
            shot=shot,
            native_speech=native_speech,
        )
        result = self.dao.video_rows([shot.id]).get(shot.id) if video_row is _UNSET else video_row
        video = None
        if result:
            current, media, asset_id, request = result
            captured = (request or {}).get("source_snapshot") or {}
            if "generation_context_hash" in captured:
                stale = video_source_changed(
                    self.session,
                    captured,
                    digest,
                    shot,
                    image_row[0] if image_row else None,
                    creation.id,
                    for_update=False,
                )
            else:
                stale = (
                    captured.get("context_hash") is not None
                    and captured["context_hash"] != video_hash
                )
            actor = self.session.info.get("actor")
            video = {
                "id": str(current.id),
                "media_id": str(media.id),
                "media_asset_id": str(asset_id) if asset_id else None,
                "url": StorageService(self.storage, self.settings).download_url(
                    media.storage_locator
                )
                if self.storage is not None and self.settings is not None
                else None,
                "resolution": ((request or {}).get("parameters") or {}).get("resolution"),
                "duration_ms": media.duration_ms,
                "first_frame_media_id": ((request or {}).get("input") or {}).get(
                    "first_frame_media_id"
                )
                if actor is None or media.created_by == actor.user_id
                else None,
                "is_stale": stale,
            }
        return ShotRead(
            generation_settings=UserCreationDraftService(self.session)
            .summaries_locked(shot.workspace_id, "storyboard_image", [shot.id])
            .get(shot.id)
            if generation_settings is _UNSET
            else generation_settings,
            video_generation_settings=UserCreationDraftService(self.session)
            .summaries_locked(shot.workspace_id, "storyboard_video", [shot.id])
            .get(shot.id)
            if video_generation_settings is _UNSET
            else video_generation_settings,
            id=shot.id,
            project_id=shot.project_id,
            workspace_id=shot.workspace_id,
            episode_id=shot.episode_id,
            position=shot.position,
            title=getattr(shot, "title", "") or "",
            shot_size=getattr(shot, "shot_size", None),
            script=shot.script,
            details=shot.details,
            duration_ms=shot.duration_ms,
            source_excerpt=shot.source_excerpt,
            row_version=shot.row_version,
            asset_ids=asset_ids,
            context_hash=digest,
            image=image,
            has_image=image is not None,
            has_video=video is not None,
            video_system_prompt=shot_video_system_prompt(),
            video_context_hash=video_hash,
            native_speech=public_voice_context(native_speech),
            video=video,
            deleted_at=shot.deleted_at,
        )

    def list(self, project_id, workspace_id, episode_id, offset=0, limit=100):
        with self._transaction(read_only=True):
            return self.list_locked(project_id, workspace_id, episode_id, offset, limit)

    def list_locked(
        self, project_id, workspace_id, episode_id, offset=0, limit=100, *, identifiers=None
    ):
        self.dao.validate_pagination(offset, limit)
        creation, episode = self._scope(project_id, workspace_id, episode_id)
        rows, total = self.dao.list_rows(episode.id, offset, limit, identifiers=identifiers)
        assets_by_shot, images_by_shot = self.dao.list_details([row.id for row in rows])
        videos_by_shot = self.dao.video_rows([row.id for row in rows])
        from short_drama.service.creation.sound.voices.context import native_contexts

        speech = native_contexts(self.session, creation, rows, settings=self.settings)
        draft_service = UserCreationDraftService(self.session)
        shot_ids = [row.id for row in rows]
        summaries = draft_service.summaries_locked(
            episode.workspace_id, "storyboard_image", shot_ids
        )
        video_summaries = draft_service.summaries_locked(
            episode.workspace_id, "storyboard_video", shot_ids
        )
        return ShotPage(
            project_id=creation.id,
            workspace_id=episode.workspace_id,
            episode_id=episode.id,
            shots_version=episode.shots_version,
            items=[
                self._shot(
                    creation,
                    row,
                    assets=assets_by_shot[row.id],
                    image_row=images_by_shot.get(row.id),
                    video_row=videos_by_shot.get(row.id),
                    native_speech=speech[row.id],
                    generation_settings=summaries.get(row.id),
                    video_generation_settings=video_summaries.get(row.id),
                )
                for row in rows
            ],
            total=total,
            offset=offset,
            limit=limit,
        )

    def get(self, project_id, workspace_id, episode_id, shot_id):
        with self._transaction(read_only=True):
            return self.get_locked(project_id, workspace_id, episode_id, shot_id)

    def get_locked(self, project_id, workspace_id, episode_id, shot_id):
        creation, episode = self._scope(project_id, workspace_id, episode_id)
        shot = self._scoped_shot(creation, episode, shot_id)
        return self._shot(creation, shot)

    def create(self, project_id, workspace_id, episode_id, payload, *, idempotency_key):
        data = StoryboardCreate.model_validate(payload).model_dump()
        project_id, workspace_id, episode_id = map(
            parse_identifier, (project_id, workspace_id, episode_id)
        )
        key = scoped_key(self.session, normalize_creation_key(idempotency_key))
        digest = storyboard_creation_hash(project_id, workspace_id, episode_id, data)
        try:
            with self._transaction():
                creation, episode = self._scope(
                    project_id, workspace_id, episode_id, for_update=True
                )
                self._writable(creation, episode)
                replay = self.dao.by_creation_key(key)
                if replay is not None:
                    return self._replay(creation, episode, replay, digest), False
                return self.create_locked(creation, episode, data, key=key, digest=digest), True
        except Conflict:
            with self._transaction():
                creation, episode = self._scope(
                    project_id, workspace_id, episode_id, for_update=True
                )
                self._writable(creation, episode)
                replay = self.dao.by_creation_key(key)
                if replay is None:
                    raise
                return self._replay(creation, episode, replay, digest), False

    def create_locked(self, creation, episode, payload, *, key=None, digest=None):
        data = StoryboardCreate.model_validate(payload).model_dump()
        self._writable(creation, episode)
        require_shots_version(episode, data["shots_version"])
        active = self.dao.list_active_for_update(creation.id, episode.id)
        if len(active) >= MAX_ACTIVE_SHOTS:
            raise WorkflowError("shot_limit_exceeded", "本集活动分镜最多500个", 422)
        self.dao.require_workspace_assets(episode.workspace_id, data["asset_ids"])
        shot = self._create_row(creation, episode, len(active) + 1, data, key=key, digest=digest)
        advance_shots_version(episode)
        self.session.flush()
        return ShotMutationRead(
            shot=self._shot(creation, shot), shots_version=episode.shots_version
        )

    def _replay(self, creation, episode, replay, digest):
        if (replay["workspace_id"], replay["episode_id"], replay["creation_hash"]) != (
            episode.workspace_id,
            episode.id,
            digest,
        ):
            raise WorkflowError("idempotency_conflict", "该幂等键已用于不同的新建请求")
        if replay["deleted_at"] is not None:
            raise WorkflowError("shot_creation_removed", "此分镜已删除，请使用新的幂等键")
        shot = self._scoped_shot(creation, episode, replay["id"])
        return ShotMutationRead(
            shot=self._shot(creation, shot), shots_version=episode.shots_version
        )

    def update(self, project_id, workspace_id, episode_id, shot_id, payload):
        data = self._payload(StoryboardUpdate, payload)
        version = data.pop("row_version")
        with self._transaction():
            creation, episode = self._scope(project_id, workspace_id, episode_id, for_update=True)
            shot = self._scoped_shot(creation, episode, shot_id, for_update=True)
            self._writable(creation, episode)
            self.apply_patch_locked(shot, data, row_version=version)
            return self._shot(creation, shot)

    def apply_patch_locked(self, shot, data, *, row_version):
        require_shot_version(shot, row_version)
        changed = {name: value for name, value in data.items() if getattr(shot, name) != value}
        if changed:
            advance_shot_version(shot)
            self._apply_update(shot, changed)

    def reorder(self, project_id, workspace_id, episode_id, payload):
        data = StoryboardOrder.model_validate(payload)
        with self._transaction():
            creation, episode = self._scope(project_id, workspace_id, episode_id, for_update=True)
            self._writable(creation, episode)
            return self.reorder_locked(creation, episode, data)

    def reorder_locked(self, creation, episode, payload):
        data = StoryboardOrder.model_validate(payload)
        require_shots_version(episode, data.shots_version)
        rows = self.dao.list_active_for_update(creation.id, episode.id)
        identifiers = data.shot_ids
        by_id = {row.id: row for row in rows}
        if any(identifier not in by_id for identifier in identifiers):
            raise NotFound("排序包含不属于本集的分镜")
        if len(identifiers) != len(rows):
            raise WorkflowError("validation_error", "排序必须完整且仅包含本集分镜", 422)
        if identifiers != [row.id for row in rows]:
            self._positions(rows, identifiers)
            advance_shots_version(episode)
            self.session.flush()
        return ShotOrderRead(shots_version=episode.shots_version, ordered_ids=identifiers)

    def _positions(self, rows, identifiers):
        by_id = {row.id: row for row in rows}
        maximum = max((row.position for row in rows), default=0)
        if maximum + len(rows) > 2**32 - 1:
            raise Conflict("Insufficient temporary ordering space")
        for position, identifier in enumerate(identifiers, maximum + 1):
            by_id[identifier].position = position
        self.session.flush()
        for position, identifier in enumerate(identifiers, 1):
            by_id[identifier].position = position
        self.session.flush()

    def delete(self, project_id, workspace_id, episode_id, shot_id, *, row_version, shots_version):
        row_version, shots_version = map(parse_identifier, (row_version, shots_version))
        with self._transaction():
            creation, episode = self._scope(project_id, workspace_id, episode_id, for_update=True)
            shot = self._scoped_shot(creation, episode, shot_id, for_update=True)
            self._writable(creation, episode)
            require_shots_version(episode, shots_version)
            require_shot_version(shot, row_version)
            self.delete_locked(creation, episode, shot)

    def delete_locked(self, creation, episode, shot):
        rows = self.dao.list_active_for_update(creation.id, episode.id)
        remaining = [row for row in rows if row.id != shot.id]
        self.archive_active_locked([shot])
        self._positions(remaining, [row.id for row in remaining])
        advance_shots_version(episode)
        self.session.flush()

    def restore_locked(self, creation, episode, shot, *, position, asset_ids):
        """Restore native membership, order and links after a checked deletion receipt."""
        rows = self.dao.list_active_for_update(creation.id, episode.id)
        shot.position = max((row.position for row in rows), default=0) + 1
        shot.deleted_at, shot.updated_at = None, utcnow()
        advance_shot_version(shot)
        self.session.flush()
        self.dao.require_workspace_assets(episode.workspace_id, asset_ids)
        self.dao.replace_assets(shot, asset_ids, utcnow())
        identifiers = [row.id for row in rows]
        identifiers.insert(position - 1, shot.id)
        self._positions([*rows, shot], identifiers)
        advance_shots_version(episode)
        self.session.flush()
