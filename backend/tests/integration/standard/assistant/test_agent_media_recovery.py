"""Real runtime/MySQL media recovery; supplier and object storage are local doubles."""

import base64
import hashlib
import io
import json
import random
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from short_drama.agent.context.media import inspect_attachment
from short_drama.agent.resources.contracts import assert_reference_payload
from short_drama.agent.resources.resolver import ResourceResolver
from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.core.config import Settings
from short_drama.core.time import utcnow
from short_drama.domain import AIModelConfig, MediaFile
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.assistant.execution.models import AgentRun, AgentTurn
from short_drama.domain.assistant.tasks.task import AgentTaskInput
from short_drama.service.ai_config.management.assistant_models import AgentModelService
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.processing.render_tools import executable
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace as harness_workspace,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_actor,
    task_service,
)
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result
from tests.unit.standard.agent.test_harness_resources import ObjectStore

pytestmark = pytest.mark.integration


class MediaStore(ObjectStore):
    def presigned_get(self, bucket, object_name, expiry):
        return f"https://storage.test/{bucket}/{object_name}"

    def freeze_agent_resource(self, data, *, invocation_id, content_type):
        location = StorageService(None, Settings()).agent_resource_location(
            data,
            invocation_id=invocation_id,
            content_type=content_type,
        )
        uri = f"minio://{location.bucket}/{location.object_name}"
        self.objects[uri] = data
        return SimpleNamespace(storage_locator=uri)


