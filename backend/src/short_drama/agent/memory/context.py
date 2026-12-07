"""L1/L2 projections, L4 compare-and-swap activation and reliable maintenance intents."""

import json
import re
from copy import deepcopy
from typing import Literal

from sqlalchemy import func, select

from short_drama.agent.memory.recovery import extraction_waterline as extraction_waterline
from short_drama.agent.memory.recovery import recover_failed_locked
from short_drama.agent.memory.sources import MAX_SOURCE_BYTES as MAX_SOURCE_BYTES
from short_drama.agent.memory.sources import SOFT_HISTORY_BYTES as SOFT_HISTORY_BYTES
from short_drama.agent.memory.sources import extraction_sources
from short_drama.agent.memory.sources import message_sources as message_sources
from short_drama.agent.memory.sources import message_subject_keys as message_subject_keys
from short_drama.agent.memory.sources import restricted_messages as restricted_messages
from short_drama.agent.memory.sources import selected_keys as selected_keys
from short_drama.agent.memory.sources import source_hash as source_hash
from short_drama.agent.memory.sources import token_estimate as token_estimate
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.memory.memory import (
    AgentConversationSummary,
    AgentMemoryItem,
    AgentMemoryJob,
)
from short_drama.schemas.assistant.memory.memory import MemoryCreate, MemoryMaintenanceResult
from short_drama.service.assistant.memory.memory_store import (
    create_memory_locked,
    extraction_generation_matches,
    memory_capture_generation,
)
from short_drama.service.base import utcnow
from short_drama.utils.json_digest import digest
from short_drama.utils.snowflake import next_id

SUMMARY_MAX_TOKENS = 3000
SUMMARY_RETAIN_RECENT = 6
SUMMARY_MIN_CANDIDATE_COUNT = 12
EXTRACT_BATCH_MIN_MESSAGES = 4
EXTRACT_BATCH_MIN_CHARS = 400
TRIVIAL_ACK_RE = re.compile(
    r"^(继续|好的|好|嗯|可以|行|收到|知道了|谢谢|谢了|确认|确定|保存|开始|下一集|下一个|ok|yes|go|continue)[。！!~～，,\s]*$",
    re.IGNORECASE,
)
PREFERENCE_SIGNAL_RE = re.compile(
    r"(记住|记下来|以后|今后|往后|默认|偏好|习惯|不要再|别再|千万别|总是|一律|固定|统一用|都用|喜欢用|讨厌|避免使用)"
)


def extraction_decision(
    rows: list[dict], generation: int | None
) -> Literal["skip", "noop", "extract"]:
    eligible = extraction_sources(rows, generation)
    if not eligible:
        return "noop"
    substantive = [row for row in eligible if not TRIVIAL_ACK_RE.match(row["content"].strip())]
    if not substantive:
        return "noop" if len(eligible) >= EXTRACT_BATCH_MIN_MESSAGES else "skip"
    if any(
        len(row["content"].strip()) >= 8 and PREFERENCE_SIGNAL_RE.search(row["content"])
        for row in substantive
    ):
        return "extract"
    if (
        len(substantive) >= EXTRACT_BATCH_MIN_MESSAGES
        or sum(len(row["content"].strip()) for row in substantive) >= EXTRACT_BATCH_MIN_CHARS
    ):
        return "extract"
    return "skip"


def _existing_memory_hints(session, owner_user_id: int, limit: int = 40) -> list[dict]:
    rows = session.scalars(
        select(AgentMemoryItem)
        .where(AgentMemoryItem.owner_user_id == owner_user_id, AgentMemoryItem.state == "active")
        .order_by(AgentMemoryItem.pinned.desc(), AgentMemoryItem.updated_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "memory_key": row.memory_key,
            "kind": row.kind,
            "title": row.title,
            "content": row.content[:120],
        }
        for row in rows
    ]


