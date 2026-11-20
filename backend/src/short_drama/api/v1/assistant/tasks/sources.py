from typing import Annotated

from fastapi import APIRouter, Query

from short_drama.api.dependencies.assistant import Tasks
from short_drama.schemas.assistant.tasks.sources import WorkbenchTaskSource
from short_drama.schemas.base import Identifier
from short_drama.schemas.common import PageResponse

router = APIRouter()


@router.get("/workbench-sources", response_model=PageResponse[WorkbenchTaskSource])
def workbench_sources(
    service: Tasks,
    project_id: Identifier,
    workspace_id: Identifier,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.workbench_sources(project_id, workspace_id, offset, limit)
