"""Explicit authoritative directory. Tool definitions never import this aggregator."""

from collections.abc import Iterable
from dataclasses import replace

from short_drama.agent.task.director import task_allows_tool
from short_drama.agent.tools.ask_user.ask_user import SPEC as RUNTIME__ASK_USER
from short_drama.agent.tools.canvas.apply_canvas_patch import SPEC as WORKBENCH__APPLY_CANVAS_PATCH
from short_drama.agent.tools.context.enable_tools import SPEC as RUNTIME__ENABLE_TOOLS
from short_drama.agent.tools.context.propose_director_plan import SPEC as DIRECTOR_PROPOSAL
from short_drama.agent.tools.context.propose_subjects import SPEC as SUBJECT_PROPOSAL
from short_drama.agent.tools.context.record_task_observation import (
    SPEC as RUNTIME__RECORD_TASK_OBSERVATION,
)
from short_drama.agent.tools.context.update_plan import SPEC as RUNTIME__UPDATE_PLAN
from short_drama.agent.tools.contracts import (
    SANDBOX_TOOL_NAMES,
    SCRIPT_RUNNER_TOOLS,
    ToolSpec,
    require_tool_description,
)
from short_drama.agent.tools.delegation.task import SPEC as TASK
from short_drama.agent.tools.media_generation.get_generation_policy import (
    SPEC as RUNTIME__GET_GENERATION_POLICY,
)
from short_drama.agent.tools.media_generation.get_generation_status import (
    SPEC as WORKBENCH__GET_GENERATION_STATUS,
)
from short_drama.agent.tools.media_generation.submit_generation_batch import (
    SPEC as WORKBENCH__SUBMIT_GENERATION_BATCH,
)
from short_drama.agent.tools.media_generation.wait_generation import (
    SPEC as RUNTIME__WAIT_GENERATION,
)
from short_drama.agent.tools.memory.manage_memory import SPEC as RUNTIME__MANAGE_MEMORY
from short_drama.agent.tools.memory.read_conversation_history import (
    SPEC as RUNTIME__READ_CONVERSATION_HISTORY,
)
from short_drama.agent.tools.memory.read_memory import SPEC as RUNTIME__READ_MEMORY
from short_drama.agent.tools.presentation import tool_trace_kind
from short_drama.agent.tools.projects.list_projects import SPEC as WORKBENCH__LIST_PROJECTS
from short_drama.agent.tools.projects.read_project import SPEC as WORKBENCH__READ_PROJECT
from short_drama.agent.tools.resources.describe_creation_target import (
    SPEC as RUNTIME__DESCRIBE_CREATION_TARGET,
)
from short_drama.agent.tools.resources.extract_video_frame import (
    SPEC as WORKBENCH__EXTRACT_VIDEO_FRAME,
)
from short_drama.agent.tools.resources.read_image_content import (
    SPEC as WORKBENCH__READ_IMAGE_CONTENT,
)
from short_drama.agent.tools.resources.read_image_group import SPEC as WORKBENCH__READ_IMAGE_GROUP
from short_drama.agent.tools.resources.read_operation_receipt import (
    SPEC as RUNTIME__READ_OPERATION_RECEIPT,
)
from short_drama.agent.tools.resources.read_resource import SPEC as RUNTIME__READ_RESOURCE
from short_drama.agent.tools.resources.read_selected_subjects import (
    SPEC as RUNTIME__READ_SELECTED_SUBJECTS,
)
from short_drama.agent.tools.resources.set_image_group_primary import (
    SPEC as WORKBENCH__SET_IMAGE_GROUP_PRIMARY,
)
from short_drama.agent.tools.sandbox.edit_file import SPEC as EDIT_FILE
from short_drama.agent.tools.sandbox.execute import SPEC as EXECUTE
from short_drama.agent.tools.sandbox.export_artifacts import SPEC as RUNTIME__EXPORT_ARTIFACTS
from short_drama.agent.tools.sandbox.glob import SPEC as GLOB
from short_drama.agent.tools.sandbox.grep import SPEC as GREP
from short_drama.agent.tools.sandbox.import_resources import SPEC as RUNTIME__IMPORT_RESOURCES
from short_drama.agent.tools.sandbox.ls import SPEC as LS
from short_drama.agent.tools.sandbox.materialize_skill_resource import (
    SPEC as RUNTIME__MATERIALIZE_SKILL_RESOURCE,
)
from short_drama.agent.tools.sandbox.read_file import SPEC as READ_FILE
from short_drama.agent.tools.sandbox.write_file import SPEC as WRITE_FILE
from short_drama.agent.tools.skill.load_skill import SPEC as RUNTIME__LOAD_SKILL
from short_drama.agent.tools.skill.read_skill_resource import SPEC as RUNTIME__READ_SKILL_RESOURCE
from short_drama.agent.tools.skill.release_skill import SPEC as RUNTIME__RELEASE_SKILL
from short_drama.agent.tools.skill.search_skills import SPEC as RUNTIME__SEARCH_SKILLS
from short_drama.agent.tools.standard.edit_assets import SPEC as WORKBENCH__EDIT_STANDARD_ASSETS
from short_drama.agent.tools.standard.edit_storyboard import (
    SPEC as WORKBENCH__EDIT_STANDARD_STORYBOARD,
)
from short_drama.agent.tools.standard.edit_writing import SPEC as WORKBENCH__EDIT_STANDARD_WRITING
from short_drama.agent.tools.standard.read_assets import SPEC as WORKBENCH__READ_ASSETS
from short_drama.agent.tools.standard.read_workspace import (
    SPEC as WORKBENCH__READ_STANDARD_WORKSPACE,
)
from short_drama.agent.tools.standard.save_generation_settings import (
    SPEC as WORKBENCH__SAVE_GENERATION_SETTINGS,
)


