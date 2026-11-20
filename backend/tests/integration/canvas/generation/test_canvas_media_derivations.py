"""Exercise derived media through canvas admission, the gateway, MySQL and MinIO."""

import hashlib
import json
import os
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.ai import GenerationGateway
from short_drama.domain import AIGenerationRecord
from short_drama.service.base import utcnow
from tests.integration.canvas.generation.test_canvas_generation_media_runtime import (
    playable_fixture,
)
from tests.integration.canvas.generation.test_canvas_generation_runtime import (
    TASKS,
    admit,
    bind,
    seed,
)
from tests.integration.canvas.resources.test_canvas_resources import png, upload
from tests.integration.canvas.resources.test_canvas_resources import resource_app as resource_app
from tests.integration.canvas.video.test_canvas_video_protocols import execute
from tests.integration.standard.identity.test_identity_collaboration import (
    identity_app as identity_app,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RUN_CANVAS_RESOURCE_MINIO") != "1", reason="Isolated MinIO required"
    ),
]
KEY = "synthetic-derivation-credential"
RESULTS = "https://media.example.com"


class ControlledDerivationGateway(GenerationGateway):
    def __init__(self, settings, outputs):
        super().__init__(settings)
        self.outputs = outputs
        self.calls = []
        self.created = []

    def _json_request(self, method, url, snapshot, headers, payload, **_):
        self.calls.append((method, url, headers["Authorization"], deepcopy(payload)))
        if method == "POST":
            identity = f"provider-{len(self.created)}"
            self.created.append(identity)
            if "/topaz/" in url:
                return {"request_id": identity, "status_url": "https://ignored.example.com/status"}
            return {"id": identity, "status": "queued"}
        if url.endswith("/status"):
            return {"status": "COMPLETED"}
        if "/topaz/" in url:
            return {kind: {"url": f"{RESULTS}/{kind}"} for kind in self.outputs}
        return {
            "id": url.rsplit("/", 1)[1],
            "status": "succeeded",
            "content": {"video_url": f"{RESULTS}/video", "last_frame_url": f"{RESULTS}/image"},
        }

    def download_media_stream(self, url, limit, *, on_headers, on_chunk, on_target, **_):
        kind = url.rsplit("/", 1)[1]
        data = self.outputs[kind]
        assert len(data) <= limit
        on_target(hashlib.sha256(url.encode()).hexdigest())
        on_headers(
            200,
            {
                "Content-Length": str(len(data)),
                "Content-Type": "video/mp4" if kind == "video" else "image/png",
            },
        )
        on_chunk(data)


def commit(client, path, change):
    state = client.get(path + "/my-document").json()
    doc = state["source_document"]
    change(doc)
    saved = client.post(
        path + "/commits",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "expected_row_version": state["row_version"],
            "source_document": doc,
        },
    )
    assert saved.status_code == 200, saved.text


def derived(client, path, base, operation, config, **metadata):
    request = deepcopy(base)
    target = uuid4().hex
    request.update(operation=operation)
    request["input"].update(config=config, capabilityOptions={})
    request["input"]["metadata"].update(nodeId=target, clientOperationId=uuid4().hex, **metadata)

    def add_output(doc):
        source = doc["nodes"][0]
        doc["nodes"].append(
            {**source, "id": target, "metadata": {}, "position": {"x": 850, "y": 0}}
        )
        doc["connections"].append(
            {"id": uuid4().hex, "fromNodeId": source["id"], "toNodeId": target}
        )

    commit(client, path, add_output)
    return request


