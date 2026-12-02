from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse

from short_drama.api.dependencies.media import get_media_asset_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.media.library.assets import MediaAssetApply, MediaAssetRename

router = APIRouter(prefix="/media-library/items", tags=["media-library"])
Service = Annotated[object, Depends(get_media_asset_service)]


@router.get("")
def list_assets(
    service: Service,
    resource_scope: Literal["all", "personal", "project"] = "all",
    media_type: Literal["image", "video", "audio", "document"] | None = None,
    workspace_mode: Literal["standard", "infinite_canvas"] | None = None,
    name: Annotated[str | None, Query(max_length=255)] = None,
    source_scene: Literal["shot_image", "shot_video", "asset_image"] | None = None,
    source_id: Identifier | None = None,
    project_id: Identifier | None = None,
    uploads_only: bool = False,
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list(
        offset,
        limit,
        {
            "resource_scope": resource_scope,
            "media_type": media_type,
            "workspace_mode": workspace_mode,
            "name": name,
            "source_scene": source_scene,
            "source_id": source_id,
            "project_id": project_id,
            "uploads_only": uploads_only,
            "created_after": created_after,
            "created_before": created_before,
        },
    )


@router.get("/{asset_id}")
def detail(asset_id: Identifier, service: Service):
    return service.detail(asset_id)


@router.get("/{asset_id}/download", response_class=RedirectResponse)
def download_original(asset_id: Identifier, service: Service):
    return RedirectResponse(service.original_url(asset_id), headers={"Cache-Control": "no-store"})


@router.patch("/{asset_id}")
def rename(asset_id: Identifier, body: MediaAssetRename, service: Service):
    return service.rename(asset_id, body)


@router.post("/{asset_id}/apply")
def apply(asset_id: Identifier, body: MediaAssetApply, service: Service):
    return service.apply(asset_id, body)