def build_catalog(specs: Iterable[ToolSpec]) -> dict[str, ToolSpec]:
    result = {}
    for spec in specs:
        require_tool_description(spec.name, spec.description)
        if spec.name in result:
            raise ValueError(f"重复工具名称：{spec.name}")
        result[spec.name] = spec
    return result


TOOL_SPECS = (
    WORKBENCH__LIST_PROJECTS,
    WORKBENCH__READ_PROJECT,
    WORKBENCH__READ_ASSETS,
    WORKBENCH__READ_STANDARD_WORKSPACE,
    WORKBENCH__EDIT_STANDARD_WRITING,
    WORKBENCH__EDIT_STANDARD_ASSETS,
    WORKBENCH__EDIT_STANDARD_STORYBOARD,
    WORKBENCH__SAVE_GENERATION_SETTINGS,
    TASK,
    RUNTIME__ASK_USER,
    RUNTIME__WAIT_GENERATION,
    WORKBENCH__APPLY_CANVAS_PATCH,
    WORKBENCH__SUBMIT_GENERATION_BATCH,
    WORKBENCH__GET_GENERATION_STATUS,
    WORKBENCH__READ_IMAGE_GROUP,
    WORKBENCH__READ_IMAGE_CONTENT,
    WORKBENCH__SET_IMAGE_GROUP_PRIMARY,
    WORKBENCH__EXTRACT_VIDEO_FRAME,
    RUNTIME__GET_GENERATION_POLICY,
    RUNTIME__DESCRIBE_CREATION_TARGET,
    RUNTIME__READ_SELECTED_SUBJECTS,
    RUNTIME__READ_OPERATION_RECEIPT,
    RUNTIME__READ_RESOURCE,
    RUNTIME__SEARCH_SKILLS,
    RUNTIME__LOAD_SKILL,
    RUNTIME__READ_SKILL_RESOURCE,
    RUNTIME__RELEASE_SKILL,
    RUNTIME__READ_MEMORY,
    RUNTIME__MANAGE_MEMORY,
    RUNTIME__READ_CONVERSATION_HISTORY,
    RUNTIME__RECORD_TASK_OBSERVATION,
    RUNTIME__UPDATE_PLAN,
    DIRECTOR_PROPOSAL,
    SUBJECT_PROPOSAL,
    RUNTIME__ENABLE_TOOLS,
    EXECUTE,
    LS,
    READ_FILE,
    WRITE_FILE,
    EDIT_FILE,
    GLOB,
    GREP,
    RUNTIME__IMPORT_RESOURCES,
    RUNTIME__EXPORT_ARTIFACTS,
    RUNTIME__MATERIALIZE_SKILL_RESOURCE,
)
TOOL_SPECS = tuple(replace(spec, trace_kind=tool_trace_kind(spec.name)) for spec in TOOL_SPECS)
_CATALOG = build_catalog(TOOL_SPECS)
__all__ = [
    "SANDBOX_TOOL_NAMES",
    "SCRIPT_RUNNER_TOOLS",
    "TOOL_SPECS",
    "available_specs",
    "default_tool_names",
    "get_spec",
    "tool_catalog",
]


def get_spec(name: str) -> ToolSpec:
    return _CATALOG[name]


def default_tool_names(mode: str | None = None) -> frozenset[str]:
    return frozenset(spec.name for spec in TOOL_SPECS if spec.is_default_for(mode))


def available_specs(
    task,
    *,
    media_enabled: bool,
    workbench_enabled: bool = True,
    memory_enabled: bool = True,
    sandbox_enabled: bool = True,
) -> tuple[ToolSpec, ...]:
    mode = (task.execution_target or {}).get("mode")
    capabilities = {
        "none": True,
        "workbench_write": workbench_enabled,
        "media_generate": workbench_enabled and media_enabled,
        "memory_read": memory_enabled,
        "memory_write": memory_enabled,
    }
    return tuple(
        spec
        for spec in TOOL_SPECS
        if spec.expose_assistant
        and task_allows_tool(task, spec.name)
        and (spec.source != "business" or bool(mode))
        and (not spec.modes or mode in spec.modes)
        and (sandbox_enabled or spec.name not in SANDBOX_TOOL_NAMES)
        and capabilities[spec.required_capability]
    )


def tool_catalog(
    task,
    *,
    media_enabled: bool,
    workbench_enabled: bool = True,
    memory_enabled: bool = True,
    sandbox_enabled: bool = True,
) -> list[dict]:
    return [
        {"name": spec.name, "description": spec.description, "effect": spec.effect}
        for spec in available_specs(
            task,
            media_enabled=media_enabled,
            workbench_enabled=workbench_enabled,
            memory_enabled=memory_enabled,
            sandbox_enabled=sandbox_enabled,
        )
    ]