def enqueue_job_locked(session, conversation, run, kind, messages, *, skip_llm: bool = False):
    if not messages:
        return None
    fingerprint = source_hash(messages)
    generation = (
        memory_capture_generation(session, conversation.owner_user_id, lock=True)
        if kind == "extract"
        else None
    )
    key = digest(
        {
            "conversation": str(conversation.id),
            "kind": kind,
            "from": messages[0]["seq"],
            "to": messages[-1]["seq"],
            "base": str(conversation.active_summary_id) if kind == "summary" else None,
            "generation": conversation.summary_generation if kind == "summary" else generation,
            "source": fingerprint,
        }
    )
    existing = session.scalar(
        select(AgentMemoryJob).where(
            AgentMemoryJob.owner_user_id == conversation.owner_user_id,
            AgentMemoryJob.request_key == key,
        )
    )
    if existing is not None:
        return existing
    prior = (
        session.get(AgentConversationSummary, conversation.active_summary_id)
        if conversation.active_summary_id
        else None
    )
    now = utcnow()
    needs_extract_llm = (
        kind == "extract" and not skip_llm and bool(extraction_sources(messages, generation))
    )
    job = AgentMemoryJob(
        id=next_id(),
        owner_user_id=conversation.owner_user_id,
        conversation_id=conversation.id,
        run_id=run.id,
        kind=kind,
        request_key=key,
        from_seq=messages[0]["seq"],
        to_seq=messages[-1]["seq"],
        base_summary_id=conversation.active_summary_id,
        base_generation=conversation.summary_generation,
        source_hash=fingerprint,
        source_snapshot={
            "messages": messages,
            "prior_facts": deepcopy(prior.content.get("facts", [])) if prior else [],
            "model": deepcopy(run.config_snapshot),
            "memory_generation": generation if kind == "extract" else None,
            **(
                {"existing_memories": _existing_memory_hints(session, conversation.owner_user_id)}
                if needs_extract_llm
                else {}
            ),
        },
        status="pending",
        provider_state="not_started",
        usage={},
        attempts=0,
        message_version=1,
        message_status="queued",
        next_run_at=now,
        created_at=now,
    )
    session.add(job)
    if kind == "extract" and not needs_extract_llm:
        job.status, job.message_status, job.finished_at = "succeeded", "idle", now
    return job


def bounded_prefix(messages):
    result = []
    total = 0
    for row in messages:
        size = len(json.dumps(row, ensure_ascii=False).encode("utf-8"))
        if result and total + size > MAX_SOURCE_BYTES:
            break
        result.append(row)
        total += size
    return result


def enqueue_bounded_locked(session, conversation, run, kind, messages, *, skip_llm: bool = False):
    if not messages:
        return None
    prefix = bounded_prefix(messages)
    return enqueue_job_locked(session, conversation, run, kind, prefix, skip_llm=skip_llm)


def schedule_maintenance_locked(session, conversation, run):
    if run.task_id is None or conversation.scope_version != 3 or conversation.status != "active":
        return
    session.flush()
    generation = memory_capture_generation(session, conversation.owner_user_id, lock=True)
    obsolete = session.scalars(
        select(AgentMemoryJob)
        .where(
            AgentMemoryJob.owner_user_id == conversation.owner_user_id,
            AgentMemoryJob.conversation_id == conversation.id,
            AgentMemoryJob.kind == "extract",
            AgentMemoryJob.status.in_(("pending", "running", "failed")),
        )
        .with_for_update()
    ).all()
    for job in obsolete:
        if generation is None or job.source_snapshot.get("memory_generation") != generation:
            # 开关代次不可复用；旧范围计为跳过，重新开启也不会补抽。
            job.status, job.message_status, job.finished_at = "abandoned", "idle", utcnow()
            job.lease_token = job.lease_until = None
            job.publish_token = job.publish_until = None
    session.flush()
    recover_failed_locked(session, conversation, run)
    latest = conversation.next_message_seq - 1
    active_seq = session.scalar(
        select(func.min(AgentMessage.seq))
        .join(AgentRun, AgentRun.trigger_message_id == AgentMessage.id)
        .where(
            AgentRun.conversation_id == conversation.id,
            AgentRun.status.in_(("queued", "running", "waiting_generation", "waiting_input")),
        )
    )
    latest = min(latest, active_seq - 1) if active_seq is not None else latest
    processed = extraction_waterline(session, conversation.id)
    blocking = session.scalar(
        select(AgentMemoryJob.id)
        .where(
            AgentMemoryJob.conversation_id == conversation.id,
            AgentMemoryJob.kind == "extract",
            AgentMemoryJob.from_seq <= processed + 1,
            AgentMemoryJob.to_seq >= processed + 1,
            AgentMemoryJob.status.in_(("pending", "running", "failed")),
        )
        .limit(1)
    )
    if latest > processed and blocking is None:
        rows = message_sources(session, conversation.id, processed + 1, latest)
        decision = extraction_decision(rows, generation)
        if decision == "noop":
            enqueue_bounded_locked(session, conversation, run, "extract", rows, skip_llm=True)
        elif decision == "extract":
            enqueue_bounded_locked(session, conversation, run, "extract", rows)
    pending_summary = session.scalar(
        select(AgentMemoryJob.id)
        .where(
            AgentMemoryJob.conversation_id == conversation.id,
            AgentMemoryJob.kind == "summary",
            AgentMemoryJob.status.in_(("pending", "running")),
            AgentMemoryJob.base_generation == conversation.summary_generation,
        )
        .limit(1)
    )
    if pending_summary is not None:
        return
    rows = message_sources(
        session, conversation.id, conversation.summary_covers_until_seq + 1, latest
    )
    # 保留最近若干条完整对话在 L2；仅当待归档候选自身达到数量或字节阈值时才生成滚动摘要。
    candidates = rows[:-SUMMARY_RETAIN_RECENT]
    if candidates and (
        len(candidates) >= SUMMARY_MIN_CANDIDATE_COUNT
        or len(json.dumps(candidates, ensure_ascii=False).encode("utf-8")) >= SOFT_HISTORY_BYTES
    ):
        enqueue_bounded_locked(session, conversation, run, "summary", candidates)


