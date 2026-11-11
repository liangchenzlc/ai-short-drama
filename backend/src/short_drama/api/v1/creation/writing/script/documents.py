from typing import Annotated

from fastapi import APIRouter, Depends, Path

from short_drama.api.dependencies.creation import get_project_writing_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.writing.script.documents import (
    ScriptSave,
    ScriptSaved,
    WritingRead,
)
from short_drama.service.creation.writing.script.documents import ProjectWritingService

router = APIRouter(prefix="/projects/{project_id}", tags=["Project writing"])
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Writing = Annotated[ProjectWritingService, Depends(get_project_writing_service)]


@router.get("/writing", response_model=WritingRead)
def read_writing(project_id: ScopedId, service: Writing):
    return service.get(project_id)


@router.put("/script", response_model=ScriptSaved)
def save_script(project_id: ScopedId, payload: ScriptSave, service: Writing):
    return service.save_script(project_id, payload)
