from dataclasses import replace

from pydantic import Field, model_validator

from short_drama.agent.task.events import task_event
from short_drama.agent.tools.context.update_plan_description import (
    DESCRIPTION,
    STANDARD_DESCRIPTION,
)
from short_drama.agent.tools.runtime import runtime_spec
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.schemas.assistant.operations.delivery import StandardDelivery
from short_drama.schemas.assistant.tasks.task import PlanStep
from short_drama.schemas.base import InputModel
from short_drama.service.assistant.execution.delivery import (
    DELIVERY_STEP,
    freeze_delivery,
    model_plan_steps,
)
from short_drama.service.base import utcnow


class UpdatePlanInput(InputModel):
    steps: list[PlanStep] = Field(
        min_length=1, max_length=20, description="完整替换的 1–20 个步骤，最多一个步骤执行中。"
    )

    @model_validator(mode="after")
    def one_active_step(self):
        if sum(step.status == "in_progress" for step in self.steps) > 1:
            raise ValueError("最多一个步骤处于 in_progress")
        return self


class StandardUpdatePlanInput(UpdatePlanInput):
    delivery: StandardDelivery | None = Field(
        default=None,
        description="标准工作台写入前登记本轮原生交付；提交一次，后续更新进度不传此字段。",
    )


def invoke_locked(
    session, conversation, task, operation, values, settings, *, resource_prepared=None
):
    delivery = freeze_delivery(task, operation, getattr(values, "delivery", None))
    steps = model_plan_steps(step.model_dump() for step in values.steps)
    plan = {"steps": steps}
    if delivery:
        plan = {
            "steps": [*steps, {"title": DELIVERY_STEP, "status": "pending"}],
            "standard_delivery": delivery,
        }
    updated = plan != task.plan
    if updated:
        task.plan = plan
        task.plan_revision += 1
        task.row_version += 1
        task.updated_at = utcnow()
        task_event(
            session,
            conversation,
            task,
            "plan.updated",
            run=session.get(AgentRun, operation.run_id),
            steps=plan["steps"],
        )
    return {"updated": updated, "plan_revision": str(task.plan_revision), "steps": steps}


SPEC = runtime_spec(
    "runtime__update_plan",
    DESCRIPTION,
    UpdatePlanInput,
    invoke_locked,
    effect="context",
    fixed=True,
    child_allowed=False,
    hidden=True,
)

STANDARD_SPEC = replace(SPEC, description=STANDARD_DESCRIPTION, args_schema=StandardUpdatePlanInput)
