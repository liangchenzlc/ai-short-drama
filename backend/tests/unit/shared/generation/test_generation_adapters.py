"""Provider contracts through local HTTP and controlled concurrency, not live providers."""

import importlib.util
import json
import threading
import time
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from types import SimpleNamespace

import pytest


def test_generation_gateway_is_available():
    assert importlib.util.find_spec("short_drama.ai") is not None


def test_text_stream_collects_chunks_usage_and_completion(gateway, provider):
    base, state, calls = provider
    state["headers"] = {"Content-Type": "text/event-stream; charset=utf-8"}
    frames = [
        {"choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {"content": "你好"}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {"content": "世界"}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"total_tokens": 12}},
    ]
    state["raw"] = (
        ": heartbeat\r\n\r\n"
        + "".join("data: " + json.dumps(x, ensure_ascii=False) + "\r\n\r\n" for x in frames)
        + "data: [DONE]\r\n\r\n"
    ).encode()
    result = gateway.submit(
        snapshot(base), {"input": {"messages": [{"role": "user", "content": "hi"}]}}, "test-secret"
    )
    assert calls[0][3]["stream"] is True
    assert result.text == "你好世界" and result.finish_reason == "stop"
    assert result.usage == {"total_tokens": 12}
    assert len(calls) == 1


@pytest.mark.parametrize(
    "ending", ["", "data: [DONE]\n\n", 'data: {"error":{"message":"private"}}\n\n']
)
def test_incomplete_stream_is_unknown_and_never_retried(gateway, provider, ending):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state["headers"] = {"Content-Type": "text/event-stream"}
    state["raw"] = (
        'data: {"choices":[{"index":0,"delta":{"content":"partial"},"finish_reason":null}]}\n\n'
        + ending
    ).encode()
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base),
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
        )
    assert error.value.accepted_unknown
    assert "private" not in str(error.value)
    assert len(calls) == 1


def test_responses_stream_uses_terminal_response(gateway, provider):
    base, state, calls = provider
    state["headers"] = {"Content-Type": "text/event-stream"}
    response = {
        "id": "resp-1",
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
        "usage": {"output_tokens": 1},
    }
    state["raw"] = (
        "event: response.completed\ndata: "
        + json.dumps({"type": "response.completed", "response": response})
        + "\n\n"
    ).encode()
    result = gateway.submit(
        snapshot(base + "/v1/responses"),
        {"input": {"messages": [{"role": "user", "content": "hi"}]}},
        "test-secret",
    )
    assert calls[0][3]["stream"] is True
    assert result.text == "OK" and result.usage == {"output_tokens": 1}


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_upstream_http_status_is_retained_without_response_body(gateway, provider, status):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state.update(status=status, raw=b"private-provider-error")
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base),
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
        )
    assert error.value.http_status == status
    assert error.value.accepted_unknown
    assert "private-provider-error" not in str(error.value)
    assert len(calls) == 1


@pytest.fixture
def provider():
    state = {"status": 200, "body": {}, "headers": {}}
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.headers.get_content_type() == "multipart/form-data":
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body
                )
                parsed = [
                    (
                        part.get_param("name", header="content-disposition"),
                        part.get_filename(),
                        part.get_content_type(),
                        part.get_payload(decode=True),
                    )
                    for part in message.iter_parts()
                ]
            else:
                parsed = json.loads(body) if body else None
            calls.append((self.command, self.path, dict(self.headers), parsed))
            if self.path in state.get("media", {}):
                data, mime = state["media"][self.path]
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if state.get("disconnect"):
                self.connection.close()
                return
            if state.get("delay"):
                time.sleep(state["delay"])
            data = state.get("raw", json.dumps(state["body"]).encode())
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(data)))
            for key, value in state["headers"].items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        do_POST = handle_request
        do_GET = handle_request

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", state, calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def gateway():
    from short_drama.ai import GenerationGateway

    return GenerationGateway(SimpleNamespace(generation_allowed_hosts=["127.0.0.1"]))


def snapshot(base, kind="text", model="model", *, protocol=None):
    value = {"base_url": base, "service_type": kind, "model_key": model, "budget_seconds": 5}
    if protocol is not None:
        value["runtime_profile"] = {"api_format": "openai", "protocol": protocol}
    return value


@pytest.mark.parametrize("adapter", ["ark_video.v1", "dashscope_video.v1"])
def test_video_uploads_stored_frame_bytes_without_fetching_local_url(gateway, provider, adapter):
    import base64

    from PIL import Image

    base, state, calls = provider
    state["body"] = (
        {"id": "video-1"}
        if adapter == "ark_video.v1"
        else {"output": {"task_id": "video-1", "task_status": "PENDING"}}
    )
    stream = BytesIO()
    Image.new("RGB", (16, 9), "blue").save(stream, "PNG")
    content = stream.getvalue()

    def loader(index, limit, deadline):
        assert index == 0 and limit == 10 * 1024**2 and deadline > time.monotonic()
        return content

    request = {
        "input": {
            "prompt": "raise umbrella",
            "first_frame_media_id": "42",
            "first_frame_url": "http://127.0.0.1:9000/image/frame.png?signature=private",
        },
        "parameters": {"duration_ms": 5000, "resolution": "720p"},
    }
    result = gateway.submit(
        snapshot(base, "video", "wan2.6-i2v"),
        request,
        "test-secret",
        adapter,
        reference_loader=loader,
    )
    body = calls[0][3]
    url = (
        body["content"][1]["image_url"]["url"]
        if adapter == "ark_video.v1"
        else body["input"]["img_url"]
    )
    assert url.startswith("data:image/png;base64,")
    assert base64.b64decode(url.split(",", 1)[1]) == content
    assert "signature=private" not in json.dumps(body)
    assert "base64" not in json.dumps(result.resolved_parameters)
    assert request["input"]["first_frame_url"].startswith("http://127.0.0.1")
    assert len(calls) == 1


def test_invalid_video_frame_never_submits_provider_request(gateway, provider):
    from short_drama.ai import GenerationError

    base, _state, calls = provider
    with pytest.raises(GenerationError, match="invalid_reference_image"):
        gateway.submit(
            snapshot(base, "video"),
            {
                "input": {
                    "prompt": "move",
                    "first_frame_media_id": "1",
                    "first_frame_url": "http://127.0.0.1:9000/image/1",
                }
            },
            "test-secret",
            "ark_video.v1",
            reference_loader=lambda *_: b"not an image",
        )
    assert calls == []


@pytest.mark.parametrize("frame_count", [1, 2])
@pytest.mark.parametrize("mode", ["frames", "reference"])
def test_modelhub_multipart_frames_and_poll(gateway, provider, frame_count, mode):
    from PIL import Image

    base, state, calls = provider
    state["body"] = {"task_id": "video-mini-1", "status": "submitted"}
    stream = BytesIO()
    Image.new("RGB", (9, 16), "blue").save(stream, "PNG")
    data = stream.getvalue()
    inputs = {"prompt": "Raise umbrella, camera slowly pushes in."}
    for name in ("first", "last")[:frame_count]:
        inputs[f"{name}_frame_media_id"] = "42"
        inputs[f"{name}_frame_url"] = "http://127.0.0.1:9000/frame.png?private=1"
    if mode == "reference":
        inputs = {
            "prompt": "Use the storyboard panels as visual references, no grid in the video.",
            "reference_media_ids": ["42"] * frame_count,
            "reference_urls": ["http://127.0.0.1:9000/grid.png?private=1"] * frame_count,
        }
    loaded = []

    def loader(index, limit, deadline):
        assert limit == 10 * 1024**2 and deadline > time.monotonic()
        loaded.append(index)
        return data

    snap = snapshot(base, "video", "seedance-2.0-mini")
    result = gateway.submit(
        snap,
        {
            "input": inputs,
            "parameters": {
                "duration_ms": 5000,
                **({"aspect": "16:9"} if mode == "reference" else {}),
            },
        },
        "test-secret",
        "modelhub_video.v1",
        reference_loader=loader,
    )
    assert result.status == "submitted" and result.provider_task_id == "video-mini-1"
    assert calls[0][:2] == ("POST", "/v1/videos/generations")
    assert calls[0][2]["Authorization"] == "Bearer test-secret"
    fields = {field[0]: field[3] for field in calls[0][3]}
    assert fields["functionMode"] == (
        b"omni_reference" if mode == "reference" else b"first_last_frames"
    )
    assert fields["ratio"] == (b"16:9" if mode == "reference" else b"auto")
    assert fields["duration"] == b"5"
    assert fields["resolution"] == b"720p"
    assert loaded == list(range(frame_count))
    for index in range(frame_count):
        assert fields[f"image_file_{index + 1}"] == data
    assert b"private=1" not in b"".join(fields.values())
    assert not any(key.startswith("image_file_") for key in result.resolved_parameters)
    state["body"] = {"status": "completed", "result": {"url": "https://cdn.example/video.mp4"}}
    result = gateway.poll(snap, "video-mini-1", "test-secret", "modelhub_video.v1")
    assert calls[-1][:2] == ("GET", "/v1/videos/tasks/video-mini-1")
    assert result.outputs == [{"url": "https://cdn.example/video.mp4", "media_type": "video"}]
    assert len(calls) == 2


