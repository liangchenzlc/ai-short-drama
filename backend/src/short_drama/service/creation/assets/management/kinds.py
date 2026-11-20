"""素材类型转换不移除关联、角色历史或声音定义。"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.domain import Asset, AssetVersion, CharacterVoice, ShotDialogue


def validate_subject_binding_locked(
    session, workspace_id, kind, subject_id, *, current_subject_id=None
):
    if subject_id is None:
        return
    subject = SubjectDAO(session).for_workspace(workspace_id, subject_id, for_update=True)
    if subject is None:
        raise NotFound("Subject does not exist in this workspace")
    if subject.kind != kind:
        raise WorkflowError("subject_kind_mismatch", "Subject kind must match the asset", 422)
    if subject.archived_at is not None and subject.id != current_subject_id:
        raise WorkflowError("subject_archived", "Restore the subject before binding", 409)


def validate_asset_kind_change(session: Session, asset: Asset, values: Mapping[str, Any]) -> None:
    kind = values.get("kind", asset.kind)
    if kind == asset.kind:
        return
    if asset.kind == "character":
        if asset.current_version_id is not None or session.scalar(
            select(AssetVersion.asset_id).where(AssetVersion.asset_id == asset.id).limit(1)
        ):
            raise WorkflowError(
                "asset_kind_incompatible", "角色已有不可变作品历史，不能转换为场景或道具", 422
            )
        if session.scalar(
            select(CharacterVoice.asset_id).where(CharacterVoice.asset_id == asset.id).limit(1)
        ):
            raise WorkflowError("asset_kind_incompatible", "角色已有声音绑定，不能修改类型", 422)
        for document in session.scalars(select(ShotDialogue.document)):
            if any(
                str(line.get("character_id")) == str(asset.id) for line in document.get("lines", [])
            ):
                raise WorkflowError(
                    "asset_kind_incompatible", "角色仍被对白引用，不能修改类型", 422
                )
    # ShotAsset 是通用关联，可保留。kind 和取消确认会使旧分镜媒体上下文过期。
