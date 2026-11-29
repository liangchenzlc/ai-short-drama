"""Business generation over MySQL, optionally real isolated RabbitMQ/MinIO.

The provider is always controlled: this suite cannot call a paid model.
"""

import base64
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from short_drama.ai import GenerationResult
from short_drama.core.config import Settings
from short_drama.core.exceptions import WorkflowError
from short_drama.domain import (
    AsyncTask,
    MediaAsset,
    ScriptShotRecord,
    ShotImage,
    ShotScript,
)
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.generations.admission.business import GenerationBusinessService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.execution.execution import GenerationExecutionService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.projects.management.project import ProjectService
from tests.support.integration.identity import actor as fixture_actor
from tests.support.integration.identity import session_factory
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import new_episode, saved_image_request

pytestmark = pytest.mark.integration


class ControlledProvider:
    def __init__(self):
        self.calls = []

    def validate(self, *_):
        return {}

    def submit(self, snapshot, request, *_args, **_kwargs):
        scene = request["source"]["scene"]
        self.calls.append(scene)
        if scene == "shot_image":
            output = BytesIO()
            Image.new("RGB", (4, 4), "blue").save(output, "PNG")
            return GenerationResult(
                status="succeeded",
                adapter="openai_images.v1",
                outputs=[{"base64": base64.b64encode(output.getvalue()).decode()}],
            )
        text = (
            "EXT. GARDEN - DAY\nA character enters."
            if scene == "script_rewrite"
            else (
                '{"shots":[{"title":"Garden entrance","shot_size":"wide_shot",'
                '"source_excerpt":"EXT. GARDEN - DAY",'
                '"story_beat":"A character enters the garden.","script":"Wide garden shot",'
                '"duration_ms":3000,"asset_ids":[]}]}'
            )
        )
        return GenerationResult(
            status="succeeded", adapter="openai_chat.v1", text=text, finish_reason="stop"
        )


