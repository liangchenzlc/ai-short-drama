"""Frozen task selections and read-only text from the same conversation."""

import json
import re

from sqlalchemy import select

from short_drama.agent.context.delegation import delegated_inputs_locked
from short_drama.core.exceptions import WorkflowError
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.tasks.task import AgentTaskInput

TEXT_ATTACHMENT_INDEX = "conversation-text-attachments"
TEXT_ATTACHMENT_PAGE = 16


def attachment_snapshot(row, storage_locator=None):
    return {
        "id": str(row.id),
        "kind": row.kind,
        "name": row.input_metadata.get("reference_token", row.name),
        "text_content": row.text_content,
        "storage_locator": storage_locator,
        "checksum_sha256": row.checksum_sha256,
        "metadata": row.input_metadata,
    }


def task_attachments(session, task, *, include_pending=False, restricted_ids=()):
    query = select(AgentTaskInput).where(AgentTaskInput.task_id == task.id)
    if not include_pending:
        query = query.where(AgentTaskInput.input_revision <= task.applied_input_revision)
    selected = {}
    for item in session.scalars(query.order_by(AgentTaskInput.input_revision)).all():
        payload = item.payload
        if "retained_attachment_ids" in payload:
            selected = {
                key: value
                for key, value in selected.items()
                if key in payload["retained_attachment_ids"]
            }
        if item.message_id not in restricted_ids:
            selected.update(
                (value["id"], value)
                for value in payload.get("attachments", [])
                if value["id"].isdecimal()
            )
    return selected


def readable_attachments(session, conversation, task, *, restricted_ids=(), delegated=None):
    selected = task_attachments(session, task, restricted_ids=restricted_ids)
    if (task.execution_target or {}).get("mode") == "standard":
        for key, value in _sent_text_attachments(
            session, conversation, task, restricted_ids
        ).items():
            selected.setdefault(key, value)
    if delegated is not None:
        allowed = {ref["ref_id"] for ref in delegated.get("resources", [])}
        selected = {key: item for key, item in selected.items() if key in allowed}
    available = available_attachment_ids(session, conversation, selected)
    return {key: item for key, item in selected.items() if key in available}


def _sent_text_attachments(session, conversation, task, restricted_ids):
    through_seq = (
        select(AgentMessage.seq)
        .join(AgentTaskInput, AgentTaskInput.message_id == AgentMessage.id)
        .where(
            AgentTaskInput.task_id == task.id,
            AgentTaskInput.input_revision <= task.applied_input_revision,
        )
        .order_by(AgentTaskInput.input_revision.desc())
        .limit(1)
        .scalar_subquery()
    )
    # An upload alone is not consent. Follow the first sent message, never a later draft.
    rows = session.scalars(
        select(AgentAttachment)
        .join(AgentMessage, AgentMessage.id == AgentAttachment.attached_message_id)
        .where(
            AgentAttachment.conversation_id == conversation.id,
            AgentAttachment.owner_user_id == conversation.owner_user_id,
            AgentAttachment.kind == "text",
            AgentAttachment.input_metadata["source_type"].as_string().is_(None),
            AgentAttachment.deleted_at.is_(None),
            AgentMessage.conversation_id == conversation.id,
            AgentMessage.task_id != task.id,
            AgentMessage.seq < through_seq,
            AgentMessage.id.not_in(restricted_ids),
        )
        .order_by(AgentMessage.seq.desc(), AgentAttachment.id.desc())
    )
    return {str(row.id): attachment_snapshot(row) for row in rows}


def _uploaded_text(item):
    return item["kind"] == "text" and not item.get("metadata", {}).get("source_type")


def text_attachments(attachments):
    return {
        key: item for key, item in attachments.items() if key.isdecimal() and _uploaded_text(item)
    }


def text_attachment_keys(attachments):
    return attachment_keys(text_attachments(attachments))


def scoped_text_attachment_keys(session, conversation, task, restricted):
    if (task.execution_target or {}).get("mode") != "standard":
        return set()
    binding = session.info.get("assistant_scope")
    delegated = delegated_inputs_locked(session, *binding) if binding else None
    return text_attachment_keys(
        readable_attachments(
            session, conversation, task, restricted_ids=restricted, delegated=delegated
        )
    )


def message_attachment_keys(messages):
    return {
        key
        for message in messages
        for key in message.additional_kwargs.get("subject_keys", [])
        if key.startswith("attachment:")
    }


def text_attachment_context(attachments, request, recent):
    """Offer bounded original text; every file remains available to the range reader."""
    query, context = _terms(request[-1600:]), _terms(recent[-3200:])
    candidates = []
    for item in attachments.values():
        text = item.get("text_content")
        if not text:
            continue
        if len(text.encode()) <= 3000:
            score, offset, part = _relevance(text, query, context), 0, text
        else:
            score, _start, part = max(
                (_relevance(chunk, query, context), -offset, chunk)
                for offset in range(0, len(text), 600)
                if (chunk := text[offset : offset + 900])
            )
            offset = -_start
        candidates.append(
            (score, {"ref_id": item["id"], "offset": offset, "content": part, "length": len(text)})
        )
    selected, remaining = [], 8000
    for _score, entry in sorted(candidates, key=lambda item: item[0], reverse=True):
        size = len(json.dumps(entry, ensure_ascii=False).encode())
        if size <= remaining:
            selected.append(entry)
            remaining -= size
    return selected


def _terms(text):
    terms = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[index : index + 2] for index in range(len(word) - 1))
        elif len(word) > 1:
            terms.add(word)
    return terms


def _relevance(text, query, context):
    terms = _terms(text)
    return 3 * len(terms & query) + len(terms & context)


def attachment_keys(attachments):
    return {f"attachment:{identifier}" for identifier in attachments}


def historical_attachment_keys(session, task_ids):
    keys = {identifier: set() for identifier in task_ids}
    if task_ids:
        for task_id, payload in session.execute(
            select(AgentTaskInput.task_id, AgentTaskInput.payload).where(
                AgentTaskInput.task_id.in_(task_ids)
            )
        ).all():
            keys[task_id].update(
                attachment_keys(
                    value["id"]
                    for value in payload.get("attachments", [])
                    if value["id"].isdecimal()
                )
            )
    return keys


def available_attachment_ids(session, conversation, attachments):
    if not attachments:
        return set()
    return {
        str(identifier)
        for identifier in session.scalars(
            select(AgentAttachment.id)
            .where(
                AgentAttachment.id.in_([int(value) for value in attachments]),
                AgentAttachment.conversation_id == conversation.id,
                AgentAttachment.owner_user_id == conversation.owner_user_id,
                AgentAttachment.deleted_at.is_(None),
            )
            .with_for_update()
        ).all()
    }


def validate_attachment_budget(attachments, source_media):
    if len(attachments) + len(source_media) > 16:
        raise WorkflowError("agent_context_too_large", "任务附件与引用媒体合计不能超过 16 项", 422)
    if (
        sum(len((item.get("text_content") or "").encode("utf-8")) for item in attachments.values())
        > 131072
    ):
        raise WorkflowError("agent_context_too_large", "任务文本资料合计不能超过 128 KiB", 422)
