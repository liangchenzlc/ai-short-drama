"""Indexed single-source-of-truth queries over agent_trace_blocks."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from short_drama.domain.assistant.execution.trace import AgentTraceBlock
from short_drama.domain.assistant.undo.undo import AgentBatchUndo
from short_drama.schemas.assistant.operations.trace import TraceBlock, TracePage

TERMINAL_TRACE_STATUSES = frozenset({"succeeded", "failed", "interrupted", "unknown", "cancelled"})


class AssistantTraceDAO:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(
        self,
        conversation_id: int,
        run_id: int,
        block_id: int | str,
    ) -> AgentTraceBlock | None:
        row = self.session.get(AgentTraceBlock, int(block_id))
        if row is None or row.conversation_id != conversation_id or row.run_id != run_id:
            return None
        return row

    def latest(
        self,
        conversation_id: int,
        run_id: int,
        block_id: int | str,
        cursor: int | None = None,
    ) -> AgentTraceBlock | None:
        row = self.get(conversation_id, run_id, block_id)
        if row is None:
            return None
        if cursor is not None and row.started_seq > cursor:
            return None
        return row

    def non_terminal_for_run(self, conversation_id: int, run_id: int) -> list[AgentTraceBlock]:
        return list(
            self.session.scalars(
                select(AgentTraceBlock)
                .where(
                    AgentTraceBlock.conversation_id == conversation_id,
                    AgentTraceBlock.run_id == run_id,
                    AgentTraceBlock.status.not_in(TERMINAL_TRACE_STATUSES),
                )
                .order_by(AgentTraceBlock.started_seq, AgentTraceBlock.id)
            ).all()
        )

    def for_runs(
        self,
        conversation_id: int,
        run_ids: list[int],
        cursor: int,
    ) -> list[TraceBlock]:
        if not run_ids:
            return []
        rows = list(
            self.session.scalars(
                select(AgentTraceBlock)
                .where(
                    AgentTraceBlock.conversation_id == conversation_id,
                    AgentTraceBlock.run_id.in_(run_ids),
                    AgentTraceBlock.started_seq <= cursor,
                )
                .order_by(AgentTraceBlock.started_seq, AgentTraceBlock.id)
            ).all()
        )
        receipts = self._undo_receipts_by_operation(rows)
        return [
            self.to_trace_block(row, undo_receipts=receipts.get(row.operation_id)) for row in rows
        ]

    def page(
        self,
        conversation_id: int,
        run_id: int | None,
        cursor: int,
        *,
        before_seq: int | None = None,
        limit: int = 50,
    ) -> TracePage:
        conditions = [
            AgentTraceBlock.conversation_id == conversation_id,
            AgentTraceBlock.started_seq <= cursor,
        ]
        if run_id is not None:
            conditions.append(AgentTraceBlock.run_id == run_id)
        if before_seq is not None:
            conditions.append(AgentTraceBlock.started_seq < before_seq)
        selected = list(
            self.session.scalars(
                select(AgentTraceBlock)
                .where(*conditions)
                .order_by(AgentTraceBlock.started_seq.desc(), AgentTraceBlock.id.desc())
                .limit(limit + 1)
            ).all()
        )
        page_rows = selected[:limit]
        receipts = self._undo_receipts_by_operation(page_rows)
        return TracePage(
            items=[
                self.to_trace_block(row, undo_receipts=receipts.get(row.operation_id))
                for row in page_rows
            ],
            has_more=len(selected) > limit,
            next_before_seq=page_rows[-1].started_seq if len(selected) > limit else None,
            snapshot_cursor=cursor,
        )

    def _undo_receipts_by_operation(self, rows: list[AgentTraceBlock]) -> dict[int, list[dict]]:
        operation_ids = [row.operation_id for row in rows if row.operation_id is not None]
        if not operation_ids:
            return {}
        undos = self.session.scalars(
            select(AgentBatchUndo)
            .where(AgentBatchUndo.operation_id.in_(operation_ids))
            .order_by(AgentBatchUndo.id)
        ).all()
        grouped: dict[int, list[dict]] = {}
        for row in undos:
            grouped.setdefault(row.operation_id, []).append(
                {
                    "id": str(row.id),
                    "operation_id": str(row.operation_id),
                    "selected_keys": list(row.selected_keys),
                    "result_refs": list(row.result_refs),
                    "created_at": row.created_at.isoformat() + "Z",
                }
            )
        return grouped

    @staticmethod
    def to_internal_dict(row: AgentTraceBlock) -> dict:
        payload = row.payload or {}
        return {
            "block_id": str(row.id),
            "block_version": str(row.block_version),
            "run_id": str(row.run_id),
            "execution_scope_id": str(row.scope_id),
            "parent_call_id": str(row.parent_call_id) if row.parent_call_id is not None else None,
            "tool_call_id": str(row.tool_call_id) if row.tool_call_id is not None else None,
            "subtask_id": (
                str(row.tool_call_id)
                if row.kind == "subtask" and row.tool_call_id is not None
                else None
            ),
            "model_call_id": str(row.turn_id) if row.kind == "reasoning" and row.turn_id else None,
            "turn_id": str(row.turn_id) if row.turn_id is not None else None,
            "operation_id": str(row.operation_id) if row.operation_id is not None else None,
            "tool_name": row.tool_name,
            "kind": row.kind,
            "source": row.source,
            "trace_visibility": row.trace_visibility,
            "status": row.status,
            "started_seq": row.started_seq,
            "updated_seq": row.updated_seq,
            "result_seq": row.result_seq,
            "started_at": row.started_at,
            "updated_at": row.updated_at,
            "finished_at": row.finished_at,
            "duration_ms": row.duration_ms,
            "action": payload.get("action", ""),
            "target": payload.get("target", {"kind": "task", "id": None, "display_name": ""}),
            "title": payload.get("title", ""),
            "summary": payload.get("summary", ""),
            "error": payload.get("error"),
            "channels": payload.get("channels", {}),
            "resources": payload.get("resources", []),
            "_resources": payload.get("_resources", []),
            "result_refs": payload.get("result_refs", []),
            "undo_receipts": payload.get("undo_receipts", []),
            "workbench_change": payload.get("workbench_change"),
        }

    def to_trace_block(
        self,
        row: AgentTraceBlock,
        *,
        undo_receipts: list[dict] | None = None,
    ) -> TraceBlock:
        from short_drama.agent.core.events import public_event_payload

        data = self.to_internal_dict(row)
        if undo_receipts:
            data["undo_receipts"] = undo_receipts
        return TraceBlock.model_validate(public_event_payload("trace.block", data))
