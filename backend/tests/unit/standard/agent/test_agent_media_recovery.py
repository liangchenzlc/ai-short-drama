"""Media failures remain correctable tool outcomes without losing pixels or protocol groups."""

import base64
import hashlib
import io
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from PIL import Image
from pydantic import ValidationError

from short_drama.agent.context.media import materialize_prompt
from short_drama.agent.resources import graph, tool_reads
from short_drama.agent.resources.contracts import HydrationIntent, ResourceRef
from short_drama.agent.resources.graph import GraphResources
from short_drama.agent.resources.resolver import ResourceResolver
from short_drama.core.config import Settings
from short_drama.core.exceptions import WorkflowError
from short_drama.schemas.assistant.operations.image import ReadImageContent
from short_drama.schemas.assistant.operations.tool_inputs import ReadResource
from short_drama.service.media.files.storage import StorageService
from tests.unit.standard.agent.test_assistant_model_protocols import configured
from tests.unit.standard.agent.test_harness_resources import ObjectStore, png

IMAGE_ARGUMENTS = {
    "project_id": "1",
    "target_kind": "canvas_node",
    "target_id": "node1",
    "canvas_id": "c1",
    "media_id": "2",
    "purpose": "inspect",
}


def test_transparent_png_is_allowed_at_the_real_storage_publication_boundary():
    storage = StorageService(None, Settings())
    location = storage.agent_resource_location(
        png(),
        invocation_id="turn:1",
        content_type="image/png",
    )
    assert location.object_name.endswith(".png")
    assert location.object_name.startswith("agent-harness/turn/1/")


@pytest.mark.parametrize("crop", [(10, 0, 5, 10), (0, 10, 5, 5), (-1, 0, 5, 10)])
@pytest.mark.parametrize("schema", [ReadImageContent, ReadResource])
def test_invalid_crop_is_rejected_at_the_public_tool_boundary(schema, crop):
    arguments = (
        IMAGE_ARGUMENTS if schema is ReadImageContent else {"ref_id": "1", "purpose": "inspect"}
    )
    with pytest.raises(ValidationError, match="positive width and height"):
        schema.model_validate({**arguments, "crop": crop})


def test_prepare_result_turns_invalid_saved_crop_into_a_tool_error(monkeypatch):
    operation = SimpleNamespace(
        arguments={**IMAGE_ARGUMENTS, "crop": [10, 0, 5, 10]}, tool_call_id=3
    )
    call = SimpleNamespace(provider_call_id="crop", turn_id=4)
    session = SimpleNamespace(get=lambda _model, identifier: operation if identifier == 1 else call)

    @contextmanager
    def begin():
        yield session

    monkeypatch.setattr(graph, "execution_locked", lambda *_: (None, None, None, operation))
    monkeypatch.setattr(graph, "assistant_invocation_locked", lambda *_: None)
    monkeypatch.setattr(
        graph,
        "authorized_business_image_locked",
        lambda *_: SimpleNamespace(storage_locator="minio://test/image.png"),
    )
    resources = GraphResources(
        SimpleNamespace(factory=SimpleNamespace(begin=begin), locked_session=begin),
        configured("http://127.0.0.1:9", "chat"),
        lambda: pytest.fail("Invalid crops must not fetch pixels"),
    )
    message = ToolMessage(
        content=json.dumps(
            {
                "image_ref": {
                    "ref_id": "media:2",
                    "kind": "image",
                    "uri": "artifact://2",
                    "source": "business_image",
                    "checksum": "a" * 64,
                }
            }
        ),
        tool_call_id="crop",
        name="workbench__read_image_content",
    )
    result = resources.prepare_result(1, message)
    assert result.status == "error"
    payload = json.loads(result.content)
    assert payload["error"]["code"] == "invalid_tool_arguments"
    assert payload["pixels_delivered"] is False


