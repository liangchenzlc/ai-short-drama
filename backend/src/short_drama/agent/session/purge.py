"""Durable deletion cleanup; business outputs and independently held media survive."""

import logging
from functools import lru_cache

from sqlalchemy import delete, select

from short_drama.domain import MediaFile
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.assistant.conversations.history import AgentDiscussionRevision
from short_drama.domain.assistant.conversations.models import (
    AgentConversation,
    AgentEvent,
    AgentMessage,
)
from short_drama.domain.assistant.execution.graph import AgentGraphCheckpoint, AgentGraphWrite
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall, AgentTurn
from short_drama.domain.assistant.execution.trace import AgentTraceBlock
from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.domain.assistant.tasks.director import AgentDirectorPlan
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput
from short_drama.domain.assistant.undo.undo import AgentBatchUndo
from short_drama.domain.base import Base

logger = logging.getLogger(__name__)
DELETED = "[已删除]"


def schedule_purge(conversation_id: int) -> None:
    try:
        from short_drama.tasks.celery_app import app

        app.send_task("short_drama.purge_agent_conversation", args=[int(conversation_id)])
    except Exception:
        logger.debug(
            "purge_agent_conversation_dispatch_skipped",
            extra={"conversation_id": conversation_id},
        )


def _rows(session, model, condition):
    return session.scalars(
        select(model).where(condition).order_by(model.id).with_for_update()
    ).all()


def _error_code(value):
    return {"code": value["code"]} if value and isinstance(value.get("code"), str) else None


@lru_cache(maxsize=1)
def _media_fk_columns():
    return tuple(
        column
        for table in Base.metadata.tables.values()
        for column in table.columns
        if any(foreign.column is MediaFile.__table__.c.id for foreign in column.foreign_keys)
    )


def _media_referenced(session, identifier):
    connection = session.connection()
    for column in _media_fk_columns():
        if connection.scalar(select(column).where(column == identifier).limit(1)) is not None:
            return True
    return False


def _scrub_locked(session, conversation):
    tasks = _rows(session, AgentTask, AgentTask.conversation_id == conversation.id)
    runs = _rows(session, AgentRun, AgentRun.conversation_id == conversation.id)
    if any(
        row.status in {"queued", "running", "waiting_media", "waiting_input"} for row in tasks
    ) or any(
        row.status in {"queued", "running", "waiting_generation", "waiting_input"} for row in runs
    ):
        raise ValueError("Deletion cleanup cannot precede terminal execution")
    task_ids, run_ids = [row.id for row in tasks], [row.id for row in runs]
    derived_locators, candidates = set(), set()

    if task_ids:
        session.execute(delete(AgentDirectorPlan).where(AgentDirectorPlan.task_id.in_(task_ids)))
        for row in tasks:
            row.goal, row.context_snapshot, row.selected_skills = DELETED, None, []
            row.effective_state = {}
            row.error = _error_code(row.error)
        for row in _rows(session, AgentTaskInput, AgentTaskInput.task_id.in_(task_ids)):
            row.payload = {}
        for row in _rows(session, AgentOperation, AgentOperation.task_id.in_(task_ids)):
            if row.status in {"running", "waiting_media", "waiting_input", "reconciling"}:
                raise ValueError("Deletion cleanup cannot precede operation settlement")
            row.arguments, row.result, row.changes, row.error = (
                {},
                None,
                [],
                _error_code(row.error),
            )
            row.wait_state = None
            for reference in row.result_refs:
                if reference.get("source") not in {"sandbox_artifact", "sandbox_log"}:
                    continue
                metadata = reference.get("metadata", {})
                if reference.get("kind") in {"image", "video", "audio"} and metadata.get(
                    "operation_id"
                ) == str(row.id):
                    candidates.add(int(metadata["media_id"]))
                elif f"/agent-harness/operation/{row.id}/" in reference.get("uri", ""):
                    derived_locators.add(reference["uri"])
            row.result_refs = [
                reference
                for reference in row.result_refs
                if reference.get("source") not in {"sandbox_artifact", "sandbox_log"}
            ]
            if row.business_invocation_id is not None:
                receipt = session.get(BusinessToolInvocation, row.business_invocation_id)
                if receipt is not None:
                    receipt.result, receipt.changes = None, []
        for row in _rows(session, AgentMediaRequest, AgentMediaRequest.task_id.in_(task_ids)):
            row.frozen_request, row.frozen_target, row.result = {}, {}, None
            row.error = _error_code(row.error)

    if run_ids:
        for row in runs:
            row.checkpoint, row.config_snapshot, row.error = {}, {}, _error_code(row.error)
        for row in _rows(session, AgentTurn, AgentTurn.run_id.in_(run_ids)):
            for envelope in row.request_messages or []:
                for intent in envelope.get("kwargs", {}).get("hydration_intents", []):
                    reference = intent.get("resource", {})
                    locator = reference.get("uri", "")
                    if (
                        reference.get("source") in {"hydrated_image", "hydrated_audio"}
                        and f"/agent-harness/turn/{row.id}/" in locator
                    ):
                        derived_locators.add(locator)
            row.request_messages, row.response, row.error = [], None, _error_code(row.error)
        for model in (AgentGraphCheckpoint, AgentGraphWrite):
            for row in _rows(session, model, model.run_id.in_(run_ids)):
                session.delete(row)
        for row in _rows(session, AgentToolCall, AgentToolCall.run_id.in_(run_ids)):
            row.arguments, row.result = {}, None
            row.error = _error_code(row.error)

    for row in _rows(session, AgentBatchUndo, AgentBatchUndo.conversation_id == conversation.id):
        row.selected_keys, row.changes, row.result_refs = [], [], []
    for row in _rows(session, AgentMessage, AgentMessage.conversation_id == conversation.id):
        row.content, row.references, row.artifacts = DELETED, [], []
    for row in _rows(
        session, AgentDiscussionRevision, AgentDiscussionRevision.conversation_id == conversation.id
    ):
        row.source_snapshot, row.reply_snapshot = {}, {}
    for row in _rows(session, AgentTraceBlock, AgentTraceBlock.conversation_id == conversation.id):
        for reference in (row.payload or {}).get("_resources", []):
            locator = reference.get("locator", "")
            if (
                reference.get("kind") == "archive"
                and f"/agent-harness/operation/{row.id}/" in locator
            ):
                derived_locators.add(locator)
        session.delete(row)
    for row in _rows(session, AgentEvent, AgentEvent.conversation_id == conversation.id):
        row.payload = (
            {"id": str(conversation.id)} if row.event_type == "conversation.deleted" else {}
        )
    for attachment in _rows(
        session, AgentAttachment, AgentAttachment.conversation_id == conversation.id
    ):
        if attachment.media_id and not attachment.input_metadata.get("source_type"):
            candidates.add(attachment.media_id)
        session.delete(attachment)
    session.flush()
    media_deletions = sorted(derived_locators)
    for identifier in sorted(candidates):
        media = session.scalar(
            select(MediaFile).where(MediaFile.id == identifier).with_for_update()
        )
        if (
            media is None
            or media.scope_user_id != conversation.owner_user_id
            or media.project_id is not None
            or media.published_at is not None
            or _media_referenced(session, identifier)
        ):
            continue
        shared = session.scalar(
            select(MediaFile.id)
            .where(
                MediaFile.id != identifier,
                MediaFile.storage_locator == media.storage_locator,
            )
            .limit(1)
        )
        if shared is None:
            media_deletions.append(media.storage_locator)
        session.delete(media)
    conversation.title = DELETED
    return media_deletions


