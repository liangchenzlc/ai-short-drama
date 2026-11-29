import base64
import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from short_drama.api.dependencies.session import get_session
from short_drama.core.config import Settings
from short_drama.core.crypto import KeyCipher
from short_drama.db.session import session_factory
from short_drama.domain import AIModelConfig, AIProviderConnection
from short_drama.domain.identity.accounts.user import User
from short_drama.main import create_app
from short_drama.service.base import utcnow
from tests.support.integration.identity import actor

pytestmark = pytest.mark.integration
MASTER_A = base64.b64encode(b"a" * 32).decode()
MASTER_B = base64.b64encode(b"b" * 32).decode()
URL = "/api/v1/ai-model-configs"
PASSWORD = "fixture-share-password"


@contextmanager
def account(engine, user_id, master):
    app = create_app(Settings(_env_file=None, auth_enabled=False, encryption_key=master))
    factory = session_factory(engine)
    app.state.session_factory = factory

    def test_session():
        with factory() as session:
            session.info["actor"] = actor(user_id)
            yield session

    app.dependency_overrides[get_session] = test_session
    yield TestClient(app)


def configure(client, connection, models, key="configure-fixture"):
    return client.post(
        f"{URL}/configure",
        json={"connection": connection, "models": models},
        headers={"Idempotency-Key": key},
    )


def model(kind, key, protocol, name=None):
    return {"service_type": kind, "name": name or key, "model_key": key, "interface_type": protocol}


def upload(client, method, content, *, password="", key="bundle-fixture", **fields):
    return client.post(
        f"{URL}/bundles/{method}",
        files={"file": ("config.json", content, "application/json")},
        data={"passphrase": password, **fields},
        headers={"Idempotency-Key": key},
    )


def test_multi_model_configuration_replay_rollback_rotation_and_no_cross_user_use(
    mysql_engine, db_session
):
    draft = {
        "preset_key": "custom",
        "display_name": "Team relay",
        "base_url": "https://example.test/v1",
        "apikey": "old-fixture-key",
    }
    models = [model("text", "writer", "deepseek-chat"), model("image", "frame", "openai-image")]
    with account(mysql_engine, 1, MASTER_A) as client:
        invalid = configure(
            client, draft, [models[0], model("image", "frame", "chat-completion")], "invalid"
        )
        assert invalid.status_code == 400, invalid.text
        assert client.get(f"{URL}/connections").json() == []
        configure_response = configure(client, draft, models)
        assert configure_response.status_code == 200, configure_response.text
        saved = configure_response.json()
        assert len(saved["models"]) == 2 and "old-fixture-key" not in configure_response.text
        connection = {
            "id": saved["connection"]["id"],
            "row_version": saved["connection"]["row_version"],
        }
        assert (
            configure(
                client, connection, [model("audio", "speaker", "openai-audio")], "audio"
            ).status_code
            == 200
        )
        with db_session.begin():
            for row in db_session.scalars(select(AIModelConfig)):
                row.capability_cache = {"agent": {"tool_calling": True}}
        rotated = configure(client, {**connection, "apikey": "new-fixture-key"}, [], "rotate")
        assert rotated.status_code == 200, rotated.text
        assert (
            configure(client, draft, models).json() == saved
        )  # Original receipt survives rotation.
        assert configure(client, {**draft, "apikey": "different"}, models).status_code == 409
        assert client.get(f"{URL}/counts").json() == {"text": 1, "image": 1, "audio": 1}
        with db_session.begin():
            rows = list(
                db_session.scalars(select(AIModelConfig).execution_options(populate_existing=True))
            )
            assert len({row.connection_id for row in rows}) == 1
            assert all(row.row_version == 2 and row.capability_cache is None for row in rows)
            assert all(KeyCipher(MASTER_A).decrypt(row.apikey) == "new-fixture-key" for row in rows)
        with db_session.begin():
            db_session.add(
                User(
                    id=2,
                    username="recipient",
                    display_name="Recipient",
                    email="recipient@example.test",
                    password_hash="fixture",
                    status="active",
                    created_at=utcnow(),
                )
            )
        with account(mysql_engine, 2, MASTER_B) as outsider:
            assert configure(outsider, connection, [], "cross-account").status_code == 404
            assert (
                outsider.post(
                    f"{URL}/bundles/export", json={"modelIds": [saved["models"][0]["id"]]}
                ).status_code
                == 404
            )


