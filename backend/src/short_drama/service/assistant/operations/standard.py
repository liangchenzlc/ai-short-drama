"""Atomic native edits; the invocation owns authority, transaction and replay."""

from difflib import SequenceMatcher

from sqlalchemy import select

from short_drama.ai.prompts.registry import append_asset_prompt_preset
from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain import Episode, EpisodeScriptRevision, Project
from short_drama.schemas.creation.assets.management.assets import AssetPatch
from short_drama.schemas.creation.assets.management.library import AssetLibraryCreate
from short_drama.schemas.creation.workspaces.changes import (
    WorkbenchChange,
    workbench_key,
    workbench_resource_key,
)
from short_drama.service.creation.assets.images.image_context import (
    asset_reference_name,
    mentions_image,
    validate_image_mentions,
)
from short_drama.service.creation.assets.management.assets import AssetService
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.media.image_tools.adoption import image_adoption_state
from short_drama.service.projects.management.project import UNTITLED_PROJECT, ProjectService


def apply_standard_patch_locked(session, identity, values, receipt_id, settings):
    return StandardPatchExecutor(session, identity, values, receipt_id).apply()


class StandardPatchExecutor:
    def __init__(self, session, identity, values, receipt_id):
        if not session.in_transaction():
            raise BusinessError("Standard patch requires the caller's transaction")
        target = identity.scope.execution_target or {}
        if (
            identity.source != "assistant"
            or target.get("mode") != "standard"
            or str(values.project_id) != str(target.get("project_id"))
            or str(values.workspace_id) != str(target.get("workspace_id"))
        ):
            raise WorkflowError("business_workspace_scope", "工作台不属于本任务冻结目标", 403)
        episode_id = getattr(values, "episode_id", None)
        if episode_id is not None and target.get("episode_id") not in (
            None,
            str(episode_id),
        ):
            raise WorkflowError("business_subject_scope", "分集超出任务冻结范围", 403)
        self.session, self.identity, self.values, self.receipt_id = (
            session,
            identity,
            values,
            receipt_id,
        )
        self.episode_id = episode_id
        self.operation = session.info.get("assistant_operation")
        self.target = target
        self.workspace = require_workspace(
            session, values.project_id, values.workspace_id, writable=True
        )
        self.episodes = EpisodeService(session)
        self.subjects, self.assets = SubjectService(session), AssetLibraryService(session)
        self.shots = ProjectStoryboardService(session)
        self.shot_episode = None
        self.versions, self.changes, self.refs, self.resources = {}, [], {}, {}
        self.temporary_ids, self.collections, self.partial_edits = {}, {}, set()
        self.action_index, self.action_total = 0, len(values.actions)

    def apply(self):
        for index, action in enumerate(self.values.actions):
            self.action_index = index
            match action.action:
                case "save_workspace_settings":
                    self.settings(action)
                case "update_story_document":
                    self.story(action)
                case "create_episode":
                    self.create_episode(action)
                case "update_episode":
                    self.update_episode(action)
                case "edit_episode_text":
                    self.edit_episode_text(action)
                case "delete_episode":
                    self.delete_episode(action)
                case "reorder_episodes":
                    self.reorder_episodes(action)
                case "create_subject":
                    self.create_subject(action)
                case "update_subject":
                    self.update_subject(action)
                case "create_asset":
                    self.create_asset(action)
                case "update_asset":
                    self.update_asset(action)
                case "delete_asset":
                    self.delete_asset(action)
                case "create_shot":
                    self.create_shot(action)
                case "update_shot":
                    self.update_shot(action)
                case "delete_shot":
                    self.delete_shot(action)
                case "reorder_shots":
                    self.reorder_shots(action)
                case "set_shot_assets":
                    self.set_shot_assets(action)
                case "save_generation_settings":
                    self.save_generation_settings(action)
                case "clear_current_image":
                    self.clear_current_image(action)
        self._annotate_text_changes()
        summary = WorkbenchChange(
            account_id=self.identity.actor.user_id,
            project_id=self.values.project_id,
            workspace_id=self.values.workspace_id,
            episode_id=self.episode_id,
            source={"kind": "operation", "id": str(self.receipt_id)},
            resources=list(self.resources.values()),
            collections=list(self.collections.values()),
        ).model_dump(mode="json", exclude_none=True)
        return {
            "project_id": str(self.values.project_id),
            "workspace_id": str(self.values.workspace_id),
            "temporary_ids": self.temporary_ids,
            "collection_versions": {
                "episodes_version": str(self.workspace.episodes_version),
                **(
                    {"shots_version": str(self.shot_episode.shots_version)}
                    if self.shot_episode
                    else {}
                ),
            },
            "result_refs": list(self.refs.values()),
            "changes": self.changes,
            "workbench_change": summary,
        }

    @staticmethod
    def _guard_non_empty_clear(before, fields, allow_clear, text_fields):
        if allow_clear:
            return
        for field in text_fields:
            if (
                field in fields
                and isinstance(before.get(field), str)
                and before[field].strip()
                and isinstance(fields[field], str)
                and not fields[field].strip()
            ):
                raise WorkflowError(
                    "text_clear_confirmation_required",
                    (
                        f"字段 {field} 已有内容，不能直接清空；"
                        "若用户明确要求清空请传 allow_clear=true。"
                    ),
                    409,
                )

    def _annotate_text_changes(self):
        text_fields = {"synopsis", "global_outline", "outline", "script", "description"}
        items = {}
        for change in self.changes:
            before, after = change["before"], change["after"]
            if not before:
                continue
            fields = [field for field in after if field in text_fields]
            if not fields:
                continue
            kind, identifier = change["kind"], change["id"]
            episode = self.session.get(Episode, int(identifier)) if kind == "episode" else None
            partial = (kind, identifier) in self.partial_edits
            archived = (
                episode is not None
                and "script" in fields
                and bool((before.get("script") or "").strip())
                and not partial
            )
            item = {
                "fields": fields,
                "mode": "partial" if partial else "replace",
                **({"episode": episode.position} if episode else {}),
            }
            if archived:
                saved = self.session.scalar(
                    select(EpisodeScriptRevision.id).where(
                        EpisodeScriptRevision.episode_id == episode.id,
                        EpisodeScriptRevision.after_version == int(after["row_version"]),
                    )
                )
                if saved is not None:
                    item["archive_id"] = str(saved)
            items[kind, identifier] = item
        for ref in self.refs.values():
            if (ref["kind"], ref["id"]) in items:
                ref["text_change"] = items[ref["kind"], ref["id"]]

    def require(self, kind, identifier):
        scope = self.identity.scope
        if str(identifier) in scope.allowed_subjects.get(kind, ()):
            return
        if scope.standard_workspace_scope:
            if kind != "episode" or not self.target.get("episode_id"):
                return
            if str(identifier) == str(self.target["episode_id"]):
                return
        raise WorkflowError("business_subject_scope", "对象未选入本次调用范围", 403)

    def require_collection(self, *, structural=True):
        if structural and (
            not self.identity.scope.standard_workspace_scope or self.target.get("episode_id")
        ):
            raise WorkflowError("business_subject_scope", "分集集合未选入本次调用范围", 403)
        return self.version(
            "episodes",
            self.workspace.id,
            self.values.episodes_version,
            self.workspace.episodes_version,
            collection=True,
        )

    def version(self, kind, identifier, supplied, current, *, collection=False):
        key = kind, identifier
        initial = self.versions.setdefault(key, current)
        if supplied not in {initial, current}:
            code = "collection_version_conflict" if collection else "entity_version_conflict"
            raise WorkflowError(
                code,
                "内容已更改，请重新核对",
                409,
                details={
                    "action_index": self.action_index,
                    "total_actions": self.action_total,
                    "kind": kind,
                    "id": str(identifier),
                    "supplied_version": str(supplied),
                    "current_version": str(current),
                },
            )
        return current

    def settings(self, action):
        self.require("workspace", self.workspace.id)
        service = WorkspaceSettingsService(self.session)
        row = service._settings(self.values.project_id, self.workspace.id, writable=True)
        fields = action.values.model_dump(exclude_unset=True, exclude={"row_version"})
        keys = set(fields) | ({"planned_episode_count"} if "format" in fields else set())
        before = self.state(row, keys)
        version = self.version(
            "workspace_settings", self.workspace.id, action.values.row_version, row.row_version
        )
        saved = service.patch_locked(row, fields, row_version=version)
        self.record("workspace_settings", self.workspace.id, before, self.state(saved, keys))

    def story(self, action):
        self.require("story", self.workspace.id)
        service = StoryDocumentService(self.session)
        row = service._document(self.values.project_id, self.workspace.id, writable=True)
        fields = action.patch.model_dump(exclude_unset=True, exclude={"row_version"})
        before = self.state(row, fields)
        self._guard_non_empty_clear(
            before, fields, getattr(action, "allow_clear", False), ("synopsis", "global_outline")
        )
        version = self.version(
            "story", self.workspace.id, action.patch.row_version, row.row_version
        )
        saved = service.patch_locked(row, fields, row_version=version)
        self.record("story", self.workspace.id, before, self.state(saved, fields))
        if action.suggested_project_name and any(
            fields[key].strip() and not before[key].strip()
            for key in fields.keys() & {"synopsis", "global_outline"}
        ):
            self.name_untitled_project(action.suggested_project_name)

    def name_untitled_project(self, name):
        project = self.session.get(Project, self.workspace.project_id, with_for_update=True)
        if (
            project.name != UNTITLED_PROJECT
            or project.row_version != 1
            or not project.prompt_request_key
            or project.owner_user_id != self.identity.actor.user_id
        ):
            return
        before = self.state(project, ["name"])
        ProjectService(self.session).rename_locked(project, name)
        self.record("project_name", project.id, before, self.state(project, ["name"]))

    def create_episode(self, action):
        version = self.require_collection()
        before_version = self.workspace.episodes_version
        saved = self.episodes.create_locked(
            self.workspace, action.values.model_dump() | {"episodes_version": version}
        ).episode
        self.temporary_ids[action.key] = str(saved.id)
        self.record(
            "episode",
            saved.id,
            None,
            self.state(saved, ("title", "outline", "script", "position", "shots_version")),
            action="created",
            collection_before=before_version,
        )

    def episode(self, identifier):
        self.require("episode", identifier)
        if self.episode_id is not None and identifier != self.episode_id:
            raise WorkflowError("business_subject_scope", "分集超出本批目标", 403)
        return self.episodes._episode(self.workspace.id, identifier, for_update=True)

    def update_episode(self, action):
        row = self.episode(action.episode_id)
        fields = action.patch.model_dump(
            exclude_unset=True, exclude={"row_version", "change_source"}
        )
        before = self.state(row, fields)
        self._guard_non_empty_clear(
            before, fields, getattr(action, "allow_clear", False), ("outline", "script")
        )
        version = self.version("episode", row.id, action.patch.row_version, row.row_version)
        source = "import" if action.patch.change_source == "import" else "assistant"
        saved = self.episodes.patch_locked(
            row,
            fields,
            row_version=version,
            change_source=source,
        )
        self.record("episode", row.id, before, self.state(saved, fields))

    def edit_episode_text(self, action):
        row = self.episode(action.episode_id)
        field = action.field
        current = getattr(row, field) or ""
        version = self.version("episode", row.id, action.row_version, row.row_version)
        old_text, new_text = action.old_text, action.new_text
        if "\r\n" in current and "\r\n" not in old_text and "\n" in old_text:
            crlf_old = old_text.replace("\n", "\r\n")
            if crlf_old in current:
                old_text = crlf_old
                new_text = new_text.replace("\r\n", "\n").replace("\n", "\r\n")
        prefix = (
            f"第 {self.action_index + 1}/{self.action_total} 个动作："
            if self.action_total > 1
            else ""
        )
        base_details = {
            "action_index": self.action_index,
            "total_actions": self.action_total,
            "episode_id": str(row.id),
            "field": field,
            "row_version": str(row.row_version),
        }
        if action.span is not None:
            start, end = action.span.start, action.span.end
            if end > len(current) or current[start:end] != old_text:
                raise WorkflowError(
                    "text_span_mismatch",
                    f"{prefix}选区原文与当前版本不一致，请核对最新正文后重试。",
                    409,
                    details={
                        **base_details,
                        "span": {"start": start, "end": end},
                        "expected_preview": _text_preview(old_text, 200),
                        "actual_text_preview": _text_preview(
                            current[start : min(len(current), end + 40)], 200
                        ),
                    },
                )
            updated = current[:start] + new_text + current[end:]
        else:
            count = current.count(old_text)
            if count == 0:
                raise WorkflowError(
                    "text_not_found",
                    f"{prefix}当前正文中未找到 old_text，请核对原文后重试。",
                    409,
                    details={
                        **base_details,
                        "old_text_preview": _text_preview(old_text, 200),
                        "nearest_match": _nearest_text_match(current, old_text),
                    },
                )
            if count > 1:
                raise WorkflowError(
                    "text_ambiguous",
                    (
                        f"{prefix}old_text 在正文中出现了 {count} 次，"
                        "请补充更多前后文使其唯一匹配，或提供 span。"
                    ),
                    409,
                    details={
                        **base_details,
                        "occurrences": count,
                        "old_text_preview": _text_preview(old_text, 200),
                        "match_previews": _ambiguous_match_previews(current, old_text),
                    },
                )
            updated = current.replace(old_text, new_text, 1)
        if current.strip() and not updated.strip():
            raise WorkflowError(
                "text_clear_confirmation_required",
                (
                    f"局部编辑不能将整段 {field} 清空；"
                    "确需清空请用 update_episode 并传 allow_clear=true。"
                ),
                409,
            )
        before = self.state(row, (field,))
        saved = self.episodes.patch_locked(
            row,
            {field: updated},
            row_version=version,
            change_source="assistant",
        )
        self.partial_edits.add(("episode", str(row.id)))
        self.record("episode", row.id, before, self.state(saved, (field,)))

    def delete_episode(self, action):
        collection_version = self.require_collection(structural=False)
        row = self.episode(action.episode_id)
        version = self.version("episode", row.id, action.row_version, row.row_version)
        before = self.state(row, ("position", "shots_version")) | {"deleted": False}
        before_version = self.workspace.episodes_version
        effects = self.episodes.delete_locked(
            self.workspace, row, row_version=version, episodes_version=collection_version
        )
        self.record(
            "episode",
            row.id,
            before,
            self.state(row, ("position", "shots_version")) | {"deleted": True},
            action="deleted",
            collection_before=before_version,
        )
        self.changes[-1]["deleted_shots"] = [
            {
                "kind": "shot",
                "id": str(shot["id"]),
                "episode_id": str(row.id),
                "before": {
                    "row_version": str(shot["before_row_version"]),
                    "deleted": False,
                    "asset_ids": [str(identifier) for identifier in shot["asset_ids"]],
                },
                "after": {
                    "row_version": str(shot["after_row_version"]),
                    "deleted": True,
                    "asset_ids": [],
                },
            }
            for shot in effects["shots"]
        ]
        for shifted in effects["shifted_episodes"]:
            self.record(
                "episode",
                shifted["id"],
                {
                    "row_version": str(shifted["row_version"]),
                    "position": shifted["before_position"],
                },
                {"row_version": str(shifted["row_version"]), "position": shifted["after_position"]},
                action="reordered",
                collection_before=before_version,
                resource=False,
            )
        self.collections["shots", row.id] = {
            "kind": "shots",
            "episode_id": str(row.id),
            "version": str(row.shots_version),
        }

    def reorder_episodes(self, action):
        version = self.require_collection()
        rows = self.episodes.dao.ordered_for_update(self.workspace.id)
        before = {row.id: self.state(row, ("position",)) for row in rows}
        before_version = self.workspace.episodes_version
        self.episodes.reorder_locked(
            self.workspace, rows, episode_ids=action.episode_ids, episodes_version=version
        )
        for row in rows:
            self.record(
                "episode",
                row.id,
                before[row.id],
                self.state(row, ("position",)),
                action="reordered",
                collection_before=before_version,
                resource=False,
            )

    def require_creation(self):
        if not self.identity.scope.standard_workspace_scope:
            raise WorkflowError("business_subject_scope", "工作台新增未选入本次调用范围", 403)

    def resolve(self, kind, reference):
        if isinstance(reference, str):
            return int(self.temporary_ids[reference[1:]])
        self.require(kind, reference)
        return reference

    def create_subject(self, action):
        self.require_creation()
        saved = self.subjects.create_locked(self.workspace, action.values.model_dump())
        self.temporary_ids[action.key] = str(saved.id)
        self.record(
            "subject",
            saved.id,
            None,
            self.state(
                saved,
                (
                    "kind",
                    "name",
                    "summary",
                    "description",
                    "profile",
                    "archived",
                ),
            ),
            action="created",
        )
        self.collections["subjects"] = {"kind": "subjects"}

    def update_subject(self, action):
        identifier = self.resolve("subject", action.subject)
        row = self.subjects._subject(self.workspace.id, identifier, for_update=True)
        fields = action.patch.model_dump(exclude_unset=True, exclude={"row_version"})
        before = self.state(self.subjects._read(row), fields)
        self._guard_non_empty_clear(
            before, fields, getattr(action, "allow_clear", False), ("description",)
        )
        version = self.version("subject", row.id, action.patch.row_version, row.row_version)
        saved = self.subjects.patch_locked(row, fields.copy(), row_version=version)
        self.record("subject", row.id, before, self.state(saved, fields))
        self.collections["subjects"] = {"kind": "subjects"}

    def asset_values(self, content, schema):
        fields = content.model_dump(exclude_unset=True)
        if fields.get("subject_id") is not None:
            fields["subject_id"] = self.resolve("subject", content.subject_id)
        return schema.model_validate(fields)

    def create_asset(self, action):
        self.require_creation()
        parsed = self.asset_values(action.values, AssetLibraryCreate)
        row = self.assets.create_locked(self.values.project_id, self.workspace.id, parsed)
        self.temporary_ids[action.key] = str(row.id)
        self.record(
            "asset",
            row.id,
            None,
            self.state(
                row,
                (
                    "kind",
                    "name",
                    "subject_id",
                ),
            ),
            action="created",
        )
        self.collections["assets"] = {"kind": "assets"}

    def asset(self, reference):
        identifier = self.resolve("asset", reference)
        return self.assets._asset(
            self.values.project_id, self.workspace.id, identifier, for_update=True
        )

    def update_asset(self, action):
        row = self.asset(action.asset)
        patch = self.asset_values(action.patch, AssetPatch)
        fields = patch.model_dump(exclude_unset=True, exclude={"row_version"})
        before = self.state(row, fields)
        version = self.version("asset", row.id, patch.row_version, row.row_version)
        AssetService(self.session).apply_patch_locked(row, fields, version)
        self.record("asset", row.id, before, self.state(row, fields))
        if "name" in fields:
            self.collections["assets"] = {"kind": "assets"}

    def delete_asset(self, action):
        from short_drama.dao.creation.storyboard.management.storyboard import ProjectStoryboardDAO

        row = self.asset(action.asset)
        version = self.version("asset", row.id, action.row_version, row.row_version)
        self.assets._check_version(row, version)
        affected = self.assets.library.active_shot_links(row)
        shots = ProjectStoryboardDAO(self.session)
        before_shots = {
            shot.id: self.state(shot, ())
            | {"asset_ids": [str(i) for i in shots.asset_ids(shot.id)]}
            for _link, shot in affected
        }
        before = self.state(row, ("kind", "name", "subject_id")) | {"deleted": False}
        self.assets.delete_locked(row, affected)
        self.record(
            "asset",
            row.id,
            before,
            self.state(row, ("kind", "name", "subject_id")) | {"deleted": True},
            action="deleted",
        )
        deleted = self.changes[-1]
        deleted["affected_shots"] = []
        for _link, shot in affected:
            after = self.state(shot, ()) | {"asset_ids": [str(i) for i in shots.asset_ids(shot.id)]}
            self.record("shot", shot.id, before_shots[shot.id], after, episode_id=shot.episode_id)
            deleted["affected_shots"].append(self.changes.pop())
        self.collections["assets"] = {"kind": "assets"}

    def shot_scope(self, *, container=False):
        creation, episode = self.shots._scope(
            self.values.project_id, self.workspace.id, self.episode_id, for_update=True
        )
        self.shots._writable(creation, episode)
        if container:
            self.require("episode", episode.id)
        self.shot_episode = episode
        return creation, episode

    def _guard_shot_source_read(self, episode, source_excerpt):
        if not (source_excerpt and source_excerpt.strip()) or self.operation is None:
            return
        from short_drama.service.assistant.operations.workspace import read_current_episode

        if not read_current_episode(self.session, self.operation, episode, "script"):
            raise WorkflowError(
                "standard_source_required",
                "拆镜引用原文前，请先读取当前版本的本集剧本正文。",
                409,
            )

    def shot(self, reference, *, settings_selected=False):
        creation, episode = self.shot_scope()
        if isinstance(reference, str):
            identifier = self.resolve("shot", reference)
        else:
            identifier = reference
            if (
                not settings_selected
                and not self.identity.scope.standard_workspace_scope
                and str(episode.id) not in self.identity.scope.allowed_subjects.get("episode", ())
            ):
                self.require("shot", identifier)
        return self.shots._scoped_shot(creation, episode, identifier, for_update=True)

    def shot_collection_version(self, episode):
        return self.version(
            "shots", episode.id, self.values.shots_version, episode.shots_version, collection=True
        )

    def shot_state(self, row):
        return self.state(
            row,
            (
                "title",
                "script",
                "shot_size",
                "details",
                "duration_ms",
                "source_excerpt",
                "position",
            ),
        ) | {"asset_ids": [str(identifier) for identifier in self.shots.dao.asset_ids(row.id)]}

    def create_shot(self, action):
        creation, episode = self.shot_scope(container=True)
        self._guard_shot_source_read(episode, action.values.source_excerpt)
        version = self.shot_collection_version(episode)
        before_version = episode.shots_version
        fields = action.values.model_dump()
        fields["asset_ids"] = [self.resolve("asset", ref) for ref in action.values.asset_ids]
        saved = self.shots.create_locked(
            creation, episode, fields | {"shots_version": version}
        ).shot
        row = self.shots._scoped_shot(creation, episode, saved.id, for_update=True)
        self.temporary_ids[action.key] = str(row.id)
        self.record(
            "shot",
            row.id,
            None,
            self.shot_state(row),
            action="created",
            episode_id=episode.id,
            collection_before=before_version,
            collection_kind="shots",
        )

    def update_shot(self, action):
        row = self.shot(action.shot)
        fields = action.patch.model_dump(exclude_unset=True, exclude={"row_version"})
        if "source_excerpt" in fields:
            self._guard_shot_source_read(self.shot_episode, fields["source_excerpt"])
        before = self.state(row, fields)
        version = self.version("shot", row.id, action.patch.row_version, row.row_version)
        self.shots.apply_patch_locked(row, fields, row_version=version)
        self.record("shot", row.id, before, self.state(row, fields), episode_id=row.episode_id)

    def delete_shot(self, action):
        row = self.shot(action.shot)
        creation, episode = self.shot_scope()
        self.shot_collection_version(episode)
        version = self.version("shot", row.id, action.row_version, row.row_version)
        from short_drama.dao.creation.storyboard.management.storyboard import require_shot_version

        require_shot_version(row, version)
        rows = self.shots.dao.list_active_for_update(creation.id, episode.id)
        before_positions = {shot.id: self.state(shot, ("position",)) for shot in rows}
        before = self.shot_state(row) | {"deleted": False}
        before_version = episode.shots_version
        self.shots.delete_locked(creation, episode, row)
        self.record(
            "shot",
            row.id,
            before,
            self.shot_state(row) | {"deleted": True},
            action="deleted",
            episode_id=episode.id,
            collection_before=before_version,
            collection_kind="shots",
        )
        for shifted in rows:
            if shifted.id != row.id:
                self.record(
                    "shot",
                    shifted.id,
                    before_positions[shifted.id],
                    self.state(shifted, ("position",)),
                    action="reordered",
                    episode_id=episode.id,
                    resource=False,
                )

    def reorder_shots(self, action):
        creation, episode = self.shot_scope(container=True)
        version = self.shot_collection_version(episode)
        rows = self.shots.dao.list_active_for_update(creation.id, episode.id)
        before = {row.id: self.state(row, ("position",)) for row in rows}
        before_version = episode.shots_version
        identifiers = [
            int(self.temporary_ids[ref[1:]]) if isinstance(ref, str) else ref
            for ref in action.shot_ids
        ]
        self.shots.reorder_locked(
            creation, episode, {"shot_ids": identifiers, "shots_version": version}
        )
        for row in rows:
            self.record(
                "shot",
                row.id,
                before[row.id],
                self.state(row, ("position",)),
                action="reordered",
                episode_id=episode.id,
                collection_before=before_version,
                collection_kind="shots",
                resource=False,
            )

    def set_shot_assets(self, action):
        row = self.shot(action.shot)
        fields = {"asset_ids": [str(identifier) for identifier in self.shots.dao.asset_ids(row.id)]}
        before = self.state(row, ()) | fields
        version = self.version("shot", row.id, action.row_version, row.row_version)
        identifiers = [self.resolve("asset", ref) for ref in action.asset_ids]
        from short_drama.schemas.creation.storyboard.references.asset import ShotAssetsReplace

        parsed = ShotAssetsReplace(row_version=version, asset_ids=identifiers)
        ShotAssetService(self.session).replace_locked(row, parsed.asset_ids, row_version=version)
        after = self.state(row, ()) | {
            "asset_ids": [str(identifier) for identifier in self.shots.dao.asset_ids(row.id)]
        }
        self.record("shot", row.id, before, after, episode_id=row.episode_id)

    def save_generation_settings(self, action):
        kind = "asset" if action.purpose == "asset_image" else "shot"
        settings_selected = (
            workbench_key("generation_settings", action.object, action.purpose)
            in self.identity.scope.subject_snapshots
        )
        if kind == "shot":
            row = self.shot(action.object, settings_selected=settings_selected)
        elif settings_selected:
            row = self.assets._asset(
                self.values.project_id, self.workspace.id, action.object, for_update=True
            )
        else:
            row = self.asset(action.object)
        service = UserCreationDraftService(self.session)
        before = service.generation_settings_locked(
            self.values.project_id, self.workspace.id, action.purpose, row.id
        )
        values = action.values
        if action.purpose != "storyboard_video":
            values = self.image_settings_values(action, row, before)
        overwrite = getattr(action, "overwrite_prompt", False)
        if (
            "input_text" in values.model_fields_set
            and before["input_text"].strip()
            and values.input_text != before["input_text"]
            and not overwrite
        ):
            raise WorkflowError(
                "generation_prompt_preserved",
                (
                    "目标已有非空提示词，默认保留。"
                    "若用户明确要求改写，请核对当前提示词后传 overwrite_prompt=true。"
                ),
                409,
                details={"current_prompt": before["input_text"][:500]},
            )
        current = int(before["row_version"]) if before["row_version"] else None
        version = self.version(
            ("generation_settings", action.purpose), row.id, values.row_version, current
        )
        service.save_for_scope_locked(
            self.values.project_id,
            self.workspace.id,
            action.purpose,
            row.id,
            values.model_copy(update={"row_version": version}),
        )
        after = service.generation_settings_locked(
            self.values.project_id, self.workspace.id, action.purpose, row.id
        )
        target = {"kind": kind, "id": str(row.id), "purpose": action.purpose}
        self.record(
            "generation_settings",
            row.id,
            before if current else None,
            after,
            episode_id=getattr(row, "episode_id", None),
            action="updated" if current else "created",
            target=target,
        )

    def image_settings_values(self, action, row, before):
        values = action.values
        fields = values.model_fields_set
        if not (
            fields & {"input_text", "reference_media_ids"}
            or action.preset_id is not None
            or action.reference_asset_ids
        ):
            return values
        text = values.input_text if "input_text" in fields else before["input_text"]
        ids = list(
            dict.fromkeys(
                values.reference_media_ids
                if "reference_media_ids" in fields
                else map(int, before["reference_media_ids"])
            )
        )
        if action.preset_id is not None:
            try:
                text = append_asset_prompt_preset(row.kind, text, action.preset_id)
            except ValueError as error:
                raise WorkflowError("invalid_asset_prompt_preset", str(error), 422) from error
        for ref in action.reference_asset_ids:
            asset = self.asset(ref)
            if asset.media_id is None:
                raise WorkflowError(
                    "asset_reference_missing",
                    f"素材「{asset_reference_name(asset)}」还没有主图",
                    422,
                )
            if asset.media_id not in ids:
                ids.append(asset.media_id)
            index = ids.index(asset.media_id) + 1
            if not mentions_image(text, index):
                text = f"{text}\n@图片{index}：{asset_reference_name(asset)}".lstrip("\n")
        validate_image_mentions(text, len(ids))
        update = {}
        if text != before["input_text"]:
            update["input_text"] = text
        if action.reference_asset_ids:
            update["reference_media_ids"] = ids
        return values.model_copy(update=update)

    def clear_current_image(self, action):
        row = (
            self.asset(action.target) if action.target_kind == "asset" else self.shot(action.target)
        )
        version = self.version(action.target_kind, row.id, action.row_version, row.row_version)
        before = image_adoption_state(self.session, row, action.target_kind)
        ImageGroupService(self.session).remove_current_locked(
            action.target_kind, row, row_version=version
        )
        after = image_adoption_state(self.session, row, action.target_kind)
        self.record(
            action.target_kind, row.id, before, after, episode_id=getattr(row, "episode_id", None)
        )

    @staticmethod
    def state(row, fields):
        result = {name: getattr(row, name) for name in fields}
        result["row_version"] = str(row.row_version)
        if "shots_version" in result:
            result["shots_version"] = str(result["shots_version"])
        if result.get("subject_id") is not None:
            result["subject_id"] = str(result["subject_id"])
        return result

    def record(
        self,
        kind,
        identifier,
        before,
        after,
        *,
        action="updated",
        collection_before=None,
        resource=True,
        episode_id=None,
        collection_kind="episodes",
        target=None,
    ):
        changed = before != after
        settings = (
            {"target": target, "settings_version": after["settings_version"]} if target else {}
        )
        if before is not None and action == "updated":
            fields = [key for key in before if key == "row_version" or before[key] != after[key]]
            before, after = ({key: state[key] for key in fields} for state in (before, after))
        ref = {
            "kind": kind,
            "id": str(identifier),
            "project_id": str(self.values.project_id),
            "workspace_id": str(self.workspace.id),
            "row_version": after["row_version"],
            "status": action if changed else "unchanged",
            **settings,
        }
        if kind == "episode":
            ref["episode_id"] = str(identifier)
        elif episode_id is not None:
            ref["episode_id"] = str(episode_id)
        key = workbench_resource_key(ref)
        self.refs[key] = ref
        if not changed:
            return
        change = {**ref, "before": before, "after": after}
        if collection_before is not None:
            change["collection"] = {
                "kind": collection_kind,
                "before_version": str(collection_before),
                "after_version": str(
                    self.shot_episode.shots_version
                    if collection_kind == "shots"
                    else self.workspace.episodes_version
                ),
            }
            self.collections[collection_kind, episode_id] = {
                "kind": collection_kind,
                **({"episode_id": str(episode_id)} if collection_kind == "shots" else {}),
                "version": change["collection"]["after_version"],
            }
        self.changes.append(change)
        if not resource:
            return
        previous = self.resources.get(key)
        self.resources[key] = {
            "kind": kind,
            "id": str(identifier),
            "action": "created" if previous and previous["action"] == "created" else action,
            "row_version": after["row_version"],
            **settings,
            **({"episode_id": str(episode_id)} if episode_id is not None else {}),
        }


