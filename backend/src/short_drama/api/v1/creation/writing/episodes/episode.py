from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status

from short_drama.api.dependencies.creation import get_episode_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.writing.episodes.episode import (
    EpisodeCreate,
    EpisodeMutationRead,
    EpisodePage,
    EpisodePatch,
    EpisodeRead,
    EpisodeReorder,
)
from short_drama.schemas.creation.writing.episodes.revisions import (
    EpisodeRevisionDetail,
    EpisodeRevisionRead,
)
from short_drama.service.creation.writing.episodes.episode import EpisodeService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/episodes", tags=["Episodes"]
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Episodes = Annotated[EpisodeService, Depends(get_episode_service)]
CreationKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


@router.get("", response_model=EpisodePage)
def list_episodes(
    project_id: ScopedId,
    workspace_id: ScopedId,
    service: Episodes,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list(project_id, workspace_id, offset, limit)


@router.post("", response_model=EpisodeMutationRead)
def create_episode(
    project_id: ScopedId,
    workspace_id: ScopedId,
    payload: EpisodeCreate,
    key: CreationKey,
    response: Response,
    service: Episodes,
):
    result, created = service.create(project_id, workspace_id, payload, idempotency_key=key)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return result


@router.put("/order", response_model=EpisodePage)
def reorder_episodes(
    project_id: ScopedId, workspace_id: ScopedId, payload: EpisodeReorder, service: Episodes
):
    return service.reorder(project_id, workspace_id, payload)


@router.get("/{episode_id}", response_model=EpisodeRead)
def get_episode(
    project_id: ScopedId, workspace_id: ScopedId, episode_id: ScopedId, service: Episodes
):
    return service.get(project_id, workspace_id, episode_id)


@router.patch("/{episode_id}", response_model=EpisodeRead)
def patch_episode(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    payload: EpisodePatch,
    service: Episodes,
):
    return service.patch(project_id, workspace_id, episode_id, payload)


@router.delete("/{episode_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_episode(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    service: Episodes,
    row_version: Annotated[Identifier, Query()],
    episodes_version: Annotated[Identifier, Query()],
):
    service.delete(
        project_id,
        workspace_id,
        episode_id,
        row_version=row_version,
        episodes_version=episodes_version,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{episode_id}/script-revisions", response_model=dict[str, list[EpisodeRevisionRead]])
def list_script_revisions(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    service: Episodes,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.revisions(project_id, workspace_id, episode_id, offset, limit)


@router.get("/{episode_id}/script-revisions/{revision_id}", response_model=EpisodeRevisionDetail)
def get_script_revision(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    revision_id: ScopedId,
    service: Episodes,
):
    return service.revisions(project_id, workspace_id, episode_id, revision_id=revision_id)