@pytest.mark.parametrize("kind", ["image", "video"])
def test_fal_topaz_canvas_task_recovers_and_does_not_submit_twice(resource_app, tmp_path, kind):
    app, factory, settings = resource_app
    settings = settings.model_copy(
        update={
            "minio_public_endpoint": "objects.example.com",
            "minio_provider_presign_expiry": 3600,
        }
    )
    app.state.settings = app.state.storage.settings = settings
    data = playable_fixture(tmp_path, "video") if kind == "video" else png()
    gateway = ControlledDerivationGateway(settings, {kind: data})
    runtime = SimpleNamespace(app=(app, factory, settings), gateway=gateway)
    mode = "generative" if kind == "video" else "precision"
    model = f"topaz/upscale/{kind}/{mode}"
    client, _, _, path, base = seed(
        runtime.app,
        f"fal_{kind}",
        kind=kind,
        model_options={
            "base_url": "https://queue.fal.run",
            "model_key": model,
            "apikey": KEY,
            "runtime_profile": {
                "version": 1,
                "api_format": "openai",
                "protocol": f"fal-topaz-{kind}",
            },
        },
    )
    uploaded = upload(
        client,
        data,
        source=base["projectId"],
        kind=kind,
        **({"name": "input.mp4", "mime": "video/mp4"} if kind == "video" else {}),
    )
    assert uploaded.status_code == 200, uploaded.text
    resource = uploaded.json()["resource"]
    commit(
        client,
        path,
        lambda doc: doc["nodes"][0]["metadata"].update(storageKey="resource:" + resource["id"]),
    )
    request = derived(client, path, base, "upscale", {"scale": 2})
    task = admit(client, request)
    assert execute(runtime, task, steps=1)[1] == ["submit"]
    assert client.get(f"{TASKS}/{task['id']}").json()["providerRequestId"] == "provider-0"
    replay = client.post(TASKS, json=request)
    assert replay.status_code == 200 and replay.json()["id"] == task["id"]
    assert execute(runtime, task, steps=1)[1] == ["poll"]
    with factory.begin() as session:
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(task["id"]))
        )
        budget = record.config_snapshot["archive_budget_seconds"]
        record.response_data = {
            **record.response_data,
            "archive_started_at": (utcnow() - timedelta(seconds=budget + 1)).isoformat(),
        }
    assert execute(runtime, task)[1] == ["save"]
    detail_url = f"{TASKS}/{task['id']}"
    failed = client.get(detail_url).json()
    assert failed["status"] == "failed" and failed["canResume"]
    resumed = client.post(f"{detail_url}/resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["id"] == task["id"]
    assert execute(runtime, task)[1] == ["save"]
    completed = client.get(f"{TASKS}/{task['id']}").json()
    assert completed["status"] == "succeeded", completed
    output = json.loads(completed["resultJson"])[kind + "s"][0]
    assert client.get(output["url"]).content == data
    bind(client, request, completed)
    nodes = client.get(path + "/my-document").json()["source_document"]["nodes"]
    assert nodes[0]["metadata"]["storageKey"] == "resource:" + resource["id"]
    assert nodes[-1]["metadata"]["storageKey"] == output["storageKey"]
    assert gateway.created == ["provider-0"]
    assert [call[1] for call in gateway.calls] == [
        f"https://queue.fal.run/{model}",
        "https://queue.fal.run/topaz/upscale/requests/provider-0/status",
        "https://queue.fal.run/topaz/upscale/requests/provider-0",
    ]
    assert all(call[2] == "Key " + KEY for call in gateway.calls)
    body = gateway.calls[0][3]
    assert body["model"] == ("Standard V2" if kind == "image" else "Starlight Fast 2")
    assert body["upscale_factor"] == 2 and body[f"{kind}_url"].startswith(
        "https://objects.example.com/"
    )
    assert (body.get("output_format"), body.get("H264_output")) == (
        ("png", None) if kind == "image" else (None, True)
    )
    assert "X-Amz-Signature" not in completed["inputJson"]
    assert KEY not in json.dumps(completed)


def test_ark_draft_final_keeps_original_task_and_native_frame(resource_app, tmp_path):
    app, _, settings = resource_app
    video, frame = playable_fixture(tmp_path, "video"), png("blue")
    gateway = ControlledDerivationGateway(settings, {"video": video, "image": frame})
    runtime = SimpleNamespace(app=resource_app, gateway=gateway)
    client, _, _, path, request = seed(
        resource_app,
        "ark_draft",
        kind="video",
        model_options={
            "model_key": "doubao-seedance-2-5",
        },
    )
    request["input"]["config"].update(videoDraft="true", videoReturnLastFrame="true")
    request["input"]["capabilityOptions"] = {"vquality": "1080p"}
    draft = admit(client, request)
    assert execute(runtime, draft)[1] == ["submit", "poll", "save"]
    done = client.get(f"{TASKS}/{draft['id']}").json()
    assert json.loads(done["inputJson"])["config"]["vquality"] == "480p"
    assert gateway.calls[0][3]["resolution"] == "480p" and gateway.calls[0][3]["draft"] is True
    result = json.loads(done["resultJson"])
    assert result["videoDraft"]["resolutions"] == ["1080p", "4k"]
    assert result["nativeLastFrameOutputIndex"] == 1
    assert [(slot["outputIndex"], slot["mediaType"]) for slot in done["outputs"]] == [
        (0, "video"),
        (1, "image"),
    ]
    assert client.get(result["videos"][0]["url"]).content == video
    assert client.get(result["images"][0]["url"]).content == frame
    bind(client, request, done)
    final_request = derived(
        client,
        path,
        request,
        "draft_to_final",
        {"vquality": "4k", "videoReturnLastFrame": "true"},
        videoDraftSourceTaskId=draft["id"],
    )
    rejected = deepcopy(final_request)
    rejected["input"]["config"]["vquality"] = "720p"
    response = client.post(TASKS, json=rejected)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "generation_unsupported_parameters"
    final = admit(client, final_request)
    assert execute(runtime, final)[1] == ["submit", "poll", "save"]
    finals = [call[3] for call in gateway.calls if call[0] == "POST"]
    assert len(finals) == 2 and finals[1] == {
        "model": "doubao-seedance-2-5",
        "resolution": "4k",
        "return_last_frame": True,
        "content": [{"type": "draft_task", "draft_task": {"id": "provider-0"}}],
    }
    final_detail = client.get(f"{TASKS}/{final['id']}").json()
    bind(client, final_request, final_detail)
    nodes = client.get(path + "/my-document").json()["source_document"]["nodes"]
    assert [node["metadata"]["taskId"] for node in nodes] == [draft["id"], final["id"]]
    assert nodes[0]["metadata"]["videoDraftInfo"] == result["videoDraft"]
    assert "videoDraftInfo" not in nodes[1]["metadata"]