def test_modelhub_capabilities_and_exact_host():
    from short_drama.ai.adapters.capabilities import capabilities
    from short_drama.ai.adapters.catalog import select_adapter

    snap = snapshot("https://api.modelhub.cc", "video", "seedance-2.0-mini")
    assert select_adapter(snap) == "modelhub_video.v1"
    caps = capabilities(snap)
    assert caps["video_input"] == {
        "first_frame": True,
        "reference_images": True,
        "duration_seconds": list(range(4, 16)),
        "resolutions": ["720p", "480p"],
        "audio_references": True,
        "generate_audio": True,
        "max_audio_references": 2,
        "audio_min_ms": 3000,
        "audio_max_ms": 7500,
        "audio_evidence": "documented_channel_dependent",
        "voice_fidelity": "unverified",
    }
    assert not capabilities({**snap, "base_url": "https://api.modelhub.cc.example"})["known"]
    assert not capabilities({**snap, "model_key": "unknown"})["video_input"]["first_frame"]


@pytest.mark.parametrize("scene", ["canvas_node", "canvas_model_test"])
@pytest.mark.parametrize("generate_audio", [False, True])
def test_modelhub_canvas_frozen_credentials_execute_submit_and_poll(
    gateway, provider, scene, generate_audio
):
    import base64

    from short_drama.ai.adapters.capabilities import validate_request
    from short_drama.ai.adapters.catalog import select_adapter
    from short_drama.ai.gateway.canvas_credentials import decode_canvas_credentials
    from short_drama.core.crypto import KeyCipher
    from short_drama.schemas.canvas.generation.tasks.task_runtime import CanvasRuntimeTaskCreate
    from short_drama.service.canvas.generation.credential_freeze import (
        freeze_canvas_credentials,
        freeze_model_credentials,
    )
    from short_drama.service.canvas.generation.generation_inputs import generation_payload
    from short_drama.service.canvas.generation.generation_parameters import frozen_canvas_parameters

    base, state, calls = provider
    snap = snapshot("https://api.modelhub.cc", "video", "seedance-2.0-mini")
    snap["runtime_profile"] = None
    adapter = select_adapter(snap)
    assert adapter == "modelhub_video.v1"
    snap["base_url"] = base
    source = CanvasRuntimeTaskCreate.model_validate(
        {
            "projectId": "canvas-source",
            "type": "canvas_video",
            "operation": "text_to_video",
            "prompt": "原版画布视频提示词",
            "logicalModelId": "17",
            "input": {
                "mode": "video",
                "prompt": "原版画布视频提示词",
                "config": {
                    "size": "16:9",
                    "videoSeconds": "5",
                    "vquality": "480",
                    "videoGenerateAudio": generate_audio,
                },
                "metadata": {
                    "nodeId": "target",
                    "sourceNodeId": "source",
                    "clientOperationId": "modelhub-canvas-operation",
                },
            },
        }
    )
    payload = generation_payload(source, 2, adapter)
    payload["source"] = {"scene": scene}
    payload["canvas_request"] = source.model_dump(mode="json", by_alias=True)
    payload["canvas_parameters"] = frozen_canvas_parameters(source, adapter)
    before = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    validated = validate_request(snap, payload, adapter)
    assert validated["adapter"] == adapter
    assert validated["resolved_parameters"]["generate_audio"] is generate_audio
    record = SimpleNamespace(
        adapter=adapter, config_snapshot=snap, request_data=payload, credential_cipher="old"
    )
    cipher = KeyCipher(base64.b64encode(b"m" * 32).decode())
    freeze = freeze_model_credentials if scene == "canvas_model_test" else freeze_canvas_credentials
    freeze(
        record,
        {"apiKey": "synthetic-modelhub-key", "headers": {"X-Private": "synthetic-modelhub-header"}},
        cipher,
    )
    assert json.dumps(record.request_data, ensure_ascii=False, sort_keys=True) == before
    assert record.config_snapshot["canvas_auth_scene"] == scene
    assert "model_auth_version" not in record.config_snapshot
    assert "synthetic-modelhub" not in record.credential_cipher
    credential = decode_canvas_credentials(
        record.config_snapshot, record.request_data, cipher.decrypt(record.credential_cipher)
    )
    state["body"] = {"task_id": "canvas-video-1", "status": "submitted"}
    submitted = gateway.submit(record.config_snapshot, record.request_data, credential, adapter)
    assert submitted.status == "submitted" and submitted.provider_task_id == "canvas-video-1"
    method, path, headers, body = calls[0]
    assert (method, path) == ("POST", "/v1/videos/generations")
    assert headers["Authorization"] == "Bearer synthetic-modelhub-key"
    assert headers["X-Private"] == "synthetic-modelhub-header"
    assert body == {
        "model": "seedance-2.0-mini",
        "prompt": source.prompt,
        "duration": 5,
        "resolution": "480p",
        "ratio": "16:9",
        "functionMode": "omni_reference",
        "generate_audio": generate_audio,
    }
    state["body"] = {"status": "completed", "result": {"url": "https://cdn.example/video.mp4"}}
    completed = gateway.poll(record.config_snapshot, "canvas-video-1", credential, adapter)
    assert completed.status == "succeeded"
    assert completed.outputs == [{"url": "https://cdn.example/video.mp4", "media_type": "video"}]
    assert calls[1][:2] == ("GET", "/v1/videos/tasks/canvas-video-1")
    assert calls[1][2]["Authorization"] == "Bearer synthetic-modelhub-key"
    assert calls[1][2]["X-Private"] == "synthetic-modelhub-header"
    assert len(calls) == 2


@pytest.mark.parametrize(
    "params",
    [
        {"duration_ms": 3000},
        {"duration_ms": 16000},
        {"duration_ms": 4500},
        {"resolution": "1080p"},
        {"aspect": "3:2"},
    ],
)
def test_modelhub_invalid_parameters_never_submit(gateway, provider, params):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError, match="unsupported_parameters"):
        gateway.submit(
            snapshot(base, "video", "seedance-2.0-mini"),
            {"input": {"prompt": "move"}, "parameters": params},
            "test-secret",
            "modelhub_video.v1",
        )
    assert calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"status": "submitted"},
        {"status": "completed", "result": {}},
        {"status": "unrecognized", "task_id": "task-1"},
    ],
)
def test_modelhub_ambiguous_submit_does_not_authorize_retry(body):
    from short_drama.ai import GenerationError
    from short_drama.ai.adapters.results import parse_result

    with pytest.raises(GenerationError) as caught:
        parse_result(body, "modelhub_video.v1", submitted=True)
    assert caught.value.accepted_unknown and not caught.value.retryable


@pytest.mark.parametrize(
    "status",
    [
        "processing",
        "in_queue",
        "pending",
        "queued",
        "not_start",
        "submitted",
        "failed",
        "cancelled",
        "blocked",
    ],
)
def test_modelhub_poll_states(status):
    from short_drama.ai.adapters.results import parse_result

    result = parse_result(
        {"status": status}, "modelhub_video.v1", submitted=False, task_id="task-1"
    )
    expected = "failed" if status in ("failed", "cancelled", "blocked") else "submitted"
    assert result.status == expected and result.provider_task_id == "task-1"


@pytest.mark.parametrize(
    "base,kind,model,expected",
    [
        ("https://api.deepseek.com", "text", "deepseek-chat", "openai_chat.v1"),
        ("https://ark.cn-beijing.volces.com/api/v3", "text", "doubao", "openai_chat.v1"),
        ("https://api.openai.com/v1/responses", "text", "gpt", "openai_responses.v1"),
        ("https://api.openai.com/v1", "image", "gpt-image-2", "openai_images.v1"),
        ("https://ark.cn-beijing.volces.com/api/v3", "image", "seedream", "ark_images.v1"),
        ("https://ark.cn-beijing.volces.com/api/v3", "video", "seedance", "ark_video.v1"),
        ("https://dashscope.aliyuncs.com", "image", "wan2.6-t2i", "dashscope_images.v1"),
        ("https://dashscope.aliyuncs.com", "video", "wan2.2-t2v-plus", "dashscope_video.v1"),
    ],
)
def test_adapter_selection_has_no_paid_probe(base, kind, model, expected):
    from short_drama.ai import select_adapter

    assert select_adapter(snapshot(base, kind, model)) == expected


def test_unknown_video_protocol_rejected():
    from short_drama.ai import GenerationError, select_adapter

    with pytest.raises(GenerationError) as error:
        select_adapter(snapshot("https://example.com/v1", "video"))
    assert error.value.code == "unsupported_protocol"
    assert not error.value.accepted_unknown


def test_chat_request_and_truncation_keep_text(gateway, provider):
    base, state, calls = provider
    state["body"] = {
        "choices": [{"message": {"content": "scene one"}, "finish_reason": "length"}],
        "usage": {"total_tokens": 42},
    }
    result = gateway.submit(
        snapshot(base + "/v1"),
        {
            "input": {"messages": [{"role": "user", "content": "write"}]},
            "parameters": {"temperature": 0.3, "max_output_tokens": 123},
        },
        "test-secret",
        "openai_chat.v1",
    )
    assert calls[0][1] == "/v1/chat/completions"
    assert calls[0][3] == {
        "model": "model",
        "messages": [{"role": "user", "content": "write"}],
        "temperature": 0.3,
        "max_tokens": 123,
        "stream": True,
    }
    assert result.text == "scene one" and result.finish_reason == "length"
    assert result.usage == {"total_tokens": 42}


