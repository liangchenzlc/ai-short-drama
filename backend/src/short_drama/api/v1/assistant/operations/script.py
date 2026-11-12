from fastapi import APIRouter

from short_drama.api.dependencies.assistant import Tasks
from short_drama.schemas.assistant.operations.script import (
    ScriptProposalRead,
)
from short_drama.schemas.base import Identifier

router = APIRouter()


@router.get("/operations/{operation_id}/script-proposal", response_model=ScriptProposalRead)
def script_proposal(operation_id: Identifier, service: Tasks):
    return service.script_proposal(operation_id)
