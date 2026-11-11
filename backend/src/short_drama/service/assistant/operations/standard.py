"""Atomic standard patches called only after the executor establishes a trusted write scope."""

import hashlib
import json
from collections.abc import Iterable
from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.core.config import Settings
from short_drama.core.exceptions import BusinessError, Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
from short_drama.dao.creation.storyboard.management.storyboard import (
    advance_shot_version,
    require_shot_version,
)
from short_drama.domain import Asset, Project, ShotDialogue, ShotScript
from short_drama.domain.creation.sound.voices.voices import CharacterVoice
from short_drama.domain.creation.storyboard.images.image import ShotImage
from short_drama.domain.creation.storyboard.videos.video import ShotVideo
from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch, StandardPatch
from short_drama.schemas.base import parse_identifier
from short_drama.service.assistant.operations.dialogue import (
    SOUND_ACTIONS,
    apply_sound_lines_locked,
)
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocation,
    require_invocation_subject,
)
from short_drama.service.base import BaseService, utcnow
from short_drama.service.creation.assets.management.assets import AssetService
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.sound.voices.voices import NativeVoiceService
from short_drama.service.creation.storyboard.management.script import ShotScriptService
from short_drama.service.creation.storyboard.management.storyboard import (
    DEFAULT_IMAGE_SETTINGS,
    ProjectStoryboardService,
)


def patch_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def apply_standard_patch_locked(
    session: Session,
    identity: BusinessInvocation,
    values: ApplyStandardPatch,
    receipt_id: int,
    settings: Settings | None,
) -> dict[str, Any]:
    if identity.scope.subject_policy == "selected":
        _require_selected_versions(identity, values.patch)
    allowed = (
        BusinessInvocationDAO(session).subjects(values.project_id)
        if identity.scope.subject_policy == "project"
        else identity.scope.allowed_subjects
    )
    return AssistantStandardService(session, settings).apply_locked(
        values.project_id,
        values.patch,
        owner_user_id=identity.actor.user_id,
        operation_id=receipt_id,
        allowed_asset_ids=allowed.get("asset", frozenset()),
        allowed_shot_ids=allowed.get("shot", frozenset()),
        allowed_sound_line_ids=allowed.get("sound_line", frozenset()),
    )


def _require_selected_versions(identity, patch):
    snapshots = identity.scope.subject_snapshots
    checked = set()
    for action in patch.actions:
        references = []
        for kind in ("asset", "shot"):
            identifier = getattr(action, kind, None)
            if identifier is not None:
                version = (
                    action.patch.row_version if hasattr(action, "patch") else action.row_version
                )
                references.append((kind, identifier, version))
        if action.action == "reorder_shots":
            references.extend(("shot", key, version) for key, version in action.versions.items())
        for kind, identifier, version in references:
            key = f"{kind}:{identifier}"
            if identifier.startswith("$") or key in checked:
                continue
            require_invocation_subject(identity, kind, identifier)
            snapshot = snapshots.get(key)
            if snapshot is None or str(version) != snapshot["revision"]:
                raise Conflict("写入版本与获准主体快照不一致，请主动刷新引用")
            checked.add(key)
        if action.action == "edit_dialogue" and not action.shot.startswith("$"):
            snapshot = snapshots.get(f"shot:{action.shot}", {})
            dialogue = snapshot.get("fields", {}).get("dialogue")
            if dialogue is None or str(action.dialogue_version) != str(dialogue["row_version"]):
                raise Conflict("对白版本与获准分镜快照不一致，请主动刷新引用")
        if action.action == "update_sound_line" and not action.line.startswith("$"):
            require_invocation_subject(identity, "sound_line", action.line)
            binding = snapshots.get(f"sound_line:{action.line}", {}).get("sound_binding")
            if binding is None or any(
                str(value) != str(binding[key])
                for key, value in patch.sound_revision.model_dump().items()
            ):
                raise Conflict("台词版本与获准声音快照不一致，请主动刷新引用")


