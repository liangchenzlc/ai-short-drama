import pytest
from sqlalchemy import select

from short_drama.core.crypto import KeyCipher
from short_drama.domain import AIModelConfig, AIProviderConnection
from tests.integration.shared.model_config.test_provider_connections import (
    MASTER_A,
    URL,
    account,
    configure,
    model,
)

pytestmark = pytest.mark.integration
CONNECTION = {
    "preset_key": "custom",
    "display_name": "Fixture relay",
    "base_url": "https://model.example/v1",
}


def test_batch_edit_preserves_hidden_runtime_and_confirms_row_version(mysql_engine, db_session):
    draft = {
        **model("text", "writer", "deepseek-chat"),
        "runtime_profile": {"protocol": "deepseek-chat", "default_options": {"temperature": 0.2}},
    }
    with account(mysql_engine, 1, MASTER_A) as client:
        made = configure(client, CONNECTION, [draft])
        assert made.status_code == 200, made.text
        saved = made.json()
        assert configure(client, CONNECTION, [draft]).json() == saved
        item = saved["models"][0]
        connection = {key: saved["connection"][key] for key in ("id", "row_version")}
        edited = {**model("text", "writer", "openai-response", "Renamed"), **item}
        updated = configure(client, connection, [edited], "profile-edit")
        assert updated.status_code == 200, updated.text
        detail = client.get(f"{URL}/{item['id']}").json()
        assert detail["name"] == "Renamed"
        assert detail["runtime_profile"]["protocol"] == "openai-response"
        assert detail["runtime_profile"]["default_options"] == {"temperature": 0.2}
        assert configure(client, connection, [edited], "stale-profile").status_code == 409


def test_http_crud_filters_every_type_and_hides_key(mysql_engine, db_session):
    kinds = ("text", "image", "video", "audio")
    with account(mysql_engine, 1, MASTER_A) as client:
        saved = configure(
            client,
            {**CONNECTION, "apikey": "test-only-key"},
            [model(kind, kind, "auto") for kind in kinds],
        ).json()
        connection = saved["connection"]
        for kind, item in zip(kinds, saved["models"], strict=True):
            listing = client.get(
                URL, params={"service_type": kind, "connection_id": connection["id"], "limit": 1}
            )
            assert listing.status_code == 200, listing.text
            assert "test-only-key" not in listing.text and listing.json()["total"] == 1
            assert listing.json()["items"][0]["id"] == item["id"]
        item = saved["models"][0]
        path = f"{URL}/{item['id']}"
        chosen = client.put(path + "/default", json={"row_version": item["row_version"]})
        assert chosen.status_code == 200 and chosen.json()["is_default"] == 1
        stopped = client.patch(
            path, json={"enabled": 0, "row_version": chosen.json()["row_version"]}
        )
        assert stopped.status_code == 200 and stopped.json()["is_default"] == 0
        assert client.delete(path, params={"row_version": item["row_version"]}).status_code == 409
        assert (
            client.delete(path, params={"row_version": stopped.json()["row_version"]}).status_code
            == 204
        )
        assert client.get(path).status_code == 404
        assert client.get(URL).json()["total"] == 3
    with mysql_engine.connect() as conn:
        envelope = conn.scalar(select(AIProviderConnection.api_key_cipher))
        assert (
            envelope != "test-only-key" and KeyCipher(MASTER_A).decrypt(envelope) == "test-only-key"
        )
        assert len(list(conn.scalars(select(AIModelConfig.id)))) == 4


def test_changing_address_cannot_forward_hidden_auth(mysql_engine, db_session):
    with account(mysql_engine, 1, MASTER_A) as client:
        initial = configure(
            client,
            {
                **CONNECTION,
                "apikey": "old-api-fixture",
                "secret_key": "old-second-fixture",
                "headers": [{"name": "X-Provider-Key", "value": "old-header-fixture"}],
            },
            [model("text", "writer", "chat-completion")],
        )
        assert initial.status_code == 200, initial.text
        saved = initial.json()["connection"]
        target = {
            "id": saved["id"],
            "row_version": saved["row_version"],
            "base_url": "https://other.example/v1",
            "apikey": None,
            "secret_key": None,
        }
        hidden = configure(
            client,
            {**target, "headers": [{"name": "X-Provider-Key", "value": ""}]},
            [],
            "hidden-header",
        )
        assert hidden.status_code == 422
        assert hidden.json()["error"]["code"] == "connection_credentials_required"
        assert client.get(f"{URL}/connections").json() == [saved]
        cleared = configure(client, {**target, "headers": []}, [], "confirmed")
        assert cleared.status_code == 200, cleared.text
        changed = cleared.json()["connection"]
        assert changed["base_url"] == target["base_url"]
        assert (
            not changed["has_api_key"]
            and not changed["has_secret_key"]
            and changed["headers"] == []
        )
