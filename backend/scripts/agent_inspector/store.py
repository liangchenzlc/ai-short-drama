"""Narrow SELECT projections: large model requests and tool bodies load only on inspection."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from short_drama.domain.assistant.conversations.models import (
    AgentConversation,
    AgentEvent,
    AgentMessage,
)
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall, AgentTurn
from short_drama.domain.assistant.execution.scope import AgentExecutionScope
from short_drama.domain.assistant.tasks.task import AgentOperation

from .projection import request_view, response_view, safe_value

VISIBLE = AgentConversation.status.in_(("active", "archived"))
# These stream fragments and start/end notifications duplicate durable turns, calls and messages.
DUPLICATES = (
    "trace.block",
    "trace.delta",
    "assistant.delta",
    "decision.started",
    "decision.completed",
    "step.started",
    "step.finished",
    "message.created",
)


def rows(db, query):
    return [
        {
            k: (
                v.replace(tzinfo=UTC).isoformat()
                if isinstance(v, datetime)
                else str(v)
                if v is not None and (k == "id" or k.endswith("_id"))
                else v
            )
            for k, v in row.items()
        }
        for row in db.execute(query).mappings()
    ]


def one(db, query):
    result = rows(db, query)
    if not result:
        raise HTTPException(404, "记录不存在或会话已删除")
    return result[0]


def conversations(db, search, offset):
    query = select(
        AgentConversation.id,
        AgentConversation.title,
        AgentConversation.updated_at,
        AgentConversation.project_id,
        AgentConversation.status,
    ).where(VISIBLE)
    if search:
        match = AgentConversation.title.contains(search, autoescape=True)
        if search.isascii() and search.isdigit() and int(search) < 2**64:
            match = or_(match, AgentConversation.id == int(search))
        query = query.where(match)
    items = rows(
        db,
        query.order_by(AgentConversation.updated_at.desc(), AgentConversation.id.desc())
        .offset(offset)
        .limit(41),
    )
    return {"items": safe_value(items[:40]), "more": len(items) > 40}


def conversation(db, cid):
    info = one(
        db,
        select(
            AgentConversation.id,
            AgentConversation.title,
            AgentConversation.updated_at,
            AgentConversation.project_id,
            AgentConversation.owner_user_id,
        ).where(AgentConversation.id == cid, VISIBLE),
    )
    runs = rows(
        db,
        select(
            AgentRun.id,
            AgentRun.status,
            AgentRun.created_at,
            AgentRun.trigger_message_id,
            func.left(AgentMessage.content, 100).label("trigger"),
        )
        .join_from(AgentRun, AgentMessage, AgentMessage.id == AgentRun.trigger_message_id)
        .where(AgentRun.conversation_id == cid)
        .order_by(AgentRun.created_at.desc(), AgentRun.id.desc()),
    )
    messages = rows(
        db,
        select(
            AgentMessage.id,
            AgentMessage.seq,
            AgentMessage.role,
            AgentMessage.kind,
            AgentMessage.created_at,
            func.left(AgentMessage.content, 100).label("preview"),
        )
        .where(AgentMessage.conversation_id == cid)
        .order_by(AgentMessage.seq),
    )
    return safe_value({**info, "runs": runs, "messages": messages})


def run_query(cid, rid):
    return (
        select(AgentRun.id)
        .join_from(AgentRun, AgentConversation, AgentConversation.id == AgentRun.conversation_id)
        .where(AgentRun.id == rid, AgentConversation.id == cid, VISIBLE)
    )


def timeline(db, cid, rid):
    info = one(
        db,
        run_query(cid, rid).add_columns(
            AgentRun.status,
            AgentRun.phase,
            AgentRun.error,
            AgentRun.config_snapshot["model_key"].as_string().label("model"),
            AgentRun.checkpoint["creative_binding"]["updates"]["creative_route"].label("route"),
        ),
    )
    scopes = rows(
        db,
        select(
            AgentExecutionScope.id,
            AgentExecutionScope.scope_key,
            AgentExecutionScope.parent_tool_call_id,
        ).where(AgentExecutionScope.run_id == rid),
    )
    turns = rows(
        db,
        select(
            AgentTurn.id,
            AgentTurn.scope_id,
            AgentTurn.turn_no,
            AgentTurn.status,
            AgentTurn.created_at,
            AgentTurn.usage["source"].as_string().label("source"),
        ).where(AgentTurn.run_id == rid),
    )
    calls = rows(
        db,
        select(
            AgentToolCall.id,
            AgentToolCall.scope_id,
            AgentToolCall.turn_id,
            AgentToolCall.tool_name,
            AgentToolCall.status,
            AgentToolCall.created_at,
            AgentToolCall.arguments["parsed"]["name"].as_string().label("target"),
        ).where(AgentToolCall.run_id == rid),
    )
    events = rows(
        db,
        select(AgentEvent.id, AgentEvent.seq, AgentEvent.event_type, AgentEvent.created_at).where(
            AgentEvent.run_id == rid,
            AgentEvent.conversation_id == cid,
            AgentEvent.event_type.not_in(DUPLICATES),
        ),
    )
    items = [
        dict(row, kind=kind)
        for kind, group in (("model", turns), ("tool", calls), ("event", events))
        for row in group
    ]
    return safe_value(
        {
            **info,
            "scopes": scopes,
            "items": sorted(items, key=lambda r: (r["created_at"], int(r["id"]))),
        }
    )


def message(db, cid, mid):
    return safe_value(
        one(
            db,
            select(
                AgentMessage.id,
                AgentMessage.seq,
                AgentMessage.role,
                AgentMessage.kind,
                AgentMessage.content,
                AgentMessage.references,
                AgentMessage.artifacts,
                AgentMessage.created_at,
            )
            .join_from(
                AgentMessage,
                AgentConversation,
                AgentConversation.id == AgentMessage.conversation_id,
            )
            .where(AgentConversation.id == cid, VISIBLE, AgentMessage.id == mid),
        )
    )


def detail(db, cid, rid, kind, item):
    one(db, run_query(cid, rid))
    if kind == "event":
        value = one(
            db,
            select(AgentEvent.seq, AgentEvent.event_type, AgentEvent.payload).where(
                AgentEvent.run_id == rid, AgentEvent.id == item
            ),
        )
    elif kind == "model":
        turn = one(
            db,
            select(
                AgentTurn.request_messages, AgentTurn.response, AgentTurn.usage, AgentTurn.error
            ).where(AgentTurn.run_id == rid, AgentTurn.id == item),
        )
        value = {
            **request_view(turn["request_messages"]),
            "output": response_view(turn["response"]),
            "usage": turn["usage"],
            "error": turn["error"],
        }
    else:
        value = one(
            db,
            select(
                AgentToolCall.provider_call_id,
                AgentToolCall.arguments,
                AgentToolCall.result,
                AgentToolCall.error,
                AgentOperation.id.label("operation_id"),
                AgentOperation.status.label("operation_status"),
                AgentOperation.result.label("operation_result"),
                AgentOperation.error.label("operation_error"),
            )
            .outerjoin_from(
                AgentToolCall, AgentOperation, AgentOperation.tool_call_id == AgentToolCall.id
            )
            .where(AgentToolCall.run_id == rid, AgentToolCall.id == item),
        )
    return safe_value(value)
