from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.api.v1.creation.storyboard.management.storyboard import ScopedId
from short_drama.schemas.creation.storyboard.management.storyboard import ShotRead
from short_drama.schemas.creation.storyboard.references.asset import ShotAssetsReplace
from short_drama.service.creation.storyboard.references.asset import ShotAssetService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots",
    tags=["Project storyboard"],
)


def get_shot_asset_service(request: Request, session: Session = Depends(get_session)):
    return ShotAssetService(
        session,
        settings=getattr(request.app.state, "settings", None),
        storage=getattr(request.app.state, "storage", None),
    )


@router.put("/{shot_id}/assets", response_model=ShotRead)
def replace_shot_assets(
    project_id: ScopedId,
    workspace_id: ScopedId,
    episode_id: ScopedId,
    shot_id: ScopedId,
    payload: ShotAssetsReplace,
    service: Annotated[ShotAssetService, Depends(get_shot_asset_service)],
):
    return service.replace(project_id, workspace_id, episode_id, shot_id, payload)
