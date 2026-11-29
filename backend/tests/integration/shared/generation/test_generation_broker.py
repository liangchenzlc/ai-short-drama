"""Opt-in real RabbitMQ/Celery/MySQL/MinIO pipeline, with a local model fixture.

Only queues with this test's UUID namespace and objects it created are removed.
No paid provider requests and no business-schema writes.
"""

import base64
import json
import os
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from uuid import uuid4

import pytest
from celery.contrib.testing.worker import start_worker
from kombu import Queue
from PIL import Image
from sqlalchemy import select

from short_drama.ai import GenerationGateway
from short_drama.core.config import Settings
from short_drama.domain import (
    AIGenerationRecord,
    AIModelConfig,
    AIProviderConnection,
    AsyncTask,
    MediaAsset,
    MediaFile,
)
from short_drama.service.base import utcnow
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.execution.execution import GenerationExecutionService
from short_drama.storage.minio import MinioStorage
from short_drama.storage.models import ObjectLocation
from short_drama.tasks.celery_app import make_celery, topology
from short_drama.tasks.runtime.publisher import Publisher
from short_drama.utils.snowflake import next_id
from tests.support.integration.identity import session_factory


@pytest.mark.skipif(os.getenv("RUN_GENERATION_BROKER_TESTS") != "1", reason="Broker test opt-in")
def test_unroutable_publication_and_expired_claim_retry_the_same_version(mysql_engine, db_session):
    from short_drama.tasks.runtime.recovery import recover
    from tests.integration.shared.generation.test_generation_execution import seeded

    settings = Settings(generation_queue_namespace="publication_test_" + uuid4().hex)
    factory = session_factory(mysql_engine)
    task_id, _record_id = seeded(factory)
    publisher = Publisher(factory, settings)
    sender = publisher.send
    route = sender.routing_key
    sender.routing_key = lambda _: "unbound_" + uuid4().hex
    try:
        assert publisher.tick()
        with factory.begin() as session:
            task = session.get(AsyncTask, task_id)
            assert (task.message_status, task.message_version, task.publish_count) == (
                "pending",
                1,
                1,
            )
            assert task.lock_token is None and task.locked_until is None
            task.next_run_at = utcnow() - timedelta(seconds=1)
        abandoned = publisher.store.claim_publish()
        assert abandoned["task_id"] == task_id and abandoned["version"] == 1
        with factory.begin() as session:
            session.get(AsyncTask, task_id).locked_until = utcnow() - timedelta(seconds=1)
        assert recover(factory, settings) == 1
        assert not publisher.store.publish_result(**abandoned, success=True)
        with factory.begin() as session:
            session.get(AsyncTask, task_id).next_run_at = utcnow() - timedelta(seconds=1)
        sender.routing_key = route
        assert publisher.tick() and not publisher.tick()
        with sender.app.connection_for_read() as broker:
            message = sender.queue({"kind": "text"})(broker).get(no_ack=False)
            assert message is not None
            assert message.payload[0] == [str(task_id), "1"]
            assert message.headers["task"] == "short_drama.execute_generation"
            assert message.delivery_info["routing_key"] == "text"
            message.ack()
        with factory() as session:
            task = session.get(AsyncTask, task_id)
            assert (task.message_status, task.message_version, task.publish_count) == (
                "published",
                1,
                3,
            )
            assert task.lock_token is None and task.locked_until is None
    finally:
        with sender.app.connection_for_write() as broker:
            queue = sender.queue({"kind": "text"})
            queue(broker).delete(if_unused=False, if_empty=False)
            Queue(queue.name + ".dead")(broker).delete(if_unused=False, if_empty=False)
            sender.exchange(broker).delete(if_unused=False)
            sender.dead_exchange(broker).delete(if_unused=False)
        sender.app.close()


pytestmark = pytest.mark.integration