def _text_preview(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else f"{text[:limit]}..."


def _line_similarity(anchor: str, candidate: str) -> float:
    matcher = SequenceMatcher(None, anchor, candidate)
    ratio = matcher.ratio()
    if len(candidate) <= len(anchor):
        return ratio
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return max(ratio, (matched / len(anchor)) * 0.9)


def _nearest_text_match(current: str, old_text: str) -> dict | None:
    lines = current.splitlines()
    if not lines:
        return None
    old_lines = old_text.splitlines()
    non_empty = [line.strip() for line in old_lines if line.strip()]
    if not non_empty:
        return None
    anchors = [non_empty[0]]
    longest = max(non_empty, key=len)
    if longest != anchors[0]:
        anchors.append(longest)
    best_index, best_ratio = 0, 0.0
    for anchor in anchors:
        for index, line in enumerate(lines):
            candidate = line.strip()
            if not candidate:
                continue
            ratio = _line_similarity(anchor, candidate)
            if ratio > best_ratio:
                best_index, best_ratio = index, ratio
        if best_ratio >= 0.7:
            break
    if best_ratio < 0.45:
        return None
    window = max(1, min(len(old_lines), 4))
    start = best_index
    end = min(len(lines), best_index + window)
    if len(old_lines) == 1:
        actual = lines[best_index]
    else:
        actual = "\n".join(lines[start:end])
        best_ratio = max(
            best_ratio, SequenceMatcher(None, old_text.strip(), actual.strip()).ratio()
        )
    return {
        "line_number": start + 1,
        "similarity": round(best_ratio, 2),
        "actual_text": _text_preview(actual, 320),
    }


def _ambiguous_match_previews(current: str, old_text: str, *, limit: int = 3) -> list[dict]:
    previews, cursor = [], 0
    while len(previews) < limit:
        position = current.find(old_text, cursor)
        if position == -1:
            break
        start = max(0, position - 24)
        end = min(len(current), position + len(old_text) + 24)
        previews.append(
            {
                "line_number": current.count("\n", 0, position) + 1,
                "excerpt": _text_preview(current[start:end], 200),
            }
        )
        cursor = position + len(old_text)
    return previews
