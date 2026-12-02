from sqlalchemy import func, select

from short_drama.dao.base import BaseDAO
from short_drama.dao.generations.runtime.tasks import scope_conditions, source_conditions
from short_drama.domain import AIGenerationRecord, MediaAsset, MediaFile, Project


class MediaAssetDAO(BaseDAO):
    def for_record_output(self, record_id, output_index):
        return self.session.scalar(
            select(MediaAsset).where(
                MediaAsset.record_id == record_id, MediaAsset.output_index == output_index
            )
        )

    def __init__(self, session):
        super().__init__(session, MediaAsset)

    def reference_files(self, media_ids):
        return dict(
            self.session.execute(
                select(MediaFile.id, MediaFile)
                .join(MediaAsset, MediaAsset.media_id == MediaFile.id)
                .where(
                    MediaFile.id.in_(media_ids),
                    MediaAsset.media_type.in_(("image", "video", "audio")),
                )
            ).all()
        )

    def history(self, filters, offset, limit):
        conditions = source_conditions(AIGenerationRecord, filters, scoped=True)
        conditions.extend(scope_conditions(MediaFile, filters, self.session))
        if not self.session.info.get("actor") and filters.get("project_id"):
            conditions.append(MediaFile.project_id == int(filters["project_id"]))
        if filters.get("workspace_mode"):
            conditions.append(
                MediaFile.project_id.in_(
                    select(Project.id).where(Project.workspace_mode == filters["workspace_mode"])
                )
            )
        if filters.get("media_type"):
            conditions.append(MediaAsset.media_type == filters["media_type"])
        elif not filters.get("uploads_only"):
            conditions.append(MediaAsset.media_type != "document")
        if filters.get("uploads_only"):
            conditions.append(MediaAsset.record_id.is_(None))
        if filters.get("name"):
            conditions.append(MediaAsset.name.contains(filters["name"], autoescape=True))
        for key, op in (
            ("created_after", MediaAsset.created_at.__ge__),
            ("created_before", MediaAsset.created_at.__le__),
        ):
            if filters.get(key):
                conditions.append(op(filters[key]))
        statement = (
            select(MediaAsset, AIGenerationRecord, MediaFile)
            .select_from(MediaFile)
            .join(MediaAsset, MediaAsset.media_id == MediaFile.id)
            .outerjoin(AIGenerationRecord, AIGenerationRecord.id == MediaAsset.record_id)
            .where(*conditions)
        )
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self.session.execute(
            statement.order_by(MediaAsset.created_at.desc(), MediaAsset.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return rows, total
