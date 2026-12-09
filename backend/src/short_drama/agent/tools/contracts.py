"""Single tool definition contract; injected identity never belongs to model arguments."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError

from short_drama.agent.tools.presentation import project_display
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.assistant.operations.trace import ToolTraceVisibility

ToolEffect = Literal[
    "read", "write", "submit", "context", "wait", "ask_user", "execute", "delegate"
]
ToolCapability = Literal["none", "workbench_write", "media_generate", "memory_read", "memory_write"]
WriteDomain = Literal["standard", "canvas", "media"]
DefaultModes = frozenset[str] | Literal["always"] | None
TOOL_VERSION = 8


def compact_json_schema(schema: Any) -> Any:
    """Drop redundant Pydantic `title` and `default: null` metadata to trim tool token overhead."""
    if isinstance(schema, list):
        return [compact_json_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    nullable = isinstance(schema.get("anyOf"), list) and any(
        isinstance(option, dict) and option.get("type") == "null" for option in schema["anyOf"]
    )
    return {
        key: compact_json_schema(value)
        for key, value in schema.items()
        if key != "title" and not (key == "default" and value is None and nullable)
    }


def validate_tool_arguments(schema, arguments):
    try:
        return schema.model_validate(arguments)
    except ValidationError as error:
        raise WorkflowError(
            "invalid_tool_arguments",
            "工具参数不符合契约，此次未执行。请按 fields 中的错误原因修正。",
            422,
            details={
                "fields": [
                    {
                        "path": ".".join(str(part)[:80] for part in item["loc"][:8]) or "$",
                        "reason": item["type"],
                        "message": str(item.get("msg", "")).removeprefix("Value error, ")[:200],
                    }
                    for item in error.errors(
                        include_input=False, include_context=False, include_url=False
                    )[:12]
                ]
            },
        ) from None


@dataclass(frozen=True)
class ToolDescription:
    purpose: str
    usage: str
    recovery: str
    example: str | None = None

    def render(self) -> str:
        lines = [
            f"用途：{self.purpose}",
            f"使用规则：{self.usage}",
            f"返回与恢复：{self.recovery}",
        ]
        if self.example:
            lines.append(f"调用示例：{self.example}")
        return "\n".join(lines)


DESCRIPTION_HEADINGS = (
    "用途：",
    "使用规则：",
    "返回与恢复：",
)


def require_tool_description(name: str, description: str) -> None:
    missing = [heading[:-1] for heading in DESCRIPTION_HEADINGS if heading not in description]
    if missing:
        raise ValueError(f"工具 {name} 的描述契约缺少章节：{', '.join(missing)}")
    empty = [
        heading[:-1]
        for heading in DESCRIPTION_HEADINGS
        if not next(
            (
                line.partition("：")[2].strip()
                for line in description.splitlines()
                if line.startswith(heading)
            ),
            "",
        )
    ]
    if empty:
        raise ValueError(f"工具 {name} 的描述契约章节不能为空：{', '.join(empty)}")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_schema: type[BaseModel] | dict[str, Any]
    handler: Callable[..., Any] | BaseTool
    effect: ToolEffect = "read"
    required_capability: ToolCapability = "none"
    expose_mcp: bool = False
    expose_assistant: bool = True
    source: Literal["business", "runtime"] = "business"
    modes: frozenset[str] = frozenset()
    presentation: Callable[..., Any] = project_display
    trace_kind: Literal["tool", "skill", "sandbox", "subtask", "wait"] = "tool"
    default_modes: DefaultModes = None
    write_domain: WriteDomain | None = None
    child_allowed: bool = True
    hidden: bool = False
    prepare: Callable[..., dict] | None = None
    skill_state: bool = False

    def is_default_for(self, mode: str | None) -> bool:
        if self.default_modes == "always":
            return True
        return bool(mode and self.default_modes and mode in self.default_modes)

    @property
    def trace_visibility(self) -> ToolTraceVisibility:
        return ToolTraceVisibility.HIDDEN if self.hidden else ToolTraceVisibility.VISIBLE


CANVAS_TOOL = "workbench__apply_canvas_patch"
IMAGE_READ_TOOL = "workbench__read_image_group"
IMAGE_CONTENT_TOOL = "workbench__read_image_content"
IMAGE_PRIMARY_TOOL = "workbench__set_image_group_primary"
EXTRACT_VIDEO_FRAME_TOOL = "workbench__extract_video_frame"
MEDIA_TOOL = "workbench__submit_generation_batch"
MEDIA_STATUS_TOOL = "workbench__get_generation_status"
WAIT_GENERATION_TOOL = "runtime__wait_generation"
STANDARD_WRITING_TOOL = "workbench__edit_standard_writing"
STANDARD_ASSETS_TOOL = "workbench__edit_standard_assets"
STANDARD_STORYBOARD_TOOL = "workbench__edit_standard_storyboard"
STANDARD_GENERATION_TOOL = "workbench__save_generation_settings"
STANDARD_WRITE_TOOLS = frozenset(
    {
        STANDARD_WRITING_TOOL,
        STANDARD_ASSETS_TOOL,
        STANDARD_STORYBOARD_TOOL,
        STANDARD_GENERATION_TOOL,
    }
)
SANDBOX_TOOL_NAMES = frozenset(
    {
        "execute",
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "glob",
        "grep",
        "runtime__import_resources",
        "runtime__export_artifacts",
        "runtime__materialize_skill_resource",
    }
)
SCRIPT_RUNNER_TOOLS = ("runtime__materialize_skill_resource", "execute")
MEMORY_READ_LIMIT = 20000
