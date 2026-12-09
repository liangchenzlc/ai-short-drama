"""The single projection boundary from real execution facts to AgentTraceBlock and SSE events."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from copy import deepcopy
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from short_drama.agent.core.access import LeaseLost, lock_run
from short_drama.agent.core.events import append_event
from short_drama.agent.core.fence import owns_execution
from short_drama.agent.runtime.delta_buffer import _DeltaBuffer
from short_drama.agent.runtime.trace_content import (
    display_refs,
    display_safe,
    display_text,
    utf8_preview,
)
from short_drama.agent.task.queries import task_for_run
from short_drama.agent.tools.presentation import tool_trace_kind
from short_drama.core.exceptions import StorageUnavailable
from short_drama.core.time import utcnow
from short_drama.dao.assistant.execution.model_ledger import AgentModelLedgerDAO
from short_drama.dao.assistant.execution.trace import AssistantTraceDAO
from short_drama.domain.assistant.conversations.models import AgentEvent
from short_drama.domain.assistant.execution.models import AgentToolCall
from short_drama.domain.assistant.execution.scope import AgentExecutionScope
from short_drama.domain.assistant.execution.trace import AgentTraceBlock
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.schemas.assistant.operations.trace import TRACE_PREVIEW_BYTES, TraceBlock
from short_drama.utils.snowflake import next_id

if TYPE_CHECKING:
    from short_drama.agent.runtime.context import RuntimeContext
    from short_drama.agent.runtime.lease import ExecutionClaim

TERMINAL_TRACE = frozenset({"succeeded", "failed", "interrupted", "unknown", "cancelled"})
ARCHIVE_MAX_BYTES = 4 * 1024**2
logger = logging.getLogger(__name__)


def channel(text: str) -> dict:
    encoded = text.encode("utf-8")
    return {
        "preview": utf8_preview(text),
        "offset": 0,
        "total_bytes": len(encoded),
        "truncated": len(encoded) > TRACE_PREVIEW_BYTES,
    }


def text_parts_for_turn(session, conversation, run, turn_id, content=None):
    if not turn_id:
        return []
    rows = session.execute(
        select(AgentEvent.seq, AgentEvent.payload)
        .where(
            AgentEvent.conversation_id == conversation.id,
            AgentEvent.run_id == run.id,
            AgentEvent.event_type == "assistant.delta",
            AgentEvent.payload["turn_id"].as_string() == str(turn_id),
        )
        .order_by(AgentEvent.seq)
    ).all()
    chunks = {}
    for seq, payload in rows:
        offset, delta = payload.get("offset"), payload.get("delta")
        if isinstance(offset, int) and isinstance(delta, str):
            chunks.setdefault(offset, (seq, delta))
    expected_offset = 0
    text_chunks = []
    for offset, (seq, delta) in sorted(chunks.items()):
        if offset != expected_offset:
            return []
        text_chunks.append((seq, delta))
        expected_offset += len(delta.encode("utf-8"))
    text = "".join(delta for _, delta in text_chunks)
    if not text or (content is not None and text != content):
        return []
    return [
        {
            "turn_id": str(turn_id),
            "event_seq": min(seq for seq, _ in text_chunks),
            "content": text,
        }
    ]


def active_streaming_parts(
    session, conversation_id: int, run_ids: list[int], cursor: int
) -> list[dict]:
    """Assemble in-flight assistant.delta chunks for active runs."""
    if not run_ids:
        return []
    rows = session.execute(
        select(AgentEvent.run_id, AgentEvent.seq, AgentEvent.payload)
        .where(
            AgentEvent.conversation_id == conversation_id,
            AgentEvent.run_id.in_(run_ids),
            AgentEvent.event_type == "assistant.delta",
            AgentEvent.seq <= cursor,
        )
        .order_by(AgentEvent.seq)
    ).all()
    turns: dict[tuple[str, str], dict[int, tuple[int, str]]] = {}
    for run_id, seq, payload in rows:
        turn_id, offset, delta = payload.get("turn_id"), payload.get("offset"), payload.get("delta")
        if isinstance(turn_id, str) and isinstance(offset, int) and isinstance(delta, str):
            turns.setdefault((str(run_id), turn_id), {}).setdefault(offset, (seq, delta))
    parts = []
    for (run_id, turn_id), chunks in turns.items():
        ordered = sorted(chunks.items())
        parts.append(
            {
                "run_id": run_id,
                "turn": turn_id,
                "seq": min(seq for _, (seq, _) in ordered),
                "text": "".join(delta for _, (_, delta) in ordered),
            }
        )
    parts.sort(key=lambda item: item["seq"])
    return parts


def _parse_dt(value, fallback: datetime | None = None) -> datetime | None:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.removesuffix("Z"))
    return fallback


def _opt_int(value) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def save_block_locked(session, conversation, run, block, *, bindings=(), emit_event: bool = True):
    dao = AssistantTraceDAO(session)
    block_id = int(block["block_id"])
    existing = dao.get(conversation.id, run.id, block_id)
    previous = dao.to_internal_dict(existing) if existing is not None else {}
    if previous.get("status") in TERMINAL_TRACE and block["status"] not in TERMINAL_TRACE:
        return previous
    block = deepcopy(block)
    event_seq = conversation.next_event_seq
    next_version = int(previous.get("block_version", 0)) + 1
    started_seq = previous.get("started_seq", event_seq) if existing is not None else event_seq
    result_seq = previous.get("result_seq")
    if result_seq is None and block["status"] in TERMINAL_TRACE:
        result_seq = event_seq
    block["block_version"] = next_version
    block["started_seq"] = started_seq
    block["updated_seq"] = event_seq
    block["result_seq"] = result_seq

    saved_bindings = deepcopy(block.get("_resources", previous.get("_resources", [])))
    for binding in bindings:
        if not any(
            all(item.get(key) == value for key, value in binding.items()) for item in saved_bindings
        ):
            saved_bindings.append({"resource_id": str(next_id()), **deepcopy(binding)})
    block["resources"] = [
        {
            "resource_id": item["resource_id"],
            "name": display_safe(item["name"]),
            "kind": item["kind"],
            "byte_size": item.get("byte_size"),
            "total_bytes": item.get("total_bytes", item.get("byte_size")),
            "truncated": item.get("truncated", False),
            "available": item.get("available", True),
        }
        for item in saved_bindings
    ]
    if "undo_receipts" not in block and previous.get("undo_receipts"):
        block["undo_receipts"] = previous["undo_receipts"]

    public = TraceBlock.model_validate(
        {key: value for key, value in block.items() if not key.startswith("_")}
    ).model_dump(mode="json")

    now = utcnow()
    started_at = _parse_dt(block.get("started_at"), now) or now
    updated_at = _parse_dt(block.get("updated_at"), now) or now
    finished_at = _parse_dt(block.get("finished_at"))
    duration_ms = block.get("duration_ms")
    if duration_ms is not None:
        duration_ms = max(0, int(duration_ms))

    stored_payload = {
        "action": public["action"],
        "target": public["target"],
        "title": public["title"],
        "summary": public.get("summary", ""),
        "error": public.get("error"),
        "channels": public.get("channels", {}),
        "resources": public.get("resources", []),
        "_resources": saved_bindings,
        "result_refs": public.get("result_refs", []),
        "undo_receipts": public.get("undo_receipts", []),
        "workbench_change": public.get("workbench_change"),
    }

    if existing is None:
        row = AgentTraceBlock(
            id=block_id,
            conversation_id=conversation.id,
            run_id=run.id,
            scope_id=int(block["execution_scope_id"]),
            parent_call_id=_opt_int(block.get("parent_call_id")),
            tool_call_id=_opt_int(block.get("tool_call_id")),
            operation_id=_opt_int(block.get("operation_id")),
            turn_id=_opt_int(block.get("turn_id")),
            tool_name=block.get("tool_name"),
            kind=block["kind"],
            source=block["source"],
            trace_visibility=str(block.get("trace_visibility", "visible")),
            status=block["status"],
            block_version=next_version,
            started_seq=started_seq,
            updated_seq=event_seq,
            result_seq=result_seq,
            payload=stored_payload,
            started_at=started_at,
            updated_at=updated_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
        )
        session.add(row)
    else:
        existing.status = block["status"]
        existing.block_version = next_version
        existing.updated_seq = event_seq
        existing.result_seq = result_seq
        existing.payload = stored_payload
        existing.updated_at = updated_at
        existing.finished_at = finished_at
        existing.duration_ms = duration_ms

    if emit_event:
        append_event(
            session,
            conversation,
            "trace.block",
            public,
            run_id=run.id,
        )
    session.flush()
    return {**public, "_resources": saved_bindings}


def append_delta_locked(
    session,
    conversation,
    run,
    row: AgentTraceBlock,
    channel_name: str,
    text: str,
    offset: int | None = None,
) -> None:
    """Update channel preview in AgentTraceBlock and emit lightweight trace.delta chunks."""
    if row.status in TERMINAL_TRACE or not text:
        return
    payload = deepcopy(row.payload or {})
    channels = payload.setdefault("channels", {})
    current = channels.setdefault(channel_name, channel(""))
    cursor_offset = current["total_bytes"] if offset is None else offset
    now = utcnow()
    for start in range(0, len(text), 2048):
        piece = text[start : start + 2048]
        row.block_version += 1
        row.updated_seq = conversation.next_event_seq
        append_event(
            session,
            conversation,
            "trace.delta",
            {
                "block_id": str(row.id),
                "block_version": str(row.block_version),
                "execution_scope_id": str(row.scope_id),
                "parent_call_id": str(row.parent_call_id) if row.parent_call_id else None,
                "tool_call_id": str(row.tool_call_id) if row.tool_call_id else None,
                "source": row.source,
                "channel": channel_name,
                "offset": cursor_offset,
                "delta": piece,
                "created_at": now.isoformat() + "Z",
            },
            run_id=run.id,
        )
        piece_bytes = len(piece.encode("utf-8"))
        if not current["truncated"]:
            current["preview"] = utf8_preview(current["preview"] + piece)
        cursor_offset += piece_bytes
        current["total_bytes"] = cursor_offset
        current["truncated"] = cursor_offset > len(current["preview"].encode("utf-8"))
    row.payload = payload
    row.updated_at = now
    session.flush()


def operation_block_locked(session, conversation, run, operation, *, spec=None, state=None):
    from short_drama.agent.tools.registry import get_spec

    if spec is None:
        try:
            spec = get_spec(operation.tool_name)
        except KeyError:
            pass
    result = operation.result or {}
    if "_display" not in result and spec is not None:
        task = (
            state["task"]
            if isinstance(state, dict) and "task" in state
            else task_for_run(session, run)
        )
        graph_state = state["state"] if isinstance(state, dict) and "state" in state else {}
        display, bindings = spec.presentation(
            spec=spec,
            session=session,
            task=task,
            run=run,
            operation=operation,
            state=graph_state,
        )
        result = {
            **result,
            "_display": display.model_dump(mode="json"),
            "_trace_bindings": bindings,
        }
        operation.result = result
    display = (
        result["_display"]
        if "_display" in result
        else {
            "action": operation.tool_name,
            "target": {
                "kind": "task",
                "id": str(getattr(operation, "task_id", "") or ""),
                "display_name": "",
            },
            "title": operation.tool_name,
            "summary": "",
        }
    )
    scope = session.get(AgentExecutionScope, operation.scope_id)
    tool_call = session.get(AgentToolCall, operation.tool_call_id)
    prior = AssistantTraceDAO(session).latest(
        conversation.id, run.id, operation.id, conversation.next_event_seq - 1
    )
    prior_payload = (
        prior.payload if isinstance(prior, AgentTraceBlock) else (prior.payload if prior else {})
    )
    channels = deepcopy(prior_payload.get("channels", {}))
    channels["input"] = channel(display_text(operation.arguments))
    if operation.finished_at:
        channels["output"] = channel(
            display_text(
                {
                    key: value
                    for key, value in result.items()
                    if not key.startswith("_") and key != "delegation_inputs"
                }
            )
        )
    now = utcnow()
    kind = spec.trace_kind if spec is not None else tool_trace_kind(operation.tool_name)
    source = (
        spec.source
        if spec is not None
        else (
            prior.source
            if isinstance(prior, AgentTraceBlock)
            else prior_payload.get("source", "runtime")
        )
    )
    return save_block_locked(
        session,
        conversation,
        run,
        {
            **display,
            "block_id": str(operation.id),
            "run_id": str(run.id),
            "execution_scope_id": str(operation.scope_id),
            "parent_call_id": str(scope.parent_tool_call_id)
            if scope is not None and scope.parent_tool_call_id
            else None,
            "tool_call_id": str(operation.tool_call_id),
            "operation_id": str(operation.id),
            "subtask_id": str(operation.tool_call_id) if kind == "subtask" else None,
            "turn_id": str(tool_call.turn_id) if tool_call is not None else None,
            "tool_name": operation.tool_name,
            "kind": kind,
            "source": source,
            "trace_visibility": (spec.trace_visibility if spec is not None else "visible"),
            "status": operation.status,
            "started_at": operation.created_at,
            "updated_at": now,
            "finished_at": operation.finished_at,
            "duration_ms": int(
                (operation.finished_at - operation.created_at).total_seconds() * 1000
            )
            if operation.finished_at
            else None,
            "error": display_safe(operation.error),
            "channels": channels,
            "result_refs": display_refs(operation.result_refs),
            "workbench_change": result.get("workbench_change"),
        },
        bindings=result.get("_trace_bindings", []),
    )


def finish_trace_locked(session, conversation, run):
    dao = AssistantTraceDAO(session)
    for row in dao.non_terminal_for_run(conversation.id, run.id):
        if row.operation_id is not None:
            operation = session.get(AgentOperation, row.operation_id)
            if operation is not None:
                operation_block_locked(session, conversation, run, operation)
                continue
        block = dao.to_internal_dict(row)
        now = utcnow()
        block.update(
            status="interrupted",
            finished_at=now,
            updated_at=now,
            duration_ms=max(0, int((now - row.started_at).total_seconds() * 1000)),
        )
        save_block_locked(session, conversation, run, block)


class AgentEventAdapter:
    def __init__(self, context: RuntimeContext, *, storage=None) -> None:
        self.context, self.storage = context, storage
        self.model_buffers, self.model_content, self.completed_calls = {}, {}, set()

    async def accept(
        self, framework_event: dict | tuple, claim: ExecutionClaim | None = None
    ) -> None:
        if isinstance(framework_event, dict) and framework_event.get("type") == "model.content":
            await asyncio.to_thread(self.model_content_event, framework_event)

    def _bound(self, session):
        rows = lock_run(session, self.context.run_id)
        if (
            rows is None
            or not owns_execution(rows[2], self.context.fence)
            or rows[1].status == "deleted"
        ):
            raise LeaseLost()
        return rows[1], rows[2]

    def sandbox_locked(self, session, conversation, run, operation, kind, payload):
        dao = AssistantTraceDAO(session)
        row = dao.get(conversation.id, run.id, operation.id)
        if row is None:
            return
        if kind == "sandbox.log":
            name, text = payload["stream"], display_safe(payload["content"])
            append_delta_locked(session, conversation, run, row, name, text)
            return
        block = dao.to_internal_dict(row)
        if kind == "sandbox.log.archived":
            reference = payload["resource_ref"]
            current = block["channels"].setdefault(payload.get("stream", "log"), channel(""))
            current.update(total_bytes=payload["total_bytes"], truncated=True)
            binding = {
                "kind": "archive",
                "name": payload.get("stream", "log"),
                "locator": reference["uri"],
                "checksum": reference["checksum"],
                "total_bytes": payload["total_bytes"],
                "truncated": payload["archive_truncated"],
                "byte_size": reference["metadata"]["byte_size"],
            }
            save_block_locked(session, conversation, run, block, bindings=[binding])
        else:
            block["updated_at"] = utcnow()
            save_block_locked(session, conversation, run, block)

    def model_content_event(self, event: dict) -> None:
        call_id, name = event["model_call_id"], event["channel"]
        if name == "end":
            for key in [key for key in self.model_buffers if key[0] == call_id]:
                self.model_buffers.pop(key).add("", final=True)
            self._finish_model(call_id, event.get("status", "succeeded"))
            return
        text = display_safe(event["delta"])
        if not text:
            return
        key = (call_id, name)
        first = key not in self.model_buffers
        buffer = self.model_buffers.setdefault(key, _DeltaBuffer(self, event))
        buffer.add(text, final=first)

    def save_delta(self, event: dict, text: str, offset: int) -> str:
        call_id, name = event["model_call_id"], event["channel"]
        with self.context.locked_session() as session:
            conversation, run = self._bound(session)
            turn = AgentModelLedgerDAO(session, run.id).call(call_id)
            if turn is None or turn.usage["source"] != event["source"]:
                raise LeaseLost()
            scope = session.get(AgentExecutionScope, turn.scope_id)
            if name == "reasoning":
                # 内部压缩/摘要调用的思考不进入用户可见轨迹。
                if turn.usage["source"] == "summarization":
                    return "ok"
                self._model_block(session, conversation, run, turn, scope, text, offset)
                accumulated = self.model_content.setdefault(call_id, bytearray())
                accumulated.extend(
                    text.encode("utf-8")[: max(0, ARCHIVE_MAX_BYTES - len(accumulated))]
                )
            elif (
                name == "text"
                and event["source"] == "assistant"
                and turn.scope_id == self.context.root_scope_id
            ):
                for start in range(0, len(text), 2048):
                    piece = text[start : start + 2048]
                    append_event(
                        session,
                        conversation,
                        "assistant.delta",
                        {
                            "run_id": str(run.id),
                            "turn_id": str(turn.id),
                            "delta": piece,
                            "offset": offset,
                        },
                        run_id=run.id,
                    )
                    offset += len(piece.encode("utf-8"))
        return "ok"

    def _model_block(self, session, conversation, run, turn, scope, text, offset):
        dao = AssistantTraceDAO(session)
        row = dao.get(conversation.id, run.id, turn.id)
        if row is None:
            save_block_locked(
                session,
                conversation,
                run,
                {
                    "block_id": str(turn.id),
                    "run_id": str(run.id),
                    "turn_id": str(turn.id),
                    "model_call_id": str(turn.id),
                    "execution_scope_id": str(turn.scope_id),
                    "parent_call_id": str(scope.parent_tool_call_id)
                    if scope.parent_tool_call_id
                    else None,
                    "kind": "reasoning",
                    "source": {"tool_selection": "selector"}.get(turn.usage["source"], "assistant"),
                    "action": "模型思考",
                    "target": {
                        "kind": "model",
                        "id": str(run.model_config_id),
                        "display_name": run.config_snapshot["model_key"],
                    },
                    "title": "思考过程",
                    "status": "running",
                    "started_at": turn.started_at,
                    "updated_at": utcnow(),
                    "channels": {"reasoning": channel("")},
                },
            )
            row = dao.get(conversation.id, run.id, turn.id)
        if row is None or row.status in TERMINAL_TRACE:
            return
        append_delta_locked(session, conversation, run, row, "reasoning", text, offset=offset)

    def _finish_model(self, call_id: str, status: str) -> None:
        self.completed_calls.add(call_id)
        with self.context.locked_session() as session:
            conversation, run = self._bound(session)
            turn = AgentModelLedgerDAO(session, run.id).call(call_id)
            dao = AssistantTraceDAO(session)
            row = dao.get(conversation.id, run.id, turn.id) if turn else None
            if row is None:
                return
            block = dao.to_internal_dict(row)
            now = utcnow()
            block.update(
                status=status,
                finished_at=now,
                updated_at=now,
                duration_ms=max(0, int((now - turn.started_at).total_seconds() * 1000)),
            )
            save_block_locked(session, conversation, run, block)
            identifier = turn.id
            total_bytes = block["channels"].get("reasoning", {}).get("total_bytes", 0)
        content = bytes(self.model_content.pop(call_id, b""))
        if len(content) > TRACE_PREVIEW_BYTES:
            self.archive(
                identifier,
                "reasoning",
                content,
                total_bytes=total_bytes,
            )

    def operation_content(self, operation_id: int, *, result=None) -> None:
        with self.context.locked_session() as session:
            conversation, run = self._bound(session)
            operation = session.get(AgentOperation, operation_id)
            values = {"input": operation.arguments} if result is None else {"output": result}
            texts = {name: display_text(value) for name, value in values.items()}
        for name, text in texts.items():
            if len(text.encode("utf-8")) > TRACE_PREVIEW_BYTES:
                self.archive(
                    operation_id, name, text.encode("utf-8"), total_bytes=len(text.encode("utf-8"))
                )

    def archive(self, block_id: int, name: str, data: bytes, *, total_bytes: int) -> None:
        from short_drama.service.media.files.storage import StorageService
        from short_drama.storage.minio import MinioStorage

        client = None if self.storage else MinioStorage(self.context.settings)
        storage = self.storage or StorageService(client, self.context.settings)
        try:
            data = data[:ARCHIVE_MAX_BYTES].decode("utf-8", errors="ignore").encode("utf-8")
            invocation = f"operation:{block_id}"
            locator = storage.agent_resource_location(
                data, invocation_id=invocation, content_type="text/plain"
            ).locator
            binding = {
                "kind": "archive",
                "name": name,
                "locator": locator,
                "total_bytes": total_bytes,
                "truncated": total_bytes > len(data),
                "byte_size": len(data),
                "checksum": hashlib.sha256(data).hexdigest(),
                "available": False,
            }
            with self.context.locked_session() as session:
                conversation, run = self._bound(session)
                dao = AssistantTraceDAO(session)
                row = dao.get(conversation.id, run.id, block_id)
                if row is None:
                    return
                save_block_locked(
                    session, conversation, run, dao.to_internal_dict(row), bindings=[binding]
                )
            try:
                storage.freeze_agent_resource(
                    data, invocation_id=invocation, content_type="text/plain"
                )
            except StorageUnavailable:
                logger.exception(
                    "agent_trace_archive_unavailable",
                    extra={
                        "run_id": self.context.run_id,
                        "block_id": block_id,
                        "channel": name,
                    },
                )
                return
            with self.context.locked_session() as session:
                conversation, run = self._bound(session)
                dao = AssistantTraceDAO(session)
                row = dao.get(conversation.id, run.id, block_id)
                if row is None:
                    return
                block = dao.to_internal_dict(row)
                for item in block["_resources"]:
                    if item.get("locator") == locator:
                        item["available"] = True
                save_block_locked(session, conversation, run, block)
        finally:
            if client:
                client.close()

    def recover(self) -> None:
        """A replacement Worker never appends regenerated reasoning to an old call."""
        with self.context.locked_session() as session:
            conversation, run = self._bound(session)
            dao = AssistantTraceDAO(session)
            for row in dao.non_terminal_for_run(conversation.id, run.id):
                if row.kind == "reasoning" and row.status == "running":
                    values = dao.to_internal_dict(row)
                    now = utcnow()
                    values.update(
                        status="interrupted",
                        finished_at=now,
                        updated_at=now,
                        duration_ms=max(0, int((now - row.started_at).total_seconds() * 1000)),
                    )
                    save_block_locked(session, conversation, run, values)
