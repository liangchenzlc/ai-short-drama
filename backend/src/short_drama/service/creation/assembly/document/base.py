from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    Episode,
    ProjectAssembly,
    ProjectAssemblyClip,
    ShotScript,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.storyboard.management.storyboard import (
    ProjectStoryboardService,
)
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.utils.json_digest import digest as digest


class AssemblyServiceBase(BaseService):
    model = ProjectAssembly

    def __init__(self, session, settings=None, storage=None):
        super().__init__(session)
        self.settings, self.storage = settings, storage
        self.storyboard = ProjectStoryboardService(session, settings, storage)

    def _scope(self, project_id, workspace_id, required=True, *, for_update=True):
        creation = self.storyboard.lock_project(project_id, for_update=for_update)
        require_workspace(self.session, creation.id, int(workspace_id))
        statement = (
            select(ProjectAssembly)
            .where(
                ProjectAssembly.project_id == creation.id,
                ProjectAssembly.workspace_id == int(workspace_id),
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        assembly = self.session.scalar(statement)
        if required and assembly is None:
            raise NotFound("尚未创建成片草稿")
        if for_update:
            require_workspace(self.session, creation.id, int(workspace_id), writable=True)
        return creation, assembly

    @staticmethod
    def _clip_key(clip):
        return clip.client_key or str(clip.id)

    def _clips(self, assembly, include_removed=False):
        return list(
            self.session.scalars(
                select(ProjectAssemblyClip)
                .where(ProjectAssemblyClip.assembly_id == assembly.id)
                .where(True if include_removed else ProjectAssemblyClip.removed == 0)
                .order_by(ProjectAssemblyClip.position)
            )
        )

    def _sources(self, creation, workspace_id):
        shots = list(
            self.session.scalars(
                select(ShotScript)
                .join(Episode, Episode.id == ShotScript.episode_id)
                .where(
                    ShotScript.project_id == creation.id,
                    ShotScript.workspace_id == int(workspace_id),
                    ShotScript.deleted_at.is_(None),
                    Episode.deleted_at.is_(None),
                )
                .order_by(Episode.position, ShotScript.position, ShotScript.id)
            )
        )
        ids = [s.id for s in shots]
        assets, images = self.storyboard.dao.list_details(ids)
        videos = self.storyboard.dao.video_rows(ids)
        from short_drama.service.creation.sound.voices.context import native_contexts

        native = native_contexts(self.session, creation, shots, settings=self.settings)
        result = {}
        for shot in shots:
            image = images.get(shot.id)
            video = videos.get(shot.id)
            detail = self.storyboard._shot(
                creation,
                shot,
                assets=assets[shot.id],
                image_row=image,
                video_row=video,
                native_speech=native[shot.id],
            )
            result[shot.id] = {
                "shot_id": str(shot.id),
                "script": shot.script,
                "position": shot.position,
                "archived": shot.deleted_at is not None,
                "media_id": str(video[1].id) if video else None,
                "context_hash": digest(
                    {
                        "video_id": str(video[0].id),
                        "source_snapshot": (video[3] or {}).get("source_snapshot"),
                    }
                )
                if video
                else None,
                "current_hash": detail.video_context_hash,
                "is_stale": detail.video.is_stale if detail.video else True,
                "poster": self._url(image[1]) if image else None,
            }
        return result

    @staticmethod
    def _source_hash(sources, creation):
        return digest(
            {
                "sources": [
                    {k: v for k, v in s.items() if k != "poster"} for s in sources.values()
                ],
            }
        )

    @staticmethod
    def _version(assembly, version):
        if assembly.row_version != int(version):
            raise WorkflowError(
                "assembly_version_conflict", "成片草稿已在其他窗口修改，请保留草稿后重新载入", 409
            )

    def _source_version(self, creation, sources, expected):
        if self._source_hash(sources, creation) != expected:
            raise WorkflowError("assembly_source_changed", "分镜来源已变化，请刷新核对后重试", 409)

    @staticmethod
    def _touch(assembly):
        assembly.row_version += 1
        assembly.updated_at = utcnow()
