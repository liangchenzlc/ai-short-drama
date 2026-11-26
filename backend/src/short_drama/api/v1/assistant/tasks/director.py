from fastapi import APIRouter

from short_drama.api.dependencies.assistant import Key, Tasks
from short_drama.schemas.assistant.tasks.director import (
    DirectorAdoption,
    DirectorApproval,
    DirectorModeChange,
    DirectorPlanRead,
    DirectorProposalDecision,
    DirectorSceneEdit,
    DirectorSelection,
    DirectorShotEdit,
)
from short_drama.schemas.base import Identifier

router = APIRouter(prefix="/tasks/{task_id}/director")


@router.get("", response_model=DirectorPlanRead | None)
def director_plan(task_id: Identifier, service: Tasks):
    return service.director_plan(task_id)


@router.patch("/shot", response_model=DirectorPlanRead)
def edit_director_shot(task_id: Identifier, payload: DirectorShotEdit, service: Tasks):
    return service.director_change(task_id, "edit", payload)


@router.patch("/scene", response_model=DirectorPlanRead)
def edit_director_scene(task_id: Identifier, payload: DirectorSceneEdit, service: Tasks):
    return service.director_change(task_id, "scene", payload)


@router.post("/proposal", response_model=DirectorPlanRead)
def decide_director_proposal(
    task_id: Identifier, payload: DirectorProposalDecision, service: Tasks
):
    return service.director_change(task_id, "proposal", payload)


@router.post("/build", response_model=DirectorPlanRead)
def build_director_shots(task_id: Identifier, payload: DirectorSelection, service: Tasks):
    return service.director_change(task_id, "build", payload)


@router.post("/approve", response_model=DirectorPlanRead)
def approve_director_batch(
    task_id: Identifier, payload: DirectorApproval, service: Tasks, idempotency_key: Key
):
    return service.director_change(task_id, "approve", payload, idempotency_key)


@router.post("/mode", response_model=DirectorPlanRead)
def change_director_mode(task_id: Identifier, payload: DirectorModeChange, service: Tasks):
    return service.director_change(task_id, "manual", payload)


@router.post("/adopt", response_model=DirectorPlanRead)
def adopt_director_result(task_id: Identifier, payload: DirectorAdoption, service: Tasks):
    return service.director_change(task_id, "adopt", payload)
