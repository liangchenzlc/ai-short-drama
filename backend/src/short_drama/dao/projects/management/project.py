from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from short_drama.dao.base import BaseDAO
from short_drama.db.access.policies.project_recycle_access import accessing_archived_projects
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


def active_canvas_exists(project_id, *, lock=False):
    # Project-level archive hides these canvases from ordinary ORM reads.
    canvas = ProjectCanvas.__table__.alias("active_canvas")
    query = (
        select(canvas.c.id)
        .where(canvas.c.project_id == project_id, canvas.c.archived_at.is_(None))
        .limit(1)
    )
    return (query.with_for_update(read=True) if lock else query).exists()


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

    def prompt_receipt(self, owner_id: int, key: str):
        # Account-key lookup must still recognize a receipt after its project is archived.
        query = select(
            Project.archived_at, Project.active_workspace_id, Project.prompt_admission
        ).where(Project.owner_user_id == owner_id, Project.prompt_request_key == key)
        if row := self.session.execute(query).one_or_none():
            return row
        with accessing_archived_projects(self.session):
            return self.session.execute(query).one_or_none()

    def has_active_canvas(self, project_id: int, *, lock=False) -> bool:
        return (
            self.session.scalar(
                select(Project.id).where(
                    Project.id == project_id, active_canvas_exists(project_id, lock=lock)
                )
            )
            is not None
        )

    def list_archived(self, offset, limit):
        self.validate_pagination(offset, limit)
        eligible = (
            Project.archived_at.is_not(None),
            or_(Project.workspace_mode == "standard", active_canvas_exists(Project.id)),
        )
        total = self.session.scalar(select(func.count()).select_from(Project).where(*eligible))
        rows = self.session.scalars(
            select(Project)
            .where(*eligible)
            .order_by(Project.archived_at.desc(), Project.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(rows), total

    def covers(self, project_ids: list[int]) -> dict[int, MediaFile]:
        """批量读取每个作品第一张有效分镜当前采用的图片。"""
        if not project_ids:
            return {}
        # 单表分步查询避免 with_loader_criteria 多表联查触发嵌套 IN 子查询组合爆炸。
        workspaces = {
            pid: wid
            for pid, wid in self.session.execute(
                select(Project.id, Project.active_workspace_id).where(Project.id.in_(project_ids))
            )
            if wid is not None
        }
        if not workspaces:
            return {}
        episodes = self.session.execute(
            select(Episode.id, Episode.position).where(
                Episode.workspace_id.in_(list(workspaces.values())),
                Episode.deleted_at.is_(None),
            )
        ).all()
        if not episodes:
            return {}
        ep_pos = {eid: pos for eid, pos in episodes}
        shots = [
            row
            for row in self.session.execute(
                select(
                    ShotScript.id,
                    ShotScript.project_id,
                    ShotScript.workspace_id,
                    ShotScript.episode_id,
                    ShotScript.position,
                ).where(
                    ShotScript.project_id.in_(list(workspaces)),
                    ShotScript.episode_id.in_(list(ep_pos)),
                    ShotScript.deleted_at.is_(None),
                )
            )
            if workspaces.get(row.project_id) == row.workspace_id
        ]
        if not shots:
            return {}
        img_by_shot = {
            (shot_id, pid): media_id
            for shot_id, pid, media_id in self.session.execute(
                select(ShotImage.shot_id, ShotImage.project_id, ShotImage.media_id).where(
                    ShotImage.shot_id.in_([s.id for s in shots])
                )
            )
        }
        best: dict[int, tuple[tuple[int, int, int], int]] = {}
        for shot_id, pid, _wid, eid, spos in shots:
            media_id = img_by_shot.get((shot_id, pid))
            if media_id is None:
                continue
            rank_key = (ep_pos[eid], spos, shot_id)
            if pid not in best or rank_key < best[pid][0]:
                best[pid] = (rank_key, media_id)
        if not best:
            return {}
        by_id = {
            media.id: media
            for media in self.session.scalars(
                select(MediaFile).where(MediaFile.id.in_([mid for _, mid in best.values()]))
            )
        }
        result: dict[int, MediaFile] = {}
        for pid, (_key, mid) in best.items():
            media = by_id.get(mid)
            if media is not None and media.project_id == pid:
                result[pid] = media
        return result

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
