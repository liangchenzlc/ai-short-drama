"""Freeze and apply Unicode selections against one stable saved Episode."""

import hashlib

from short_drama.ai.business_prompts import text_messages
from short_drama.ai.prompts.registry import PROMPT_VERSIONS
from short_drama.core.exceptions import WorkflowError
from short_drama.dao.base import BaseDAO
from short_drama.domain import AsyncTask, Project
from short_drama.schemas.creation.writing.script.documents import writing_text
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.generations.admission.project_scope import require_generation_source

WRITING_SCENES = frozenset({"script_rewrite"})


def document_fingerprint(episode):
    return {
        "id": str(episode.id),
        "hash": hashlib.sha256(episode.script.encode("utf-8")).hexdigest(),
    }


class WritingGenerationService:
    def __init__(self, session):
        self.session = session

    def lock_project(self, request):
        return BaseDAO(self.session, Project).get(
            int(request["source"]["project_id"]), for_update=True
        )

    def prepare(self, request):
        source = request["source"]
        _project, episode = require_generation_source(self.session, source)
        if episode.row_version != int(source["row_version"]):
            raise WorkflowError("writing_version_conflict", "正文已变化，请刷新后生成", 409)
        start, end = source["start"], source["end"]
        if end > len(episode.script) or episode.script[start:end] != source["selected_text"]:
            raise WorkflowError("writing_selection_changed", "选中文字已变化，请重新选择", 409)
        source["source_id"] = str(episode.id)
        snapshot = {
            "project_id": source["project_id"],
            "workspace_id": str(episode.workspace_id),
            "episode_id": str(episode.id),
            "source_row_version": str(episode.row_version),
            "target": document_fingerprint(episode),
            "selected_text": source["selected_text"],
            "before": episode.script[max(0, start - 2000) : start],
            "after": episode.script[end : end + 2000],
        }
        instructions = request.pop("instructions", "")
        request["source_snapshot"] = snapshot
        request["business_intent"] = {"instructions": instructions}
        request["template_version"] = PROMPT_VERSIONS[source["scene"]]
        request["input"] = {"messages": text_messages(source["scene"], snapshot, instructions)}
        return request

    def validate_target(self, request):
        creation, episode = require_generation_source(self.session, request["source"])
        snapshot = request["source_snapshot"]
        if (
            document_fingerprint(episode) != snapshot["target"]
            or str(episode.row_version) != snapshot["source_row_version"]
        ):
            raise WorkflowError("writing_target_changed", "目标正文已变化，生成结果未覆盖原文", 409)
        return creation, episode

    def apply(self, record, content):
        creation, episode = self.validate_target(record.request_data)
        task = self.session.get(AsyncTask, record.task_id)
        if task is None or task.cancel_requested or task.status not in {"queued", "running"}:
            raise WorkflowError("generation_cancelled", "任务已停止，正文未被覆盖", 409)
        if task.initiated_by is not None and creation.owner_user_id != task.initiated_by:
            raise WorkflowError("writing_source_inaccessible", "作品归属已变化，正文未被覆盖", 409)
        source = record.request_data["source"]
        start, end = source["start"], source["end"]
        if episode.script[start:end] != source["selected_text"]:
            raise WorkflowError("writing_selection_changed", "原文选区已变化，结果未覆盖", 409)
        content = episode.script[:start] + content + episode.script[end:]
        try:
            writing_text(content)
        except ValueError as error:
            raise WorkflowError("writing_result_too_large", str(error), 422) from error
        before = episode.row_version
        saved = EpisodeService(self.session).patch_locked(
            episode, {"script": content}, row_version=before, change_source="script_rewrite"
        )
        return {
            "kind": source["scene"],
            "schema_version": 1,
            "episode_id": str(episode.id),
            "workspace_id": str(episode.workspace_id),
            "before_row_version": str(before),
            "after_row_version": str(saved.row_version),
            "status": "applied",
        }
