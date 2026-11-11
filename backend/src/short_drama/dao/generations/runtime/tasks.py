from sqlalchemy import func, select
from sqlalchemy.orm import defer

from short_drama.core.exceptions import BusinessError
from short_drama.dao.base import BaseDAO
from short_drama.domain import AIGenerationRecord, AsyncTask


def source_conditions(record, filters, *, scoped=False):
    scene, identifier = filters.get("source_scene"), filters.get("source_id")
    if scene is not None and scene not in {
        "shot_image",
        "shot_video",
        "script_shots",
        "script_assets",
        "asset_image",
        "character_voice_design",
        "dialogue_audio",
        "dialogue_extract",
    }:
        raise BusinessError("Unsupported source scene")
    if identifier is not None and scene is None:
        raise BusinessError("source_id requires source_scene")
    conditions = []
    if scene:
        conditions.append(record.request_data["source"]["scene"].as_string() == scene)
    if filters.get("episode_number") is not None:
        conditions.append(
            func.coalesce(record.request_data["source"]["episode_number"].as_integer(), 1)
            == filters["episode_number"]
        )
    if identifier:
        field = {
            "shot_image": "shot_id",
            "shot_video": "shot_id",
            "script_shots": "script_id",
            "script_assets": "script_id",
            "asset_image": "asset_id",
            "character_voice_design": "asset_id",
            "dialogue_audio": "shot_id",
            "dialogue_extract": "shot_id",
        }[scene]
        conditions.append(record.request_data["source"][field].as_string() == str(identifier))
    for field in ("project_id", "project_id"):
        if scoped and field == "project_id":
            continue
        if filters.get(field) is not None:
            conditions.append(
                record.request_data["source"][field].as_string() == str(filters[field])
            )
    return conditions


def scope_conditions(model, filters, session):
    actor = session.info.get("actor")
    if not actor:
        return []
    scope = filters.get("resource_scope", "all")
    if scope == "personal":
        return [model.scope_user_id == actor.user_id]
    if filters.get("project_id"):
        return [model.project_id == int(filters["project_id"])]
    if scope == "project":
        return [model.project_id.is_not(None)]
    return []


class AsyncTaskDAO(BaseDAO):
    def __init__(self, session):
        super().__init__(session, AsyncTask)

    def by_key(self, key):
        return self.session.scalar(select(AsyncTask).where(AsyncTask.idempotency_key == key))

    def history(self, filters, offset, limit):
        conditions = source_conditions(
            AIGenerationRecord, filters, scoped=bool(self.session.info.get("actor"))
        )
        conditions.extend(scope_conditions(AsyncTask, filters, self.session))
        for key in ("service_type", "status"):
            if filters.get(key) is not None:
                conditions.append(getattr(AsyncTask, key) == filters[key])
        if filters.get("config_id"):
            conditions.append(AIGenerationRecord.config_id == int(filters["config_id"]))
        if filters.get("created_after"):
            conditions.append(AsyncTask.created_at >= filters["created_after"])
        if filters.get("created_before"):
            conditions.append(AsyncTask.created_at <= filters["created_before"])
        statement = (
            select(AsyncTask, AIGenerationRecord)
            .options(defer(AIGenerationRecord.text_content))
            .join(
                AIGenerationRecord,
                (AIGenerationRecord.task_id == AsyncTask.id) & (AIGenerationRecord.call_no == 1),
            )
            .where(*conditions)
        )
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self.session.execute(
            statement.order_by(AsyncTask.created_at.desc(), AsyncTask.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return rows, total
