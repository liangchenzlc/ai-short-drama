import base64

import pytest
from sqlalchemy import select

from short_drama.core.crypto import KeyCipher
from short_drama.core.exceptions import Conflict, NotFound
from short_drama.domain import AIModelConfig

pytestmark = pytest.mark.integration


def test_model_encryption_versions_defaults_and_soft_delete(db_session):
    from tests.support.model_config import ModelConfigFixture as AIModelConfigService

    cipher = KeyCipher(base64.b64encode(b"m" * 32).decode())
    service = AIModelConfigService(db_session, cipher=cipher)
    payload = {"service_type": "text", "name": "Model", "provider": "provider", "model_key": "m"}
    first = service.create({**payload, "apikey": "private-api-key"})
    second = service.create(payload)
    assert first.has_api_key and "apikey" not in first.model_dump()
    with db_session.begin():
        ciphertext = db_session.scalar(
            select(AIModelConfig.apikey).where(AIModelConfig.id == first.id)
        )
        assert ciphertext != "private-api-key"
        assert cipher.decrypt(ciphertext) == "private-api-key"
    first = service.set_default(first.id, first.row_version)
    assert first.is_default == 1
    second = service.set_default(second.id, second.row_version)
    assert service.get(first.id).is_default == 0
    with pytest.raises(Conflict):
        service.update(first.id, {"name": "stale", "row_version": 1})
    disabled = service.update(second.id, {"enabled": 0, "row_version": second.row_version})
    assert disabled.is_default == 0 and disabled.row_version == second.row_version + 1
    unchanged = service.update(disabled.id, {"enabled": 0, "row_version": disabled.row_version})
    assert unchanged.updated_at == disabled.updated_at
    service.delete(first.id, service.get(first.id).row_version)
    with pytest.raises(NotFound):
        service.get(first.id)
    assert service.list().total == 1
