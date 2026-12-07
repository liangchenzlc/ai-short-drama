"""Account memory has no conversation identity and never captures paused inputs."""

import pytest
from pydantic import ValidationError

from short_drama.schemas.assistant.memory.memory import MemoryCreate, MemoryRead


def test_restore_memory_accepts_only_identity_version_and_real_source_ids():
    from short_drama.agent.tools.registry import get_spec

    schema = get_spec("runtime__manage_memory").args_schema
    arguments = {
        "action": "restore",
        "memory_id": "1",
        "content_version": "3",
        "source_message_ids": ["2"],
    }
    values = schema.model_validate(arguments)
    assert values.action == "restore"
    assert values.memory_id == 1 and values.source_message_ids == [2]
    assert values.content is None
    for change in (
        {"content": "不能替换恢复正文"},
        {"source_message_ids": []},
        {"source_message_ids": ["伪造来源"]},
    ):
        with pytest.raises(ValidationError):
            schema.model_validate({**arguments, **change})


def test_memory_contract_has_no_conversation_or_project_scope():
    values = {
        "kind": "preference",
        "memory_key": "对白偏好",
        "title": "对白偏好",
        "content": "以后对白简短",
    }
    memory = MemoryCreate.model_validate(values)
    assert memory.memory_key == "对白偏好"
    for extra in ({"scope_type": "user"}, {"conversation_id": "1"}, {"source_message_ids": ["2"]}):
        with pytest.raises(ValidationError):
            MemoryCreate.model_validate({**values, **extra})
    assert (
        not {"scope_type", "project_id", "conversation_id", "sources"}
        & MemoryRead.model_fields.keys()
    )


def test_extraction_only_uses_applied_inputs_from_the_current_enabled_generation():
    from short_drama.agent.memory.sources import extraction_sources

    eligible = {
        "role": "user",
        "input_applied": True,
        "memory_restricted": False,
        "explicit_memory_processed": False,
        "memory_capture_generation": 2,
    }
    inputs = [
        eligible,
        {**eligible, "memory_capture_generation": None},
        {**eligible, "memory_capture_generation": 0},
        {**eligible, "role": "assistant"},
        {**eligible, "input_applied": False},
        {**eligible, "memory_restricted": True},
    ]
    assert extraction_sources(inputs, 2) == [eligible]
    assert extraction_sources(inputs, None) == []


def test_extraction_decision_skips_trivial_and_triggers_on_preference_or_batch():
    from short_drama.agent.memory.context import extraction_decision

    def user_msg(seq, content):
        return {
            "id": str(seq),
            "seq": seq,
            "role": "user",
            "content": content,
            "input_applied": True,
            "memory_restricted": False,
            "explicit_memory_processed": False,
            "memory_capture_generation": 1,
        }

    # 无合格消息时直接推进水位（0 LLM）
    assert extraction_decision([], 1) == "noop"
    # 单条“继续”不触发 LLM
    assert extraction_decision([user_msg(1, "继续")], 1) == "skip"
    # 累计 4 条纯确认/继续消息时直接 noop 推进水位，不调用 LLM
    assert extraction_decision([user_msg(i, "继续") for i in range(1, 5)], 1) == "noop"
    # 含明确偏好信号立即触发
    assert (
        extraction_decision([user_msg(1, "以后国漫分镜默认用16:9画幅，不要再写旁白")], 1)
        == "extract"
    )
    # 普通消息不足 4 条且不足 400 字时暂存累积
    assert extraction_decision([user_msg(1, "帮我看一下第1集的开头节奏")], 1) == "skip"
    # 普通实质消息达到 4 条触发批处理抽取
    assert (
        extraction_decision([user_msg(i, f"帮我看一下第{i}集大纲里的转折") for i in range(1, 5)], 1)
        == "extract"
    )


def test_extract_prompt_messages_keeps_truncated_assistant_context_non_extractable():
    from short_drama.agent.memory.runtime import _extract_prompt_messages

    rows = [
        {
            "id": "1",
            "seq": 1,
            "role": "assistant",
            "content": "方案二：" + ("详细描述" * 200),
            "memory_restricted": False,
            "interrupted": False,
        },
        {
            "id": "2",
            "seq": 2,
            "role": "user",
            "content": "以后都按方案二这种简洁风格来写",
            "input_applied": True,
            "memory_restricted": False,
            "explicit_memory_processed": False,
            "memory_capture_generation": 1,
        },
    ]
    projected = _extract_prompt_messages(rows, 1)
    assert len(projected) == 2
    assert projected[0]["role"] == "assistant"
    assert projected[0]["extractable"] is False
    assert len(projected[0]["content"]) == 300
    assert projected[1]["role"] == "user"
    assert projected[1]["extractable"] is True


def test_core_memory_projection_respects_budget_and_moves_overflow_to_catalog():
    from types import SimpleNamespace

    from short_drama.service.assistant.memory import memory_store

    rows = [
        SimpleNamespace(
            id=1,
            kind="preference",
            memory_key="style",
            title="画风偏好",
            content="国漫赛博写实" * 50,
            pinned=1,
            content_version=1,
        ),
        SimpleNamespace(
            id=2,
            kind="setting",
            memory_key="voice",
            title="配音偏好",
            content="沉稳旁白配音" * 50,
            pinned=0,
            content_version=2,
        ),
    ]

    class FakeDAO:
        def __init__(self, _session):
            pass

        def core_rows(self, _scope, *, limit=40):
            return rows

        def permitted(self, _scope):
            return True

    fake_session = SimpleNamespace(scalar=lambda _stmt: 2)
    orig_dao = memory_store.AgentMemoryDAO
    memory_store.AgentMemoryDAO = FakeDAO
    try:
        projected = memory_store.core_memory_projection_locked(
            fake_session, SimpleNamespace(owner_user_id=1), token_budget=350, item_char_limit=200
        )
    finally:
        memory_store.AgentMemoryDAO = orig_dao
    assert projected is not None
    assert projected["total"] == 2
    assert len(projected["items"]) == 1
    assert projected["items"][0]["id"] == "1"
    assert projected["items"][0]["pinned"] is True
    assert projected["items"][0]["truncated"] is True
    assert len(projected["more_catalog"]) == 1
    assert projected["more_catalog"][0]["id"] == "2"
