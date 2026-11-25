from sqlalchemy import func, select
from sqlalchemy.orm import Session

from short_drama.dao.base import BaseDAO
from short_drama.domain import (
    Episode,
    MediaFile,
    Project,
    ProjectCanvas,
    ProjectWorkspace,
    ShotImage,
    ShotScript,
    User,
)


class ProjectDAO(BaseDAO):
    def __init__(self, session: Session):
        super().__init__(session, Project)

    def lock_creation_owner(self, owner_id: int) -> int | None:
        return self.session.scalar(select(User.id).where(User.id == owner_id).with_for_update())

    def creation_receipt(self, owner_id: int, key: str):
        # A discarded first workspace or archived project must still reserve its creation key.
        workspace = ProjectWorkspace.__table__
        project = Project.__table__
        return self.session.execute(
            select(workspace.c.project_id, workspace.c.creation_hash)
            .select_from(User)
            .join(project, project.c.owner_user_id == User.id)
            .join(workspace, workspace.c.project_id == project.c.id)
            .where(User.id == owner_id, workspace.c.creation_key == key)
        ).one_or_none()

    def lock_all_canvases(self, project_id: int) -> list[ProjectCanvas]:
        """删除整个项目时也锁定已归档画布，阻止旧回收站收据恢复项目。"""
        return list(
            self.session.scalars(
                select(ProjectCanvas)
                .where(ProjectCanvas.project_id == project_id)
                .order_by(ProjectCanvas.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def covers(self, project_ids: list[int]) -> dict[int, MediaFile]:
        """批量读取每个作品第一张有效分镜当前采用的图片。"""
        if not project_ids:
            return {}
        ranked = (
            select(
                ShotScript.project_id,
                ShotImage.media_id,
                func.row_number()
                .over(
                    partition_by=ShotScript.project_id,
                    order_by=(Episode.position, ShotScript.position, ShotScript.id),
                )
                .label("rank"),
            )
            .join(Project, Project.id == ShotScript.project_id)
            .join(Episode, Episode.id == ShotScript.episode_id)
            .join(ShotImage, ShotImage.shot_id == ShotScript.id)
            .join(MediaFile, MediaFile.id == ShotImage.media_id)
            .where(
                ShotScript.project_id.in_(project_ids),
                ShotScript.workspace_id == Project.active_workspace_id,
                ShotScript.deleted_at.is_(None),
                Episode.deleted_at.is_(None),
                ShotImage.project_id == ShotScript.project_id,
                MediaFile.project_id == ShotScript.project_id,
            )
            .subquery()
        )
        rows = self.session.execute(
            select(ranked.c.project_id, MediaFile)
            .join(MediaFile, MediaFile.id == ranked.c.media_id)
            .where(ranked.c.rank == 1)
        )
        return {project_id: media for project_id, media in rows}

    def list_recent(self, offset, limit, query):
        self.validate_pagination(offset, limit)
        conditions = [Project.name.contains(query, autoescape=True)] if query else []
        total = self.session.scalar(select(func.count()).select_from(Project).where(*conditions))
        rows = list(
            self.session.scalars(
                select(Project)
                .where(*conditions)
                .order_by(Project.last_opened_at.desc(), Project.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        return rows, total
