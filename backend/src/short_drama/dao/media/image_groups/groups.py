from sqlalchemy import func, select

from short_drama.dao.base import BaseDAO
from short_drama.domain import (
    Asset,
    ImageGroup,
    ImageGroupItem,
    ImageOperation,
    Project,
    ShotScript,
)


class ImageGroupDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, ImageGroup)

    def lock_project_for(self, source, identifier):
        """A locking Project lookup precedes ordinary reads, including internal callers."""
        if source in {Asset, ShotScript}:
            query = select(Project).join(source, source.project_id == Project.id)
        else:
            query = select(Project).join(ImageGroup, ImageGroup.project_id == Project.id)
            if source in {ImageGroupItem, ImageOperation}:
                query = query.join(ImageGroupItem, ImageGroupItem.group_id == ImageGroup.id)
            if source is ImageOperation:
                query = query.join(ImageOperation, ImageOperation.item_id == ImageGroupItem.id)
        return self.session.scalar(
            query.where(source.id == identifier)
            .with_for_update(of=Project)
            .execution_options(populate_existing=True)
        )

    def page_for_target(self, kind, identifier, offset, limit):
        field = ImageGroup.asset_id if kind == "asset" else ImageGroup.shot_id
        rows = list(
            self.session.scalars(
                select(ImageGroup)
                .where(field == identifier)
                .order_by(ImageGroup.created_at.desc(), ImageGroup.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        total = self.session.scalar(
            select(func.count()).select_from(ImageGroup).where(field == identifier)
        )
        return rows, total

    def for_target(self, kind, identifier, *, current=False, lock=False):
        field = ImageGroup.asset_id if kind == "asset" else ImageGroup.shot_id
        query = select(ImageGroup).where(field == identifier)
        if current:
            query = query.where(ImageGroup.active_slot == 1)
        query = query.order_by(ImageGroup.created_at.desc(), ImageGroup.id.desc())
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.session.scalars(query)

    def items(self, group_id, *, lock=False):
        query = select(ImageGroupItem).where(ImageGroupItem.group_id == group_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return list(self.session.scalars(query.order_by(ImageGroupItem.output_index)))
