import json
from pathlib import Path

import pytest

from short_drama.core.exceptions import WorkflowError
from short_drama.service.ai_config.management.bundle_codec import FILE_LIMIT, pack, unpack

FIXTURES = Path(__file__).resolve().parents[5] / "docs/data/2026-11-29-AI模型配置包"
PASSWORD = "demo-only-do-not-reuse"


def test_frozen_bundle_vectors_and_mixed_portable_templates():
    mode, providers = unpack((FIXTURES / "template.example.json").read_bytes(), None)
    assert mode == "template"
    assert {model["type"] for model in providers[0]["models"]} == {
        "text",
        "image",
        "video",
        "audio",
    }
    document = (FIXTURES / "encrypted.example.json").read_bytes()
    mode, providers = unpack(document, PASSWORD)
    assert mode == "encrypted" and len(providers[0]["models"]) == 2
    assert providers[0]["credentials"]["apiKey"]
    with pytest.raises(WorkflowError, match="口令错误或文件已损坏"):
        unpack(document, "different-password")
    tampered = json.loads(document)
    ciphertext = tampered["encryption"]["ciphertext"]
    tampered["encryption"]["ciphertext"] = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
    with pytest.raises(WorkflowError, match="口令错误或文件已损坏"):
        unpack(json.dumps(tampered).encode(), PASSWORD)


def test_generated_envelope_is_random_and_authenticates_the_whole_provider():
    document = json.loads((FIXTURES / "template.example.json").read_bytes())
    providers = document["providers"]
    providers[0]["credentials"] = {"apiKey": "fixture-only"}
    a = pack(providers, "encrypted", PASSWORD)
    b = pack(providers, "encrypted", PASSWORD)
    assert a != b
    assert b"fixture-only" not in a and b"gateway.example" not in a
    assert unpack(a, PASSWORD)[1][0]["credentials"] == {"apiKey": "fixture-only"}


@pytest.mark.parametrize("case", ["credential", "protocol", "option", "duplicate", "oversize"])
def test_untrusted_template_never_accepts_secrets_retired_types_or_bad_json(case):
    contents = (FIXTURES / "template.example.json").read_bytes()
    doc = json.loads(contents)
    provider = doc["providers"][0]
    if case == "credential":
        provider["credentials"] = {"apiKey": "must-not-echo"}
    elif case == "protocol":
        provider["models"][0]["protocol"] = "openai-image"
    elif case == "option":
        provider["models"][0]["settings"] = {"default_options": {"callback": "must-not-echo"}}
    content = json.dumps(doc).encode()
    if case == "duplicate":
        content = content.replace(b'"version": 1', b'"version": 1, "version": 1')
    elif case == "oversize":
        content = b" " * (FILE_LIMIT + 1)
    with pytest.raises(WorkflowError) as error:
        unpack(content, None)
    assert error.value.status_code == 422
    assert "must-not-echo" not in str(error.value)
