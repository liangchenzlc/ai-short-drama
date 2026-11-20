from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status

from short_drama.api.dependencies.creation import get_asset_library_service
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.base import Identifier, parse_identifier
from short_drama.schemas.common import PageResponse
from short_drama.schemas.creation.assets.management.assets import AssetPatch, AssetRead
from short_drama.schemas.creation.assets.management.library import (
    AssetLibraryCreate,
    LibraryAssetRead,
)
from short_drama.service.creation.assets.management.library import AssetLibraryService

router = APIRouter(tags=["Asset libraries"])
AssetId = Annotated[Identifier, Path(description="Decimal Snowflake asset identifier")]
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake scope identifier")]
Libraries = Annotated[AssetLibraryService, Depends(get_asset_library_service)]
CreationKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def _version(value):
    if not isinstance(value, str) or len(value) > 24:
        raise WorkflowError("invalid_version", "If-Match must be a quoted asset version", 422)
    if value.startswith("W/"):
        raise WorkflowError("invalid_version", "A strong If-Match asset version is required", 422)
    if len(value) < 3 or value[0] != '"' or value[-1] != '"':
        raise WorkflowError("invalid_version", "If-Match must be a quoted asset version", 422)
    try:
        return parse_identifier(value[1:-1])
    except ValueError:
        raise WorkflowError(
            "invalid_version", "If-Match must be a quoted asset version", 422
        ) from None


@router.get(
    "/projects/{project_id}/workspaces/{workspace_id}/assets",
    response_model=PageResponse[LibraryAssetRead],
)
def list_project_assets(
    project_id: ScopedId,
    workspace_id: ScopedId,
    service: Libraries,
    kind: Annotated[Literal["character", "scene", "prop"] | None, Query()] = None,
    subject_id: Annotated[Identifier | None, Query()] = None,
    q: Annotated[str, Query(max_length=120)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list(
        project_id,
        workspace_id,
        asset_kind=kind,
        subject_id=subject_id,
        q=q.strip(),
        offset=offset,
        limit=limit,
    )


@router.post(
    "/projects/{project_id}/workspaces/{workspace_id}/assets", response_model=LibraryAssetRead
)
def create_project_asset(
    project_id: ScopedId,
    workspace_id: ScopedId,
    payload: AssetLibraryCreate,
    key: CreationKey,
    response: Response,
    service: Libraries,
):
    result, created = service.create(project_id, workspace_id, payload, idempotency_key=key)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return result


@router.delete(
    "/projects/{project_id}/workspaces/{workspace_id}/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_project_asset(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: AssetId,
    service: Libraries,
    if_match: Annotated[str, Header(alias="If-Match")],
):
    service.delete(project_id, workspace_id, asset_id, _version(if_match))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/workspaces/{workspace_id}/assets/{asset_id}", response_model=AssetRead
)
def get_asset(project_id: ScopedId, workspace_id: ScopedId, asset_id: AssetId, service: Libraries):
    return service.get(project_id, workspace_id, asset_id)


@router.patch(
    "/projects/{project_id}/workspaces/{workspace_id}/assets/{asset_id}", response_model=AssetRead
)
def patch_asset(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: AssetId,
    payload: AssetPatch,
    service: Libraries,
):
    return service.patch(project_id, workspace_id, asset_id, payload)
