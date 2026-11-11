from typing import Annotated

from fastapi import APIRouter, Depends, Path

from short_drama.api.dependencies.creation import get_story_document_service
from short_drama.schemas.base import Identifier
from short_drama.schemas.creation.writing.story.document import (
    StoryDocumentPatch,
    StoryDocumentRead,
)
from short_drama.service.creation.writing.story.document import StoryDocumentService

router = APIRouter(
    prefix="/projects/{project_id}/workspaces/{workspace_id}/story", tags=["Story document"]
)
ScopedId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]
Story = Annotated[StoryDocumentService, Depends(get_story_document_service)]


@router.get("", response_model=StoryDocumentRead)
def get_story(project_id: ScopedId, workspace_id: ScopedId, service: Story):
    return service.get(project_id, workspace_id)


@router.patch("", response_model=StoryDocumentRead)
def patch_story(
    project_id: ScopedId, workspace_id: ScopedId, payload: StoryDocumentPatch, service: Story
):
    return service.patch(project_id, workspace_id, payload)