def purge_conversation(factory, storage, conversation_id: int) -> bool:
    """Scrub one deleted conversation and remove its private storage objects."""
    locators = []
    with factory.begin() as session:
        conversation = session.scalar(
            select(AgentConversation)
            .where(AgentConversation.id == int(conversation_id))
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if conversation is None or conversation.status != "deleted":
            return False
        deletion = dict((conversation.fixed_requirements or {}).get("deletion") or {})
        if deletion.get("purged"):
            return False
        if not deletion.get("scrubbed"):
            locators = _scrub_locked(session, conversation)
            deletion["scrubbed"] = True
            deletion["pending_locators"] = locators
            conversation.fixed_requirements = {
                **(conversation.fixed_requirements or {}),
                "deletion": deletion,
            }
        else:
            locators = list(deletion.get("pending_locators") or [])
    failed = []
    for locator in locators:
        try:
            storage.delete(locator)
        except Exception as error:
            failed.append(locator)
            logger.warning(
                "Agent conversation media cleanup failed: conversation=%s error=%s",
                conversation_id,
                type(error).__name__,
            )
    with factory.begin() as session:
        conversation = session.scalar(
            select(AgentConversation)
            .where(AgentConversation.id == int(conversation_id))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if conversation is None:
            return True
        deletion = dict((conversation.fixed_requirements or {}).get("deletion") or {})
        if failed:
            deletion["pending_locators"] = failed
        else:
            deletion.pop("pending_locators", None)
            deletion["purged"] = True
        conversation.fixed_requirements = {
            **(conversation.fixed_requirements or {}),
            "deletion": deletion,
        }
    return True


def purge_pending_conversations(factory, storage, *, limit: int = 5) -> int:
    """Scheduler fallback: scrub deleted conversations that have not completed purge."""
    with factory() as session:
        rows = session.scalars(
            select(AgentConversation)
            .where(AgentConversation.status == "deleted")
            .order_by(AgentConversation.id)
            .limit(50)
        ).all()
        pending = [
            row.id
            for row in rows
            if not ((row.fixed_requirements or {}).get("deletion") or {}).get("purged")
        ][:limit]
    return sum(1 for cid in pending if purge_conversation(factory, storage, cid))