def test_sharing_reencrypts_for_recipient_and_never_overwrites_existing_key(
    mysql_engine, db_session
):
    with db_session.begin():
        db_session.add(
            User(
                id=2,
                username="recipient",
                display_name="Recipient",
                email="recipient@example.test",
                password_hash="fixture",
                status="active",
                created_at=utcnow(),
            )
        )
    with (
        account(mysql_engine, 1, MASTER_A) as source,
        account(mysql_engine, 2, MASTER_B) as recipient,
    ):
        draft = {
            "preset_key": "custom",
            "display_name": "Share source",
            "base_url": "https://gateway.example/v1",
            "apikey": "source-fixture",
        }
        saved = configure(
            source,
            draft,
            [model("text", "writer", "deepseek-chat"), model("video", "vis", "newapi")],
        ).json()
        ids = [item["id"] for item in saved["models"]]
        exported = source.post(f"{URL}/bundles/export", json={"modelIds": ids[:1]})
        assert exported.status_code == 200 and exported.headers["Cache-Control"] == "no-store"
        assert exported.json()["providers"][0]["models"][0]["protocol"] == "deepseek-chat"
        assert "credentials" not in exported.text and "source-fixture" not in exported.text
        encrypted = source.post(
            f"{URL}/bundles/export",
            json={"modelIds": ids, "mode": "encrypted", "passphrase": PASSWORD},
        )
        assert encrypted.status_code == 200, encrypted.text
        assert "source-fixture" not in encrypted.text and "gateway.example" not in encrypted.text
        expected = upload(recipient, "preview", encrypted.content, password=PASSWORD)
        assert expected.status_code == 200, expected.text
        assert recipient.get(URL).json()["total"] == 0
        choices = [{"index": 0, "action": "new"}]
        selection = json.dumps({"preview": expected.json()["preview"], "choices": choices})
        imported = upload(
            recipient, "import", encrypted.content, password=PASSWORD, selection=selection
        )
        assert imported.status_code == 200, imported.text
        assert len(imported.json()["model_ids"]) == 2 and imported.json()["pending"] == 0
        assert (
            upload(
                recipient, "import", encrypted.content, password=PASSWORD, selection=selection
            ).json()
            == imported.json()
        )
        current = upload(recipient, "preview", exported.content).json()
        local = current["providers"][0]["candidates"][0]
        assert current["providers"][0]["models"][0]["matches"][local["id"]] == "skip"
        selection = json.dumps(
            {
                "preview": current["preview"],
                "choices": [
                    {
                        "index": 0,
                        "action": "link",
                        "connectionId": local["id"],
                        "apiKey": "overwrite",
                    }
                ],
            }
        )
        collision = upload(
            recipient, "import", exported.content, selection=selection, key="cannot-overwrite"
        )
        assert (
            collision.status_code == 409 and "导入不能替换" in collision.json()["error"]["message"]
        )
        assert "overwrite" not in collision.text
        with mysql_engine.connect() as connection:
            keys = dict(
                connection.execute(
                    select(AIProviderConnection.owner_user_id, AIProviderConnection.api_key_cipher)
                ).all()
            )
        assert keys[1] != keys[2]
        assert (
            KeyCipher(MASTER_A).decrypt(keys[1])
            == KeyCipher(MASTER_B).decrypt(keys[2])
            == "source-fixture"
        )
        with pytest.raises(ValueError):
            KeyCipher(MASTER_A).decrypt(keys[2])


def test_template_without_key_and_stale_preview_never_partially_write(mysql_engine, db_session):
    content = json.dumps(
        {
            "format": "ai-short-drama.model-config",
            "version": 1,
            "mode": "template",
            "providers": [
                {
                    "preset": "custom",
                    "name": "Template relay",
                    "baseUrl": "https://bundle.example/v1",
                    "models": [
                        {
                            "type": "text",
                            "displayName": "Writer",
                            "requestModel": "writer",
                            "protocol": "chat-completion",
                        }
                    ],
                }
            ],
        }
    ).encode()
    with account(mysql_engine, 1, MASTER_A) as client:
        before = upload(client, "preview", content).json()
        selection = json.dumps(
            {"preview": before["preview"], "choices": [{"index": 0, "action": "new"}]}
        )
        imported = upload(client, "import", content, selection=selection)
        assert imported.status_code == 200, imported.text
        assert imported.json()["pending"] == 1
        assert client.get(URL).json()["items"][0]["enabled"] == 0
        # A distinct request using the original now-stale preview must not add a connection.
        stale = client.post(
            f"{URL}/bundles/import",
            files={"file": ("config.json", content)},
            data={"selection": selection},
            headers={"Idempotency-Key": "second-import"},
        )
        assert stale.status_code == 409
        (connection,) = client.get(f"{URL}/connections").json()
        (pending,) = client.get(URL).json()["items"]
        assert (
            configure(
                client,
                {
                    "id": connection["id"],
                    "row_version": connection["row_version"],
                    "apikey": "recipient-local-key",
                },
                [],
                "supply-key",
            ).status_code
            == 200
        )
        completed = client.get(f"{URL}/{pending['id']}").json()
        assert completed["has_api_key"] and completed["enabled"] == 0
        enabled = client.patch(
            f"{URL}/{pending['id']}", json={"enabled": 1, "row_version": completed["row_version"]}
        )
        assert enabled.status_code == 200 and enabled.json()["enabled"] == 1


def test_custom_connection_without_api_key_can_be_reenabled(mysql_engine, db_session):
    with account(mysql_engine, 1, MASTER_A) as client:
        saved = configure(
            client,
            {
                "preset_key": "custom",
                "display_name": "No auth relay",
                "base_url": "https://relay.example/v1",
            },
            [model("text", "writer", "chat-completion")],
        ).json()["models"][0]
        path = f"{URL}/{saved['id']}"
        disabled = client.patch(
            path, json={"enabled": 0, "row_version": saved["row_version"]}
        ).json()
        enabled = client.patch(path, json={"enabled": 1, "row_version": disabled["row_version"]})
        assert enabled.status_code == 200 and enabled.json()["enabled"] == 1
        assert not enabled.json()["has_api_key"]
