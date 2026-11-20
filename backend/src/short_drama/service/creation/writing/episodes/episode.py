import hashlib
import json

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.db.access.identity import scoped_key
from short_drama.domain import Episode, Project
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.writing.episodes.episode import (
    EpisodeCreate,
    EpisodeMutationRead,
    EpisodePage,
    EpisodePatch,
    EpisodeRead,
    EpisodeReorder,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.revisions import EpisodeRevisionService


class EpisodeService(BaseService):
    model = Episode
    read_schema = EpisodeRead

    def __init__(self, session):
        super().__init__(session)
        self.dao = EpisodeDAO(session)
        self.revision_service = EpisodeRevisionService(session)

    def list(self, project_id, workspace_id, offset=0, limit=20):
        with self._transaction(read_only=True):
            return self.list_locked(project_id, workspace_id, offset, limit)

    def list_locked(self, project_id, workspace_id, offset=0, limit=20, *, identifiers=None):
        self.dao.validate_pagination(offset, limit)
        workspace = self._workspace(project_id, workspace_id)
        return self._page(workspace, offset, limit, identifiers=identifiers)

    def get(self, project_id, workspace_id, episode_id):
        with self._transaction(read_only=True):
            return self.get_locked(project_id, workspace_id, episode_id)

    def get_locked(self, project_id, workspace_id, episode_id):
        workspace = self._workspace(project_id, workspace_id)
        return self._read(self._episode(workspace.id, episode_id))

    def create(self, project_id, workspace_id, payload, *, idempotency_key):
        values = {"title": "", "outline": "", "script": ""} | self._payload(EpisodeCreate, payload)
        project_id, workspace_id = parse_identifier(project_id), parse_identifier(workspace_id)
        key, digest = self._creation_intent(project_id, workspace_id, values, idempotency_key)
        try:
            with self._transaction():
                self._require(Project, project_id)
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.dao.creation(key)
                if existing is not None:
                    return self._replay(workspace, existing, digest), False
                return self.create_locked(
                    workspace, values, creation_key=key, creation_hash=digest
                ), True
        except Conflict:
            # A globally unique scoped key can race across different project locks.
            with self._transaction():
                self._require(Project, project_id)
                workspace = self._workspace(project_id, workspace_id, writable=True)
                existing = self.dao.creation(key)
                if existing is None:
                    raise
                return self._replay(workspace, existing, digest), False

    def create_locked(self, workspace, values, *, creation_key=None, creation_hash=None):
        """Create validated content inside the caller's project lock and transaction."""
        self._require_collection(workspace, values["episodes_version"])
        episode = self.dao.create(
            self._creation_audit(
                {
                    **{name: values[name] for name in ("title", "outline", "script")},
                    "workspace_id": workspace.id,
                    "position": self.dao.count_active(workspace.id) + 1,
                    "row_version": 1,
                    "shots_version": 1,
                    "creation_key": creation_key,
                    "creation_hash": creation_hash,
                }
            )
        )
        self._advance_collection(workspace)
        return EpisodeMutationRead(
            episode=self._read(episode), episodes_version=workspace.episodes_version
        )

    def patch(self, project_id, workspace_id, episode_id, payload):
        values = self._payload(EpisodePatch, payload)
        version = values.pop("row_version")
        source = values.pop("change_source", "edit")
        with self._transaction():
            self._require(Project, project_id)
            workspace = self._workspace(project_id, workspace_id)
            episode = self._episode(workspace.id, episode_id, for_update=True)
            self._workspace(project_id, workspace_id, writable=True)
            return self.patch_locked(
                episode,
                values,
                row_version=version,
                change_source=None if source == "edit" else source,
            )

    def patch_locked(self, episode, changes, *, row_version, change_source=None):
        """Apply validated fields inside the caller's project lock and transaction."""
        self._require_entity(episode, row_version)
        changed = {
            name: value for name, value in changes.items() if getattr(episode, name) != value
        }
        if changed:
            before_content, before_version = episode.script, episode.row_version
            self._apply_update(episode, changed | {"row_version": before_version + 1})
            if change_source and "script" in changed:
                self.revision_service.append_locked(
                    episode,
                    before_content=before_content,
                    before_version=before_version,
                    source=change_source,
                )
        return self._read(episode)

    def delete(self, project_id, workspace_id, episode_id, *, row_version, episodes_version):
        row_version, episodes_version = (
            parse_identifier(row_version),
            parse_identifier(episodes_version),
        )
        with self._transaction():
            self._require(Project, project_id)
            workspace = self._workspace(project_id, workspace_id)
            episode = self._episode(workspace.id, episode_id, for_update=True)
            self._workspace(project_id, workspace_id, writable=True)
            self.delete_locked(
                workspace, episode, row_version=row_version, episodes_version=episodes_version
            )

    def delete_locked(self, workspace, episode, *, row_version, episodes_version):
        """Remove the native episode and its shots in the caller's transaction."""
        self._require_collection(workspace, episodes_version)
        self._require_entity(episode, row_version)
        removed_position = episode.position
        from short_drama.dao.creation.storyboard.management.storyboard import ProjectStoryboardDAO

        shots = ProjectStoryboardDAO(self.session).delete_episode_shots(episode.id, utcnow())
        self.session.flush()
        self._apply_update(
            episode, {"deleted_at": utcnow(), "row_version": episode.row_version + 1}
        )
        shifted = []
        for remaining in self.dao.ordered_for_update(workspace.id):
            if remaining.position > removed_position:
                before_position = remaining.position
                self.dao.update(remaining, {"position": remaining.position - 1})
                shifted.append(
                    {
                        "id": remaining.id,
                        "row_version": remaining.row_version,
                        "before_position": before_position,
                        "after_position": remaining.position,
                    }
                )
        self._advance_collection(workspace)
        return {"shots": shots, "shifted_episodes": shifted}

    def reorder(self, project_id, workspace_id, payload):
        values = self._payload(EpisodeReorder, payload)
        with self._transaction():
            self._require(Project, project_id)
            workspace = self._workspace(project_id, workspace_id)
            rows = self.dao.ordered_for_update(workspace.id)
            ids = values["episode_ids"]
            by_id = {row.id: row for row in rows}
            if any(identifier not in by_id for identifier in ids):
                raise NotFound("排序包含不属于本工作台的分集")
            self._workspace(project_id, workspace_id, writable=True)
            return self.reorder_locked(
                workspace, rows, episode_ids=ids, episodes_version=values["episodes_version"]
            )

    def restore_locked(self, workspace, episode, position):
        """Restore a receipt-checked deleted episode and its native collection order."""
        rows = self.dao.ordered_for_update(workspace.id)
        maximum = max((row.position for row in rows), default=0)
        self._apply_update(
            episode,
            {
                "deleted_at": None,
                "position": maximum + 1,
                "row_version": episode.row_version + 1,
            },
        )
        ordered = [row.id for row in rows]
        ordered.insert(position - 1, episode.id)
        self.reorder_locked(
            workspace,
            [*rows, episode],
            episode_ids=ordered,
            episodes_version=workspace.episodes_version,
        )
        self._advance_collection(workspace)

    def reorder_locked(self, workspace, rows, *, episode_ids, episodes_version):
        """Reorder resolved native rows in the caller's project lock and transaction."""
        by_id = {row.id: row for row in rows}
        if any(identifier not in by_id for identifier in episode_ids):
            raise NotFound("排序包含不属于本工作台的分集")
        self._require_collection(workspace, episodes_version)
        if len(episode_ids) != len(set(episode_ids)) or set(episode_ids) != set(by_id):
            raise WorkflowError("validation_error", "排序必须完整且每个分集仅出现一次", 422)
        if episode_ids != [row.id for row in rows]:
            maximum = max(row.position for row in rows)
            if maximum + len(rows) > 2**32 - 1:
                raise Conflict("Insufficient temporary ordering space")
            for position, identifier in enumerate(episode_ids, maximum + 1):
                self.dao.update(by_id[identifier], {"position": position})
            for position, identifier in enumerate(episode_ids, 1):
                self.dao.update(by_id[identifier], {"position": position})
            self._advance_collection(workspace)
        return self._page(workspace, 0, len(rows))

    def revisions(self, project_id, workspace_id, episode_id, offset=0, limit=20, revision_id=None):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            workspace = self._workspace(project_id, workspace_id)
            episode = self._episode(workspace.id, episode_id, with_text=False)
            return self.revision_service.read_locked(
                episode.id,
                offset=offset,
                limit=limit,
                revision_id=parse_identifier(revision_id) if revision_id is not None else None,
            )

    def _workspace(self, project_id, workspace_id, *, writable=False):
        return require_workspace(
            self.session,
            parse_identifier(project_id),
            parse_identifier(workspace_id),
            writable=writable,
        )

    def _episode(self, workspace_id, episode_id, *, for_update=False, with_text=True):
        episode = self.dao.for_workspace(
            workspace_id, parse_identifier(episode_id), for_update=for_update, with_text=with_text
        )
        if episode is None:
            raise NotFound("分集不存在或已删除")
        return episode

    def _page(self, workspace, offset, limit, *, identifiers=None):
        return EpisodePage(
            items=self.dao.summaries(workspace.id, offset, limit, identifiers=identifiers),
            total=self.dao.count_active(workspace.id, identifiers=identifiers),
            offset=offset,
            limit=limit,
            episodes_version=workspace.episodes_version,
        )

    def _replay(self, workspace, existing, digest):
        if existing["workspace_id"] != workspace.id or existing["creation_hash"] != digest:
            raise WorkflowError("idempotency_conflict", "该幂等键已用于不同的新建请求")
        if existing["deleted_at"] is not None:
            raise WorkflowError("episode_creation_removed", "此分集已删除，请使用新的幂等键")
        return EpisodeMutationRead(
            episode=self._read(self._episode(workspace.id, existing["id"])),
            episodes_version=workspace.episodes_version,
        )

    def _creation_intent(self, project_id, workspace_id, values, raw_key):
        key = raw_key.strip() if isinstance(raw_key, str) else ""
        if not 1 <= len(key) <= 128:
            raise WorkflowError(
                "validation_error", "Idempotency-Key must contain 1 to 128 characters", 422
            )
        content = json.dumps(
            {
                "kind": "episode",
                "project_id": project_id,
                "workspace_id": workspace_id,
                "payload": values,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return scoped_key(self.session, key), hashlib.sha256(content).hexdigest()

    def _advance_collection(self, workspace):
        workspace.episodes_version += 1
        workspace.updated_at = max(utcnow(), workspace.created_at)
        self.session.flush()

    @staticmethod
    def _require_collection(workspace, version):
        if workspace.episodes_version != version:
            raise WorkflowError("collection_version_conflict", "分集列表已更改，请重新核对", 409)

    @staticmethod
    def _require_entity(episode, version):
        if episode.row_version != version:
            raise WorkflowError("entity_version_conflict", "分集已更改，请重新核对", 409)
