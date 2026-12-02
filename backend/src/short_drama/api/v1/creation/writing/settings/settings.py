from typing import Annotated

from fastapi import APIRouter, Depends, Path

from short_drama.api.dependencies.creation import get_workspace_settings_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.writing.settings.settings import (
    WorkspaceSettingsPatch,
    WorkspaceSettingsRead,
)
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/settings", tags=["Workspace settings"]
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Settings = Annotated[WorkspaceSettingsService, Depends(get_workspace_settings_service)]


@router.get("", response_model=WorkspaceSettingsRead)
def get_settings(project_id: ScopedId, workspace_id: ScopedId, service: Settings):
    return service.get(project_id, workspace_id)


@router.patch("", response_model=WorkspaceSettingsRead)
def save_settings(
    project_id: ScopedId, workspace_id: ScopedId, payload: WorkspaceSettingsPatch, service: Settings
):
    return service.save(project_id, workspace_id, payload)