def test_responses_request_and_output(gateway, provider):
    base, state, calls = provider
    state["body"] = {
        "id": "resp-1",
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "hello"}]}],
        "usage": {"output_tokens": 2},
    }
    result = gateway.submit(
        snapshot(base + "/v1/responses"),
        {
            "input": {"messages": [{"role": "user", "content": "hello"}]},
            "parameters": {"max_output_tokens": 50},
        },
        "test-secret",
        "openai_responses.v1",
    )
    assert calls[0][1] == "/v1/responses"
    assert calls[0][3]["input"] == [{"role": "user", "content": "hello"}]
    assert calls[0][3]["max_output_tokens"] == 50
    assert result.text == "hello" and result.status == "succeeded"


def test_openai_images_preserves_count_and_base64(gateway, provider):
    base, state, calls = provider
    state["body"] = {"data": [{"b64_json": "aW1hZ2U="}], "usage": {"total_tokens": 8}}
    result = gateway.submit(
        snapshot(base + "/v1", "image", "gpt-image-2", protocol="openai-image"),
        {
            "input": {"prompt": "scene"},
            "parameters": {"count": 1, "aspect": "1:1", "resolution": "1024x1024"},
        },
        "test-secret",
        "openai_images.v1",
    )
    assert calls[0][1] == "/v1/images/generations"
    assert calls[0][3] == {"model": "gpt-image-2", "prompt": "scene", "n": 1, "size": "1024x1024"}
    assert result.outputs[0] == {"base64": "aW1hZ2U=", "media_type": "image", "mime": "image/png"}


@pytest.mark.parametrize("adapter", ["openai_images.v1", "ark_images.v1"])
def test_standard_images_use_parallel_single_image_requests(gateway, monkeypatch, adapter):
    from copy import deepcopy

    barrier = threading.Barrier(4)
    calls = []
    request = {
        "input": {"prompt": "scene"},
        "parameters": {"count": 4, "aspect": "16:9", "resolution": "2K"},
    }
    original = deepcopy(request)

    def respond(method, url, snapshot, headers, body, **_options):
        calls.append(deepcopy(body))
        barrier.wait(timeout=3)
        return {"data": [{"b64_json": "aW1hZ2U="}], "usage": {"total_tokens": 8}}

    monkeypatch.setattr(gateway, "_json_request", respond)
    result = gateway.submit(
        snapshot(
            "https://provider.example/v1",
            "image",
            "gpt-image-2.5-flare" if adapter == "openai_images.v1" else "doubao-seedream-4-5",
        ),
        request,
        "test-secret",
        adapter,
    )
    assert len(calls) == len(result.outputs) == 4
    assert [output["output_index"] for output in result.outputs] == [1, 2, 3, 4]
    assert result.usage == {"total_tokens": 32}
    assert result.resolved_parameters["request_count"] == 4
    if adapter == "openai_images.v1":
        assert all(body["n"] == 1 for body in calls)
        assert result.resolved_parameters["n"] == 1
    else:
        assert all(body["sequential_image_generation"] == "disabled" for body in calls)
        assert all("sequential_image_generation_options" not in body for body in calls)
    assert request == original


@pytest.mark.parametrize("all_failed", [False, True])
def test_parallel_images_preserve_successes_and_never_resubmit_unknown_requests(
    gateway, monkeypatch, all_failed
):
    from short_drama.ai import GenerationError

    barrier, lock = threading.Barrier(4), threading.Lock()
    calls = []

    def respond(method, url, snapshot, headers, body, **_options):
        with lock:
            calls.append(body)
            number = len(calls)
        barrier.wait(timeout=3)
        if number == 2:
            raise GenerationError("upstream_unavailable", accepted_unknown=True, http_status=503)
        if all_failed:
            raise GenerationError("provider_rate_limit", retryable=True)
        return {"data": [{"b64_json": "aW1hZ2U="}]}

    monkeypatch.setattr(gateway, "_json_request", respond)
    args = (
        snapshot(
            "https://provider.example/v1", "image", "gpt-image-2.5-flare", protocol="openai-image"
        ),
        {"input": {"prompt": "scene"}, "parameters": {"count": 4}},
        "test-secret",
    )
    if all_failed:
        with pytest.raises(GenerationError) as error:
            gateway.submit(*args)
        assert error.value.code == "upstream_unavailable"
        assert error.value.accepted_unknown and not error.value.retryable
        assert error.value.http_status == 503
    else:
        result = gateway.submit(*args)
        assert len(result.outputs) == 3
        failures = result.error["output_errors"]
        assert len(failures) == 1
        assert failures[0]["code"] == "upstream_unavailable"
        assert failures[0]["accepted_unknown"] is True
        assert sorted(item["output_index"] for item in result.outputs + failures) == [1, 2, 3, 4]
    assert len(calls) == 4
    assert all(body["n"] == 1 for body in calls)


def reference_image(format="PNG", color="red"):
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format=format)
    return output.getvalue()


@pytest.mark.parametrize("base_path", ["", "/v1", "/v1/images/generations", "/v1/images/edits"])
def test_gpt_image_edits_upload_all_references_without_leaking_credentials(
    gateway, provider, base_path
):
    base, state, calls = provider
    png, jpeg = reference_image(), reference_image("JPEG", "blue")
    state["media"] = {
        "/character?signature=abc": (png, "application/octet-stream"),
        "/scene": (jpeg, "image/jpeg"),
    }
    state["body"] = {"data": [{"b64_json": "aW1hZ2U="}, {"url": "https://cdn.example/b.png"}]}
    request = {
        "input": {"prompt": "场景参考", "reference_urls": [base + path for path in state["media"]]},
        "parameters": {"count": 2, "aspect": "16:9", "resolution": "2K"},
    }
    result = gateway.submit(
        snapshot(base + base_path, "image", "gpt-image-2.5-flare", protocol="openai-image"),
        request,
        "test-secret",
    )
    downloads = [call for call in calls if call[0] == "GET"]
    submissions = [call for call in calls if call[0] == "POST"]
    assert (
        sorted(call[1] for call in downloads) == ["/character?signature=abc"] * 2 + ["/scene"] * 2
    )
    assert all("Authorization" not in call[2] for call in downloads)
    assert len(submissions) == 2
    for call in submissions:
        assert call[1] == "/v1/images/edits"
        assert call[2]["Authorization"] == "Bearer test-secret"
        fields = call[3]
        assert {name: data.decode() for name, filename, _, data in fields if filename is None} == {
            "model": "gpt-image-2.5-flare",
            "prompt": "场景参考",
            "n": "1",
            "size": "2560x1440",
        }
        assert [(name, mime, data) for name, filename, mime, data in fields if filename] == [
            ("image[]", "image/png", png),
            ("image[]", "image/jpeg", jpeg),
        ]
    assert result.status == "succeeded" and len(result.outputs) == 2
    assert result.resolved_parameters == {"n": 1, "size": "2560x1440", "request_count": 2}
    assert "image" not in request["input"]


@pytest.mark.parametrize(
    "model", ["gpt-image-1", "gpt-image-1.5", "gpt-image-2", "gpt-image-2.5-flare"]
)
def test_gpt_image_reference_admission_is_pure_and_matches_capabilities(model):
    from short_drama.ai import capabilities, validate_request

    snap = snapshot("https://provider.example/v1", "image", model, protocol="openai-image")
    request = {"input": {"prompt": "scene", "reference_media_ids": ["1", "2"]}}
    assert capabilities(snap)["reference_images"] is True
    assert validate_request(snap, request)["resolved_parameters"] == {"n": 1}
    assert request == {"input": {"prompt": "scene", "reference_media_ids": ["1", "2"]}}


@pytest.mark.parametrize("model,count", [("dall-e-3", 1), ("unknown", 1), ("gpt-image-2", 17)])
def test_unsupported_image_edits_are_rejected_before_any_http(gateway, provider, model, count):
    from short_drama.ai import GenerationError, capabilities

    base, _, calls = provider
    snap = snapshot(base, "image", model, protocol="openai-image")
    with pytest.raises(GenerationError, match="unsupported_parameters"):
        gateway.submit(
            snap, {"input": {"prompt": "hi", "reference_urls": [base + "/ref"] * count}}, "secret"
        )
    assert not calls
    if model != "gpt-image-2":
        assert not capabilities(snap)["reference_images"]


@pytest.mark.parametrize("data", [b"not an image", reference_image("GIF")])
def test_invalid_reference_file_never_submits_generation(gateway, provider, data):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state["media"] = {"/ref": (data, "image/png")}
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", "gpt-image-2", protocol="openai-image"),
            {"input": {"prompt": "scene", "reference_urls": [base + "/ref"]}},
            "secret",
        )
    assert error.value.code == "invalid_reference_image"
    assert not error.value.accepted_unknown
    assert [call[0] for call in calls] == ["GET"]


@pytest.mark.parametrize(
    "status,code,unknown", [(404, "provider_endpoint", False), (503, "upstream_unavailable", True)]
)
def test_edit_error_never_falls_back_to_text_to_image(gateway, provider, status, code, unknown):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state.update(media={"/ref": (reference_image(), "image/png")}, status=status)
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", "gpt-image-2", protocol="openai-image"),
            {"input": {"prompt": "scene", "reference_urls": [base + "/ref"]}},
            "secret",
        )
    assert error.value.code == code and error.value.accepted_unknown is unknown
    assert [(call[0], call[1]) for call in calls] == [("GET", "/ref"), ("POST", "/v1/images/edits")]


