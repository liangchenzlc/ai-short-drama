"""Atomic standard patches called only after the executor establishes a trusted write scope."""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.core.config import Settings
from short_drama.core.exceptions import BusinessError, NotFound, WorkflowError
from short_drama.domain import Project
from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch, StandardPatch
from short_drama.schemas.base import parse_identifier
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocation,
)
from short_drama.service.base import BaseService


def apply_standard_patch_locked(
    session: Session,
    identity: BusinessInvocation,
    values: ApplyStandardPatch,
    receipt_id: int,
    settings: Settings | None,
) -> dict[str, Any]:
    return AssistantStandardService(session, settings).apply_locked(
        values.project_id,
        values.patch,
        owner_user_id=identity.actor.user_id,
        operation_id=receipt_id,
    )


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
        project_id, owner_user_id = parse_identifier(project_id), parse_identifier(owner_user_id)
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
        raise WorkflowError(
            "assistant_creation_tools_deferred",
            "创作助手写入工具本轮延期，请使用工作台保存",
            409,
        )
