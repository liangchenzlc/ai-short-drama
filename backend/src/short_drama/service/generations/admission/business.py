"""Persist local business projections; caller owns task fencing and transaction."""

from copy import deepcopy

from sqlalchemy import select

from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AsyncTask,
    Project,
)
from short_drama.schemas.base import parse_identifier
from short_drama.schemas.creation.storyboard.management.results import parse_storyboard_result
from short_drama.schemas.creation.storyboard.management.storyboard import (
    StoryboardResultAdoption,
    StoryboardResultPage,
)
from short_drama.service.base import BaseService, utcnow


class GenerationBusinessService(BaseService):
    model = AsyncTask

    def save_text_result(self, task_id, record_id):
        record = self.session.get(AIGenerationRecord, record_id)
        if record is None or record.task_id != task_id:
            raise WorkflowError("source_missing", "生成记录不存在", 404)
        response = deepcopy(record.response_data or {})
        existing = response.get("business_result")
        if existing:
            return existing
        content = record.text_content or ""
        if not content.strip():
            raise WorkflowError("empty_result", "模型未返回正文", 422)
        if response.get("finish_reason") in {"length", "max_output_tokens"}:
            raise WorkflowError("text_truncated", "模型输出被截断", 422)
        source = record.request_data.get("source") or {}
        from short_drama.service.creation.writing.rewrite.generation import (
            WRITING_SCENES,
            WritingGenerationService,
        )

        if source.get("scene") in WRITING_SCENES:
            try:
                with self.session.begin_nested():
                    result = WritingGenerationService(self.session).apply(record, content)
            except BusinessError as error:
                result = {
                    "kind": source["scene"],
                    "schema_version": 1,
                    "status": "skipped",
                    "code": error.code,
                }
            response["business_result"] = result
            record.response_data = response
            record.updated_at = utcnow()
            self.session.flush()
            return result
        if source.get("scene") != "script_shots":
            return None
        snapshot = record.request_data["source_snapshot"]
        try:
            parsed = parse_storyboard_result(
                content,
                {int(a["id"]) for a in snapshot["assets"]},
                snapshot["content"],
            )
        except ValueError as error:
            code = (
                "unknown_asset_reference"
                if str(error) == "unknown_asset_reference"
                else "invalid_structured_output"
            )
            raise WorkflowError(code, "分镜结果格式不正确，原始文本已保留", 422) from None
        result = {"kind": "script_shots", "schema_version": 1, **parsed, "applied": None}
        response["business_result"] = result
        record.response_data = response
        record.updated_at = utcnow()
        self.session.flush()
        return result

    def storyboard_result_page(self, project_id, generation_id, offset=0, limit=20):
        self.dao.validate_pagination(offset, limit)
        project_id, generation_id = map(parse_identifier, (project_id, generation_id))
        with self._transaction():
            task = self._require(AsyncTask, generation_id, for_update=False)
            record = self.session.scalar(
                select(AIGenerationRecord)
                .where(AIGenerationRecord.task_id == generation_id)
                .order_by(AIGenerationRecord.call_no.desc())
                .limit(1)
            )
            source = (record.request_data.get("source") or {}) if record else {}
            if source.get("scene") != "script_shots" or str(source.get("project_id")) != str(
                project_id
            ):
                raise WorkflowError("not_found", "此生成结果不属于当前作品", 404)
            result = (record.response_data or {}).get("business_result") or {}
            if task.status != "succeeded" or result.get("kind") != "script_shots":
                raise WorkflowError("result_not_ready", "分镜结果尚不可用")
            shots = result.get("shots", [])
            applied = result.get("applied")
            if applied is not None:
                applied = {
                    name: applied[name]
                    for name in StoryboardResultAdoption.model_fields
                    if name in applied
                }
            snapshot_assets = {
                str(asset["id"]): asset
                for asset in (record.request_data.get("source_snapshot") or {}).get("assets", [])
            }
            current_asset_ids = set(
                self.session.scalars(
                    select(Asset.id).where(
                        Asset.project_id == project_id, Asset.deleted_at.is_(None)
                    )
                )
            )
            items = []
            for index, shot in enumerate(shots[offset : offset + limit], offset):
                asset_ids = list(map(str, shot.get("asset_ids", [])))
                items.append(
                    {
                        "position": index + 1,
                        "title": shot.get("title", ""),
                        "shot_size": shot.get("shot_size"),
                        "details": shot.get("details", {}),
                        "script": shot["script"],
                        "duration_ms": shot.get("duration_ms", 3000),
                        "source_excerpt": shot.get("source_excerpt", ""),
                        "story_beat": shot.get("story_beat", ""),
                        "asset_ids": asset_ids,
                        "assets": [
                            {
                                "id": identifier,
                                "kind": snapshot_assets.get(identifier, {}).get("kind"),
                                "name": snapshot_assets.get(identifier, {}).get("name", ""),
                                "available": int(identifier) in current_asset_ids,
                                "snapshot_missing": identifier not in snapshot_assets,
                            }
                            for identifier in asset_ids
                        ],
                    }
                )
            return StoryboardResultPage.model_validate(
                {
                    "generation_id": str(generation_id),
                    "total": len(shots),
                    "total_duration_ms": sum(shot.get("duration_ms", 3000) for shot in shots),
                    "offset": offset,
                    "limit": limit,
                    "applied": applied,
                    "items": items,
                }
            ).model_dump(mode="json")

    def apply_storyboard(self, project_id, generation_id, payload):
        from short_drama.schemas.creation.storyboard.management.adoption import StoryboardApply

        payload = StoryboardApply.model_validate(payload)
        with self._transaction():
            return self.apply_storyboard_locked(project_id, generation_id, payload)

    def apply_storyboard_locked(self, project_id, generation_id, payload):
        """Caller owns the project lock and transaction; adoption and receipt are atomic."""
        from short_drama.dao.creation.storyboard.management.storyboard import require_shots_version
        from short_drama.schemas.creation.storyboard.management.adoption import (
            StoryboardApplied,
            StoryboardApply,
        )
        from short_drama.service.creation.storyboard.management.records import (
            ScriptShotRecordService,
        )
        from short_drama.service.creation.storyboard.management.storyboard import (
            ProjectStoryboardService,
        )
        from short_drama.service.generations.admission.context import GenerationContextService
        from short_drama.service.generations.admission.project_scope import (
            require_generation_source,
        )

        if not self.session.in_transaction():
            raise BusinessError("Native adoption requires an active transaction")
        payload = StoryboardApply.model_validate(payload)
        project_id, generation_id = map(parse_identifier, (project_id, generation_id))
        self._require(Project, project_id)
        task = self._require(AsyncTask, generation_id)
        record = self.session.scalar(
            select(AIGenerationRecord)
            .where(AIGenerationRecord.task_id == generation_id)
            .order_by(AIGenerationRecord.call_no.desc())
            .limit(1)
        )
        source = (record.request_data.get("source") or {}) if record else {}
        if source.get("scene") != "script_shots" or str(source.get("project_id")) != str(
            project_id
        ):
            raise WorkflowError("not_found", "This result does not belong to the project", 404)
        creation, episode = require_generation_source(self.session, source)
        if task.project_id != creation.id or task.initiated_by != creation.owner_user_id:
            raise WorkflowError("source_mismatch", "生成任务与原始目标不一致", 409)
        response = deepcopy(record.response_data or {})
        result = response.get("business_result") or {}
        if task.status != "succeeded" or result.get("kind") != "script_shots":
            raise WorkflowError("result_not_ready", "分镜结果尚不可用", 409)
        applied = result.get("applied")
        if applied:
            if applied["mode"] != payload.mode:
                raise WorkflowError("storyboard_already_applied", "此结果已按其他方式采用", 409)
            return StoryboardApplied.model_validate(
                {
                    "generation_id": generation_id,
                    **{key: value for key, value in applied.items() if key != "applied_at"},
                    "already_applied": True,
                }
            ).model_dump(mode="json")
        GenerationContextService(self.session).validate_dependencies(record.request_data)
        if episode.row_version != payload.row_version:
            raise WorkflowError("episode_version_conflict", "分集正文已变化，请刷新", 409)
        require_shots_version(episode, payload.shots_version)
        before = episode.shots_version
        storyboard = ProjectStoryboardService(self.session)
        if payload.mode == "replace":
            storyboard.archive_active_locked(
                storyboard.list_active_for_update(creation.id, episode.id)
            )
        rows = storyboard.create_generated_locked(
            creation, episode.workspace_id, episode.id, result["shots"]
        )
        ScriptShotRecordService(self.session).record_locked(
            episode,
            rows,
            batch_id=task.id,
            model_id=record.config_id,
            source_row_version=int(record.request_data["source_snapshot"]["source_row_version"]),
            created_by=task.initiated_by,
        )
        applied = {
            "workspace_id": str(episode.workspace_id),
            "episode_id": str(episode.id),
            "mode": payload.mode,
            "shot_ids": [str(row.id) for row in rows],
            "before_shots_version": str(before),
            "after_shots_version": str(episode.shots_version),
            "applied_at": utcnow().isoformat(),
        }
        result["applied"] = applied
        response["business_result"] = result
        record.response_data, record.updated_at = response, utcnow()
        self.session.flush()
        return StoryboardApplied.model_validate(
            {
                "generation_id": generation_id,
                **{key: value for key, value in applied.items() if key != "applied_at"},
                "already_applied": False,
            }
        ).model_dump(mode="json")
