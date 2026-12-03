"""Authorized native reads reuse the workbench services inside the invocation transaction."""

from pydantic import TypeAdapter
from sqlalchemy import select

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.assistant.context.context import AssistantContextDAO
from short_drama.domain import Project
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
from short_drama.schemas.creation.workspaces.changes import workbench_key
from short_drama.service.assistant.context.subject import freeze_subject
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService


def read_current_episode(session, operation, episode, field):
    current = AgentOperation.result["episode"]
    call = session.get(AgentToolCall, operation.tool_call_id)
    return (
        session.scalar(
            select(AgentOperation.id)
            .join(AgentToolCall, AgentToolCall.id == AgentOperation.tool_call_id)
            .where(
                AgentToolCall.turn_id < call.turn_id,
                AgentOperation.run_id == operation.run_id,
                AgentOperation.scope_id == operation.scope_id,
                AgentOperation.input_revision == operation.input_revision,
                AgentOperation.id < operation.id,
                AgentOperation.tool_name == "workbench__read_standard_workspace",
                AgentOperation.status == "succeeded",
                AgentOperation.result["workspace_id"].as_string() == str(episode.workspace_id),
                current["id"].as_string() == str(episode.id),
                current["row_version"].as_string() == str(episode.row_version),
                current[field].as_string() != "",
            )
            .limit(1)
        )
        is not None
    )


def read_standard_workspace_locked(session, identity, values, receipt_id, settings):
    reader = WorkspaceReader(session, identity, values, settings)
    result = reader.read()
    reader.page_text(result)
    return {
        "project_id": str(values.project_id),
        "workspace_id": str(values.workspace_id),
        "query_kind": values.query.kind,
        **result,
        "scope_subjects": reader.subjects,
    }