class AssistantStandardService(BaseService):
    model = Project

    def __init__(self, session: Session, settings=None):
        super().__init__(session)
        self.settings = settings if settings is not None else Settings()

    def apply_locked(
        self,
        project_id: int | str,
        payload: StandardPatch | dict[str, Any],
        *,
        owner_user_id: int | str,
        operation_id: int | str,
        allowed_asset_ids: Iterable[int | str] = (),
        allowed_shot_ids: Iterable[int | str] = (),
        allowed_sound_line_ids: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Caller owns the transaction, authorization, durable operation and its replay guard.

        The allowed IDs must come from validated task subjects/results, never model arguments.
        A failed batch must roll back to the caller's savepoint with its operation receipt.
        """
        if not self.session.in_transaction():
            raise BusinessError("Standard patch requires the caller's transaction")
        batch = StandardPatch.model_validate(self._payload(StandardPatch, payload))
        if any(
            action.action in {"create_shot", "reorder_shots", "delete_shot"}
            for action in batch.actions
        ):
            raise WorkflowError(
                "storyboard_source_unavailable",
                "New assistant shot tools await stable episode scope",
                409,
            )
        project_id, owner_user_id = parse_identifier(project_id), parse_identifier(owner_user_id)
        operation_id = parse_identifier(operation_id)
        creation = self.session.scalar(
            select(Project)
            .where(
                Project.id == project_id,
                Project.owner_user_id == owner_user_id,
                Project.workspace_mode == "standard",
                Project.archived_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if creation is None:
            raise NotFound("标准写入目标不存在或无权访问")
        storyboard = ProjectStoryboardService(self.session)
        allowed = {
            "asset": {parse_identifier(value) for value in allowed_asset_ids},
            "shot": {parse_identifier(value) for value in allowed_shot_ids},
        }
        temporary = {}
        changes = {}

        def resolve(reference: str, kind: str) -> Asset | ShotScript:
            if reference.startswith("$"):
                row = temporary.get(reference[1:])
                if (
                    row is None
                    or not isinstance(row, Asset if kind == "asset" else ShotScript)
                    or row.deleted_at is not None
                ):
                    raise WorkflowError("assistant_reference_invalid", "批次临时引用无效", 422)
                return row
            identifier = parse_identifier(reference)
            if identifier not in allowed[kind]:
                raise WorkflowError(
                    "assistant_write_scope", "只能修改或关联获准主体及本任务成果", 422
                )
            model = Asset if kind == "asset" else ShotScript
            row = self.session.scalar(
                select(model)
                .where(
                    model.id == identifier,
                    model.project_id == creation.id,
                    model.workspace_id == creation.active_workspace_id,
                    model.deleted_at.is_(None),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if row is None:
                raise NotFound("批次目标已移除或不属于写入作品")
            if isinstance(row, ShotScript):
                scoped_project, episode = storyboard._scope(
                    creation.id, row.workspace_id, row.episode_id, for_update=True
                )
                storyboard._writable(scoped_project, episode)
            return row

        def remember(row: Asset | ShotScript, kind: str, before: dict | None) -> None:
            key = (kind, row.id)
            if key not in changes:
                changes[key] = {"kind": kind, "id": str(row.id), "before": before}
            changes[key]["after"] = self._snapshot(row, kind, storyboard)
            if kind == "shot" and row.deleted_at is not None and before is not None:
                changes[key]["after"]["dialogue"] = deepcopy(before["dialogue"])
                changes[key]["after"]["media_state"] = deepcopy(before["media_state"])

        for index, action in enumerate(batch.actions):
            if action.action in SOUND_ACTIONS:
                continue
            if action.action == "create_asset":
                row = AssetLibraryService(self.session).create_locked(
                    creation.id,
                    creation.active_workspace_id,
                    action.values,
                    f"assistant:{operation_id}:{index}",
                    patch_hash(action.values.model_dump(mode="json")),
                )
                temporary[action.key] = row
                remember(row, "asset", None)
            elif action.action == "update_asset":
                row = resolve(action.asset, "asset")
                before = self._snapshot(row, "asset", storyboard)
                AssetService(self.session).apply_patch_locked(
                    row,
                    action.patch.model_dump(exclude_unset=True, exclude={"row_version"}),
                    action.patch.row_version,
                )
                remember(row, "asset", before)
            elif action.action == "update_shot":
                row = resolve(action.shot, "shot")
                before = self._snapshot(row, "shot", storyboard)
                values = action.patch.model_dump(exclude_unset=True, exclude={"row_version"})
                if "image_settings" in values:
                    values["image_settings"] = action.patch.image_settings.model_dump()
                if "video_settings" in values:
                    values["video_settings"] = action.patch.video_settings.model_dump(
                        exclude_none=True
                    )
                ShotScriptService(self.session).apply_patch_locked(
                    creation, row, values, action.patch.row_version
                )
                remember(row, "shot", before)
            elif action.action == "set_shot_assets":
                row = resolve(action.shot, "shot")
                require_shot_version(row, action.row_version)
                before = self._snapshot(row, "shot", storyboard)
                identifiers = sorted(resolve(ref, "asset").id for ref in action.assets)
                current = storyboard.dao.asset_ids(row.id)
                if current != identifiers:
                    # A replacement also removes old links. Every removed object must be in scope.
                    newly_created = {
                        item.id for item in temporary.values() if isinstance(item, Asset)
                    }
                    if not set(current).issubset(allowed["asset"] | newly_created):
                        raise WorkflowError(
                            "assistant_related_scope",
                            "替换关联会移除未获准素材，请先明确关联范围",
                            409,
                        )
                    storyboard.dao.require_workspace_assets(row.workspace_id, identifiers)
                    storyboard.dao.replace_assets(row, identifiers, utcnow())
                    row.updated_at, row.updated_by = utcnow(), owner_user_id
                    advance_shot_version(row)
                    self.session.flush()
                remember(row, "shot", before)
            elif action.action == "edit_dialogue":
                row = resolve(action.shot, "shot")
                require_shot_version(row, action.row_version)
                before = self._snapshot(row, "shot", storyboard)
                document = action.document.model_dump(mode="json")
                for line in document["lines"]:
                    line["character_id"] = str(resolve(line["character_id"], "asset").id)
                NativeVoiceService(self.session, self.settings).save_dialogue_locked(
                    creation.id,
                    row.id,
                    {
                        "row_version": action.dialogue_version,
                        "request_id": f"assistant:{operation_id}:{index}",
                        "document": document,
                    },
                    skip_unchanged=True,
                )
                remember(row, "shot", before)
            elif action.action == "delete_asset":
                row = resolve(action.asset, "asset")
                library = AssetLibraryService(self.session)
                library._check_version(row, action.row_version)
                before = self._snapshot(row, "asset", storyboard)
                affected = library.library.active_shot_links(row)
                before_shots = {
                    shot.id: self._snapshot(shot, "shot", storyboard) for _link, shot in affected
                }
                library.delete_locked(row, affected)
                for _link, shot in affected:
                    remember(shot, "shot", before_shots[shot.id])
                remember(row, "asset", before)
        self.session.flush()
        sound_result = (
            apply_sound_lines_locked(
                self.session,
                creation.id,
                batch,
                operation_id,
                set(allowed_sound_line_ids),
                self.settings,
                owner_user_id,
            )
            if any(action.action in SOUND_ACTIONS for action in batch.actions)
            else {"changes": [], "result_refs": [], "temporary_ids": {}}
        )
        return {
            "project_id": str(creation.id),
            "temporary_ids": {
                **{key: str(row.id) for key, row in temporary.items()},
                **sound_result["temporary_ids"],
            },
            **(
                {"sound_revision": sound_result["sound_revision"]}
                if "sound_revision" in sound_result
                else {}
            ),
            "result_refs": [
                {
                    "kind": item["kind"],
                    "id": item["id"],
                    "project_id": str(creation.id),
                    "name": item["after"]["name" if item["kind"] == "asset" else "title"],
                    "row_version": item["after"]["row_version"],
                    **(
                        {"dialogue_version": item["after"]["dialogue"]["row_version"]}
                        if item["kind"] == "shot"
                        else {}
                    ),
                    "status": "deleted"
                    if item["after"]["deleted"]
                    else "created"
                    if item["before"] is None
                    else "unchanged"
                    if item["before"] == item["after"]
                    else "updated",
                }
                for item in changes.values()
            ]
            + sound_result["result_refs"],
            "changes": [item for item in changes.values() if item["before"] != item["after"]]
            + sound_result["changes"],
        }

    @staticmethod
    def _snapshot(
        row: Asset | ShotScript, kind: str, storyboard: ProjectStoryboardService
    ) -> dict[str, Any]:
        fields = (
            ("name", "kind", "prompt")
            if kind == "asset"
            else (
                "title",
                "script",
                "duration_ms",
                "shot_size",
                "image_settings",
                "video_prompt",
                "video_settings",
            )
        )
        result = {field: deepcopy(getattr(row, field)) for field in fields}
        result["row_version"] = str(row.row_version)
        result["position"] = row.position
        result["deleted"] = row.deleted_at is not None
        if kind == "asset":
            result["subject_id"] = str(row.subject_id) if row.subject_id is not None else None
            voice = storyboard.session.get(
                CharacterVoice, (row.project_id, row.id), with_for_update=True
            )
            result["media_state"] = {
                "media_id": str(row.media_id) if row.media_id is not None else None,
                "voice_version": str(voice.row_version) if voice else "0",
            }
            result["current_version_id"] = (
                str(row.current_version_id) if row.current_version_id is not None else None
            )
        if kind == "shot":
            if row.details:
                result["details"] = deepcopy(row.details)
            result["media_state"] = {
                kind: [
                    {"id": str(item.id), "media_id": str(item.media_id)}
                    for item in storyboard.session.scalars(
                        select(model)
                        .where(model.shot_id == row.id)
                        .order_by(model.id)
                        .with_for_update()
                    )
                ]
                for kind, model in (("images", ShotImage), ("videos", ShotVideo))
            }
            result["asset_ids"] = [str(value) for value in storyboard.dao.asset_ids(row.id)]
            result["image_settings"] = result["image_settings"] or DEFAULT_IMAGE_SETTINGS.copy()
            dialogue = storyboard.session.get(ShotDialogue, row.id, with_for_update=True)
            result["dialogue"] = {
                "row_version": str(dialogue.row_version) if dialogue else "0",
                "document": deepcopy(dialogue.document)
                if dialogue
                else {"lines": [], "reviewed": False},
            }
        return result
