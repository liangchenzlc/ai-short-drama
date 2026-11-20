from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.storyboard.management.storyboard import (
    ShotMutationRead,
    ShotOrderRead,
    ShotPage,
    ShotRead,
    StoryboardCreate,
    StoryboardOrder,
    StoryboardUpdate,
)
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots",
    tags=["Project storyboard"],
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]


def get_storyboard_service(request: Request, session: Session = Depends(get_session)):
    return ProjectStoryboardService(
        session,
        settings=getattr(request.app.state, "settings", None),
        storage=getattr(request.app.state, "storage", None),
    )


Storyboard = Annotated[ProjectStoryboardService, Depends(get_storyboard_service)]


@router.get("", response_model=ShotPage)
def list_shots(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    service: Storyboard,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
):
    return service.list(project_id, workspace_id, episode_id, offset=offset, limit=limit)


@router.post("", response_model=ShotMutationRead, status_code=201)
def create_shot(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    payload: StoryboardCreate,
    service: Storyboard,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
):
    result, created = service.create(
        project_id, workspace_id, episode_id, payload, idempotency_key=idempotency_key
    )
    response.status_code = 201 if created else 200
    return result


@router.put("/order", response_model=ShotOrderRead)
def reorder_shots(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    payload: StoryboardOrder,
    service: Storyboard,
):
    return service.reorder(project_id, workspace_id, episode_id, payload)


@router.get("/{shot_id}", response_model=ShotRead)
def get_shot(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    service: Storyboard,
):
    return service.get(project_id, workspace_id, episode_id, shot_id)


@router.patch("/{shot_id}", response_model=ShotRead)
def update_shot(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    payload: StoryboardUpdate,
    service: Storyboard,
):
    return service.update(project_id, workspace_id, episode_id, shot_id, payload)


@router.delete("/{shot_id}", status_code=204)
def delete_shot(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    service: Storyboard,
    row_version: Annotated[Identifier, Query()],
    shots_version: Annotated[Identifier, Query()],
):
    service.delete(
        project_id,
        workspace_id,
        episode_id,
        shot_id,
        row_version=row_version,
        shots_version=shots_version,
    )
    return Response(status_code=204)