@pytest.mark.skipif(os.getenv("RUN_GENERATION_BROKER_TESTS") != "1", reason="Broker test opt-in")
def test_saved_episode_rewrite_crosses_real_text_worker_and_http(
    mysql_engine, db_session, monkeypatch
):
    import short_drama.tasks.generations.worker as worker
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.projects.management.project import ProjectService
    from tests.support.workbench_fixtures import new_episode

    posts = []
    original, replacement = "😀开头\n重复句\n重复句\n结尾", "新的对白"

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            posts.append(body)
            result = {"choices": [{"message": {"content": replacement}, "finish_reason": "stop"}]}
            data = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = Settings().model_copy(
        update={
            "generation_queue_namespace": "writing_test_" + uuid4().hex,
            "model_discovery_allowed_hosts": ["127.0.0.1"],
        }
    )
    factory = session_factory(mysql_engine)
    executor = GenerationExecutionService(factory, settings, GenerationGateway(settings), None)
    monkeypatch.setattr(worker, "execution_service", lambda: executor)
    app = make_celery(settings)
    exchange, dead_exchange, queues = topology(settings)
    publisher = Publisher(factory, settings)
    with factory.begin() as session:
        model = AIModelConfig(
            id=next_id(),
            service_type="text",
            name="Writing HTTP fixture",
            model_key="fixture",
            connection=AIProviderConnection(
                id=next_id(),
                owner_user_id=1,
                preset_key="fixture",
                display_name="Fixture",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
            ),
        )
        session.add(model)
        model_id = model.id
    project = ProjectService(db_session).create_project({"name": "Writing worker test"})
    writing = EpisodeService(db_session)
    episode = new_episode(db_session, project, script=original)

    def run(source, **extra):
        state = writing.get(project.id, project.active_workspace_id, episode.id)
        source.update(
            project_id=str(project.id),
            workspace_id=str(project.active_workspace_id),
            episode_id=str(episode.id),
            row_version=str(state.row_version),
        )
        with factory() as session:
            receipt, _ = AIGenerationService(session, settings).create(
                "text",
                {
                    "config_id": str(model_id),
                    "source": source,
                    **extra,
                },
                str(uuid4()),
            )
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            publisher.tick()
            with factory() as session:
                task = session.get(AsyncTask, int(receipt["generation_id"]))
                if task.status in {"succeeded", "failed", "cancelled"}:
                    assert task.status == "succeeded", task.error
                    return writing.get(project.id, project.active_workspace_id, episode.id)
            time.sleep(0.1)
        pytest.fail("Text worker did not complete the writing business save")

    try:
        with start_worker(
            app,
            perform_ping_check=False,
            pool="threads",
            concurrency=2,
            queues=[queues["text"].name],
            loglevel="CRITICAL",
            shutdown_timeout=20,
        ):
            start = original.rindex("重复句")
            state = run(
                {
                    "scene": "script_rewrite",
                    "start": start,
                    "end": start + 3,
                    "selected_text": "重复句",
                },
                instructions="只改这一句",
            )
            assert state.script == original[:start] + replacement + original[start + 3 :]
            assert state.id == episode.id and state.row_version == 2
            assert len(posts) == 1
            assert "重复句" in posts[0]["messages"][1]["content"]
    finally:
        try:
            with app.connection_for_write() as connection:
                channel = connection.channel()
                for queue in queues.values():
                    queue(channel).delete(if_unused=False, if_empty=False)
                    Queue(queue.name + ".dead", channel=channel).delete(
                        if_unused=False, if_empty=False
                    )
                exchange(channel).delete(if_unused=False)
                dead_exchange(channel).delete(if_unused=False)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