def test_edit_reference_download_blocks_private_destinations(provider):
    from short_drama.ai import GenerationError, GenerationGateway

    base, _, calls = provider
    gateway = GenerationGateway(SimpleNamespace())
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(
                "https://provider.example/v1", "image", "gpt-image-2", protocol="openai-image"
            ),
            {"input": {"prompt": "scene", "reference_urls": [base + "/ref"]}},
            "secret",
        )
    assert error.value.code == "unsafe_address" and not error.value.accepted_unknown
    assert not calls


def test_trusted_references_upload_in_order_without_fetching_private_urls(gateway, provider):
    base, state, calls = provider
    state["body"] = {"data": [{"b64_json": "aW1hZ2U="}]}
    images = [reference_image(fmt) for fmt in ("PNG", "JPEG", "WEBP")]
    loaded = []

    def load(index, limit, deadline):
        loaded.append((index, limit, deadline))
        return images[index]

    result = gateway.submit(
        snapshot(base, "image", "gpt-image-2.5-flare", protocol="openai-image"),
        {"input": {"prompt": "scene", "reference_urls": ["http://10.0.0.1/ref"] * 3}},
        "test-secret",
        reference_loader=load,
    )
    assert result.status == "succeeded"
    assert [(call[0], call[1]) for call in calls] == [("POST", "/v1/images/edits")]
    files = [(mime, data) for _, filename, mime, data in calls[0][3] if filename]
    assert files == list(zip(("image/png", "image/jpeg", "image/webp"), images, strict=True))
    assert [item[0] for item in loaded] == [0, 1, 2]
    assert len({item[2] for item in loaded}) == 1


def test_corrupt_trusted_reference_never_submits(gateway, provider):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError, match="invalid_reference_image"):
        gateway.submit(
            snapshot(base, "image", "gpt-image-2", protocol="openai-image"),
            {"input": {"prompt": "scene", "reference_urls": ["http://10.0.0.1/ref"]}},
            "secret",
            reference_loader=lambda *_: b"broken",
        )
    assert not calls


@pytest.mark.parametrize("per_file,total", [(1, 1024), (1024, 100)])
def test_edit_downloads_enforce_file_and_total_limits(
    gateway, provider, monkeypatch, per_file, total
):
    from short_drama.ai import GenerationError

    monkeypatch.setattr(
        "short_drama.ai.gateway.transport_client.MAX_REFERENCE_IMAGE_BYTES", per_file
    )
    monkeypatch.setattr("short_drama.ai.gateway.transport_client.MAX_REFERENCE_TOTAL_BYTES", total)
    base, state, calls = provider
    data = reference_image()
    assert len(data) < 100 < 2 * len(data)
    state["media"] = {"/a": (data, "image/png"), "/b": (data, "image/png")}
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", "gpt-image-2", protocol="openai-image"),
            {"input": {"prompt": "scene", "reference_urls": [base + "/a", base + "/b"]}},
            "secret",
        )
    assert error.value.code == "response_too_large" and not error.value.accepted_unknown
    assert all(call[0] == "GET" for call in calls)


def test_edit_downloads_and_post_share_one_deadline(gateway, provider, monkeypatch):
    base, state, _ = provider
    state.update(
        media={"/ref": (reference_image("WEBP"), "image/webp")},
        body={"data": [{"b64_json": "aW1hZ2U="}]},
    )
    deadlines = []
    original = gateway.transport.request

    def request(*args, **kwargs):
        deadlines.append(kwargs["deadline"])
        return original(*args, **kwargs)

    monkeypatch.setattr(gateway.transport, "request", request)
    gateway.submit(
        snapshot(base, "image", "gpt-image-2", protocol="openai-image"),
        {"input": {"prompt": "scene", "reference_urls": [base + "/ref"]}},
        "secret",
    )
    assert len(deadlines) == 2 and deadlines[0] == deadlines[1]


@pytest.mark.parametrize(
    "aspect,size", [("16:9", "2560x1440"), ("9:16", "1440x2560"), ("1:1", "2048x2048")]
)
def test_gpt_image_2_default_storyboard_resolution_preserves_aspect(aspect, size):
    from short_drama.ai import GenerationError, validate_request

    request = {
        "input": {"prompt": "scene", "reference_media_ids": ["1"]},
        "parameters": {"aspect": aspect, "resolution": "2K"},
    }
    value = validate_request(
        snapshot(
            "https://provider.example/v1", "image", "gpt-image-2.5-flare", protocol="openai-image"
        ),
        request,
    )
    assert value["resolved_parameters"] == {"n": 1, "size": size}
    with pytest.raises(GenerationError) as error:
        validate_request(
            snapshot(
                "https://provider.example/v1", "image", "gpt-image-1", protocol="openai-image"
            ),
            request,
        )
    assert error.value.code == "unsupported_image_size"


def test_ark_image_single_generation_still_uses_inline_bytes(gateway, provider):
    base, state, calls = provider
    state["body"] = {"data": [{"b64_json": "aGVsbG8="}]}
    result = gateway.submit(
        snapshot(base + "/api/v3", "image", "doubao-seedream-4-5"),
        {"input": {"prompt": "scene", "reference_urls": []}, "parameters": {"count": 1}},
        "test-secret",
        "ark_images.v1",
    )
    assert calls[0][3]["response_format"] == "b64_json"
    assert result.outputs == [{"base64": "aGVsbG8=", "media_type": "image", "mime": "image/png"}]


@pytest.mark.parametrize(
    "model",
    [
        "doubao-seedream-5-5-261028",
        "doubao-seedream-5-0-pro-260628",
        "doubao-seedream-5-0-flash-260915",
    ],
)
def test_seedream_single_image_models_never_send_group_options(gateway, provider, model):
    base, state, calls = provider
    state["body"] = {"data": [{"b64_json": "aGVsbG8="}]}
    result = gateway.submit(
        snapshot(base + "/api/v3/images/generations", "image", model),
        {
            "input": {
                "prompt": "studio",
                "reference_media_ids": ["12"],
                "reference_urls": ["https://reference.invalid/0"],
            },
            "parameters": {"count": 1, "resolution": "1.5K"},
        },
        "test-secret",
        "ark_images.v1",
        reference_loader=lambda *_: _test_png(),
    )
    assert len(result.outputs) == len(calls) == 1
    assert calls[0][1] == "/api/v3/images/generations"
    assert calls[0][3]["image"].startswith("data:image/png;base64,")
    assert calls[0][3]["size"] == "1.5K"
    assert calls[0][3]["output_format"] == "png"
    assert (
        not {"n", "sequential_image_generation", "sequential_image_generation_options"}
        & calls[0][3].keys()
    )


def _test_png(mode="RGB"):
    from io import BytesIO

    from PIL import Image

    with BytesIO() as buffer:
        Image.new(mode, (32, 32)).save(buffer, "PNG")
        return buffer.getvalue()


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_seedream_50_transparent_edit_requires_alpha_before_submission(gateway, provider, mode):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state["body"] = {"data": [{"b64_json": "aGVsbG8="}]}
    snap = snapshot(base, "image", "doubao-seedream-5-0-pro-260628")
    req = {
        "input": {
            "prompt": "scene",
            "reference_media_ids": ["12"],
            "reference_urls": ["https://reference.invalid/0"],
        },
        "source": {"scene": "canvas_node"},
        "parameters": {"count": 1},
        "canvas_request": {"input": {"mode": "image"}},
        "canvas_parameters": {"mode": "image", "transparent_background": True},
    }
    if mode == "RGB":
        with pytest.raises(GenerationError, match="reference_alpha_required"):
            gateway.submit(
                snap,
                req,
                "test-secret",
                "ark_images.v1",
                reference_loader=lambda *_: _test_png(mode),
            )
        assert not calls
    else:
        result = gateway.submit(
            snap, req, "test-secret", "ark_images.v1", reference_loader=lambda *_: _test_png(mode)
        )
        assert result.status == "succeeded" and len(calls) == 1
        assert calls[0][3]["background"] == "transparent"


