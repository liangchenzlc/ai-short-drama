"""Owner-only memory management CRUD routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from short_drama.api.dependencies.session import get_session
from short_drama.schemas.assistant.memory.memory import (
    MemoryCreate,
    MemoryPatch,
    MemoryRead,
    MemoryVersion,
)
from short_drama.schemas.base import Identifier
from short_drama.schemas.common import PageResponse
from short_drama.service.assistant.memory.memory import AgentMemoryService

router = APIRouter(prefix="/memory")


def service(session: Session = Depends(get_session)):
    return AgentMemoryService(session)


Memories = Annotated[AgentMemoryService, Depends(service)]


@router.get("", response_model=PageResponse[MemoryRead])
def list_memories(
    service: Memories,
    query: Annotated[str | None, Query(max_length=120)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    include_forgotten: bool = False,
):
    return service.list_items(
        query=query,
        offset=offset,
        limit=limit,
        include_forgotten=include_forgotten,
    )


@router.post("", response_model=MemoryRead, status_code=201)
def create_memory(
    payload: MemoryCreate,
    service: Memories,
    idempotency_key: Annotated[
        str, Header(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_:-]+$")
    ],
):
    return service.create_item(payload, idempotency_key)


@router.get("/{memory_id}", response_model=MemoryRead)
def read_memory(memory_id: Identifier, service: Memories):
    return service.get_item(memory_id)


@router.patch("/{memory_id}", response_model=MemoryRead)
def patch_memory(memory_id: Identifier, payload: MemoryPatch, service: Memories):
    return service.patch_item(memory_id, payload)


@router.delete("/{memory_id}", response_model=MemoryRead)
def forget_memory(memory_id: Identifier, payload: MemoryVersion, service: Memories):
    return service.forget_item(memory_id, payload)
