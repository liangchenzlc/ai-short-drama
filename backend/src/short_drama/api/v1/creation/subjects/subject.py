from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status

from short_drama.api.dependencies.creation import get_subject_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.subjects.subject import (
    SubjectCreate,
    SubjectKind,
    SubjectPage,
    SubjectPatch,
    SubjectRead,
    SubjectUsage,
)
from short_drama.service.creation.subjects.subject import SubjectService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/subjects", tags=["Subjects"]
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Subjects = Annotated[SubjectService, Depends(get_subject_service)]
CreationKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


@router.get("", response_model=SubjectPage)
def list_subjects(
    project_id: ScopedId,
    workspace_id: ScopedId,
    service: Subjects,
    kind: Annotated[SubjectKind | None, Query()] = None,
    archived: Annotated[bool, Query()] = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list(project_id, workspace_id, offset, limit, kind=kind, archived=archived)


@router.post("", response_model=SubjectRead)
def create_subject(
    project_id: ScopedId,
    workspace_id: ScopedId,
    payload: SubjectCreate,
    key: CreationKey,
    response: Response,
    service: Subjects,
):
    result, created = service.create(project_id, workspace_id, payload, idempotency_key=key)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return result


@router.get("/{subject_id}", response_model=SubjectRead)
def get_subject(
    project_id: ScopedId, workspace_id: ScopedId, subject_id: ScopedId, service: Subjects
):
    return service.get(project_id, workspace_id, subject_id)


@router.patch("/{subject_id}", response_model=SubjectRead)
def patch_subject(
    project_id: ScopedId,
    workspace_id: ScopedId,
    subject_id: ScopedId,
    payload: SubjectPatch,
    service: Subjects,
):
    return service.patch(project_id, workspace_id, subject_id, payload)


@router.get("/{subject_id}/usage", response_model=SubjectUsage)
def get_subject_usage(
    project_id: ScopedId, workspace_id: ScopedId, subject_id: ScopedId, service: Subjects
):
    return service.usage(project_id, workspace_id, subject_id)
