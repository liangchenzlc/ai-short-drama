from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Query, Request, UploadFile
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.storyboard.management.storyboard import ShotRead
from short_drama.schemas.creation.storyboard.videos.video import (
    CurrentVideoSet,
    ShotVideoPage,
    ShotVideoRead,
)
from short_drama.service.creation.storyboard.videos.uploads import ShotVideoUploadService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots/{shot_id}",
    tags=["Shot videos"],
)
ScopedId = Annotated[Identifier, Path()]


def get_video_service(request: Request, session: Session = Depends(get_session)):
    return ShotVideoUploadService(session, request.app.state.settings, request.app.state.storage)


Videos = Annotated[ShotVideoUploadService, Depends(get_video_service)]


@router.post("/videos", response_model=ShotVideoRead, status_code=201)
def upload_video(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    service: Videos,
    file: Annotated[UploadFile, File()],
):
    return service.upload(project_id, workspace_id, episode_id, shot_id, file)


@router.get("/videos", response_model=ShotVideoPage)
def video_history(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    service: Videos,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list(project_id, workspace_id, episode_id, shot_id, offset, limit)


@router.put("/current-video", response_model=ShotRead)
def set_current_video(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    payload: CurrentVideoSet,
    service: Videos,
):
    return service.select_current(project_id, workspace_id, episode_id, shot_id, payload)


@router.delete("/current-video", status_code=204)
def remove_current_video(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    service: Videos,
    row_version: Annotated[Identifier, Query()],
):
    service.withdraw_current(project_id, workspace_id, episode_id, shot_id, row_version=row_version)