def validated_facts(job, values):
    messages = {row["id"]: row for row in job.source_snapshot["messages"]}
    prior = job.source_snapshot.get("prior_facts", [])
    prior_sources = {identifier for fact in prior for identifier in fact["source_message_ids"]}
    facts = []
    for fact in values.facts:
        if any(
            str(identifier) not in messages and str(identifier) not in prior_sources
            for identifier in fact.source_message_ids
        ):
            raise ValueError("Summary cites a message outside its frozen sources")
        sources = [
            messages[str(identifier)]
            for identifier in fact.source_message_ids
            if str(identifier) in messages
        ]
        if any(row.get("memory_restricted") or not row["input_applied"] for row in sources):
            raise ValueError("Summary cannot restore a restricted or unapplied source")
        indexes = set(fact.prior_fact_indexes)
        # Old frozen provider receipts may cite previous message identities.
        # Convert them to the same bounded immutable parent references.
        identifiers = {str(identifier) for identifier in fact.source_message_ids}
        indexes.update(
            index
            for index, previous in enumerate(prior)
            if identifiers.intersection(previous["source_message_ids"])
        )
        if indexes and (
            job.base_summary_id is None or any(index >= len(prior) for index in indexes)
        ):
            raise ValueError("Summary cites a fact outside its previous summary")
        old = [prior[index] for index in sorted(indexes)]
        kind = fact.kind
        if kind == "user_fact" and (
            any(row["role"] != "user" for row in sources)
            or any(row["kind"] != "user_fact" for row in old)
        ):
            kind = "proposal"
        if kind == "completed" and not (
            any(row["completed_operation_ids"] for row in sources)
            or any(row["kind"] == "completed" for row in old)
        ):
            kind = "proposal"
        keys = sorted(
            {key for row in sources for key in row["subject_keys"]}
            | {key for row in old for key in row.get("subject_keys", [])}
        )
        facts.append(
            {
                "kind": kind,
                "text": fact.text,
                "source_message_ids": [row["id"] for row in sources],
                "prior_fact_indexes": sorted(indexes),
                "source_summary_id": str(job.base_summary_id) if indexes else None,
                "subject_keys": keys,
            }
        )
    if token_estimate(facts) > SUMMARY_MAX_TOKENS:
        raise ValueError("Summary exceeds its bounded phase budget")
    return facts


