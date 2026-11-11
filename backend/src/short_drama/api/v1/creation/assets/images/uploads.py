from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Query, Request, UploadFile
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.schemas.base import Identifier
from short_drama.schemas.media.image_groups.groups import (
    CurrentImageSet,
    ImageGroupPage,
    ImageGroupRead,
)
from short_drama.service.media.image_groups.uploads import ImageUploadService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/assets/{asset_id}",
    tags=["Asset images"],
)
ScopedId = Annotated[Identifier, Path()]


def get_image_upload_service(request: Request, session: Session = Depends(get_session)):
    return ImageUploadService(session, request.app.state.settings, request.app.state.storage)


Images = Annotated[ImageUploadService, Depends(get_image_upload_service)]


@router.post("/images", response_model=ImageGroupRead, status_code=201)
def upload_images(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: ScopedId,
    service: Images,
    files: Annotated[list[UploadFile], File()],
):
    return service.upload_asset(project_id, workspace_id, asset_id, files)


@router.get("/images", response_model=ImageGroupPage)
def image_history(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: ScopedId,
    service: Images,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.history_for_scope(
        "asset", project_id, workspace_id, asset_id, offset=offset, limit=limit
    )


@router.put("/current-image", response_model=ImageGroupRead)
def set_current_image(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: ScopedId,
    payload: CurrentImageSet,
    service: Images,
):
    return service.primary_for_scope("asset", project_id, workspace_id, asset_id, payload)


@router.delete("/current-image", status_code=204)
def remove_current_image(
    project_id: ScopedId,
    workspace_id: ScopedId,
    asset_id: ScopedId,
    service: Images,
    row_version: Annotated[Identifier, Query()],
):
    service.remove_current("asset", project_id, workspace_id, asset_id, row_version=row_version)
