"""Global conversation, logical task and durable tool/control display contracts."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from short_drama.schemas.assistant.context.inputs import AssistantMessageCreate
from short_drama.schemas.assistant.conversations.engine import Title
from short_drama.schemas.assistant.operations.questions import PendingQuestion
from short_drama.schemas.assistant.operations.runtime import MessageRead, RunRead
from short_drama.schemas.assistant.operations.script import ScriptReference
from short_drama.schemas.assistant.operations.trace import (
    ExecutionTarget,
    ToolTraceVisibility,
    TraceBlock,
)
from short_drama.schemas.assistant.tasks.director import DirectorEditSelection
from short_drama.schemas.base import (
    Identifier,
    InputModel,
    NonnegativeVersion,
    ReadModel,
    parse_identifier,
)
from short_drama.schemas.common import PageResponse
from short_drama.schemas.creation.drafts.drafts import DraftPurpose
from short_drama.schemas.creation.workspaces.changes import WorkbenchChange

TaskStatus = Literal[
    "queued",
    "running",
    "waiting_media",
    "waiting_input",
    "succeeded",
    "stopped",
    "paused_error",
    "paused_budget",
]
TaskPhase = Literal[
    "deciding",
    "tool_running",
    "waiting_media",
    "waiting_input",
    "settling_result",
    "reconciling",
    "at_boundary",
    "terminal",
]


class ConversationTitle(InputModel):
    title: Title = "新对话"

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Title must not be blank")
        return value.strip()


class GlobalConversationCreate(ConversationTitle):
    project_id: Identifier | None = None


class GlobalConversationPatch(ConversationTitle):
    row_version: Identifier
    title: Title


class GlobalConversationDelete(InputModel):
    row_version: Identifier


class ScriptSelection(InputModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=30000)

    @model_validator(mode="after")
    def valid_span(self):
        if self.end - self.start != len(self.text):
            raise ValueError("剧本选区与原文长度不一致")
        return self


class TaskSubjectReference(InputModel):
    field: (
        Literal[
            "source_text",
            "logline",
            "synopsis",
            "global_outline",
            "outline",
            "script",
            "description",
        ]
        | None
    ) = None
    selection: ScriptSelection | None = None
    project_id: Identifier
    workspace_id: Identifier | None = None
    episode_id: Identifier | None = None
    purpose: DraftPurpose | None = None
    source_kind: Literal["project", "canvas"]
    source_id: Annotated[str, Field(min_length=1, max_length=128)]
    kind: Literal[
        "workspace",
        "story",
        "episode",
        "subject",
        "generation_settings",
        "asset",
        "shot",
        "node",
        "image_group",
        "image_slot",
        "sound_line",
    ]
    id: Annotated[str, Field(min_length=1, max_length=128)]
    revision: Identifier
    content_revision: Identifier | None = None
    checksum: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def matching_subject(self):
        if (self.kind == "node") != (self.source_kind == "canvas"):
            raise ValueError("Subject must belong to the source kind")
        if self.source_kind == "project" and parse_identifier(self.source_id) != self.project_id:
            raise ValueError("Subject source must identify its owning project")
        if (self.source_kind == "project") != (self.workspace_id is not None):
            raise ValueError("Native subjects require an explicit workspace")
        if self.kind == "node" and self.episode_id is not None:
            raise ValueError("Canvas nodes cannot identify a native episode")
        if self.kind == "shot" and self.episode_id is None:
            raise ValueError("Shots require an explicit episode")
        if self.episode_id is not None and self.kind not in {
            "episode",
            "shot",
            "image_group",
            "image_slot",
            "generation_settings",
        }:
            raise ValueError("This subject has no episode location")
        if self.kind == "episode" and self.episode_id != parse_identifier(self.id):
            raise ValueError("Episode identity must match its location")
        if self.kind in {"workspace", "story"} and self.workspace_id != parse_identifier(self.id):
            raise ValueError("Workspace documents must identify their owning workspace")
        if (self.kind == "generation_settings") != (self.purpose is not None):
            raise ValueError("Only generation settings require a purpose")
        if self.purpose in {"storyboard_image", "storyboard_video"} and self.episode_id is None:
            raise ValueError("Shot generation settings require an episode")
        if self.kind == "sound_line" and not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", self.id):
            raise ValueError("Sound lines require a real saved line identifier")
        if self.kind not in {"node", "sound_line"}:
            parse_identifier(self.id)
        if self.kind != "node" and self.content_revision is not None:
            raise ValueError("Only canvas nodes have a separate content revision")
        if self.field and self.field not in {
            "workspace": {"source_text"},
            "story": {"logline", "synopsis", "global_outline"},
            "episode": {"outline", "script"},
            "subject": {"description"},
        }.get(self.kind, ()):
            raise ValueError("该对象没有此字段")
        if self.selection and self.field != "script":
            raise ValueError("只有正文可选中片段")
        return self


class TaskSubjectSelection(InputModel):
    expected_input_revision: NonnegativeVersion
    retain_keys: Annotated[list[str], Field(max_length=16)] = Field(default_factory=list)
    subjects: Annotated[list[TaskSubjectReference], Field(max_length=16)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def bounded_unique_selection(self):
        if len(self.retain_keys) + len(self.subjects) > 16:
            raise ValueError("A task can select at most 16 subjects")
        if any(not key.startswith("subject:") or len(key) != 72 for key in self.retain_keys):
            raise ValueError("Retained subjects require real subject keys")
        if len(set(self.retain_keys)) != len(self.retain_keys):
            raise ValueError("Retained subjects must be unique")
        keys = [
            (
                s.project_id,
                s.source_kind,
                s.source_id,
                s.workspace_id,
                s.kind,
                s.id,
                s.purpose,
                s.field,
                (s.selection.start, s.selection.end) if s.selection else None,
            )
            for s in self.subjects
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("Selected subjects must be unique")
        return self


class TaskSubjectLocation(ReadModel):
    project_id: Identifier
    workspace_id: Identifier | None = None
    episode_id: Identifier | None = None
    purpose: DraftPurpose | None = None
    assembly_id: Identifier | None = None
    kind: Literal[
        "workspace",
        "story",
        "episode",
        "subject",
        "generation_settings",
        "asset",
        "shot",
        "node",
        "sound_line",
    ]
    id: str
    canvas_id: str | None = None
    image_group_id: Identifier | None = None
    image_slot_id: Identifier | None = None


class TaskSubjectRead(TaskSubjectReference, ReadModel):
    subject_key: str
    snapshot_id: str
    project_name: str
    checksum: str
    name: str
    allowed_fields: list[str]
    source_location: TaskSubjectLocation | None = None


class TaskSubjectStatus(TaskSubjectRead):
    availability: Literal["current", "changed", "unavailable"]
    current_revision: Identifier | None = None
    current_content_revision: Identifier | None = None
    current_checksum: str | None = None


class TaskSubjectMetadata(ReadModel):
    task_id: Identifier
    input_revision: NonnegativeVersion
    applied_input_revision: NonnegativeVersion
    pending: bool
    items: list[TaskSubjectStatus]


class TaskSubjectOption(TaskSubjectReference):
    name: str
    project_name: str
    source_name: str


class SubjectAdoption(InputModel):
    selected: list[int] = Field(min_length=1, max_length=30)


class SubjectAdoptionRead(ReadModel):
    selected: list[int]
    workbench_change: WorkbenchChange


class TaskSubjectInspect(InputModel):
    subjects: Annotated[list[TaskSubjectReference], Field(min_length=1, max_length=16)]


class TaskExecutionTarget(InputModel):
    mode: Literal["standard", "infinite_canvas"]
    project_id: Identifier
    workspace_id: Identifier | None = None
    episode_id: Identifier | None = None
    canvas_id: Annotated[str, Field(min_length=1, max_length=128)] | None = None

    @model_validator(mode="after")
    def matching_canvas(self):
        if (self.mode == "infinite_canvas") != (self.canvas_id is not None):
            raise ValueError("Only a canvas target requires an explicit canvas identity")
        if (self.mode == "standard") != (self.workspace_id is not None):
            raise ValueError("Standard targets require an explicit workspace")
        if self.mode == "infinite_canvas" and self.episode_id is not None:
            raise ValueError("Canvas targets cannot identify a native episode")
        return self


class TaskAttachmentSelection(InputModel):
    expected_input_revision: NonnegativeVersion
    retain_ids: Annotated[list[Identifier], Field(max_length=16)]

    @model_validator(mode="after")
    def unique_attachments(self):
        if len(set(self.retain_ids)) != len(self.retain_ids):
            raise ValueError("Retained attachments must be unique")
        return self


class TaskAttachmentRead(ReadModel):
    id: Identifier
    kind: Literal["text", "image", "video", "audio"]
    name: str
    checksum_sha256: str
    available: bool


class TaskAttachmentMetadata(ReadModel):
    task_id: Identifier
    input_revision: NonnegativeVersion
    applied_input_revision: NonnegativeVersion
    pending: bool
    items: list[TaskAttachmentRead]


class EpisodeCountDecision(InputModel):
    request_id: Identifier
    choice: Literal["apply", "keep"]


class AssistantTaskMessage(AssistantMessageCreate):
    count_decision: EpisodeCountDecision | None = None
    creative: bool = False
    active_subject: TaskSubjectReference | None = None
    director: bool = False
    director_edit: DirectorEditSelection | None = None
    confirm_unknown: bool = False
    task_id: Identifier | None = None
    new_task: bool = False
    script_reference: ScriptReference | None = None
    subject_selection: TaskSubjectSelection | None = None
    attachment_selection: TaskAttachmentSelection | None = None
    execution_target: TaskExecutionTarget | None = None

    @model_validator(mode="after")
    def independent_task(self):
        if self.count_decision and not (self.creative and self.new_task and not self.director):
            raise ValueError("分集确认需作为独立创作回复发送")
        if self.director and (not self.new_task or len(self.skills or []) > 1):
            raise ValueError("导演任务须独立启动，最多指定一种导演方法")
        if self.director_edit and (self.task_id is None or len(self.director_edit.shots) > 16):
            raise ValueError("修改请求须指定导演任务，最多选择 16 镜")
        if self.new_task and self.task_id is not None:
            raise ValueError("A new task cannot address an existing task")
        if "subject_selection" in self.model_fields_set and self.subject_selection is None:
            raise ValueError("An explicit selection must provide its revision and desired subjects")
        if "attachment_selection" in self.model_fields_set and self.attachment_selection is None:
            raise ValueError("An attachment selection must provide its revision and retained IDs")
        return self


class TaskControlRequest(InputModel):
    kind: Literal["stop"]
    queued_run_id: Identifier | None = None


class OperationRead(ReadModel):
    workbench_change: WorkbenchChange | None = None
    action: str = ""
    target: ExecutionTarget | None = None
    title: str = ""
    id: Identifier
    task_id: Identifier
    run_id: Identifier
    call_id: Identifier
    turn_id: Identifier | None = None
    tool_name: str
    item_seq: int | None = None
    event_seq: int | None = None
    result_seq: int | None = None
    trace_visibility: ToolTraceVisibility = ToolTraceVisibility.VISIBLE
    label: str = ""
    tool_version: Identifier
    plan_revision: Identifier
    state_version: Identifier
    phase: TaskPhase
    outcome: Literal[
        "running",
        "waiting_media",
        "waiting_input",
        "reconciling",
        "succeeded",
        "failed",
        "conflict",
    ]
    result_refs: list[dict]
    skill_activations: list[dict] = Field(default_factory=list)
    undo_receipts: list[dict] = Field(default_factory=list)
    error: dict | None
    created_at: datetime
    finished_at: datetime | None


class PlanStep(InputModel):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
    ] = Field(description="简短步骤标题，去除首尾空白后为 1–160 字。")
    status: Literal["pending", "in_progress", "done", "failed", "skipped"] = Field(
        description="步骤状态：待执行、执行中、完成、失败或主动跳过。"
    )


class TaskPlanRead(ReadModel):
    revision: Identifier
    steps: list[PlanStep]


class TaskRead(ReadModel):
    director: bool = False
    can_change_model: bool = False
    id: Identifier
    conversation_id: Identifier
    goal: str
    status: TaskStatus
    phase: TaskPhase
    row_version: Identifier
    plan_revision: Identifier
    plan: TaskPlanRead
    input_revision: NonnegativeVersion
    applied_input_revision: NonnegativeVersion
    control_seq: NonnegativeVersion
    applied_control_seq: NonnegativeVersion
    control_state: Literal["none", "stop_pending", "redirect_pending", "delete_pending"]
    interruptions: dict = Field(
        default_factory=lambda: {"stop": True, "redirect": False, "resume": False}
    )
    execution_target: TaskExecutionTarget | None
    selected_subjects: list[TaskSubjectRead]
    source_context: dict | None
    skills: list[dict]
    skill_activations: list[dict] = Field(default_factory=list)
    media_usage: dict
    active_operation: OperationRead | None
    error: dict | None
    created_at: datetime
    updated_at: datetime


class TaskMessageAccepted(ReadModel):
    message: MessageRead
    task: TaskRead
    run: RunRead
    cursor: int


class TaskControlAccepted(ReadModel):
    control_id: Identifier
    task: TaskRead
    run: RunRead
    cursor: int


class TaskRuntimeState(ReadModel):
    title: str
    conversation_version: Identifier
    trace_blocks: list[TraceBlock] = Field(default_factory=list)
    has_more_trace: bool = False
    trace_before_seq: int | None = None
    pending_questions: list[PendingQuestion] = Field(default_factory=list)
    conversation_id: Identifier
    snapshot_cursor: int
    resume_cursor: int
    messages: PageResponse[MessageRead]
    runs: list[RunRead]
    tasks: list[TaskRead]
    operations: list[OperationRead]
    inputs: list[dict]
    has_more_tasks: bool
    has_more_operations: bool


class OperationDetailRead(OperationRead):
    result: dict | None


class OperationPage(ReadModel):
    items: list[OperationRead]
    has_more: bool
    next_after_id: Identifier | None
    snapshot_cursor: int
