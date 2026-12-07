import base64
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from scripts.agent_inspector import server
from scripts.agent_inspector.projection import request_view, response_view, safe_value


def test_chat_roles_order_and_call_identity_are_preserved():
    messages = [
        {"role": "system", "content": "当时的提示词"},
        {"role": "user", "content": "任务"},
        {"role": "assistant", "tool_calls": [{"id": "call-1"}]},
        {"role": "tool", "tool_call_id": "call-1", "content": {"operation_ref": "81"}},
    ]
    result = request_view(
        [
            {
                "url": "private",
                "body": {
                    "messages": messages,
                    "model": "m",
                    "tools": [{"name": "example"}],
                },
            }
        ]
    )
    assert result["messages"] == messages
    assert result["tools"] == [{"name": "example"}]
    assert result["settings"][0]["model"] == "m" and "private" not in str(result)


def test_responses_and_anthropic_system_messages():
    view = request_view(
        [
            {
                "body": {
                    "instructions": "s",
                    "input": [
                        {"type": "function_call", "call_id": "x"},
                        {"type": "function_call_output", "call_id": "x", "output": "done"},
                    ],
                }
            }
        ]
    )
    assert [m["role"] for m in view["messages"]] == ["system", "assistant", "tool"]
    assert view["messages"][-1]["output"] == "done"
    system = [{"type": "text", "text": "frozen"}]
    assert request_view([{"body": {"system": system}}])["messages"][0]["content"] == system


def test_prefer_graph_message_and_do_not_invent_missing_output():
    payload = {"content": "", "tool_calls": [{"id": "x", "name": "load_skill"}]}
    assert response_view({"graph_message": {"data": payload}})["value"] == payload
    assert response_view({"raw": {}}) is None


@pytest.mark.parametrize("stream", [False, True])
def test_helpers_without_graph_messages(stream):
    value = '{"action":"write"}'
    if stream:
        pieces = [{"choices": [{"delta": {"content": part}}]} for part in [value[:4], value[4:]]]
        body = "".join(f"data: {json.dumps(p)}\n\n" for p in pieces) + "data: [DONE]\n\n"
    else:
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": value}}]})
    view = response_view(
        {
            "raw": {
                "body_b64": base64.b64encode(body.encode()).decode(),
                "content_type": "text/event-stream" if stream else "application/json",
            }
        }
    )
    assert view["value"]["content"] == value


def test_streamed_tool_selection_keeps_parallel_calls_and_joins_argument_fragments():
    pieces = [
        [
            {"index": 0, "id": "a", "function": {"name": "choose", "arguments": "{"}},
            {"index": 1, "id": "b", "function": {"name": "other", "arguments": "["}},
        ],
        [
            {"index": 1, "function": {"arguments": "]"}},
            {"index": 0, "function": {"arguments": "}"}},
        ],
    ]
    body = "".join(
        "data: " + json.dumps({"choices": [{"delta": {"tool_calls": p}}]}) + "\n\n" for p in pieces
    )
    raw = {
        "body_b64": base64.b64encode(body.encode()).decode(),
        "content_type": "text/event-stream",
    }
    calls = response_view({"raw": raw})["value"]["tool_calls"]
    assert [(c["id"], c["function"]["arguments"]) for c in calls] == [("a", "{}"), ("b", "[]")]


def test_redaction_in_structured_tool_text_does_not_alter_plain_prompts():
    data = safe_value(
        {
            "id": 387084651761504256,
            "text": '{"token":"sensitive","value":2}',
            "original": '{"example":  1}',
            "headers": {"Authorization": "sensitive"},
            "body_b64": "sensitive",
            "uri": "sensitive",
        }
    )
    assert data == {
        "id": "387084651761504256",
        "text": '{"value": 2}',
        "original": '{"example":  1}',
    }


def test_local_get_only_api_opens_read_only_transaction(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(server, "build_engine", lambda settings: engine)
    monkeypatch.setattr(
        server.store, "conversations", lambda db, q, offset: {"items": [], "more": False}
    )
    with TestClient(server.create_app(), base_url="http://localhost") as client:
        endpoint = "/api/conversations"
        response = client.get(endpoint)
        assert response.json() == {"items": [], "more": False}
        engine.connect.return_value.__enter__.return_value.exec_driver_sql.assert_called_once_with(
            "START TRANSACTION READ ONLY"
        )
        assert response.headers["cache-control"] == "no-store"
        assert client.get(endpoint, headers={"host": "other.example"}).status_code == 400
        assert client.post(endpoint).status_code == 405
        assert client.get("/api/conversations/not-a-number").status_code == 422
        assert client.get("/").status_code == 200
