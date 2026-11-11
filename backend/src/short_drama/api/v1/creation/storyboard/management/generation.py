from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.storyboard.management.adoption import (
    StoryboardApplied,
    StoryboardApply,
)
from short_drama.schemas.creation.storyboard.management.storyboard import StoryboardResultPage
from short_drama.service.generations.admission.business import GenerationBusinessService

router = APIRouter(prefix="/projects/{project_id}", tags=["Project generation"])


@router.post("/storyboard-results/{generation_id}/apply", response_model=StoryboardApplied)
def apply_storyboard(
    project_id: Identifier,
    generation_id: Identifier,
    body: StoryboardApply,
    session: Annotated[Session, Depends(get_session)],
):
    return GenerationBusinessService(session).apply_storyboard(project_id, generation_id, body)


@router.get("/storyboard-results/{generation_id}/shots", response_model=StoryboardResultPage)
def storyboard_result_page(
    project_id: Identifier,
    generation_id: Identifier,
    session: Annotated[Session, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return GenerationBusinessService(session).storyboard_result_page(
        project_id, generation_id, offset, limit
    )
