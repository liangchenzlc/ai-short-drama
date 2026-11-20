from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.service.generations.references.task_references import TaskReferenceService

router = APIRouter(prefix="/generation-references", tags=["Generation reference images"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.post("/uploads", status_code=201)
def upload_task_reference(
    request: Request,
    session: SessionDep,
    file: Annotated[UploadFile, File()],
):
    return TaskReferenceService(
        session, request.app.state.settings, request.app.state.storage
    ).upload(file.file, file.size, file.filename or "", file.content_type)