def test_seedance_25_flash_reference_submission_keeps_task_and_presigned_url_ephemeral(
    gateway, provider
):
    from copy import deepcopy

    from short_drama.ai import GenerationError
    from short_drama.ai.gateway.canvas_credentials import CanvasCredentials

    base, state, calls = provider
    adapter = "ark_video.v1"
    snap = {
        **snapshot(base, "video", "doubao-seedance-2-5-flash-261115"),
        "canvas_auth_version": 1,
        "canvas_auth_scene": "canvas_node",
    }
    credentials = CanvasCredentials(apiKey="ark-fixture")
    request = {
        "input": {"prompt": "continue the video"},
        "source": {"scene": "canvas_node"},
        "canvas_parameters": {"mode": "video"},
        "canvas_request": {
            "operation": "extend",
            "input": {
                "mode": "video",
                "prompt": "continue the video",
                "config": {"size": "16:9", "videoSeconds": "5", "vquality": "720p"},
                "referenceVideos": [{"storageKey": "resource:4", "durationMs": 6000}],
                "referenceImages": [{"storageKey": "resource:5"}],
            },
        },
    }
    original = deepcopy(request)
    reference = "https://cdn.example/input.mp4?signature=short-lived"
    state["body"] = {"id": "seedance-task"}
    submitted = gateway.submit(
        snap,
        request,
        credentials,
        adapter,
        canvas_reference_loader=lambda *_: _test_png(),
        canvas_reference_url_resolver=lambda *_: reference,
    )
    assert request == original
    assert submitted.status == "submitted" and submitted.provider_task_id == "seedance-task"
    assert reference not in repr(submitted.resolved_parameters)
    body = calls[0][3]
    assert body["omni_reference_task_type"] == "extend" and body["ratio"] == "adaptive"
    assert body["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert body["content"][2] == {
        "type": "video_url",
        "role": "reference_video",
        "video_url": {"url": reference},
    }
    state["body"] = {
        "id": "seedance-task",
        "status": "succeeded",
        "content": {"video_url": "https://cdn.example/result.mp4"},
    }
    result = gateway.poll(snap, submitted.provider_task_id, credentials, adapter)
    assert result.outputs == [{"media_type": "video", "url": "https://cdn.example/result.mp4"}]
    assert [call[:2] for call in calls] == [
        ("POST", "/api/v3/contents/generations/tasks"),
        ("GET", "/api/v3/contents/generations/tasks/seedance-task"),
    ]
    request["canvas_request"]["input"]["config"]["vquality"] = "1080p"
    with pytest.raises(GenerationError, match="unsupported_parameters"):
        gateway.submit(snap, request, credentials, adapter)
    assert len(calls) == 2