@pytest.mark.parametrize("protocol", ["chat", "responses", "claude"])
@pytest.mark.parametrize("references_only", [True, False])
@pytest.mark.parametrize("sizes", [(3, 3), (2, 2), (1, 3, 1)])
def test_media_group_budget_returns_explicit_overflow_and_allows_a_later_batch(
    protocol, references_only, sizes, monkeypatch
):
    store = ObjectStore()
    resolver = ResourceResolver(store)
    resources = GraphResources(None, configured("http://127.0.0.1:9", protocol), lambda: resolver)
    monkeypatch.setattr(resources, "_authorize", lambda *_: None)
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {"id": str(index), "name": "runtime__read_resource", "args": {}}
                for index in range(len(sizes))
            ],
        )
    ]
    for index, size in enumerate(sizes):
        data = png().ljust(size * 1024**2, b"\0")
        uri = f"minio://test/view-{index}.png"
        store.objects[uri] = data
        intent = HydrationIntent(
            resource=ResourceRef(
                kind="image",
                ref_id=f"view:{index}",
                uri=uri,
                source="hydrated_image",
                checksum=hashlib.sha256(data).hexdigest(),
                metadata={"mime_type": "image/png", "byte_size": len(data)},
            ),
            purpose="compare",
            tool_call_id=str(index),
            invocation_id="turn:1",
        )
        messages.append(
            ToolMessage(
                content=json.dumps({"hydration_intents": [intent.model_dump(mode="json")]}),
                tool_call_id=str(index),
                name="runtime__read_resource",
            )
        )
    delivered, admitted, _ = resources._hydrate(messages, references_only=references_only)
    assert [message.type for message in delivered[: len(messages)]] == [
        "ai",
        *["tool"] * len(sizes),
    ]
    expected_count = 2 if sizes != (3, 3) else 1
    assert len(admitted) == expected_count
    assert sum(item.reference.metadata["byte_size"] for item in admitted) <= 4 * 1024**2
    assert store.reads == (0 if references_only else expected_count)
    last = delivered[len(sizes)]
    if sum(sizes) > 4:
        payload = json.loads(last.content)
        assert last.status == "error" and payload["pixels_delivered"] is False
        assert payload["error"]["code"] == "agent_resource_too_large"
        assert "分批" in payload["error"]["message"]
        assert payload["hydration_intents"][0]["resource"]["ref_id"] == f"view:{len(sizes) - 1}"
        later = AIMessage(
            content="",
            tool_calls=[{"id": "retry", "name": last.name, "args": {}}],
        )
        _delivered, next_batch, _ = resources._hydrate(
            [*messages, later, messages[-1].model_copy(update={"tool_call_id": "retry"})],
            references_only=references_only,
        )
        assert len(next_batch) == 1
    assert all(message.status == "success" for message in messages[1:])


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
@pytest.mark.parametrize("path", ["resolver", "prompt"])
@pytest.mark.parametrize("transparent", [True, False])
def test_transparency_survives_both_media_processing_paths(mode, path, transparent):
    fill = 0 if transparent else {"RGBA": (0, 0, 0, 255), "LA": (0, 255), "P": 1}[mode]
    image = Image.new(mode, (64, 40), fill)
    if mode == "P":
        image.info["transparency"] = 0
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    data = buffer.getvalue()
    store = ObjectStore()
    uri = "minio://test/transparent.png"
    store.objects[uri] = data
    attachment = {
        "id": "1",
        "name": "transparent.png",
        "kind": "image",
        "storage_locator": uri,
        "checksum_sha256": hashlib.sha256(data).hexdigest(),
    }
    if path == "resolver":
        frozen = ResourceResolver(store).freeze_image(
            HydrationIntent(
                resource=ResourceRef(
                    kind="image",
                    ref_id="1",
                    uri=uri,
                    source="task_attachment",
                    checksum=attachment["checksum_sha256"],
                ),
                purpose="inspect",
                tool_call_id="alpha",
                invocation_id="turn:1",
            )
        )
        assert frozen.resource.metadata["mime_type"] == (
            "image/png" if transparent else "image/jpeg"
        )
        processed = store.objects[frozen.resource.uri]
    else:
        parts = materialize_prompt(
            {"codec": "agent.attachments", "content": "", "attachments": [attachment]},
            None,
            store,
        )
        binary = next(part for part in parts if isinstance(part, dict))
        assert binary["media_type"] == ("image/png" if transparent else "image/jpeg")
        processed = base64.urlsafe_b64decode(binary["data"])
    with Image.open(io.BytesIO(processed)) as actual:
        assert actual.convert("RGBA").getpixel((20, 20))[3] == (0 if transparent else 255)


@pytest.mark.parametrize(
    "has_audio,visual_only,rejected",
    [(False, False, False), (True, False, True), (True, True, False)],
)
def test_video_capability_uses_the_actual_audio_track(
    monkeypatch, has_audio, visual_only, rejected
):
    attachment = {
        "id": "1",
        "kind": "video",
        "name": "clip.mp4",
        "storage_locator": "minio://test/clip.mp4",
        "checksum_sha256": "a" * 64,
        "metadata": {"has_audio": has_audio},
    }
    monkeypatch.setattr(tool_reads, "attachments_locked", lambda *_: {"1": attachment})
    monkeypatch.setattr(
        tool_reads, "input_capabilities", lambda *_: {"audio": False, "image": True}
    )
    monkeypatch.setattr(
        tool_reads,
        "_intent",
        lambda *_: {"video_audio": "visual_only" if visual_only else "include"},
    )
    session = SimpleNamespace(get=lambda *_: SimpleNamespace(config_snapshot={}))
    values = ReadResource(ref_id="1", purpose="inspect")
    if rejected:
        with pytest.raises(WorkflowError) as caught:
            tool_reads.read_resource_locked(
                session, None, None, SimpleNamespace(run_id=1), values, None
            )
        assert caught.value.code == "agent_resource_modality"
    else:
        result = tool_reads.read_resource_locked(
            session, None, None, SimpleNamespace(run_id=1), values, None
        )
        assert result["resource_ref"]["kind"] == "video"