class WorkspaceReader:
    def __init__(self, session, identity, values, settings):
        self.session, self.identity, self.values, self.settings = (
            session,
            identity,
            values,
            settings,
        )
        target = identity.scope.execution_target or {}
        if (
            identity.source != "assistant"
            or target.get("mode") != "standard"
            or str(values.project_id) != str(target.get("project_id"))
            or str(values.workspace_id) != str(target.get("workspace_id"))
        ):
            raise WorkflowError("business_workspace_scope", "工作台不属于本任务冻结目标", 403)
        self.target = target
        self.workspace = require_workspace(session, values.project_id, values.workspace_id)
        self.allowed = identity.scope.allowed_subjects
        self.whole_workspace = identity.scope.standard_workspace_scope
        self.subjects = []

    def permitted(self, kind, identifier):
        if str(identifier) in self.allowed.get(kind, ()):
            return True
        if kind == "episode" and self.target.get("episode_id"):
            return self.whole_workspace and str(identifier) == str(self.target["episode_id"])
        return self.whole_workspace

    def require(self, kind, identifier):
        if not self.permitted(kind, identifier):
            raise WorkflowError("business_subject_scope", "对象未选入本次调用范围", 403)

    def identifiers(self, kind):
        if self.whole_workspace and (kind != "episode" or not self.target.get("episode_id")):
            return None
        values = {int(value) for value in self.allowed.get(kind, ())}
        if kind == "episode" and self.whole_workspace and self.target.get("episode_id"):
            values.add(int(self.target["episode_id"]))
        return values

    def freeze(self, kind, item, *, episode_id=None, purpose=None, resolved_settings=None):
        reference = TaskSubjectReference(
            project_id=self.values.project_id,
            workspace_id=self.values.workspace_id,
            source_kind="project",
            source_id=str(self.values.project_id),
            kind=kind,
            id=str(item.get("id", self.values.workspace_id)),
            revision=item["row_version"],
            episode_id=episode_id,
            purpose=purpose,
        )
        self.subjects.append(
            freeze_subject(
                AssistantContextDAO(self.session),
                self.identity.actor.user_id,
                reference,
                resolved_settings=resolved_settings,
            )
        )

    def read(self):
        query = self.values.query
        match query.kind:
            case "workspace_context":
                return self.context()
            case "episodes" | "subjects" | "assets" | "shots":
                return self.directory()
            case "generation_settings":
                return self.generation_settings()
            case _:
                return self.object()

    def context(self):
        pid, wid = self.values.project_id, self.values.workspace_id
        result = {
            "workspace": {"id": str(wid), "sequence": self.workspace.sequence},
            "collection_versions": {"episodes_version": str(self.workspace.episodes_version)},
        }
        if self.permitted("workspace", wid):
            result["settings"] = (
                WorkspaceSettingsService(self.session).get_locked(pid, wid).model_dump(mode="json")
            )
            self.freeze("workspace", result["settings"])
        if self.permitted("story", wid):
            result["story"] = (
                StoryDocumentService(self.session).get_locked(pid, wid).model_dump(mode="json")
            )
            self.freeze("story", result["story"])
        if not self.subjects:
            raise WorkflowError("business_subject_scope", "未选入工作台设置或故事文档", 403)
        result["directory_summary"] = self.directory_summary()
        return result

    def directory_summary(self):
        pid, wid = self.values.project_id, self.values.workspace_id
        episodes = EpisodeService(self.session).list_locked(
            pid, wid, limit=1, identifiers=self.identifiers("episode")
        )
        subjects = SubjectService(self.session).list_locked(
            pid, wid, limit=1, identifiers=self.identifiers("subject")
        )
        assets = AssetLibraryService(self.session, self.settings).list_locked(
            pid, wid, limit=1, identifiers=self.identifiers("asset")
        )
        result = {"episodes": episodes.total, "subjects": subjects.total, "assets": assets["total"]}
        if episode_id := self.target.get("episode_id"):
            shots = ProjectStoryboardService(self.session, self.settings).list_locked(
                pid,
                wid,
                episode_id,
                limit=1,
                identifiers=None
                if self.permitted("episode", episode_id)
                else self.identifiers("shot"),
            )
            result["shots"] = shots.total
        return result

    def directory(self):
        query, pid, wid = self.values.query, self.values.project_id, self.values.workspace_id
        kind = {"episodes": "episode", "subjects": "subject", "assets": "asset", "shots": "shot"}[
            query.kind
        ]
        identifiers = self.identifiers(kind)
        match query.kind:
            case "episodes":
                page = (
                    EpisodeService(self.session)
                    .list_locked(pid, wid, query.offset, query.limit, identifiers=identifiers)
                    .model_dump(mode="json")
                )
            case "subjects":
                page = (
                    SubjectService(self.session)
                    .list_locked(
                        pid,
                        wid,
                        query.offset,
                        query.limit,
                        kind=query.subject_kind,
                        archived=query.archived,
                        identifiers=identifiers,
                    )
                    .model_dump(mode="json")
                )
            case "assets":
                page = TypeAdapter(dict).dump_python(
                    AssetLibraryService(self.session, self.settings).list_locked(
                        pid,
                        wid,
                        asset_kind=query.asset_kind,
                        subject_id=query.subject_id,
                        q=query.q,
                        offset=query.offset,
                        limit=query.limit,
                        identifiers=identifiers,
                    ),
                    mode="json",
                )
            case "shots":
                if self.permitted("episode", query.episode_id):
                    identifiers = None
                else:
                    identifiers = {
                        int(value)
                        for value in self.allowed.get("shot", ())
                        if str(
                            self.identity.scope.subject_snapshots.get(f"shot:{value}", {}).get(
                                "episode_id"
                            )
                        )
                        == str(query.episode_id)
                    }
                    if not identifiers:
                        raise WorkflowError("business_subject_scope", "剧集未选入本次调用范围", 403)
                page = (
                    ProjectStoryboardService(self.session, self.settings)
                    .list_locked(
                        pid,
                        wid,
                        query.episode_id,
                        query.offset,
                        query.limit,
                        identifiers=identifiers,
                    )
                    .model_dump(mode="json")
                )
        for item in page["items"]:
            self.freeze(
                kind,
                item,
                episode_id=item["id"] if kind == "episode" else getattr(query, "episode_id", None),
            )
        page["items"] = [_directory_item(kind, item) for item in page["items"]]
        page["next_offset"] = (
            query.offset + len(page["items"])
            if query.offset + len(page["items"]) < page["total"]
            else None
        )
        return page

    def object(self):
        query, pid, wid = self.values.query, self.values.project_id, self.values.workspace_id
        identifier = getattr(query, f"{query.kind}_id")
        if query.kind == "shot":
            if not self.permitted("episode", query.episode_id):
                if str(identifier) not in self.allowed.get("shot", ()):
                    raise WorkflowError("business_subject_scope", "分镜超出本次剧集范围", 403)
        else:
            self.require(query.kind, identifier)
        match query.kind:
            case "episode":
                dto = EpisodeService(self.session).get_locked(pid, wid, identifier)
            case "subject":
                dto = SubjectService(self.session).get_locked(pid, wid, identifier)
            case "asset":
                dto = AssetLibraryService(self.session, self.settings).get_locked(
                    pid, wid, identifier
                )
            case "shot":
                dto = ProjectStoryboardService(self.session, self.settings).get_locked(
                    pid, wid, query.episode_id, identifier
                )
        item = dto.model_dump(mode="json")
        self.freeze(
            query.kind,
            item,
            episode_id=identifier
            if query.kind == "episode"
            else getattr(query, "episode_id", None),
        )
        return {query.kind: item}

    def generation_settings(self):
        query, pid, wid = self.values.query, self.values.project_id, self.values.workspace_id
        service = UserCreationDraftService(self.session)
        ids = list(dict.fromkeys(query.object_ids))
        objects = service.dao.objects_for_scope(pid, wid, ids, query.purpose)
        if objects.keys() != set(ids):
            raise NotFound("生成设置的对象不存在或不属于此工作台")
        for obj in objects.values():
            self.require_generation_settings(obj, query.purpose)
        drafts = service.dao.scoped_batch(self.identity.actor.user_id, wid, ids, query.purpose)
        project = self.session.get(Project, pid)
        result = {}
        for identifier in ids:
            obj, draft = objects[identifier], drafts.get(identifier)
            item = service.generation_settings_read(pid, wid, query.purpose, identifier, draft)
            result[str(identifier)] = item
            if draft is not None:
                self.freeze(
                    "generation_settings",
                    {**item, "id": str(identifier)},
                    episode_id=getattr(obj, "episode_id", None),
                    purpose=query.purpose,
                    resolved_settings=(project, obj, draft),
                )
        return {"generation_settings": result}

    def require_generation_settings(self, obj, purpose):
        key = workbench_key("generation_settings", obj.id, purpose)
        if key in self.identity.scope.subject_snapshots:
            return
        if purpose == "asset_image":
            self.require("asset", obj.id)
        elif not self.permitted("episode", obj.episode_id) and str(obj.id) not in self.allowed.get(
            "shot", ()
        ):
            raise WorkflowError("business_subject_scope", "生成设置的分镜未选入", 403)

    def page_text(self, result):
        pages = {}

        def visit(value, path):
            for key, item in value.items():
                name = f"{path}.{key}" if path else key
                if isinstance(item, dict):
                    visit(item, name)
                elif isinstance(item, str) and (
                    "profile" in path.split(".")
                    or "details" in path.split(".")
                    or key
                    in {
                        "source_text",
                        "logline",
                        "synopsis",
                        "world_background",
                        "global_outline",
                        "outline",
                        "script",
                        "summary",
                        "description",
                        "input_text",
                        "source_excerpt",
                        "video_system_prompt",
                    }
                ):
                    start, limit = self.values.character_offset, self.values.character_limit
                    end = min(start + limit, len(item))
                    value[key] = item[start:end]
                    pages[name] = {
                        "offset": start,
                        "total_characters": len(item),
                        "next_offset": end if end < len(item) else None,
                    }

        visit(result, "")
        if pages:
            result["text_pages"] = pages


def _directory_item(kind, item):
    if kind == "subject":
        return {
            key: item[key]
            for key in ("id", "workspace_id", "kind", "name", "summary", "archived", "row_version")
        }
    if kind == "asset":
        item = {**item}
        if item.get("subject"):
            item["subject"] = _directory_item("subject", item["subject"])
    if kind == "shot":
        return {
            key: item[key]
            for key in (
                "id",
                "workspace_id",
                "episode_id",
                "position",
                "title",
                "shot_size",
                "duration_ms",
                "row_version",
                "asset_ids",
                "image",
                "has_image",
                "has_video",
                "video",
            )
        }
    return item