@pytest.mark.parametrize("series25", [False, True])
def test_standard_seedance_native_voice_uses_archived_wav(gateway, provider, series25):
    from wave import open as wave_open

    from short_drama.ai import GenerationError
    from short_drama.ai.adapters.capabilities import validate_request
    from short_drama.core.config import Settings

    base, state, calls = provider
    gateway.settings.render_ffmpeg_path = Settings(_env_file=None).render_ffmpeg_path
    model = "doubao-seedance-2-5-260628" if series25 else "doubao-seedance-2-0-mini-260615"
    snap = snapshot(base, "video", model)
    inputs = {
        "prompt": "角色说话",
        "audio_reference_media_ids": ["7"],
        "audio_reference_urls": ["https://reference.invalid/audio/0"],
    }
    request = {
        "input": inputs,
        "source": {"scene": "shot_video"},
        "parameters": {"duration_ms": 5000, "generate_audio": True},
    }
    adapter = "ark_video.v1"
    if not series25:
        with pytest.raises(GenerationError, match="unsupported_parameters"):
            validate_request(snap, request, adapter)
        inputs.update(reference_media_ids=["8"], reference_urls=["https://reference.invalid/0"])
    validate_request(snap, request, adapter)
    audio = BytesIO()
    with wave_open(audio, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(b"\0\0" * 8000 * 4)
    state["body"] = {"id": "native-voice-task"}
    result = gateway.submit(
        snap,
        request,
        "test-secret",
        adapter,
        audio_reference_loader=lambda *_: audio.getvalue(),
        reference_loader=None if series25 else lambda *_: _test_png(),
    )
    assert result.provider_task_id == "native-voice-task" and len(calls) == 1
    sent = calls[0][3]
    assert sent["generate_audio"] is True
    assert sent["content"][-1]["role"] == "reference_audio"
    assert sent["content"][-1]["audio_url"]["url"].startswith("data:audio/wav;base64,")
    assert "reference.invalid" not in json.dumps(sent)
    assert sent.get("omni_reference_task_type") == ("reference" if series25 else None)


@pytest.mark.parametrize("stream", [False, True])
def test_ark_text_chat_returns_reasoning_and_answer(gateway, provider, stream):
    base, state, calls = provider
    model = "doubao-seed-2-1-pro-260915"
    snap = snapshot(
        base + "/api/v3/chat/completions", "text", model, protocol="volcengine-ark-chat"
    )
    request = {
        "input": {
            "messages": [
                {"role": "developer", "content": "brief"},
                {"role": "user", "content": "hello"},
            ]
        },
        "source": {"scene": "canvas_node"},
        "canvas_request": {
            "type": "canvas_text",
            "operation": "text",
            "input": {"textOptions": {"stream": stream, "thinking": True}},
        },
    }
    state["body"] = {
        "choices": [
            {
                "message": {"content": "answer", "reasoning_content": "reasoning"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"total_tokens": 7},
    }
    if stream:
        state["headers"] = {"Content-Type": "text/event-stream"}
        events = [
            {"choices": [{"delta": {"reasoning_content": "reasoning"}}]},
            {"choices": [{"delta": {"content": "answer"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 7}},
        ]
        state["raw"] = (
            "".join("data: " + json.dumps(event) + "\n\n" for event in events) + "data: [DONE]\n\n"
        ).encode()
    result = gateway.submit(snap, request, "test-secret", "openai_chat.v1")
    assert (
        result.text == "answer"
        and result.reasoning == "reasoning"
        and result.usage["total_tokens"] == 7
    )
    assert calls[0][1] == "/api/v3/chat/completions"
    assert calls[0][3]["thinking"] == {"type": "enabled"}
    assert calls[0][3]["messages"][0]["role"] == "system"


@pytest.mark.parametrize(
    "status, preview", [(2, True), (4, True), (3, False), (1, False), (4, False)]
)
def test_doubao_voice_design_uses_one_post_and_only_accepts_a_finished_preview(
    gateway, provider, status, preview
):
    from uuid import UUID

    from short_drama.ai import GenerationError
    from short_drama.ai.adapters.audio.voice_design import (
        VOLC_VOICE_DESIGN_INTERFACE,
        VOLC_VOICE_DESIGN_MODEL,
    )
    from short_drama.ai.gateway.canvas_credentials import CanvasCredentials

    base, state, calls = provider
    scene = "character_voice_design"
    snap = {
        **snapshot(
            base + "/api/v3/tts/voice_design",
            "audio",
            VOLC_VOICE_DESIGN_MODEL,
            protocol=VOLC_VOICE_DESIGN_INTERFACE,
        ),
        "model_auth_version": 1,
        "model_auth_scope": "generation",
        "model_auth_scene": scene,
        "model_auth_kind": "audio",
    }
    credentials = CanvasCredentials(
        apiKey="speech-fixture", headers=[{"name": "X-Api-Request-Id", "value": "stale"}]
    )
    audio_url = "https://media.example/preview.mp3?signature=short-lived"
    state["body"] = {
        "status": status,
        "speaker_id": "S_Fixture",
        **({"demo_audio": audio_url} if preview else {}),
    }
    req = {
        "source": {"scene": scene},
        "input": {
            "speaker_id": "S_Fixture",
            "voice_prompt": "沉稳自然",
            "preview_text": "清晨的风吹过窗前，今天又是新的开始。",
        },
    }
    with pytest.raises(GenerationError, match="unsupported_voice_design"):
        gateway.submit(
            snap, {"input": {"text": "普通配音"}, "parameters": {"voice": "S_Fixture"}}, credentials
        )
    assert not calls
    if status != 3 and not preview:
        with pytest.raises(GenerationError, match="voice_design_preview_pending") as error:
            gateway.submit(snap, req, credentials)
        assert error.value.accepted_unknown and not error.value.retryable
    else:
        result = gateway.submit(snap, req, credentials)
        if preview:
            assert result.status == "succeeded"
            assert result.voice["voice_id"] == "S_Fixture"
            assert result.outputs == [{"url": audio_url, "media_type": "audio"}]
            assert result.resolved_parameters == {"speaker_id": "S_Fixture"}
        else:
            assert result.status == "failed" and result.error == {"code": "voice_design_failed"}
    assert len(calls) == 1 and calls[0][:2] == ("POST", "/api/v3/tts/voice_design")
    headers, body = calls[0][2:]
    assert headers["X-Api-Key"] == "speech-fixture" and "Authorization" not in headers
    assert UUID(headers["X-Api-Request-Id"]).version == 4
    assert body == {
        "speaker_id": "S_Fixture",
        "text": req["input"]["preview_text"],
        "prompt": {"text_prompt": "沉稳自然"},
    }


def test_ark_image_reference_and_parallel_images(gateway, provider):
    base, state, calls = provider
    references = [
        "https://cdn.example/character.png",
        "https://cdn.example/scene.png",
        "https://cdn.example/prop.png",
    ]
    state["body"] = {"data": [{"b64_json": "aGVsbG8="}]}
    result = gateway.submit(
        snapshot(base + "/api/v3", "image", "doubao-seedream-4-5"),
        {
            "input": {"prompt": "scene", "reference_urls": references},
            "parameters": {"count": 2, "resolution": "2K"},
        },
        "test-secret",
        "ark_images.v1",
    )
    assert calls[0][1] == "/api/v3/images/generations"
    assert calls[0][3]["image"] == references
    assert len(calls) == 2
    assert all(call[3]["sequential_image_generation"] == "disabled" for call in calls)
    assert all("sequential_image_generation_options" not in call[3] for call in calls)
    assert all(call[3]["response_format"] == "b64_json" for call in calls)
    assert len(result.outputs) == 2
    assert all("base64" in output for output in result.outputs)


def test_ark_video_submit_and_poll_use_distinct_methods(gateway, provider):
    base, state, calls = provider
    snap = snapshot(base + "/api/v3", "video", "doubao-seedance")
    state["body"] = {"id": "task-1"}
    result = gateway.submit(
        snap,
        {
            "input": {
                "prompt": "pan",
                "first_frame_url": "https://cdn.example/first.png",
                "last_frame_url": "https://cdn.example/last.png",
            },
            "parameters": {"aspect": "16:9", "resolution": "1080p", "duration_ms": 6000},
        },
        "test-secret",
        "ark_video.v1",
    )
    assert result.status == "submitted" and result.provider_task_id == "task-1"
    assert calls[0][1] == "/api/v3/contents/generations/tasks"
    assert calls[0][3]["duration"] == 6 and calls[0][3]["ratio"] == "16:9"
    assert calls[0][3]["content"][2]["role"] == "last_frame"
    state["body"] = {
        "id": "task-1",
        "status": "succeeded",
        "content": {"video_url": "https://cdn.example/video.mp4"},
        "usage": {"total_tokens": 100},
    }
    result = gateway.poll(snap, "task-1", "test-secret", "ark_video.v1")
    assert calls[1][0:2] == ("GET", "/api/v3/contents/generations/tasks/task-1")
    assert result.outputs == [{"url": "https://cdn.example/video.mp4", "media_type": "video"}]


def test_dashscope_legacy_images_submit_then_poll(gateway, provider):
    base, state, calls = provider
    snap = snapshot(base, "image", "wan2.2-t2i-flash")
    state["body"] = {
        "output": {"task_id": "task-2", "task_status": "PENDING"},
        "request_id": "req-2",
    }
    result = gateway.submit(
        snap,
        {"input": {"prompt": "scene"}, "parameters": {"count": 2, "resolution": "1024x1024"}},
        "test-secret",
        "dashscope_images.v1",
    )
    assert result.status == "submitted"
    assert calls[0][1] == "/api/v1/services/aigc/text2image/image-synthesis"
    assert calls[0][2]["X-DashScope-Async"] == "enable"
    assert calls[0][3]["parameters"] == {"n": 2, "size": "1024*1024"}
    state["body"] = {
        "output": {
            "task_id": "task-2",
            "task_status": "SUCCEEDED",
            "results": [{"url": "https://cdn.example/a.png"}],
        }
    }
    assert (
        gateway.poll(snap, "task-2", "test-secret", "dashscope_images.v1").outputs[0]["media_type"]
        == "image"
    )
    assert calls[1][1] == "/api/v1/tasks/task-2"


def test_dashscope_modern_images_messages_contract(gateway, provider):
    base, state, calls = provider
    state["body"] = {
        "output": {"choices": [{"message": {"content": [{"image": "https://cdn.example/a.png"}]}}]}
    }
    result = gateway.submit(
        snapshot(base, "image", "wan2.6-t2i"),
        {"input": {"prompt": "scene"}, "parameters": {"count": 1}},
        "test-secret",
        "dashscope_images.v1",
    )
    assert calls[0][1] == "/api/v1/services/aigc/multimodal-generation/generation"
    assert calls[0][3]["input"] == {"messages": [{"role": "user", "content": [{"text": "scene"}]}]}
    assert calls[0][3]["parameters"]["n"] == 1
    assert result.status == "succeeded"


def test_dashscope_video_submit_poll(gateway, provider):
    base, state, calls = provider
    snap = snapshot(base, "video", "wan2.2-i2v-flash")
    state["body"] = {"output": {"task_id": "task-3", "task_status": "PENDING"}}
    gateway.submit(
        snap,
        {
            "input": {"prompt": "pan", "first_frame_url": "https://cdn.example/ref.png"},
            "parameters": {"resolution": "720p", "duration_ms": 5000},
        },
        "test-secret",
        "dashscope_video.v1",
    )
    assert calls[0][3]["input"]["img_url"] == "https://cdn.example/ref.png"
    assert calls[0][3]["parameters"] == {"resolution": "720P", "duration": 5}
    state["body"] = {
        "output": {
            "task_id": "task-3",
            "task_status": "SUCCEEDED",
            "video_url": "https://cdn.example/v.mp4",
        }
    }
    assert (
        gateway.poll(snap, "task-3", "test-secret", "dashscope_video.v1").outputs[0]["media_type"]
        == "video"
    )


@pytest.mark.parametrize(
    "state_update,code,unknown,mismatch",
    [
        ({"disconnect": True}, "transport_error", True, False),
        ({"status": 503}, "upstream_unavailable", True, False),
        ({"status": 404}, "provider_endpoint", False, False),
        ({"raw": b"not json"}, "invalid_response", True, False),
        ({"body": {"unexpected": "test-secret"}}, "invalid_response", True, False),
    ],
)
def test_submit_never_retries_or_echoes_errors(
    gateway, provider, state_update, code, unknown, mismatch
):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state.update(state_update)
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base),
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
            "openai_chat.v1",
        )
    assert error.value.code == code
    assert error.value.accepted_unknown is unknown
    assert error.value.protocol_mismatch is mismatch
    assert len(calls) == 1 and "test-secret" not in str(error.value)


def test_unsupported_parameter_rejected_before_post(gateway, provider):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", protocol="openai-image"),
            {"input": {"prompt": "hi"}, "parameters": {"invented": True}},
            "test-secret",
            "openai_images.v1",
        )
    assert error.value.code == "unsupported_parameters" and calls == []


def test_private_destinations_blocked_before_credential_sent(provider):
    from short_drama.ai import GenerationError, GenerationGateway

    base, _, calls = provider
    with pytest.raises(GenerationError) as error:
        GenerationGateway(SimpleNamespace()).submit(
            snapshot(base),
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
            "openai_chat.v1",
        )
    assert error.value.code == "unsafe_address" and calls == []


def test_download_has_no_authorization_and_retains_signed_query(gateway, provider):
    base, state, calls = provider
    state.update(raw=b"image", headers={"Content-Type": "image/png"})
    assert gateway.download_media(base + "/image?signature=abc", 10) == (b"image", "image/png")
    assert calls[0][1] == "/image?signature=abc"
    assert "Authorization" not in calls[0][2]


def test_download_rechecks_redirect_destination(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state.update(status=302, headers={"Location": "http://169.254.169.254/latest/meta-data"})
    with pytest.raises(GenerationError) as error:
        gateway.download_media(base + "/image", 10)
    assert error.value.code == "unsafe_address" and len(calls) == 1


def test_download_enforces_byte_limit(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, _ = provider
    state["raw"] = b"01234567890"
    with pytest.raises(GenerationError) as error:
        gateway.download_media(base + "/image", 10)
    assert error.value.code == "response_too_large"


def test_admission_validates_media_ids_without_resolving_or_mutating():
    from short_drama.ai import validate_request

    request = {
        "input": {"prompt": "scene", "reference_media_ids": ["123"]},
        "parameters": {"count": 2},
    }
    result = validate_request(
        snapshot("https://ark.cn-beijing.volces.com/api/v3", "image", "doubao-seedream-4-5-251128"),
        request,
    )
    assert result["adapter"] == "ark_images.v1"
    assert result["resolved_parameters"]["sequential_image_generation_options"] == {"max_images": 2}
    assert request["input"] == {"prompt": "scene", "reference_media_ids": ["123"]}


def test_capabilities_reject_unknown_video_and_do_not_claim_verified_model_support():
    from short_drama.ai import capabilities

    value = capabilities(snapshot("https://unknown.example/v1", "video"))
    assert value["known"] is False and value["parameters"] == []
    value = capabilities(snapshot("https://ark.cn-beijing.volces.com/api/v3", "video", "seedance"))
    assert value["known"] is True and value["last_frame"] is True


def test_unknown_dashscope_task_outcome_is_not_a_confirmed_failure(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, _ = provider
    state["body"] = {"output": {"task_id": "task-3", "task_status": "UNKNOWN"}}
    with pytest.raises(GenerationError) as error:
        gateway.poll(snapshot(base, "video"), "task-3", "test-secret", "dashscope_video.v1")
    assert error.value.accepted_unknown is True


def test_poll_with_missing_status_is_invalid_not_pending(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, _ = provider
    state["body"] = {"id": "task-3"}
    with pytest.raises(GenerationError) as error:
        gateway.poll(snapshot(base, "video"), "task-3", "test-secret", "ark_video.v1")
    assert error.value.code == "invalid_response"


def test_credential_echo_is_removed_from_text_and_usage(gateway, provider):
    base, state, _ = provider
    state["body"] = {
        "choices": [{"message": {"content": "test-secret"}, "finish_reason": "stop"}],
        "usage": {"metadata": "test-secret"},
    }
    result = gateway.submit(
        snapshot(base),
        {"input": {"messages": [{"role": "user", "content": "hi"}]}},
        "test-secret",
        "openai_chat.v1",
    )
    assert "test-secret" not in repr(result)


def test_json_url_with_credential_cannot_escape_to_manifest(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, _ = provider
    state["body"] = {"data": [{"url": "https://example.com/test-secret"}]}
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", protocol="openai-image"),
            {"input": {"prompt": "hi"}},
            "test-secret",
            "openai_images.v1",
        )
    assert error.value.accepted_unknown


def test_video_duration_never_silently_rounds_milliseconds(gateway, provider):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "video"),
            {"input": {"prompt": "hi"}, "parameters": {"duration_ms": 5500}},
            "test-secret",
            "ark_video.v1",
        )
    assert error.value.code == "unsupported_parameters" and not calls


def test_provider_task_id_cannot_rewrite_poll_path(gateway, provider):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError) as error:
        gateway.poll(snapshot(base, "video"), "../other", "test-secret", "ark_video.v1")
    assert error.value.code == "invalid_provider_task" and not calls


def test_gateway_validation_is_pure_and_uses_frozen_adapter(gateway, provider):
    base, _, calls = provider
    params = gateway.validate(
        snapshot(base),
        {
            "input": {"messages": [{"role": "user", "content": "hi"}]},
            "parameters": {"max_output_tokens": 42},
        },
        "openai_responses.v1",
    )
    assert params == {"stream": True, "max_output_tokens": 42}
    assert not calls


def test_generation_error_accepts_internal_message_without_reflecting_it():
    from short_drama.ai import GenerationError

    error = GenerationError("reference_missing", "secret-provider-body")
    assert error.code == "reference_missing"
    assert "secret-provider-body" not in str(error)


def test_verified_cache_matches_credential_and_resolver_fingerprint():
    from short_drama.ai import capability_fingerprint, select_adapter

    snap = snapshot("https://custom.example/v1", "text")
    snap["credential_identity"] = "cipher-hash"
    snap["capability_cache"] = {
        "adapter": "openai_responses.v1",
        "fingerprint": capability_fingerprint(snap, "cipher-hash"),
    }
    assert select_adapter(snap) == "openai_responses.v1"
    snap["credential_identity"] = "rotated-cipher-hash"
    assert select_adapter(snap) == "openai_chat.v1"
    snap["credential_identity"] = "cipher-hash"
    snap["model_key"] = "other-model"
    assert select_adapter(snap) == "openai_chat.v1"


@pytest.mark.parametrize(
    "model,inputs,params",
    [
        ("wan2.6-t2i", {"prompt": "hi", "reference_media_ids": ["1"]}, {}),
        ("wan2.6-image", {"prompt": "hi"}, {}),
        ("qwen-image", {"prompt": "hi", "reference_media_ids": ["1"]}, {}),
    ],
)
def test_dashscope_image_inputs_follow_model_contract(model, inputs, params):
    from short_drama.ai import GenerationError, validate_request

    with pytest.raises(GenerationError) as error:
        validate_request(
            snapshot("https://dashscope.aliyuncs.com", "image", model, protocol="qwen-image"),
            {"input": inputs, "parameters": params},
        )
    assert error.value.code == "unsupported_parameters"


def test_dashscope_image_edit_supports_documented_2k_tier():
    from short_drama.ai import validate_request

    value = validate_request(
        snapshot("https://dashscope.aliyuncs.com", "image", "wan2.6-image"),
        {
            "input": {"prompt": "hi", "reference_media_ids": ["1"]},
            "parameters": {"resolution": "2K", "count": 2},
        },
    )
    assert value["resolved_parameters"] == {"n": 2, "size": "2K", "enable_interleave": False}


def test_known_dashscope_i2v_resolution_is_rejected_before_submission():
    from short_drama.ai import GenerationError, validate_request

    with pytest.raises(GenerationError) as error:
        validate_request(
            snapshot("https://dashscope.aliyuncs.com", "video", "wan2.2-i2v-plus"),
            {
                "input": {"prompt": "hi", "first_frame_media_id": "1"},
                "parameters": {"resolution": "720p"},
            },
        )
    assert error.value.code == "unsupported_parameters"


def test_submit_read_timeout_is_unknown_without_second_post(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state["delay"] = 0.15
    snap = snapshot(base)
    snap["budget_seconds"] = 0.03
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snap,
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
            "openai_chat.v1",
        )
    assert error.value.code == "timeout" and error.value.accepted_unknown
    assert len(calls) == 1


def test_generation_redirect_does_not_forward_authorization(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, calls = provider
    state.update(status=302, headers={"Location": base + "/stolen"})
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base),
            {"input": {"messages": [{"role": "user", "content": "hi"}]}},
            "test-secret",
            "openai_chat.v1",
        )
    assert error.value.code == "provider_redirect" and len(calls) == 1


def test_output_manifest_cannot_exceed_application_limit(gateway, provider):
    from short_drama.ai import GenerationError

    base, state, _ = provider
    state["body"] = {"data": [{"url": "https://cdn.example/image.png"}] * 5}
    with pytest.raises(GenerationError) as error:
        gateway.submit(
            snapshot(base, "image", protocol="openai-image"),
            {"input": {"prompt": "hi"}},
            "test-secret",
            "openai_images.v1",
        )
    assert error.value.code == "invalid_response" and error.value.accepted_unknown


def test_https_pins_validated_ip_and_verifies_original_hostname(monkeypatch):
    import short_drama.ai.gateway.transport as transport
    from short_drama.ai import GenerationGateway

    connections = []
    resolutions = []
    data = json.dumps(
        {"choices": [{"message": {"content": "safe"}, "finish_reason": "stop"}]}
    ).encode()

    def resolve(host, port, **kwargs):
        resolutions.append((host, port))
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    class Response:
        status = 200
        headers = {}

        def __init__(self):
            self.data = data

        def read1(self, *_args, **_kwargs):
            value, self.data = self.data, b""
            return value

        def close(self):
            pass

        release_conn = close

    class Pool:
        def __init__(self, **kwargs):
            connections.append(kwargs)

        def request(self, method, path, **kwargs):
            assert method == "POST" and path == "/v1/chat/completions"
            assert kwargs["retries"] is False and kwargs["redirect"] is False
            assert kwargs["headers"]["Host"] == "provider.example"
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(transport.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(transport.urllib3, "HTTPSConnectionPool", Pool)
    result = GenerationGateway(SimpleNamespace()).submit(
        snapshot("https://provider.example/v1"),
        {"input": {"messages": [{"role": "user", "content": "hi"}]}},
        "test-secret",
    )
    assert result.text == "safe"
    assert resolutions == [("provider.example", 443)]
    assert connections[0]["host"] == "8.8.8.8"
    assert (
        connections[0]["server_hostname"] == connections[0]["assert_hostname"] == "provider.example"
    )
    assert connections[0]["cert_reqs"] == "CERT_REQUIRED"


@pytest.mark.parametrize("multipart,budget", [(True, 60), (True, 4), (False, 60)])
def test_upload_timeout_uses_remaining_budget_without_enabling_retries(
    monkeypatch, multipart, budget
):
    import short_drama.ai.gateway.transport as transport

    monkeypatch.setattr(transport.time, "monotonic", lambda: 100)
    monkeypatch.setattr(
        transport.socket, "getaddrinfo", lambda *_args, **_kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))]
    )
    calls = []

    class Pool:
        def __init__(self, **_kwargs):
            pass

        def request(self, method, path, **kwargs):
            calls.append((method, path))
            timeout = kwargs["timeout"]
            assert timeout.total == budget
            assert timeout.connect_timeout == (budget if multipart else 10)
            assert kwargs["retries"] is False
            assert kwargs["redirect"] is False
            return SimpleNamespace(
                status=401, headers={}, close=lambda: None, release_conn=lambda: None
            )

        def close(self):
            pass

    monkeypatch.setattr(transport.urllib3, "HTTPSConnectionPool", Pool)
    body = (
        transport.MultipartBody([("image[]", ("ref.png", b"image", "image/png"))])
        if multipart
        else {"prompt": "test"}
    )
    result = transport.SafeTransport(SimpleNamespace()).request(
        "POST",
        "https://provider.example/v1/images/edits",
        body=body,
        max_bytes=1024,
        deadline=100 + budget,
    )
    assert result[0] == 401 and len(calls) == 1


