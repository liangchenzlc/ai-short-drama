from sqlalchemy import func, select

from short_drama.domain import (
    Asset,
    Episode,
    ImageGroup,
    ImageGroupItem,
    MediaFile,
    Project,
    ShotAsset,
    ShotScript,
)


class AssetLibraryDAO:
    """Query assets owned directly by one creation."""

    def __init__(self, session):
        self.session = session

    def scope_conditions(self, project_id, workspace_id):
        return [
            Asset.project_id == int(project_id),
            Asset.workspace_id == int(workspace_id),
            Asset.deleted_at.is_(None),
        ]

    def link(self, project_id, workspace_id, asset_id, *, for_update=False):
        statement = select(Asset).where(
            *self.scope_conditions(project_id, workspace_id), Asset.id == asset_id
        )
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(statement)

    def links(
        self,
        project_id,
        workspace_id,
        *,
        asset_kind=None,
        subject_id=None,
        query="",
        offset=0,
        limit=20,
        identifiers=None,
    ):
        conditions = self.scope_conditions(project_id, workspace_id)
        if identifiers is not None:
            conditions.append(Asset.id.in_(identifiers))
        if asset_kind:
            conditions.append(Asset.kind == asset_kind)
        if subject_id is not None:
            conditions.append(Asset.subject_id == subject_id)
        if query:
            conditions.append(Asset.name.contains(query, autoescape=True))
        statement = (
            select(Asset, MediaFile)
            .execution_options(populate_existing=True)
            .outerjoin(MediaFile, MediaFile.id == Asset.media_id)
            .where(*conditions)
        )
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self.session.execute(
            statement.order_by(Asset.position, Asset.id).offset(offset).limit(limit)
        ).all()
        return [(asset, asset, media) for asset, media in rows], total

    def by_media_ids(self, project_id, workspace_id, media_ids):
        scope = self.scope_conditions(project_id, workspace_id)
        assets = {}
        for asset in self.session.scalars(
            select(Asset).where(*scope, Asset.media_id.in_(media_ids)).order_by(Asset.id)
        ):
            assets.setdefault(str(asset.media_id), asset)
        missing = set(map(str, media_ids)) - assets.keys()
        if missing:
            for media_id, asset in self.session.execute(
                select(ImageGroupItem.media_id, Asset)
                .join(ImageGroup, ImageGroup.asset_id == Asset.id)
                .join(ImageGroupItem, ImageGroupItem.group_id == ImageGroup.id)
                .where(*scope, ImageGroupItem.media_id.in_(missing))
                .order_by(Asset.id)
            ):
                assets.setdefault(str(media_id), asset)
        return assets

    def next_position(self, workspace_id):
        assets = Asset.__table__.alias("asset_position")
        value = self.session.scalar(
            select(func.max(assets.c.position))
            .select_from(Project)
            .join(assets, assets.c.project_id == Project.id)
            .where(assets.c.workspace_id == int(workspace_id))
        )
        return (value or 0) + 1

    def reference_count(self, asset_id):
        return self.reference_counts([asset_id])[asset_id]

    def reference_counts(self, asset_ids):
        counts = {asset_id: 0 for asset_id in asset_ids}
        if counts:
            for asset_id, count in self.session.execute(
                select(ShotAsset.asset_id, func.count())
                .join(ShotScript, ShotScript.id == ShotAsset.shot_id)
                .join(Episode, Episode.id == ShotScript.episode_id)
                .where(
                    ShotAsset.asset_id.in_(counts),
                    ShotScript.deleted_at.is_(None),
                    Episode.deleted_at.is_(None),
                )
                .group_by(ShotAsset.asset_id)
            ):
                counts[asset_id] = count
        return counts

    def active_shot_ids(self, project_id, asset_id):
        return list(
            self.session.scalars(
                select(ShotAsset.shot_id)
                .join(ShotScript, ShotScript.id == ShotAsset.shot_id)
                .join(Episode, Episode.id == ShotScript.episode_id)
                .where(
                    ShotScript.project_id == project_id,
                    ShotAsset.asset_id == asset_id,
                    ShotScript.deleted_at.is_(None),
                    Episode.deleted_at.is_(None),
                )
                .order_by(ShotAsset.shot_id)
            )
        )

    def active_shot_links(self, asset):
        return self.session.execute(
            select(ShotAsset, ShotScript)
            .join(ShotScript, ShotScript.id == ShotAsset.shot_id)
            .join(Episode, Episode.id == ShotScript.episode_id)
            .where(
                ShotAsset.asset_id == asset.id,
                ShotAsset.workspace_id == asset.workspace_id,
                ShotScript.workspace_id == asset.workspace_id,
                ShotScript.project_id == asset.project_id,
                ShotScript.deleted_at.is_(None),
                Episode.deleted_at.is_(None),
            )
            .order_by(ShotScript.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()

    def creation(self, key, *, for_update=False):
        statement = select(Asset).where(Asset.creation_key == key)
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self.session.scalar(statement)

    def removed_creation_hash(self, key):
        # 只查询本人项目中已删除作品的幂等信息，不将作品内容重新暴露给调用方。
        removed = Asset.__table__.alias("removed_creation")
        statement = (
            select(removed.c.creation_hash)
            .select_from(Project)
            .join(removed, removed.c.project_id == Project.id)
            .where(removed.c.creation_key == key, removed.c.deleted_at.is_not(None))
            .with_for_update()
        )
        return self.session.scalar(statement)

    def media(self, media_id):
        return self.session.scalar(select(MediaFile).where(MediaFile.id == media_id))

    def project_ids(self, asset_id):
        project_id = self.session.scalar(
            select(Asset.project_id).where(Asset.id == asset_id, Asset.deleted_at.is_(None))
        )
        return {project_id} if project_id is not None else set()
