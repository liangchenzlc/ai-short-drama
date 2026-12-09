"""Single-source-of-truth trajectory block state table (one row per block, updated in place)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.dialects.mysql import INTEGER, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.assistant.columns import _fk, _id, _json, _number, _time
from short_drama.domain.base import Base
from short_drama.domain.options import OPTIONS


class AgentTraceBlock(Base):
    __tablename__ = "agent_trace_blocks"

    id: Mapped[int] = _id()
    conversation_id: Mapped[int] = _number()
    run_id: Mapped[int] = _number()
    scope_id: Mapped[int] = _number()
    parent_call_id: Mapped[int | None] = _number(nullable=True)
    tool_call_id: Mapped[int | None] = _number(nullable=True)
    operation_id: Mapped[int | None] = _number(nullable=True)
    turn_id: Mapped[int | None] = _number(nullable=True)
    tool_name: Mapped[str | None] = mapped_column(
        VARCHAR(80, collation="utf8mb4_0900_bin"), nullable=True
    )
    kind: Mapped[str] = mapped_column(VARCHAR(16, collation="utf8mb4_0900_bin"))
    source: Mapped[str] = mapped_column(VARCHAR(24, collation="utf8mb4_0900_bin"))
    trace_visibility: Mapped[str] = mapped_column(
        VARCHAR(16, collation="utf8mb4_0900_bin"), server_default=text("'visible'")
    )
    status: Mapped[str] = mapped_column(
        VARCHAR(24, collation="utf8mb4_0900_bin"), server_default=text("'running'")
    )
    block_version: Mapped[int] = _number(1)
    started_seq: Mapped[int] = _number(0)
    updated_seq: Mapped[int] = _number(0)
    result_seq: Mapped[int | None] = _number(nullable=True)
    payload: Mapped[dict] = _json()
    started_at: Mapped[datetime] = _time()
    updated_at: Mapped[datetime] = _time()
    finished_at: Mapped[datetime | None] = _time(nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(INTEGER(unsigned=True), nullable=True)

    __table_args__ = (
        _fk(["conversation_id"], "agent_conversations", name="fk_agent_trace_blocks_conversation"),
        _fk(
            ["run_id", "conversation_id"],
            "agent_runs",
            ["id", "conversation_id"],
            name="fk_agent_trace_blocks_run",
        ),
        _fk(
            ["scope_id", "run_id"],
            "agent_execution_scopes",
            ["id", "run_id"],
            name="fk_agent_trace_blocks_scope",
        ),
        Index("idx_agent_trace_blocks_conv_seq", "conversation_id", "started_seq", "id"),
        Index("idx_agent_trace_blocks_run_seq", "run_id", "started_seq", "id"),
        Index("idx_agent_trace_blocks_operation", "operation_id"),
        CheckConstraint(
            "kind IN ('reasoning','tool','skill','subtask','sandbox','wait')",
            name="ck_agent_trace_blocks_kind",
        ),
        CheckConstraint(
            "trace_visibility IN ('visible','hidden')",
            name="ck_agent_trace_blocks_visibility",
        ),
        CheckConstraint("block_version > 0", name="ck_agent_trace_blocks_version"),
        CheckConstraint("JSON_TYPE(payload) = 'OBJECT'", name="ck_agent_trace_blocks_payload"),
        OPTIONS,
    )
