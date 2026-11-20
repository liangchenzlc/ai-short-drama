"""Locked persistence primitives for the creation storyboard aggregate."""

from sqlalchemy import func, select

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.base import BaseDAO
from short_drama.domain.creation.assets.management.assets import Asset
from short_drama.domain.creation.storyboard.images.image import ShotImage
from short_drama.domain.creation.storyboard.management.script import ShotScript
from short_drama.domain.creation.storyboard.references.asset import ShotAsset
from short_drama.domain.creation.storyboard.videos.video import ShotVideo
from short_drama.domain.creation.writing.episodes.episode import Episode
from short_drama.domain.generations.results.records import AIGenerationRecord
from short_drama.domain.media.files.files import MediaFile
from short_drama.domain.media.library.assets import MediaAsset
from short_drama.domain.projects.management.project import Project
from short_drama.schemas.base import UINT64_MAX


def require_shot_version(shot: ShotScript, expected: int) -> None:
    if shot.row_version != expected:
        raise WorkflowError(
            "shot_version_conflict",
            "分镜内容已变化，请刷新后重试",
            details={"current_version": shot.row_version},
        )


def advance_shot_version(shot: ShotScript) -> int:
    if shot.row_version >= UINT64_MAX:
        raise Conflict("Shot version exhausted")
    shot.row_version += 1
    return shot.row_version


def require_shots_version(episode: Episode, expected: int) -> None:
    if episode.shots_version != expected:
        raise WorkflowError(
            "collection_version_conflict",
            "本集分镜列表已变化，请刷新后重试",
            409,
            details={"current_version": episode.shots_version},
        )


def advance_shots_version(episode: Episode) -> int:
    if episode.shots_version >= UINT64_MAX:
        raise Conflict("Shots version exhausted")
    episode.shots_version += 1
    return episode.shots_version


class ProjectStoryboardDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, ShotScript)

    def scoped_project(self, project_id: int, *, for_update=True) -> Project:
        statement = (
            select(Project)
            .where(Project.id == project_id, Project.workspace_mode == "standard")
            .execution_options(populate_existing=True)
        )
        if for_update:
            statement = statement.with_for_update()
        creation = self.session.scalar(statement)
        if creation is None:
            raise NotFound("作品不存在")
        return creation

    def scoped_shot(
        self,
        project_id: int,
        workspace_id: int,
        episode_id: int,
        shot_id: int,
        *,
        for_update=True,
    ) -> ShotScript:
        statement = select(ShotScript).where(
            ShotScript.id == shot_id,
            ShotScript.project_id == project_id,
            ShotScript.workspace_id == workspace_id,
            ShotScript.episode_id == episode_id,
            ShotScript.deleted_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        shot = self.session.scalar(statement)
        if shot is None:
            raise NotFound("分镜不存在或不属于当前作品")
        return shot

    def by_creation_key(self, creation_key: str):
        shots = ShotScript.__table__.alias("shot_creation")
        return (
            self.session.execute(
                select(
                    shots.c.id,
                    shots.c.workspace_id,
                    shots.c.episode_id,
                    shots.c.creation_hash,
                    shots.c.deleted_at,
                )
                .select_from(Project)
                .join(shots, shots.c.project_id == Project.id)
                .where(shots.c.creation_key == creation_key)
                .with_for_update()
            )
            .mappings()
            .first()
        )

    def list_rows(self, episode_id: int, offset: int, limit: int, *, identifiers=None):
        conditions = [
            ShotScript.episode_id == episode_id,
            ShotScript.deleted_at.is_(None),
        ]
        if identifiers is not None:
            conditions.append(ShotScript.id.in_(identifiers))
        ordering = [ShotScript.position, ShotScript.id]
        rows = list(
            self.session.scalars(
                select(ShotScript)
                .where(*conditions)
                .order_by(*ordering)
                .offset(offset)
                .limit(limit)
            )
        )
        total = self.session.scalar(select(func.count()).select_from(ShotScript).where(*conditions))
        return rows, total

    def list_active_for_update(self, project_id: int, episode_id: int) -> list[ShotScript]:
        return list(
            self.session.scalars(
                select(ShotScript)
                .where(
                    ShotScript.project_id == project_id,
                    ShotScript.episode_id == episode_id,
                    ShotScript.deleted_at.is_(None),
                )
                .order_by(ShotScript.position, ShotScript.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def assets(self, shot_id: int) -> list[Asset]:
        return list(
            self.session.scalars(
                select(Asset)
                .join(ShotAsset, ShotAsset.asset_id == Asset.id)
                .where(ShotAsset.shot_id == shot_id, Asset.deleted_at.is_(None))
                .order_by(Asset.id)
            )
        )

    def asset_ids(self, shot_id: int) -> list[int]:
        return list(
            self.session.scalars(
                select(ShotAsset.asset_id)
                .where(ShotAsset.shot_id == shot_id)
                .order_by(ShotAsset.asset_id)
            )
        )

    def require_workspace_assets(self, workspace_id: int, asset_ids: list[int]) -> None:
        if not asset_ids:
            return
        found = set(
            self.session.scalars(
                select(Asset.id).where(
                    Asset.workspace_id == workspace_id,
                    Asset.id.in_(asset_ids),
                    Asset.deleted_at.is_(None),
                )
            )
        )
        if found != set(asset_ids):
            raise NotFound("一个或多个素材不属于此工作台或已删除")

    def replace_assets(self, shot: ShotScript, asset_ids: list[int], now) -> None:
        current = list(self.session.scalars(select(ShotAsset).where(ShotAsset.shot_id == shot.id)))
        requested = set(asset_ids)
        for link in current:
            if link.asset_id not in requested:
                self.session.delete(link)
        links = BaseDAO(self.session, ShotAsset)
        for asset_id in sorted(requested - {link.asset_id for link in current}):
            links.create(
                {
                    "project_id": shot.project_id,
                    "workspace_id": shot.workspace_id,
                    "shot_id": shot.id,
                    "asset_id": asset_id,
                    "created_at": now,
                    "updated_at": now,
                    "created_by": None,
                    "updated_by": None,
                }
            )

    def delete_episode_shots(self, episode_id: int, now) -> list[dict]:
        rows = list(
            self.session.scalars(
                select(ShotScript)
                .where(ShotScript.episode_id == episode_id, ShotScript.deleted_at.is_(None))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        changes = []
        if rows:
            asset_ids = {row.id: [] for row in rows}
            links = list(
                self.session.scalars(
                    select(ShotAsset).where(ShotAsset.shot_id.in_([row.id for row in rows]))
                )
            )
            for link in links:
                asset_ids[link.shot_id].append(link.asset_id)
                self.session.delete(link)
            for row in rows:
                before_version = row.row_version
                row.deleted_at, row.updated_at = now, now
                advance_shot_version(row)
                changes.append(
                    {
                        "id": row.id,
                        "before_row_version": before_version,
                        "after_row_version": row.row_version,
                        "asset_ids": sorted(asset_ids[row.id]),
                    }
                )
        return changes

    def image_row(self, shot_id: int):
        return self.session.execute(
            select(ShotImage, MediaFile, MediaAsset.id)
            .join(MediaFile, MediaFile.id == ShotImage.media_id)
            .outerjoin(MediaAsset, MediaAsset.media_id == MediaFile.id)
            .where(ShotImage.shot_id == shot_id)
        ).first()

    def video_rows(self, shot_ids):
        return (
            {
                video.shot_id: (video, media, asset_id, request)
                for video, media, asset_id, request in self.session.execute(
                    select(ShotVideo, MediaFile, MediaAsset.id, AIGenerationRecord.request_data)
                    .join(MediaFile, MediaFile.id == ShotVideo.media_id)
                    .outerjoin(MediaAsset, MediaAsset.media_id == MediaFile.id)
                    .outerjoin(AIGenerationRecord, AIGenerationRecord.id == MediaAsset.record_id)
                    .where(ShotVideo.shot_id.in_(shot_ids), ShotVideo.active_slot == 1)
                )
            }
            if shot_ids
            else {}
        )

    def list_details(self, shot_ids: list[int]):
        assets = {shot_id: [] for shot_id in shot_ids}
        images = {}
        if not shot_ids:
            return assets, images
        for shot_id, asset in self.session.execute(
            select(ShotAsset.shot_id, Asset)
            .join(Asset, Asset.id == ShotAsset.asset_id)
            .where(ShotAsset.shot_id.in_(shot_ids))
            .order_by(ShotAsset.shot_id, Asset.id)
        ):
            assets[shot_id].append(asset)
        for shot_id, image, media, media_asset_id in self.session.execute(
            select(
                ShotImage.shot_id,
                ShotImage,
                MediaFile,
                MediaAsset.id,
            )
            .join(MediaFile, MediaFile.id == ShotImage.media_id)
            .outerjoin(MediaAsset, MediaAsset.media_id == MediaFile.id)
            .where(ShotImage.shot_id.in_(shot_ids))
        ):
            images[shot_id] = (image, media, media_asset_id)
        return assets, images