@pytest.mark.parametrize(
    "cause,code",
    [
        (TimeoutError("private details"), "upload_timeout"),
        (ConnectionResetError("private details"), "transport_error"),
    ],
)
def test_interrupted_upload_is_unknown_and_never_resent(monkeypatch, cause, code):
    import short_drama.ai.gateway.transport as transport
    from short_drama.ai import GenerationError
    from short_drama.service.generations.admission.task_policy import safe_error

    monkeypatch.setattr(
        transport.socket, "getaddrinfo", lambda *_args, **_kwargs: [(2, 1, 6, "", ("8.8.8.8", 443))]
    )
    calls = []

    class Pool:
        def __init__(self, **_kwargs):
            pass

        def request(self, *args, **kwargs):
            calls.append(args)
            raise transport.ProtocolError("Connection aborted", cause)

        def close(self):
            pass

    monkeypatch.setattr(transport.urllib3, "HTTPSConnectionPool", Pool)
    with pytest.raises(GenerationError) as caught:
        transport.SafeTransport(SimpleNamespace()).request(
            "POST",
            "https://provider.example/v1/images/edits",
            body=transport.MultipartBody([("image[]", ("ref.png", b"image", "image/png"))]),
            max_bytes=1024,
            deadline=time.monotonic() + 60,
        )
    assert caught.value.code == code and caught.value.accepted_unknown
    assert not caught.value.retryable and len(calls) == 1
    assert "private" not in str(caught.value)
    assert "未自动重发" in safe_error({"code": code})["message"]


