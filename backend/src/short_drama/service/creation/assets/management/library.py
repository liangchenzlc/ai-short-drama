import hashlib
import json

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.base import BaseDAO
from short_drama.dao.creation.assets.management.library import AssetLibraryDAO
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.domain import Asset, Project
from short_drama.schemas.base import UINT64_MAX, parse_identifier
from short_drama.schemas.creation.assets.management.assets import (
    AssetImageRead,
    AssetPatch,
    AssetRead,
)
from short_drama.schemas.creation.assets.management.library import (
    AssetLibraryCreate,
    LibraryAssetRead,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.media.files.storage import StorageService


def creation_fingerprint(project_id, workspace_id, payload):
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(exclude={"model_id", "media_id"})
    values = AssetLibraryCreate.model_validate(payload).model_dump(
        mode="json", exclude={"model_id", "media_id"}
    )
    raw = json.dumps(
        {
            "kind": "asset",
            "project_id": int(project_id),
            "workspace_id": int(workspace_id),
            "asset": values,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class AssetLibraryService(BaseService):
    model = Asset

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.assets = BaseDAO(session, Asset)
        self.library = AssetLibraryDAO(session)
        self.storage = (
            storage
            if callable(getattr(storage, "download_url", None))
            else StorageService(storage, settings)
            if settings is not None and storage
            else None
        )

    def _workspace(self, project_id, workspace_id, *, writable=False):
        return require_workspace(
            self.session,
            parse_identifier(project_id),
            parse_identifier(workspace_id),
            writable=writable,
        )

    def _asset(self, project_id, workspace_id, asset_id, *, for_update=False):
        asset = self.library.link(
            project_id, workspace_id, parse_identifier(asset_id), for_update=for_update
        )
        if asset is None:
            raise NotFound("Asset does not exist in this workspace")
        return asset

    def validate_binding_locked(self, workspace_id, kind, subject_id, *, current_subject_id=None):
        if subject_id is None:
            return
        subject = SubjectDAO(self.session).for_workspace(workspace_id, subject_id, for_update=True)
        if subject is None:
            raise NotFound("Subject does not exist in this workspace")
        if subject.kind != kind:
            raise WorkflowError("subject_kind_mismatch", "Subject kind must match the asset", 422)
        if subject.archived_at is not None and subject.id != current_subject_id:
            raise WorkflowError("subject_archived", "Restore the subject before binding", 409)

    def _url(self, media):
        return self.storage.download_url(media.storage_locator) if self.storage and media else None

    def _read(self, asset, media=None, *, library=False, reference_count=None):
        schema = LibraryAssetRead if library else AssetRead
        values = {
            name: getattr(asset, name)
            for name in schema.model_fields
            if name != "subject" and hasattr(asset, name)
        }
        values["subject"] = (
            SubjectService(self.session)._read(asset.subject) if asset.subject else None
        )
        values["reference_count"] = (
            self.library.reference_count(asset.id) if reference_count is None else reference_count
        )
        values["image"] = (
            AssetImageRead(
                media_id=media.id,
                url=self._url(media) or "",
                width=media.width,
                height=media.height,
            )
            if media
            else None
        )
        return schema.model_validate(values)

    def list(
        self,
        project_id,
        workspace_id,
        *,
        asset_kind=None,
        subject_id=None,
        q="",
        offset=0,
        limit=20,
    ):
        with self._transaction(read_only=True):
            return self.list_locked(
                project_id,
                workspace_id,
                asset_kind=asset_kind,
                subject_id=subject_id,
                q=q,
                offset=offset,
                limit=limit,
            )

    def list_locked(
        self,
        project_id,
        workspace_id,
        *,
        asset_kind=None,
        subject_id=None,
        q="",
        offset=0,
        limit=20,
    ):
        self.assets.validate_pagination(offset, limit)
        workspace = self._workspace(project_id, workspace_id)
        if subject_id is not None:
            subject_id = parse_identifier(subject_id)
        rows, total = self.library.links(
            workspace.project_id,
            workspace.id,
            asset_kind=asset_kind,
            subject_id=subject_id,
            query=q,
            offset=offset,
            limit=limit,
        )
        counts = self.library.reference_counts([asset.id for _link, asset, _media in rows])
        return {
            "items": [
                self._read(asset, media, library=True, reference_count=counts[asset.id])
                for _link, asset, media in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    def create(self, project_id, workspace_id, payload, *, idempotency_key):
        key = idempotency_key.strip() if isinstance(idempotency_key, str) else ""
        if not 1 <= len(key) <= 128:
            raise WorkflowError(
                "validation_error", "Idempotency-Key must contain 1 to 128 characters", 422
            )
        from short_drama.db.access.identity import scoped_key

        key = scoped_key(self.session, key)
        parsed = AssetLibraryCreate.model_validate(payload)
        digest = creation_fingerprint(project_id, workspace_id, parsed)
        try:
            with self._transaction():
                self._require(Project, project_id)
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.library.creation(key, for_update=True)
                if existing is not None:
                    return self._creation_replay(workspace, existing, digest)
                removed_hash = self.library.removed_creation_hash(key)
                if removed_hash is not None:
                    self._removed_replay(removed_hash, digest)
                asset = self.create_locked(workspace.project_id, workspace.id, parsed, key, digest)
                return self._read(asset, library=True), True
        except Conflict:
            with self._transaction():
                self._require(Project, project_id)
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.library.creation(key)
                if existing is None:
                    raise
                return self._creation_replay(workspace, existing, digest)

    def create_locked(self, project_id, workspace_id, parsed, key, digest, *, model_id=None):
        """Caller holds the project lock and has checked writable workspace and intent."""
        values = parsed.model_dump(exclude={"model_id", "media_id"})
        self.validate_binding_locked(workspace_id, values["kind"], values["subject_id"])
        values.update(
            project_id=project_id,
            workspace_id=workspace_id,
            position=self.library.next_position(workspace_id),
            deleted_at=None,
            model_id=model_id,
            media_id=None,
            row_version=1,
            creation_key=key,
            creation_hash=digest,
        )
        if values["position"] > 2**32 - 1:
            raise Conflict("Asset position exhausted")
        from short_drama.db.access.identity import set_scope
        from short_drama.service.creation.assets.management.version import AssetVersionService

        set_scope(self.session, (None, project_id))
        asset = self.assets.create(self._creation_audit(values))
        AssetVersionService(self.session).append_locked(asset, initial=True)
        return asset

    @staticmethod
    def _removed_replay(removed_hash, digest):
        if removed_hash != digest:
            raise WorkflowError(
                "idempotency_conflict", "Idempotency-Key was used for another request"
            )
        raise WorkflowError(
            "asset_creation_removed", "This creation was removed; use a new Idempotency-Key"
        )

    def _creation_replay(self, workspace, existing, digest):
        if existing.workspace_id != workspace.id or existing.creation_hash != digest:
            raise WorkflowError(
                "idempotency_conflict", "Idempotency-Key was used for another request"
            )
        if existing.deleted_at is not None:
            self._removed_replay(existing.creation_hash, digest)
        media = self.library.media(existing.media_id) if existing.media_id else None
        return self._read(existing, media, library=True), False

    def delete(self, project_id, workspace_id, asset_id, row_version):
        row_version = parse_identifier(row_version)
        with self._transaction():
            self._require(Project, project_id)
            self._workspace(project_id, workspace_id)
            asset = self._asset(project_id, workspace_id, asset_id, for_update=True)
            self._workspace(project_id, workspace_id, writable=True)
            self._check_version(asset, row_version)
            self.delete_locked(asset, self.library.active_shot_links(asset))

    def delete_locked(self, asset, affected):
        """Caller holds the asset's Project lock and has checked Workspace and row version."""
        from short_drama.dao.creation.storyboard.management.storyboard import advance_shot_version

        now = utcnow()
        for link, shot in affected:
            self.session.delete(link)
            advance_shot_version(shot)
            shot.updated_at = now
        # References are removed while their asset is still visible to the entity guard.
        self.session.flush()
        self._apply_update(asset, {"deleted_at": now, "row_version": asset.row_version + 1})
        return [shot for _link, shot in affected]

    def get(self, project_id, workspace_id, asset_id):
        with self._transaction(read_only=True):
            self._workspace(project_id, workspace_id)
            asset = self._asset(project_id, workspace_id, asset_id)
            media = self.library.media(asset.media_id) if asset.media_id else None
            return self._read(asset, media)

    def patch(self, project_id, workspace_id, asset_id, payload):
        parsed = AssetPatch.model_validate(payload)
        values = parsed.model_dump(exclude_unset=True, exclude={"row_version"})
        with self._transaction():
            self._require(Project, project_id)
            self._workspace(project_id, workspace_id)
            asset = self._asset(project_id, workspace_id, asset_id, for_update=True)
            self._workspace(project_id, workspace_id, writable=True)
            self._check_version(asset, parsed.row_version)
            from short_drama.service.creation.assets.management.kinds import (
                validate_asset_kind_change,
            )
            from short_drama.service.creation.assets.management.version import AssetVersionService

            validate_asset_kind_change(self.session, asset, values)
            self.validate_binding_locked(
                asset.workspace_id,
                values.get("kind", asset.kind),
                values.get("subject_id", asset.subject_id),
                current_subject_id=asset.subject_id,
            )
            changes = {
                name: value for name, value in values.items() if getattr(asset, name) != value
            }
            self._apply_update(asset, changes | {"row_version": asset.row_version + 1})
            if "subject_id" in changes:
                self.session.expire(asset, ["subject"])
            if changes:
                AssetVersionService(self.session).append_locked(asset)
            media = self.library.media(asset.media_id) if asset.media_id else None
            return self._read(asset, media)

    @staticmethod
    def _check_version(asset, version):
        if asset.row_version != version:
            raise WorkflowError(
                "asset_version_conflict",
                "Asset changed; refresh before saving",
                details={"current_version": asset.row_version},
            )
        if asset.row_version >= UINT64_MAX:
            raise Conflict("Asset version exhausted")
