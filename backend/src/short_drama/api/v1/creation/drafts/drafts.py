from typing import Annotated

from fastapi import APIRouter, Depends, Path

from short_drama.api.dependencies.creation import get_user_creation_draft_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.drafts.drafts import (
    DraftPurpose,
    UserCreationDraftRead,
    UserCreationDraftSave,
)
from short_drama.service.creation.drafts.drafts import UserCreationDraftService

router = APIRouter(
    tags=["User creation drafts"],
    prefix="/projects/{project_id}/workspaces/{workspace_id}/creation-drafts",
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Draft = Annotated[UserCreationDraftService, Depends(get_user_creation_draft_service)]


@router.get("/{purpose}/{object_id}", response_model=UserCreationDraftRead | None)
def get_user_draft(
    project_id: ScopedId,
    workspace_id: ScopedId,
    object_id: ScopedId,
    purpose: DraftPurpose,
    service: Draft,
):
    return service.get_for_scope(project_id, workspace_id, purpose, object_id)


@router.put("/{purpose}/{object_id}", response_model=UserCreationDraftRead)
def save_user_draft(
    project_id: ScopedId,
    workspace_id: ScopedId,
    object_id: ScopedId,
    purpose: DraftPurpose,
    payload: UserCreationDraftSave,
    service: Draft,
):
    return service.save_for_scope(project_id, workspace_id, purpose, object_id, payload)
