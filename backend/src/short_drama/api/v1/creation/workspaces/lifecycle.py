from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Response

from short_drama.api.dependencies.creation import get_workspace_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.workspaces.lifecycle import (
    WorkspaceCreate,
    WorkspacePage,
    WorkspaceRestore,
    WorkspaceSwitchRead,
)
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

router = APIRouter(prefix="/projects/{project_id}/workspaces", tags=["Workspaces"])
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Workspaces = Annotated[WorkspaceService, Depends(get_workspace_service)]


@router.get("", response_model=WorkspacePage)
def list_archives(
    project_id: ScopedId,
    service: Workspaces,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list_archives(project_id, offset, limit)


@router.post("", response_model=WorkspaceSwitchRead, status_code=201)
def create_workspace(
    project_id: ScopedId,
    payload: WorkspaceCreate,
    service: Workspaces,
    response: Response,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
):
    result, created = service.create_workspace(project_id, payload, idempotency_key=idempotency_key)
    response.status_code = 201 if created else 200
    return result


@router.post("/{workspace_id}/restore", response_model=WorkspaceSwitchRead)
def restore_workspace(
    project_id: ScopedId,
    workspace_id: ScopedId,
    payload: WorkspaceRestore,
    service: Workspaces,
):
    return service.restore(project_id, workspace_id, payload)