@pytest.mark.skipif(os.getenv("RUN_GENERATION_BROKER_TESTS") != "1", reason="Broker test opt-in")
def test_four_generation_actions_cross_real_broker_and_archive(
    mysql_engine, db_session, monkeypatch
):
    import short_drama.tasks.generations.worker as worker

    image_bytes = BytesIO()
    Image.new("RGB", (8, 6), "orange").save(image_bytes, "PNG")
    # Container header is a protocol fixture, not a claim of playable vendor video.
    video_bytes = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isomiso2"
    import wave

    audio_bytes = BytesIO()
    with wave.open(audio_bytes, "wb") as recording:
        recording.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        recording.writeframes(b"\0\0" * 4800)
    posts = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            posts.append((self.path, body))
            if self.path.endswith("/audio/speech"):
                self.respond(audio_bytes.getvalue(), "audio/wav")
                return
            if self.path.endswith("/chat/completions"):
                result = {
                    "choices": [
                        {"message": {"content": "消息队列联调文本"}, "finish_reason": "stop"}
                    ]
                }
            elif self.path.endswith("/images/generations"):
                result = {"data": [{"b64_json": base64.b64encode(image_bytes.getvalue()).decode()}]}
            else:
                result = {"id": "fixture-video"}
            self.respond(json.dumps(result).encode(), "application/json")

        def do_GET(self):
            if self.path.endswith("/fixture.mp4"):
                self.respond(video_bytes, "video/mp4")
            else:
                result = {
                    "id": "fixture-video",
                    "status": "succeeded",
                    "content": {
                        "video_url": f"http://127.0.0.1:{self.server.server_port}/fixture.mp4",
                    },
                }
                self.respond(json.dumps(result).encode(), "application/json")

        def respond(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    namespace = "generation_test_" + uuid4().hex
    settings = Settings(encryption_key=base64.b64encode(os.urandom(32)).decode()).model_copy(
        update={
            "generation_queue_namespace": namespace,
            "model_discovery_allowed_hosts": ["127.0.0.1"],
            "generation_poll_seconds": 3,
            "minio_audio_bucket": "audio-test-" + uuid4().hex,
        }
    )
    factory = session_factory(mysql_engine)
    storage = MinioStorage(settings)
    executor = GenerationExecutionService(factory, settings, GenerationGateway(settings), storage)
    monkeypatch.setattr(worker, "execution_service", lambda: executor)
    app = make_celery(settings)
    exchange, dead_exchange, queues = topology(settings)
    publisher = Publisher(factory, settings)
    ids = []
    audio_bucket_created = False
    try:
        storage.check_buckets()
        storage.client.make_bucket(settings.minio_audio_bucket)
        audio_bucket_created = True
        with factory.begin() as session:
            for kind, protocol in (
                ("text", "chat-completion"),
                ("image", "openai-image"),
                ("video", "volcengine-ark-video"),
                ("audio", "openai-audio"),
            ):
                path = "/api/v3/contents/generations/tasks" if kind == "video" else "/v1"
                config = AIModelConfig(
                    id=next_id(),
                    service_type=kind,
                    name="pipeline fixture",
                    model_key="fixture",
                    connection=AIProviderConnection(
                        id=next_id(),
                        owner_user_id=1,
                        preset_key="fixture",
                        display_name="Fixture",
                        base_url=f"http://127.0.0.1:{server.server_port}{path}",
                    ),
                    runtime_profile={"protocol": protocol},
                )
                session.add(config)
                ids.append((kind, config.id))
        tasks = []
        for kind, config_id in ids:
            payload = {
                "config_id": str(config_id),
                "input": {
                    "messages": [{"role": "user", "content": "test"}],
                }
                if kind == "text"
                else {"prompt": "fixture media"},
                "parameters": {},
            }
            if kind == "audio":
                payload.update(input={"text": "语音链路测试"}, parameters={"voice": "fixture"})
            with factory() as session:
                created, _ = AIGenerationService(session, settings).create(
                    kind, payload, str(uuid4())
                )
                tasks.append(int(created["generation_id"]))
        with start_worker(
            app,
            perform_ping_check=False,
            pool="threads",
            concurrency=2,
            queues=[q.name for q in queues.values()],
            loglevel="CRITICAL",
            shutdown_timeout=20,
        ):
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                publisher.tick()
                with factory() as session:
                    states = list(
                        session.scalars(select(AsyncTask.status).where(AsyncTask.id.in_(tasks)))
                    )
                if len(states) == 4 and all(status == "succeeded" for status in states):
                    break
                time.sleep(0.15)
            assert states == ["succeeded"] * 4, states
            with factory() as session:
                records = list(
                    session.scalars(
                        select(AIGenerationRecord).where(AIGenerationRecord.task_id.in_(tasks))
                    )
                )
                assert len(records) == 4
                assert any(record.text_content == "消息队列联调文本" for record in records)
                assets = list(session.scalars(select(MediaAsset)))
                assert sorted(asset.media_type for asset in assets) == ["audio", "image", "video"]
                image_media = session.get(
                    MediaFile, next(a.media_id for a in assets if a.media_type == "image")
                )
                assert (image_media.width, image_media.height) == (8, 6)
                audio_media = session.get(
                    MediaFile, next(a.media_id for a in assets if a.media_type == "audio")
                )
                assert audio_media.duration_ms == 100
            assert len(posts) == 4, "A completed action was submitted more than once"
    finally:
        # Prefix comes solely from a generated namespace; never touch application queues.
        try:
            with app.connection_for_write() as connection:
                channel = connection.channel()
                for queue in queues.values():
                    queue(channel).delete(if_unused=False, if_empty=False)
                    Queue(queue.name + ".dead", channel=channel).delete(
                        if_unused=False, if_empty=False
                    )
                exchange(channel).delete(if_unused=False)
                dead_exchange(channel).delete(if_unused=False)
        finally:
            with factory() as session:
                for media in session.scalars(select(MediaFile)):
                    location = ObjectLocation.parse(
                        media.storage_locator,
                        {
                            settings.minio_image_bucket,
                            settings.minio_video_bucket,
                            settings.minio_audio_bucket,
                        },
                    )
                    assert location.object_name.startswith("generations/")
                    storage.remove(location.bucket, location.object_name)
            if audio_bucket_created:
                storage.client.remove_bucket(settings.minio_audio_bucket)
            storage.close()
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=3)