@pytest.mark.parametrize("infrastructure", [False, True])
def test_script_to_storyboard_and_automatic_image_primary(mysql_engine, db_session, infrastructure):
    if infrastructure and os.environ.get("TEST_PRODUCTION_INFRA") != "1":
        pytest.skip("Opt in to isolated real RabbitMQ and MinIO smoke")
    namespace = "production_test_" + uuid4().hex
    settings = Settings() if infrastructure else Settings(_env_file=None)
    settings = settings.model_copy(update={"generation_queue_namespace": namespace})
    factory = session_factory(mysql_engine)
    provider = ControlledProvider()
    storage = None
    sender = None
    uploaded = []
    if infrastructure:
        from short_drama.storage.minio import MinioStorage
        from short_drama.tasks.runtime.publisher import generation_sender

        storage = MinioStorage(settings)
        original_put = storage.put

        def tracked_put(bucket, key, *args):
            uploaded.append((bucket, key))
            return original_put(bucket, key, *args)

        storage.put = tracked_put
        sender = generation_sender(settings)
    executor = GenerationExecutionService(factory, settings, provider, storage)

    def drain(task_id, kind):
        from short_drama.tasks.runtime.publisher import Publisher

        for _ in range(5):
            with factory() as session:
                task = session.get(AsyncTask, int(task_id))
                if task.status in {"succeeded", "failed"}:
                    assert task.status == "succeeded", task.error
                    return
                version = task.message_version
            if sender:
                assert Publisher(factory, settings, sender).tick()
                with sender.app.connection_for_read() as connection:
                    queue = sender.queue({"kind": kind})(connection)
                    message = queue.get(no_ack=False)
                    assert message is not None
                    assert message.payload[0] == [str(task_id), str(version)]
                    executor.execute(task_id, version)
                    message.ack()
            else:
                executor.execute(task_id, version)
            executor.execute(task_id, version)  # duplicate deliveries are harmless
        pytest.fail("Controlled generation did not finish")

    try:
        configs = {}
        for kind in ("text", "image"):
            configs[kind] = (
                AIModelConfigService(db_session)
                .create(
                    {
                        "service_type": kind,
                        "name": "controlled " + kind,
                        "model_key": "fixture",
                        "provider": "ark",
                        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                    }
                )
                .id
            )
        project = ProjectService(db_session).create_project({"name": namespace})
        p = project.id
        workspace_id = project.active_workspace_id
        writing = EpisodeService(db_session)
        episode = new_episode(db_session, project, script="A garden encounter.")
        generations = AIGenerationService(db_session, settings)
        task, _ = generations.create(
            "text",
            {
                "config_id": str(configs["text"]),
                "source": {
                    "scene": "script_rewrite",
                    "project_id": str(p),
                    "workspace_id": str(workspace_id),
                    "episode_id": str(episode.id),
                    "row_version": str(episode.row_version),
                    "start": 0,
                    "end": 19,
                    "selected_text": "A garden encounter.",
                },
                "instructions": "Stage the garden encounter",
            },
            "novel-smoke",
        )
        drain(task["generation_id"], "text")
        confirmed = writing.get(p, workspace_id, episode.id)
        assert confirmed.script == "EXT. GARDEN - DAY\nA character enters."
        assert confirmed.id == episode.id and confirmed.row_version == 2
        task, _ = generations.create(
            "text",
            {
                "config_id": str(configs["text"]),
                "source": {
                    "scene": "script_shots",
                    "project_id": str(p),
                    "workspace_id": str(workspace_id),
                    "episode_id": str(episode.id),
                    "row_version": str(confirmed.row_version),
                },
            },
            "shots-smoke",
        )
        drain(task["generation_id"], "text")
        board = ProjectStoryboardService(db_session)
        assert board.list(p, workspace_id, episode.id).total == 0
        payload = {
            "mode": "append",
            "row_version": str(confirmed.row_version),
            "shots_version": "1",
        }
        barrier = Barrier(2)

        def apply_storyboard(_attempt):
            with Session(
                mysql_engine,
                expire_on_commit=False,
                autoflush=False,
                info={"actor": fixture_actor()},
            ) as session:
                barrier.wait(timeout=10)
                return GenerationBusinessService(session).apply_storyboard(
                    p, task["generation_id"], payload
                )

        with ThreadPoolExecutor(max_workers=2) as executor_pool:
            applications = list(executor_pool.map(apply_storyboard, range(2)))
        assert sorted(result["already_applied"] for result in applications) == [False, True]
        assert applications[0]["shot_ids"] == applications[1]["shot_ids"]
        assert {result["after_shots_version"] for result in applications} == {"2"}
        shot_id = applications[0]["shot_ids"][0]
        db_session.expire_all()
        assert board.list(p, workspace_id, episode.id).total == 1
        adopted = board.get(p, workspace_id, episode.id, shot_id).model_dump(mode="json")
        assert adopted["title"] == "Garden entrance" and adopted["shot_size"] == "wide_shot"
        with db_session.begin():
            assert (
                db_session.scalar(
                    select(func.count()).select_from(ShotScript).where(ShotScript.project_id == p)
                )
                == 1
            )
            assert (
                db_session.scalar(
                    select(func.count())
                    .select_from(ScriptShotRecord)
                    .where(ScriptShotRecord.batch_id == int(task["generation_id"]))
                )
                == 1
            )
        if infrastructure:
            context = board.get_shot_context(p, shot_id)
            task, _ = generations.create(
                "image",
                saved_image_request(
                    generations,
                    {
                        "config_id": str(configs["image"]),
                        "input": {"prompt": ""},
                        "parameters": {"count": 1, "aspect": "16:9", "resolution": "2K"},
                        "source": {
                            "scene": "shot_image",
                            "project_id": str(p),
                            "workspace_id": str(workspace_id),
                            "episode_id": str(episode.id),
                            "shot_id": shot_id,
                            "layout": "single",
                            "context_mode": "saved",
                            "row_version": "1",
                            "context_hash": context["context_hash"],
                        },
                    },
                ),
                "image-smoke",
            )
            drain(task["generation_id"], "image")
            group = ImageGroupService(db_session, settings, storage).current("shot", shot_id)
            assert group["id"] == task["image_group_id"]
            assert group["status"] == "completed" and group["primary_index"] == 1
            saved = board.get(p, workspace_id, episode.id, shot_id).model_dump(mode="json")
            assert saved["image"]["media_id"] == group["items"][0]["media_id"]
            assert not saved["image"]["is_stale"] and saved["row_version"] == "2"
            with db_session.begin():
                assert db_session.scalar(select(ShotImage)).media_id == int(
                    group["items"][0]["media_id"]
                )
                assert db_session.scalar(select(func.count()).select_from(MediaAsset)) == 1
            # 同一个图位版本的并发采用只允许一次成功，保留自动保存的作品身份。
            body = {
                "item_id": group["items"][0]["id"],
                "expected_item_version": group["items"][0]["item_version"],
                "expected_primary_version": group["primary_version"],
                "expected_target_version": group["target_version"],
            }
            image_barrier = Barrier(2)

            def adopt_image(_attempt):
                with Session(
                    mysql_engine,
                    expire_on_commit=False,
                    autoflush=False,
                    info={"actor": fixture_actor()},
                ) as session:
                    image_barrier.wait(timeout=10)
                    try:
                        return ImageGroupService(session, settings, storage).primary(
                            group["id"], body
                        )["primary_index"]
                    except WorkflowError as error:
                        return error.code

            with ThreadPoolExecutor(max_workers=2) as executor_pool:
                adoptions = list(executor_pool.map(adopt_image, range(2)))
            assert adoptions.count(1) == 1 and adoptions.count("image_version_conflict") == 1
            db_session.expire_all()
            with db_session.begin():
                assert db_session.scalar(select(func.count()).select_from(ShotImage)) == 1
            assert board.get(p, workspace_id, episode.id, shot_id).image is not None
            assert uploaded
        assert provider.calls == (
            ["script_rewrite", "script_shots", "shot_image"]
            if infrastructure
            else ["script_rewrite", "script_shots"]
        )
    finally:
        if storage:
            for bucket, key in uploaded:
                storage.remove(bucket, key)
            storage.close()
        if sender:
            from kombu import Queue

            with sender.app.connection_for_write() as connection:
                for kind in ("text", "image", "video", "audio"):
                    queue = sender.queue({"kind": kind})
                    queue(connection).delete()
                    Queue(queue.name + ".dead")(connection).delete()
                sender.exchange(connection).delete()
                sender.dead_exchange(connection).delete()
            sender.app.close()