def settle_maintenance_locked(session, conversation, job, payload, usage):
    if job.status not in {"pending", "running"}:
        return False
    if conversation.status != "active":
        job.status = "cancelled"
        return False
    if not extraction_generation_matches(session, job):
        job.status = "abandoned"
        return False
    current = message_sources(session, conversation.id, job.from_seq, job.to_seq)
    if (
        source_hash(current) != job.source_hash
        or job.kind == "summary"
        and conversation.summary_generation != job.base_generation
    ):
        job.status = "stale"
        return False
    values = MemoryMaintenanceResult.model_validate(payload)
    if job.kind == "summary":
        if (
            conversation.active_summary_id != job.base_summary_id
            or conversation.summary_covers_until_seq + 1 != job.from_seq
        ):
            job.status = "stale"
            return False
        facts = validated_facts(job, values)
        summary = AgentConversationSummary(
            id=next_id(),
            owner_user_id=job.owner_user_id,
            conversation_id=conversation.id,
            from_seq=job.from_seq,
            to_seq=job.to_seq,
            base_summary_id=job.base_summary_id,
            base_generation=job.base_generation,
            source_hash=job.source_hash,
            content={"facts": facts},
            token_estimate=token_estimate(facts),
            model_config_id=job.source_snapshot["model"].get("id"),
            usage=usage,
            status="ready",
            created_at=utcnow(),
        )
        session.add(summary)
        session.flush()
        if conversation.active_summary_id:
            prior = session.get(AgentConversationSummary, conversation.active_summary_id)
            if prior:
                prior.status = "ready"
        summary.status = "active"
        summary.activated_at = utcnow()
        conversation.active_summary_id = summary.id
        conversation.summary_covers_until_seq = job.to_seq
        conversation.summary_generation += 1
    else:
        messages = {
            row["id"]: row
            for row in extraction_sources(current, job.source_snapshot["memory_generation"])
        }
        clarifications = []
        for candidate in values.memories:
            identifiers = [str(identifier) for identifier in candidate.source_message_ids]
            if any(
                identifier not in messages
                or messages[identifier]["role"] != "user"
                or messages[identifier].get("memory_restricted")
                or not messages[identifier]["input_applied"]
                for identifier in identifiers
            ):
                raise ValueError("Automatic memory must cite actual user messages")
            sources = [messages[identifier] for identifier in identifiers]
            if any(row.get("explicit_memory_processed") for row in sources):
                continue
            candidate_values = MemoryCreate.model_validate(
                candidate.model_dump(exclude={"source_message_ids"})
            )
            create_memory_locked(
                session,
                job.owner_user_id,
                candidate_values,
                origin="extracted",
                clarifications=clarifications,
                sources=[
                    {
                        "message_id": int(row["id"]),
                        "hash": row["hash"],
                    }
                    for row in sources
                ],
            )
        if clarifications:
            job.source_snapshot = {**job.source_snapshot, "clarifications": clarifications}
    job.status = "succeeded"
    job.usage = usage
    job.finished_at = utcnow()
    return True


def _subject_keys_permitted(
    subject_keys: list[str], allowed_keys: set[str], project_id: int | None
) -> bool:
    prefix = f"{project_id}:" if project_id is not None else None
    return all(
        key in allowed_keys or (prefix is not None and key.startswith(prefix))
        for key in subject_keys
    )


def history_projection_locked(
    session,
    conversation,
    task,
    from_seq,
    to_seq,
    *,
    limit=20,
    allowed_subject_keys=None,
    message_ids=None,
):
    keys = selected_keys(task) if allowed_subject_keys is None else allowed_subject_keys
    page = message_sources(
        session, conversation.id, from_seq, to_seq, limit=limit + 1, message_ids=message_ids
    )
    rows = page[:limit]
    items = []
    for row in rows:
        if (
            row["interrupted"]
            or not row["input_applied"]
            or row["task_id"] != str(task.id)
            and row["task_status"] in {"queued", "running", "waiting_media", "waiting_input"}
        ):
            continue
        permitted = not row["memory_restricted"] and _subject_keys_permitted(
            row["subject_keys"], keys, conversation.project_id
        )
        items.append(
            {
                "id": row["id"],
                "seq": row["seq"],
                "role": row["role"],
                "content": row["content"]
                if permitted or row["memory_restricted"]
                else "历史回复引用了未选入主体；本次未自动读取正文。",
                "source_restricted": not permitted,
                "operation_ids": row["completed_operation_ids"],
                "subject_keys": row["subject_keys"] if permitted else [],
            }
        )
    return {"items": items, "next_seq": rows[-1]["seq"] + 1 if rows and len(page) > limit else None}


def summary_projection_locked(session, conversation, task, allowed_subject_keys=None):
    summary = (
        session.get(AgentConversationSummary, conversation.active_summary_id)
        if conversation.active_summary_id
        else None
    )
    if summary is not None and (
        summary.status != "active"
        or summary.conversation_id != conversation.id
        or summary.owner_user_id != conversation.owner_user_id
        or summary.to_seq != conversation.summary_covers_until_seq
    ):
        summary = None
    keys = selected_keys(task) if allowed_subject_keys is None else allowed_subject_keys
    facts = [
        fact
        for fact in (
            summary.content.get("facts", []) if summary and summary.status == "active" else []
        )
        if _subject_keys_permitted(fact.get("subject_keys", []), keys, conversation.project_id)
    ]
    return summary, facts


def memory_capacity_error(session, conversation):
    pending = session.scalar(
        select(AgentMemoryJob.id)
        .where(
            AgentMemoryJob.conversation_id == conversation.id,
            AgentMemoryJob.kind == "summary",
            AgentMemoryJob.status.in_(("pending", "running")),
            AgentMemoryJob.base_generation == conversation.summary_generation,
        )
        .limit(1)
    )
    return "agent_memory_waiting" if pending else "agent_memory_maintenance_required"
