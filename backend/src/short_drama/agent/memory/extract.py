"""Lightweight best-effort background preference extraction via Celery."""

import asyncio
import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select

from short_drama.agent.gateway.contracts import ModelCallbacks
from short_drama.agent.gateway.langchain import build_chat_model
from short_drama.domain.assistant.conversations.models import AgentConversation, AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.memory.memory import AgentMemoryItem
from short_drama.schemas.assistant.memory.memory import MemoryCreate, MemoryExtractionResult
from short_drama.service.ai_config.management.assistant_models import model_credentials
from short_drama.service.assistant.memory.memory_store import (
    create_memory_locked,
    memory_capture_generation,
)

logger = logging.getLogger(__name__)
PREFERENCE_SIGNAL_RE = re.compile(
    r"(记住|记下来|以后|今后|往后|默认|偏好|习惯|不要再|别再|千万别|总是|一律|固定|统一用|都用|喜欢用|讨厌|避免使用)"
)
_EXTRACT_PROMPT = (
    "你负责从用户近期对话中提取跨会话可复用的长期偏好或稳定设定。"
    "仅提取用户明确表达的风格偏好、写作约束、长期约定；忽略临时任务需求和闲聊。"
    '若没有值得记住的内容，返回 {"memories":[]}。'
    '只返回严格 JSON 对象：{"memories":[{"kind":"preference|correction|setting|'
    'decision|reference","memory_key":"短英文或中文稳定键","title":"简短标题",'
    '"content":"精炼正文"}]}。'
)


def schedule_memory_extraction(conversation_id: int, run_id: int) -> None:
    try:
        from short_drama.tasks.celery_app import app

        app.send_task("short_drama.extract_agent_memory", args=[int(conversation_id), int(run_id)])
    except Exception:
        logger.debug(
            "extract_agent_memory_dispatch_skipped",
            extra={"conversation_id": conversation_id, "run_id": run_id},
        )


def _parse_json(text: str) -> dict:
    cleaned = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return {"memories": []}
    return json.loads(cleaned[start : end + 1])


def extract_conversation_memories(factory, settings, conversation_id: int, run_id: int) -> int:
    with factory() as session:
        conversation = session.get(AgentConversation, int(conversation_id))
        run = session.get(AgentRun, int(run_id))
        if (
            conversation is None
            or run is None
            or conversation.status != "active"
            or not run.config_snapshot
        ):
            return 0
        if memory_capture_generation(session, conversation.owner_user_id) is None:
            return 0
        recent = list(
            reversed(
                session.scalars(
                    select(AgentMessage)
                    .where(
                        AgentMessage.conversation_id == conversation.id,
                        AgentMessage.role == "user",
                    )
                    .order_by(AgentMessage.seq.desc())
                    .limit(6)
                ).all()
            )
        )
        if not any(
            len(msg.content.strip()) >= 8 and PREFERENCE_SIGNAL_RE.search(msg.content)
            for msg in recent
        ):
            return 0
        existing = [
            {"kind": row.kind, "memory_key": row.memory_key, "title": row.title}
            for row in session.scalars(
                select(AgentMemoryItem)
                .where(
                    AgentMemoryItem.owner_user_id == conversation.owner_user_id,
                    AgentMemoryItem.state == "active",
                )
                .order_by(AgentMemoryItem.updated_at.desc())
                .limit(30)
            ).all()
        ]
        owner_id = conversation.owner_user_id
        snapshot = dict(run.config_snapshot)
        payload = {
            "existing_memories": existing,
            "recent_user_messages": [msg.content[:1500] for msg in recent],
        }
    model = build_chat_model(
        snapshot,
        model_credentials(snapshot, settings.encryption_key),
        callbacks=ModelCallbacks(
            settings=settings, stream=False, max_output_tokens=1024, timeout_seconds=30
        ),
    )
    response = asyncio.run(
        model.ainvoke(
            [
                SystemMessage(content=_EXTRACT_PROMPT),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ],
            config={"metadata": {"lc_source": "memory_extract"}},
        )
    )
    parsed = MemoryExtractionResult.model_validate(_parse_json(response.text))
    if not parsed.memories:
        return 0
    created = 0
    with factory.begin() as session:
        if memory_capture_generation(session, owner_id) is None:
            return 0
        for item in parsed.memories:
            values = MemoryCreate.model_validate(item.model_dump())
            if create_memory_locked(session, owner_id, values, origin="extracted") is not None:
                created += 1
    return created