def media_task(workspace, assets):
    factory, settings, model_id = workspace
    store, identifiers = MediaStore(), []
    storage_settings = Settings()
    with factory() as session:
        session.info["actor"] = task_actor()
        version = session.get(AIModelConfig, model_id).row_version
        session.rollback()
        AgentModelService(session, settings).patch_inputs(
            model_id,
            {"row_version": str(version), "image": True, "audio": False},
        )
        service = task_service(session, settings)
        service._storage = StorageService(store, storage_settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        for name, kind, mime, data, metadata in assets:
            media_id, attachment_id = next_id(), next_id()
            uri = f"minio://{getattr(storage_settings, f'minio_{kind}_bucket')}/{media_id}/{name}"
            store.objects[uri] = data
            checksum = hashlib.sha256(data).hexdigest()
            session.add(
                MediaFile(
                    id=media_id,
                    scope_user_id=1,
                    project_id=None,
                    format_code=mime,
                    storage_locator=uri,
                    original_name=name,
                    byte_size=len(data),
                    checksum_sha256=checksum,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.flush()
            session.add(
                AgentAttachment(
                    id=attachment_id,
                    owner_user_id=1,
                    conversation_id=conversation.id,
                    kind=kind,
                    name=name,
                    mime_type=mime,
                    media_id=media_id,
                    checksum_sha256=checksum,
                    byte_size=len(data),
                    input_metadata=metadata,
                    created_at=utcnow(),
                )
            )
            identifiers.append(str(attachment_id))
        session.commit()
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "读取这些附件并核对实际媒体",
                "model_config_id": model_id,
                "attachment_ids": identifiers,
            },
            uuid4().hex,
        )
    return accepted, store, identifiers


def run_media(workspace, accepted, store, replies):
    factory, settings, _ = workspace
    transport = RuntimeTransport(
        [
            calls(("enable", "runtime__enable_tools", {"names": ["runtime__read_resource"]})),
            *replies,
        ],
        title_reply={"text": "Media recovery"},
    )
    AgentRuntime(
        factory,
        settings,
        transport=transport,
        resolver_factory=lambda: ResourceResolver(store, Settings()),
    ).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        turns = session.scalars(select(AgentTurn).where(AgentTurn.run_id == run.id)).all()
        for turn in turns:
            assert_reference_payload(turn.request_messages)
    return transport


def media_blocks(body):
    return [
        part
        for message in body["messages"]
        if isinstance(message.get("content"), list)
        for part in message["content"]
        if part.get("type") == "image_url"
    ]


def test_parallel_images_overflow_becomes_tool_feedback_and_recovers_by_batch(harness_workspace):
    image = Image.frombytes("RGB", (2100, 2100), random.Random(19).randbytes(2100 * 2100 * 3))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    data = buffer.getvalue()
    accepted, store, identifiers = media_task(
        harness_workspace,
        [
            (f"image-{index}.png", "image", "image/png", data, {"width": 2100, "height": 2100})
            for index in range(2)
        ],
    )

    def correct_batch(body):
        assert len(media_blocks(body)) == 1
        failed = [
            tool_result(body, str(index))
            for index in range(2)
            if tool_result(body, str(index)).get("error")
        ]
        assert len(failed) == 1 and failed[0]["pixels_delivered"] is False
        assert failed[0]["error"]["code"] == "agent_resource_too_large"
        return calls(
            (
                "retry",
                "runtime__read_resource",
                {
                    "ref_id": identifiers[1],
                    "purpose": "read the remaining image",
                    "detail": "original",
                },
            )
        )

    def finish(body):
        assert len(media_blocks(body)) == 1
        assert not tool_result(body, "retry").get("error")
        return {"text": "两张图片已分批核对"}

    run_media(
        harness_workspace,
        accepted,
        store,
        [
            calls(
                *[
                    (
                        str(index),
                        "runtime__read_resource",
                        {
                            "ref_id": identifier,
                            "purpose": "compare",
                            "detail": "original",
                        },
                    )
                    for index, identifier in enumerate(identifiers)
                ]
            ),
            correct_batch,
            finish,
        ],
    )


def test_silent_video_retains_audio_metadata_and_reaches_an_image_only_model(
    harness_workspace, tmp_path
):
    settings = Settings()
    target = tmp_path / "silent.mp4"
    subprocess.run(
        [
            executable(settings.render_ffmpeg_path),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x40:r=2",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(target),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    data = target.read_bytes()
    kind, mime, _text, metadata = inspect_attachment(data, target.name, settings)
    assert metadata["has_audio"] is False
    accepted, store, identifiers = media_task(
        harness_workspace,
        [
            (target.name, kind, mime, data, metadata),
        ],
    )

    def finish(body):
        assert media_blocks(body)
        assert not tool_result(body, "video").get("error")
        assert "input_audio" not in json.dumps(body)
        return {"text": "已查看无声视频画面"}

    run_media(
        harness_workspace,
        accepted,
        store,
        [
            calls(
                (
                    "video",
                    "runtime__read_resource",
                    {"ref_id": identifiers[0], "purpose": "inspect"},
                )
            ),
            finish,
        ],
    )
    with harness_workspace[0]() as session:
        payload = session.scalar(
            select(AgentTaskInput.payload).where(
                AgentTaskInput.task_id == accepted.task.id,
            )
        )
        assert payload["attachments"][0]["metadata"]["has_audio"] is False


def test_transparent_attachment_reaches_the_provider_with_its_alpha(harness_workspace):
    buffer = io.BytesIO()
    Image.new("RGBA", (64, 40), (0, 0, 0, 0)).save(buffer, "PNG")
    accepted, store, identifiers = media_task(
        harness_workspace,
        [
            ("alpha.png", "image", "image/png", buffer.getvalue(), {"width": 64, "height": 40}),
        ],
    )

    def finish(body):
        url = media_blocks(body)[0]["image_url"]["url"]
        assert url.startswith("data:image/png;base64,")
        with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as image:
            assert image.convert("RGBA").getpixel((20, 20))[3] == 0
        return {"text": "已核对透明素材"}

    run_media(
        harness_workspace,
        accepted,
        store,
        [
            calls(
                (
                    "alpha",
                    "runtime__read_resource",
                    {"ref_id": identifiers[0], "purpose": "inspect"},
                )
            ),
            finish,
        ],
    )