@pytest.mark.parametrize("edit", [False, True])
def test_aipai_async_images_use_matching_task_endpoints(gateway, provider, edit):
    base, state, calls = provider
    snap = {
        **snapshot(base, "image", "gpt-image-2", protocol="aipai-image-async"),
        "submission_key": "repeatable-key",
    }
    png = reference_image()
    inputs = {"prompt": "A quiet room"}
    if edit:
        inputs.update(reference_media_ids=["11"], reference_urls=["https://reference.invalid/0"])
    state["body"] = {
        "task_id": "img_123",
        "status": "queued",
        "query_endpoint": "https://untrusted.invalid/query",
    }
    accepted = gateway.submit(
        snap,
        {"input": inputs, "parameters": {"count": 1, "aspect": "16:9", "resolution": "2K"}},
        "test-secret",
        reference_loader=(lambda *_: png) if edit else None,
    )
    path = "/v1/images/edits/tasks" if edit else "/v1/images/generations/tasks"
    assert accepted.status == "submitted" and accepted.provider_task_id == "img_123"
    assert calls[0][:2] == ("POST", path)
    assert calls[0][2]["Idempotency-Key"] == "repeatable-key"
    if edit:
        fields = calls[0][3]
        assert [(key, data) for key, name, _, data in fields if name] == [("image[]", png)]
        sent = {key: data.decode() for key, name, _, data in fields if not name}
    else:
        sent = calls[0][3]
    assert sent["size"] == "1536x864" and sent["quality"] == "2K"

    poll = {**snap, "image_task_is_edit": edit}
    state["body"] = {"task_id": "img_123", "status": "terminated"}
    assert gateway.poll(poll, "img_123", "test-secret", accepted.adapter).status == "submitted"
    state["body"] = {
        "task_id": "img_123",
        "status": "completed",
        "response": {"data": [{"url": "https://cdn.example/image.png"}]},
    }
    result = gateway.poll(poll, "img_123", "test-secret", accepted.adapter)
    assert result.status == "succeeded" and result.outputs[0]["url"].endswith("/image.png")
    assert [call[:2] for call in calls] == [
        ("POST", path),
        ("GET", path + "/img_123"),
        ("GET", path + "/img_123"),
    ]
    assert all(call[2]["Authorization"] == "Bearer test-secret" for call in calls)


def test_nano_banana_uses_ratio_resolution_and_inline_saved_references(gateway, provider):
    import base64

    base, state, calls = provider
    snap = snapshot(base, "image", "Nano Banana 2", protocol="nano-banana-image")
    settings = {"aspect": "16:9", "resolution": "4K"}
    state["body"] = {"data": [{"url": "https://cdn.example/image.png"}]}
    text = gateway.submit(
        snap, {"input": {"prompt": "Room"}, "parameters": settings}, "test-secret"
    )
    assert text.outputs[0]["url"].endswith("/image.png")
    assert calls[0][:2] == ("POST", "/v1/images/generations")
    assert calls[0][3] == {
        "model": "Nano Banana 2",
        "prompt": "Room",
        "n": 1,
        "response_format": "url",
        "aspect_ratio": "16:9",
        "output_resolution": "4K",
    }
    pics = [reference_image(), reference_image("JPEG", "blue")]
    encoded = base64.b64encode(pics[0]).decode()
    state["body"] = {"data": [{"b64_json": encoded}]}
    edited = gateway.submit(
        snap,
        {
            "input": {
                "prompt": "Edit",
                "reference_media_ids": ["11", "12"],
                "reference_urls": ["https://reference.invalid/0", "https://reference.invalid/1"],
            },
            "parameters": {**settings, "count": 2},
        },
        "test-secret",
        reference_loader=lambda index, *_: pics[index],
    )
    assert len(edited.outputs) == 2 and edited.outputs[0]["base64"] == encoded
    assert [call[:2] for call in calls[1:]] == [("POST", "/v1/images/edits")] * 2
    for _, _, headers, body in calls[1:]:
        assert headers["Content-Type"] == "application/json"
        assert body["n"] == 1
        assert body["image"] == [
            f"data:image/{kind};base64,{base64.b64encode(pic).decode()}"
            for kind, pic in zip(("png", "jpeg"), pics, strict=True)
        ]
    assert "image" not in edited.resolved_parameters


@pytest.mark.parametrize(
    "speed,suffix,expected",
    [("relax", "", "--relax"), ("fast", "", "--fast"), ("relax", " --fast", "--fast")],
)
def test_midjourney_uses_configured_speed_unless_prompt_specifies_it(speed, suffix, expected):
    from short_drama.ai.adapters.image.midjourney import MidjourneyImagesAdapter

    snap = snapshot(
        "https://provider.example", "image", "Midjourney-v8.2", protocol="midjourney-image"
    )
    snap["runtime_profile"]["default_options"] = {"speed": speed}
    _, _, body = MidjourneyImagesAdapter().build_submission(
        snap, {"input": {"prompt": f"Scene\nAsset context{suffix}"}}
    )
    flags = [flag for flag in body["prompt"].split() if flag in {"--fast", "--relax"}]
    assert flags == [expected]
    if not suffix:
        assert body["prompt"].endswith(expected)


def test_midjourney_http_rejection_retains_safe_status_without_resubmitting(gateway, provider):
    from short_drama.ai import GenerationError
    from short_drama.service.generations.admission.task_policy import safe_error

    base, state, calls = provider
    state.update(status=400, raw=b"private-provider-error")
    with pytest.raises(GenerationError) as caught:
        gateway.submit(
            snapshot(base, "image", "Midjourney-v8.2", protocol="midjourney-image"),
            {"input": {"prompt": "Scene --relax"}},
            "test-secret",
        )
    error = caught.value
    assert error.code == "provider_rejected" and error.http_status == 400
    assert not error.accepted_unknown and not error.retryable
    assert [call[:2] for call in calls] == [("POST", "/mj/submit/imagine")]
    public = safe_error({"code": error.code, "http_status": error.http_status})
    assert "HTTP 400" in public["message"] and "令牌分组" in public["message"]
    assert "private-provider-error" not in str(error)
    assert "private-provider-error" not in str(public)


def test_midjourney_uses_proxy_paths_and_waits_for_sorted_split_images(gateway, provider):
    import base64

    base, state, calls = provider
    pic = reference_image()
    snap = snapshot(base + "/v1", "image", "Midjourney-v8.2", protocol="midjourney-image")
    state["body"] = {"code": 21, "result": "mj_123"}
    accepted = gateway.submit(
        snap,
        {
            "input": {
                "prompt": "A drawing --aspect 3:2 --relax",
                "reference_media_ids": ["11"],
                "reference_urls": ["https://reference.invalid/0"],
            },
            "parameters": {"count": 4, "aspect": "16:9", "resolution": "2K"},
        },
        "test-secret",
        reference_loader=lambda *_: pic,
    )
    assert accepted.status == "submitted" and accepted.provider_task_id == "mj_123"
    assert accepted.resolved_parameters == {}
    assert calls[0][:2] == ("POST", "/mj/submit/imagine")
    assert calls[0][3] == {
        "model": "Midjourney-v8.2",
        "prompt": "A drawing --aspect 3:2 --relax --v 8.2 --hd",
        "base64Array": ["data:image/png;base64," + base64.b64encode(pic).decode()],
    }
    state["body"] = {
        "status": "SUCCESS",
        "splitStatus": "polling",
        "imageUrl": "https://cdn.example/grid.png",
    }
    waiting = gateway.poll(snap, "mj_123", "test-secret", accepted.adapter)
    assert waiting.status == "submitted" and not waiting.outputs
    state["body"].update(
        splitStatus="succeeded",
        images=[
            {"index": index, "url": f"https://cdn.example/{index}.png"} for index in (4, 2, 1, 3)
        ],
    )
    result = gateway.poll(snap, "mj_123", "test-secret", accepted.adapter)
    assert result.status == "succeeded"
    assert [item["url"] for item in result.outputs] == [
        f"https://cdn.example/{i}.png" for i in range(1, 5)
    ]
    assert [call[:2] for call in calls[1:]] == [("GET", "/mj/task/mj_123/fetch")] * 2


@pytest.mark.parametrize(
    "status,code", [("failed", "midjourney_split_failed"), ("expired", "midjourney_output_expired")]
)
def test_midjourney_distinguishes_split_failure_and_expiry(status, code):
    from short_drama.ai.adapters.results import parse_result

    result = parse_result(
        {"id": "mj_123", "status": "SUCCESS", "splitStatus": status, "splitError": "private"},
        "midjourney_images.v1",
        submitted=False,
        task_id="mj_123",
    )
    assert result.status == "failed" and result.error == {"code": code}


def test_midjourney_is_not_submitted_for_single_image_processing(gateway, provider):
    from short_drama.ai import GenerationError

    base, _, calls = provider
    with pytest.raises(GenerationError, match="unsupported_parameters"):
        gateway.submit(
            snapshot(base, "image", "Midjourney-v8.2", protocol="midjourney-image"),
            {"source": {"scene": "image_operation"}, "input": {"prompt": "Edit"}},
            "test-secret",
        )
    assert not calls
