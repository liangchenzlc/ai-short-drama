"""Invalid Agent authority and cursor inputs stop before any database or model I/O."""

import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from short_drama.agent.gateway.langchain import LangChainGateway, ProtectedChatModel
from short_drama.api.dependencies.session import get_session
from short_drama.core.config import Settings
from short_drama.main import create_app


@pytest.mark.parametrize("failure", ["temporary", "resync", "access"])
def test_sse_stream_distinguishes_retry_resync_and_access_end(monkeypatch, failure):
    from short_drama.api.v1.assistant.conversations import events as events_module
    from short_drama.api.v1.assistant.conversations.events import conversation_events
    from short_drama.core.exceptions import DatabaseUnavailable, NotFound, WorkflowError
    from short_drama.schemas.assistant.operations.runtime import EventRead
    from short_drama.service.assistant.execution.run import AgentRunService

    cursors = []

    def events(_service, _conversation, cursor, **_kwargs):
        cursors.append(cursor)
        if len(cursors) == 1:
            return [
                EventRead(
                    seq=9007199254740993,
                    event_type="plan.updated",
                    run_id="12",
                    payload={"text": "镜头\n继续"},
                    created_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            ]
        raise {
            "temporary": DatabaseUnavailable("database temporarily unavailable"),
            "resync": WorkflowError("agent_event_resync_required", "reload snapshot", 409),
            "access": NotFound("conversation unavailable"),
        }[failure]

    @contextmanager
    def factory():
        yield SimpleNamespace(info={})

    async def no_wait(*_args):
        return None

    async def connected():
        return False

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(session_factory=factory, settings=SimpleNamespace())
        ),
        state=SimpleNamespace(actor=None),
        is_disconnected=connected,
    )
    monkeypatch.setattr(AgentRunService, "events", events)
    monkeypatch.setattr("short_drama.api.v1.assistant.conversations.events.asyncio.sleep", no_wait)
    ticks = iter([0, 16, 16])
    monkeypatch.setattr(events_module, "time", SimpleNamespace(monotonic=lambda: next(ticks)))

    async def run():
        response = await conversation_events(1, request, 2, "7")
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-accel-buffering"] == "no"
        return "".join([part async for part in response.body_iterator])

    frames = asyncio.run(run())
    assert cursors == [7, 9007199254740993]
    first, heartbeat, ended, _ = frames.split("\n\n")
    assert first.startswith("id: 9007199254740993\nevent: agent\ndata: ")
    assert json.loads(first.split("data: ", 1)[1]) == {
        "seq": 9007199254740993,
        "event_type": "plan.updated",
        "run_id": "12",
        "payload": {"text": "镜头\n继续"},
        "created_at": "2026-01-01T00:00:00Z",
    }
    assert heartbeat == ": heartbeat"
    expected = {"temporary": "retry", "resync": "resync", "access": "access-ended"}[failure]
    assert f"event: {expected}\n" in frames
    assert "id:" not in ended
    if failure != "access":
        assert "access-ended" not in frames


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Validation invoked a database or provider")

    class GuardedSession(Session):
        execute = forbidden
        _execute_internal = forbidden

    monkeypatch.setattr(ProtectedChatModel, "_agenerate", forbidden)
    monkeypatch.setattr(LangChainGateway, "validate_capability", forbidden)
    app = create_app(Settings(_env_file=None, auth_enabled=False, agent_enabled=False))
    app.state.session_factory = GuardedSession

    def session():
        with GuardedSession() as value:
            yield value

    app.dependency_overrides[get_session] = session
    # Pure request validation must not start schema readiness or network clients.
    value = TestClient(app)
    try:
        yield value
    finally:
        value.close()


@pytest.mark.parametrize(
    "body,headers",
    [
        ({"content": "Write it"}, {}),
        ({"content": "Write it"}, {"Idempotency-Key": "bad key"}),
        ({"content": "   "}, {"Idempotency-Key": "valid"}),
        ({"content": "Write it", "owner_user_id": "2"}, {"Idempotency-Key": "valid"}),
        ({"content": "Review", "attachment_ids": ["1", "1"]}, {"Idempotency-Key": "valid"}),
        (
            {"content": "Review", "attachment_ids": [str(i) for i in range(1, 18)]},
            {"Idempotency-Key": "valid"},
        ),
        (
            {"content": "Review", "skills": [{"id": "script.v1", "content_version": "1"}] * 2},
            {"Idempotency-Key": "valid"},
        ),
        ({"content": "Review", "video_audio": "ignore"}, {"Idempotency-Key": "valid"}),
        (
            {
                "content": "Discuss",
                "mode": "discuss",
                "task": {"kind": "novel", "instructions": "Write"},
            },
            {"Idempotency-Key": "valid"},
        ),
        (
            {
                "content": "Write",
                "mode": "generate",
                "task": {"kind": "novel", "instructions": "Write", "count": 2},
            },
            {"Idempotency-Key": "valid"},
        ),
        (
            {
                "content": "Generate",
                "mode": "generate",
                "task": {"kind": "image", "instructions": "Draw", "count": True},
            },
            {"Idempotency-Key": "valid"},
        ),
        (
            {
                "content": "Generate",
                "mode": "generate",
                "task": {"kind": "video", "instructions": "Render", "count": 5},
            },
            {"Idempotency-Key": "valid"},
        ),
        (
            {
                "content": "Generate",
                "mode": "generate",
                "task": {"kind": "image", "instructions": "Draw", "project_id": "2"},
            },
            {"Idempotency-Key": "valid"},
        ),
    ],
)
def test_message_validation_cannot_create_authority_or_effects(client, body, headers):
    response = client.post(
        "/api/v1/assistant/global/conversations/1/messages", json=body, headers=headers
    )
    assert response.status_code == 422, response.text


def test_model_probe_requires_version_and_forbids_caller_supplied_snapshot(client):
    path = "/api/v1/agent/models/1/verify"
    assert client.post(path, json={}).status_code == 422
    assert (
        client.post(path, json={"row_version": 1, "base_url": "https://other.test"}).status_code
        == 422
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"row_version": 1, "image": True, "audio": False, "owner_user_id": "2"},
        {"row_version": 0, "image": True, "audio": False},
    ],
)
def test_model_input_declaration_rejects_invalid_versions_and_authority(client, body):
    assert client.patch("/api/v1/agent/models/1/inputs", json=body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"row_version": "1"},
        {"row_version": "1", "instructions": "a\x00b"},
        {"row_version": "1", "enabled": None},
        {"row_version": "1", "instructions": "Valid", "owner_user_id": "2"},
    ],
)
def test_skill_management_rejects_empty_or_unauthorized_changes(client, body):
    assert client.patch("/api/v1/agent/skills/1", json=body).status_code == 422


def test_attachment_upload_requires_idempotency_key_before_io(client):
    response = client.post(
        "/api/v1/assistant/conversations/1/attachments/uploads",
        files={"file": ("notes.md", b"Notes", "text/markdown")},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("cursor", ["-1", str(2**64)])
def test_sse_query_cursor_must_fit_unsigned_sequence(client, cursor):
    assert (
        client.get(
            "/api/v1/assistant/global/conversations/1/events", params={"cursor": cursor}
        ).status_code
        == 422
    )


@pytest.mark.parametrize("cursor", ["-1", " 1", "1.0", "١", str(2**64)])
def test_sse_reconnect_cursor_is_validated_before_private_lookup(client, cursor):
    response = client.get(
        "/api/v1/assistant/global/conversations/1/events",
        headers={"Last-Event-ID": cursor.encode("utf-8")},
    )
    assert response.status_code == 422
