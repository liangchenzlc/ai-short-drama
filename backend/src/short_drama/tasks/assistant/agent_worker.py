"""Dedicated Agent worker; broker retries cannot resubmit a model request."""

import logging
from functools import lru_cache

from celery.exceptions import Reject

from short_drama.agent.memory.extract import extract_conversation_memories
from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.agent.session.purge import purge_conversation
from short_drama.core.config import Settings
from short_drama.db.readiness import assert_agent_ready, assert_identity_ready
from short_drama.db.session import build_engine, session_factory
from short_drama.service.media.files.storage import StorageService
from short_drama.storage.minio import MinioStorage
from short_drama.tasks.celery_app import app

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def runtime():
    settings = Settings()
    engine = build_engine(settings)
    assert_identity_ready(engine, settings)
    assert_agent_ready(engine, settings)
    return session_factory(engine), settings


@app.task(
    name="short_drama.execute_agent", acks_late=True, reject_on_worker_lost=True, ignore_result=True
)
def execute_agent(run_id, message_version):
    try:
        factory, settings = runtime()
        AgentRuntime(factory, settings).execute(run_id, message_version)
    except Exception:
        logger.exception(
            "execute_agent_failed", extra={"run_id": run_id, "message_version": message_version}
        )
        raise Reject(
            "Agent action interrupted; database recovery will reconcile", requeue=False
        ) from None


@app.task(name="short_drama.extract_agent_memory", ignore_result=True)
def extract_agent_memory(conversation_id, run_id):
    try:
        factory, settings = runtime()
        extract_conversation_memories(factory, settings, conversation_id, run_id)
    except Exception:
        logger.exception(
            "extract_agent_memory_failed",
            extra={"conversation_id": conversation_id, "run_id": run_id},
        )


@app.task(name="short_drama.purge_agent_conversation", ignore_result=True)
def purge_agent_conversation(conversation_id):
    try:
        factory, settings = runtime()
        storage = MinioStorage(settings)
        try:
            purge_conversation(factory, StorageService(storage, settings), conversation_id)
        finally:
            storage.close()
    except Exception:
        logger.exception(
            "purge_agent_conversation_failed",
            extra={"conversation_id": conversation_id},
        )
