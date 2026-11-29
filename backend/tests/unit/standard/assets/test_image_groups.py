"""图片组与逐图处理的业务测试；供应商和对象存储使用本地替身。"""

from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from short_drama.core.config import Settings
from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.core.identity import SessionActorContext
from short_drama.domain import ImageGroup
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.media.image_tools.operations import ImageOperationService
from short_drama.service.media.processing.image import (
    composite_emotion,
    decode,
    emotion_artifacts,
    process,
)
from short_drama.service.projects.management.project import ProjectService
from short_drama.storage.models import ObjectLocation, StoredObject
from tests.support.generation_fixtures import generation_session
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import new_episode, new_shot, saved_image_request


def pixels(size=(12, 8), color=(30, 70, 120, 255)):
    output = BytesIO()
    Image.new("RGBA", size, color).save(output, "PNG")
    return output.getvalue()


class Storage:
    def __init__(self):
        self.objects = {}

    def put(self, bucket, key, stream, length, mime):
        data = stream.read()
        assert len(data) == length
        self.objects[bucket, key] = data, mime
        return self.stat(bucket, key)

    def stat(self, bucket, key):
        if (bucket, key) not in self.objects:
            raise NotFound()
        data, mime = self.objects[bucket, key]
        return StoredObject(
            bucket=bucket,
            object_name=key,
            storage_locator=ObjectLocation(bucket, key).locator,
            size=len(data),
            content_type=mime,
        )

    @contextmanager
    def open(self, bucket, key):
        data, _ = self.objects[bucket, key]
        yield SimpleNamespace(
            stream=lambda size: (data[i : i + size] for i in range(0, len(data), size))
        )

    def remove(self, bucket, key, **_):
        self.objects.pop((bucket, key), None)

    def presigned_get(self, bucket, key, expiry):
        return f"https://media.invalid/{bucket}/{key}"


@pytest.fixture
def flow():
    session = generation_session()
    session.info["actor"] = SessionActorContext(
        user_id=1,
        username="fixture",
        email="test@example.test",
        verified=True,
        session_id=1,
        csrf_hash="",
        request_id="test",
    )
    settings = Settings(_env_file=None, auth_enabled=False, agent_enabled=False)
    storage = Storage()
    project = ProjectService(session).create_project({"name": "图片组"})
    library = AssetLibraryService(session, settings, storage)
    asset, _ = library.create(
        project.id,
        project.active_workspace_id,
        {"name": "庭院", "kind": "scene"},
        idempotency_key=str(uuid4()),
    )
    config = AIModelConfigService(session, settings=settings).create(
        {
            "service_type": "image",
            "name": "图片测试替身",
            "model_key": "fixture",
            "provider": "ark",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        }
    )
    value = SimpleNamespace(
        session=session,
        storage=storage,
        settings=settings,
        asset=asset,
        project=project,
        library=library,
        config=config,
        groups=ImageGroupService(session, settings, storage),
        tools=ImageOperationService(session, settings, storage),
        generations=AIGenerationService(session, settings),
    )
    try:
        yield value
    finally:
        session.close()
        session.get_bind().dispose()


def group(flow, count=1):
    asset = flow.library.get(flow.project.id, flow.project.active_workspace_id, flow.asset.id)
    receipt, _ = flow.generations.create(
        "image",
        saved_image_request(
            flow.generations,
            {
                "config_id": str(flow.config.id),
                "input": {"prompt": "仅本人可见"},
                "parameters": {"count": count},
                "source": {
                    "scene": "asset_image",
                    "project_id": str(flow.project.id),
                    "workspace_id": str(flow.project.active_workspace_id),
                    "asset_id": str(asset.id),
                    "row_version": str(asset.row_version),
                },
            },
        ),
        str(uuid4()),
    )
    current = flow.groups.current("asset", asset.id)
    assert current["task_id"] == receipt["generation_id"]
    return current


def fill(flow, current, index, data=None):
    # 模拟 Worker 在已归档事务中回填固定 output_index；不声称真实供应商验收。
    with flow.tools._transaction():
        row = flow.session.get(ImageGroup, int(current["id"]))
        item = flow.groups.groups.items(row.id, lock=True)[index - 1]
        values = flow.tools._upload(data or pixels(color=(index * 30, 80, 140, 255)))
        media = flow.tools._media(values, (None, flow.project.id), 1)
        item.media_id = media.id
        item.item_version += 1
        from short_drama.service.media.files.publication import publish

        publish(media)
        if index == 1 and row.primary_mode == "pending":
            flow.groups.write_primary(row, item)
    return flow.groups.current("asset", flow.asset.id)


def operation(flow, current, kind, parameters=None, index=1, **extra):
    item = current["items"][index - 1]
    body = {
        "item_id": item["id"],
        "expected_item_version": item["item_version"],
        "operation_type": kind,
        "parameters": parameters or {},
        **extra,
    }
    return flow.tools.create_operation(body, str(uuid4())), body


@pytest.mark.parametrize("kind", ["asset", "shot"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("batch", [False, True])
def test_single_and_batch_results_become_the_primary(flow, kind, existing, batch):
    from fastapi import UploadFile

    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.generations.batches.batch import GenerationBatchService
    from short_drama.service.media.image_groups.uploads import ImageUploadService

    storyboard = ProjectStoryboardService(flow.session)
    target_id = flow.asset.id
    episode = None
    if kind == "shot":
        episode = new_episode(flow.session, flow.project)
        target_id = new_shot(flow.session, flow.project, episode, script="雨夜").id

    def read_shot():
        return storyboard.get(
            flow.project.id, flow.project.active_workspace_id, episode.id, target_id
        ).model_dump(mode="json")

    before = None
    if existing:
        uploads = ImageUploadService(flow.session, flow.settings, flow.storage)
        files = [UploadFile(filename="original.png", file=BytesIO(pixels()))]
        args = [flow.project.id, flow.project.active_workspace_id]
        args.extend([target_id] if kind == "asset" else [episode.id, target_id])
        previous = getattr(uploads, f"upload_{kind}")(*args, files)
        before = str(previous.items[0].media_id)
        flow.groups.primary(
            previous.id,
            {
                "item_id": previous.items[0].id,
                "expected_item_version": previous.items[0].item_version,
                "expected_primary_version": previous.primary_version,
                "expected_target_version": previous.target_version,
            },
        )
    if batch:
        from short_drama.service.creation.drafts.drafts import UserCreationDraftService

        UserCreationDraftService(flow.session).save_for_scope(
            flow.project.id,
            flow.project.active_workspace_id,
            "asset_image" if kind == "asset" else "storyboard_image",
            target_id,
            {"model_config_id": flow.config.id},
        )
        flow.settings.generation_batches_enabled = True
        service = GenerationBatchService(flow.session, flow.settings)
        body = {
            "scene": f"{kind}_image",
            "config_id": str(flow.config.id),
            "scope": {
                "project_id": str(flow.project.id),
                "workspace_id": str(flow.project.active_workspace_id),
                **({"episode_id": str(episode.id)} if episode is not None else {}),
            },
            "source_ids": [str(target_id)],
            "mode": "regenerate",
        }
        preview = service.preflight(body)
        assert preview["task_count"] == 1, preview
        service.create(
            {**body, "preflight_hash": preview["preflight_hash"], "accepted_ids": [str(target_id)]},
            str(uuid4()),
        )
    elif kind == "asset":
        group(flow)
    else:
        shot = read_shot()
        flow.generations.create(
            "image",
            saved_image_request(
                flow.generations,
                {
                    "config_id": str(flow.config.id),
                    "input": {"prompt": ""},
                    "parameters": {"count": 1, "resolution": "2K", "aspect": None},
                    "source": {
                        "scene": "shot_image",
                        "project_id": str(flow.project.id),
                        "workspace_id": str(flow.project.active_workspace_id),
                        "episode_id": str(episode.id),
                        "shot_id": target_id,
                        "row_version": shot["row_version"],
                        "context_mode": "saved",
                        "context_hash": shot["context_hash"],
                        "layout": "single",
                    },
                },
            ),
            str(uuid4()),
        )
    with flow.tools._transaction():
        record = flow.session.scalars(select(AIGenerationRecord)).one()
        task = flow.session.get(AsyncTask, record.task_id)
        values = flow.tools._upload(pixels(color=(80, 100, 120, 255)))
        media = flow.tools._media(values, (None, flow.project.id), 1)
        generated_id = str(media.id)
        flow.groups.attach(task, record, media.id, 1)
        flow.groups.finalize(task.id)
    current = flow.groups.current(kind, target_id)
    assert current["primary_index"] == 1
    assert flow.groups.detail(current["id"])["items"][0]["media_id"] == generated_id
    previous = None
    if existing:
        history = flow.groups.history(kind, target_id)
        previous = next(
            group
            for group in history["items"]
            if any(item["media_id"] == before for item in group["items"])
        )
        assert previous["items"][0]["url"]
    if kind == "asset":
        assert (
            str(
                flow.library.get(
                    flow.project.id, flow.project.active_workspace_id, target_id
                ).media_id
            )
            == generated_id
        )
    else:
        assert (read_shot()["image"] or {}).get("media_id") == generated_id
    item = current["items"][0]
    assert item["media_id"] == generated_id
    flow.groups.primary(
        current["id"],
        {
            "item_id": item["id"],
            "expected_item_version": item["item_version"],
            "expected_primary_version": current["primary_version"],
            "expected_target_version": current["target_version"],
        },
    )
    if kind == "asset":
        assert (
            str(
                flow.library.get(
                    flow.project.id, flow.project.active_workspace_id, target_id
                ).media_id
            )
            == generated_id
        )
    else:
        assert read_shot()["image"]["media_id"] == generated_id
    if previous:
        old = flow.groups.detail(previous["id"])
        old_item = old["items"][0]
        flow.groups.primary(
            old["id"],
            {
                "item_id": old_item["id"],
                "expected_item_version": old_item["item_version"],
                "expected_primary_version": old["primary_version"],
                "expected_target_version": old["target_version"],
            },
        )
        assert flow.groups.current(kind, target_id)["id"] == old["id"]
        candidate = flow.groups.detail(current["id"])
        item = candidate["items"][0]
        flow.groups.primary(
            candidate["id"],
            {
                "item_id": item["id"],
                "expected_item_version": item["item_version"],
                "expected_primary_version": candidate["primary_version"],
                "expected_target_version": candidate["target_version"],
            },
        )
        assert flow.groups.current(kind, target_id)["id"] == candidate["id"]


def test_partial_image_group_adopts_the_successful_result(flow):
    from short_drama.domain import AIGenerationRecord, AsyncTask

    current = group(flow, 2)
    with flow.tools._transaction():
        record = flow.session.scalars(select(AIGenerationRecord)).one()
        task = flow.session.get(AsyncTask, record.task_id)
        values = flow.tools._upload(pixels())
        media = flow.tools._media(values, (None, flow.project.id), 1)
        flow.groups.attach(task, record, media.id, 2)
        flow.groups.finalize(task.id)
    current = flow.groups.current("asset", flow.asset.id)
    assert current["status"] == "partial"
    assert current["primary_index"] == 2
    assert current["items"][1]["status"] == "ready"
    assert (
        str(
            flow.library.get(
                flow.project.id, flow.project.active_workspace_id, flow.asset.id
            ).media_id
        )
        == current["items"][1]["media_id"]
    )


def test_asset_batch_uses_form_settings_instead_of_private_draft(flow):
    from short_drama.domain import AIGenerationRecord
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.generations.batches.batch import GenerationBatchService

    UserCreationDraftService(flow.session).save_for_scope(
        flow.project.id,
        flow.project.active_workspace_id,
        "asset_image",
        flow.asset.id,
        {
            "model_config_id": str(flow.config.id),
            "input_text": "红色灯笼",
            "image_settings": {"aspect": "9:16", "resolution": "4K", "count": 1},
        },
    )
    flow.settings.generation_batches_enabled = True
    service = GenerationBatchService(flow.session, flow.settings)
    body = {
        "scene": "asset_image",
        "config_id": str(flow.config.id),
        "scope": {
            "project_id": str(flow.project.id),
            "workspace_id": str(flow.project.active_workspace_id),
        },
        "source_ids": [str(flow.asset.id)],
        "count": 2,
        "asset_parameters": {"aspect": "16:9", "resolution": "2K"},
    }
    preview = service.preflight(body)
    assert preview["task_count"] == 1, preview
    assert preview["items"][0]["parameters"] == {"aspect": "16:9", "resolution": "2K", "count": 2}
    automatic = service.preflight({**body, "asset_parameters": {}})
    assert automatic["items"][0]["parameters"] == {"aspect": None, "resolution": None, "count": 2}
    service.create(
        {**body, "preflight_hash": preview["preflight_hash"], "accepted_ids": body["source_ids"]},
        str(uuid4()),
    )
    record = flow.session.scalars(select(AIGenerationRecord)).one()
    assert record.request_data["parameters"] == preview["items"][0]["parameters"]
    assert record.request_data["source_snapshot"]["creation_draft"]["image_settings"] == {
        "layout": "single",
        "aspect": "16:9",
        "resolution": "2K",
        "count": 2,
    }
    assert "红色灯笼" in record.request_data["input"]["prompt"]


def test_changed_image_source_retains_result_without_selecting_the_primary(flow):
    from short_drama.domain import AIGenerationRecord, AsyncTask

    current = group(flow)
    asset = flow.library.get(flow.project.id, flow.project.active_workspace_id, flow.asset.id)
    flow.library.patch(
        flow.project.id,
        flow.project.active_workspace_id,
        asset.id,
        {"row_version": str(asset.row_version), "name": "新设定"},
    )
    with flow.tools._transaction():
        record = flow.session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(current["task_id"]))
        )
        task = flow.session.get(AsyncTask, record.task_id)
        values = flow.tools._upload(pixels())
        media = flow.tools._media(values, (None, flow.project.id), 1)
        flow.groups.attach(task, record, media.id, 1)
        flow.groups.finalize(task.id)
    current = flow.groups.current("asset", asset.id)
    assert current["items"][0]["status"] == "ready"
    assert current["primary_index"] is None
    assert (
        flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id
        is None
    )
    assert "来源内容已变化" in current["notice"]


def test_assistant_image_completion_adopts_without_conflict(flow):
    from short_drama.domain import AIGenerationRecord, Asset, AsyncTask, MediaAsset
    from short_drama.service.assistant.operations.media_settlement import (
        _result_refs,
        _settle_media,
    )
    from short_drama.service.base import utcnow
    from short_drama.service.media.image_tools.adoption import image_adoption_state

    with flow.tools._transaction():
        target = flow.session.get(Asset, flow.asset.id)
        before = image_adoption_state(flow.session, target, "asset")
        accepted, _ = flow.generations.create_locked(
            "image",
            saved_image_request(
                flow.generations,
                {
                    "config_id": str(flow.config.id),
                    "input": {"prompt": "仅本人可见"},
                    "source": {
                        "scene": "asset_image",
                        "project_id": str(flow.project.id),
                        "workspace_id": str(target.workspace_id),
                        "asset_id": str(target.id),
                        "row_version": str(target.row_version),
                    },
                },
            ),
            str(uuid4()),
            assistant_managed=True,
        )
    parent = SimpleNamespace(media_usage={"images": {"succeeded": 0}})
    intent = SimpleNamespace(
        generation_task_id=int(accepted["generation_id"]),
        reservation_state="committed",
        frozen_target={
            "kind": "asset",
            "id": str(flow.asset.id),
            "project_id": str(flow.project.id),
            "row_version": before["row_version"],
            "before": before,
        },
        media_kind="image",
        requested_count=1,
    )
    with flow.tools._transaction():
        record = flow.session.scalar(
            select(AIGenerationRecord).where(
                AIGenerationRecord.task_id == intent.generation_task_id
            )
        )
        task = flow.session.get(AsyncTask, intent.generation_task_id)
        task.status, task.finished_at = "succeeded", utcnow()
        record.status = "succeeded"
        values = flow.tools._upload(pixels())
        media = flow.tools._media(values, (None, flow.project.id), 1)
        flow.session.add(
            MediaAsset(
                id=1001,
                record_id=record.id,
                output_index=1,
                media_id=media.id,
                media_type="image",
                name="candidate",
                row_version=1,
            )
        )
        flow.groups.attach(task, record, media.id, 1)
        flow.groups.finalize(task.id)
        flow.session.flush()
        _settle_media(flow.session, 1, parent, intent, flow.settings)
        assert intent.status == "succeeded" and intent.error is None
        assert intent.result["adopted"] is True
        assert _result_refs([intent])[0]["status"] == "adopted"


@pytest.mark.parametrize("kind", ["asset", "shot"])
@pytest.mark.parametrize("manual", [False, True])
def test_generation_status_tracks_only_the_current_primary_and_later_content_conflicts(
    flow, kind, manual
):
    from copy import deepcopy

    from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
    from short_drama.domain import AIGenerationRecord, Asset, AsyncTask, MediaAsset, ShotScript
    from short_drama.service.assistant.operations.media import _generation_status
    from short_drama.service.base import utcnow
    from short_drama.service.creation.assets.management.assets import AssetService
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.generations.admission.context import GenerationContextService
    from short_drama.utils.snowflake import next_id
    from tests.support.workbench_fixtures import new_subject

    subject = new_subject(flow.session, flow.project, kind="scene", name="庭院主体")
    asset = AssetService(flow.session).update(
        flow.asset.id, {"row_version": flow.asset.row_version, "subject_id": subject.id}
    )
    target = (
        asset
        if kind == "asset"
        else new_shot(
            flow.session,
            flow.project,
            new_episode(flow.session, flow.project),
            script="雨夜庭院",
            asset_ids=[asset.id],
        )
    )
    with flow.tools._transaction():
        source = {
            "scene": f"{kind}_image",
            "project_id": str(flow.project.id),
            "workspace_id": str(target.workspace_id),
            f"{kind}_id": str(target.id),
            "row_version": str(target.row_version),
        }
        if kind == "shot":
            source.update(
                episode_id=str(target.episode_id),
                context_mode="saved",
                context_hash=GenerationContextService(flow.session).locked_shot_context(target.id)[
                    4
                ],
                layout="single",
            )
        receipt, _ = flow.generations.create_locked(
            "image",
            saved_image_request(
                flow.generations,
                {
                    "config_id": str(flow.config.id),
                    "source": source,
                    "input": {"prompt": "雨夜庭院"},
                    "parameters": {"count": 2},
                },
            ),
            uuid4().hex,
            assistant_managed=True,
        )
        task = flow.session.get(AsyncTask, int(receipt["generation_id"]))
        record = flow.session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        image_group = flow.session.get(ImageGroup, int(record.request_data["image_group_id"]))
        for index in (1, 2):
            media = flow.tools._media(
                flow.tools._upload(pixels(color=(index * 30, 80, 140, 255))),
                (None, flow.project.id),
                1,
            )
            flow.session.add(
                MediaAsset(
                    id=next_id(),
                    record_id=record.id,
                    output_index=index,
                    media_id=media.id,
                    media_type="image",
                    name="candidate",
                    row_version=1,
                )
            )
            flow.groups.attach(task, record, media.id, index)
        task.status, record.status = "succeeded", "succeeded"
        task.finished_at = utcnow()
        flow.groups.finalize(task.id)
        original_proof = {
            key: deepcopy(value)
            for key, value in image_group.source_context.items()
            if key
            in {
                "assistant_adoption_before",
                "assistant_adoption_snapshot",
                "assistant_shot_transition",
            }
        }

    def read_status():
        with flow.tools._transaction():
            return _generation_status(
                flow.session,
                task,
                record,
                image_group,
                BusinessInvocationDAO(flow.session).generation_outputs([task.id])[task.id],
            )

    def select_second():
        current = flow.groups.current(kind, target.id)
        flow.groups.primary(
            current["id"],
            {
                "item_id": current["items"][1]["id"],
                "expected_item_version": current["items"][1]["item_version"],
                "expected_primary_version": current["primary_version"],
                "expected_target_version": current["target_version"],
            },
        )

    if manual:
        select_second()
    result = read_status()
    assert result["status"] == "adopted"
    assert [ref["status"] for ref in result["result_refs"]] == (
        ["candidate_available", "adopted"] if manual else ["adopted", "candidate_available"]
    )
    assert {key: image_group.source_context[key] for key in original_proof} == original_proof
    SubjectService(flow.session).patch(
        flow.project.id,
        target.workspace_id,
        subject.id,
        {"row_version": subject.row_version, "description": "墙面新增藤蔓"},
    )
    assert read_status()["status"] == "adoption_conflict"
    select_second()
    assert read_status()["status"] == "adopted"
    with flow.tools._transaction():
        row = flow.session.get(Asset if kind == "asset" else ShotScript, target.id)
        if kind == "asset":
            row.name = "正文后改庭院"
        else:
            row.script = "正文后改镜头"
        row.row_version += 1
    assert read_status()["status"] == "adoption_conflict"
    assert {key: image_group.source_context[key] for key in original_proof} == original_proof


@pytest.mark.parametrize("count", [1, 2, 4])
def test_fixed_positions_and_explicit_first_primary(flow, count):
    current = group(flow, count)
    assert len(current["items"]) == count
    assert all(item["status"] == "generating" for item in current["items"])
    current = fill(flow, current, 1)
    asset = flow.library.get(flow.project.id, flow.project.active_workspace_id, flow.asset.id)
    assert str(asset.media_id) == current["items"][0]["media_id"]
    assert current["primary_index"] == 1


def test_manual_primary_survives_late_first_result_and_version_conflict(flow):
    from short_drama.domain import AIGenerationRecord, AsyncTask

    current = fill(flow, group(flow, 4), 2)
    payload = {
        "item_id": current["items"][1]["id"],
        "expected_item_version": current["items"][1]["item_version"],
        "expected_primary_version": current["primary_version"],
        "expected_target_version": current["target_version"],
    }
    selected = flow.groups.primary(current["id"], payload)
    with flow.tools._transaction():
        record = flow.session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(selected["task_id"]))
        )
        task = flow.session.get(AsyncTask, record.task_id)
        media = flow.tools._media(flow.tools._upload(pixels()), (None, flow.project.id), 1)
        flow.groups.attach(task, record, media.id, 1)
    current = flow.groups.current("asset", flow.asset.id)
    assert current["primary_index"] == 2
    assert (
        str(
            flow.library.get(
                flow.project.id, flow.project.active_workspace_id, flow.asset.id
            ).media_id
        )
        == current["items"][1]["media_id"]
    )
    with pytest.raises(WorkflowError, match="主图或图片已变化"):
        flow.groups.primary(current["id"], payload)


@pytest.mark.parametrize("operation_kind", ["crop", "split"])
def test_older_generation_cannot_replace_edited_newer_primary(flow, operation_kind):
    from short_drama.domain import AIGenerationRecord, AsyncTask, MediaAsset

    older, newer = group(flow), group(flow)
    with flow.tools._transaction():
        record = flow.session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(newer["task_id"]))
        )
        task = flow.session.get(AsyncTask, record.task_id)
        media = flow.tools._media(flow.tools._upload(pixels()), (None, flow.project.id), 1)
        flow.session.add(
            MediaAsset(
                id=1001,
                record_id=record.id,
                output_index=1,
                media_id=media.id,
                media_type="image",
                name="generated",
                row_version=1,
            )
        )
        flow.groups.attach(task, record, media.id, 1)
    newer = flow.groups.current("asset", flow.asset.id)
    parameters = {"width": 0.5} if operation_kind == "crop" else {"rows": 2, "columns": 2}
    created, _ = operation(flow, newer, operation_kind, parameters)
    flow.tools.execute_operation(created["id"])
    edited = flow.groups.current("asset", flow.asset.id)
    edited_media = edited["items"][0]["media_id"]
    with flow.tools._transaction():
        record = flow.session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(older["task_id"]))
        )
        task = flow.session.get(AsyncTask, record.task_id)
        media = flow.tools._media(flow.tools._upload(pixels()), (None, flow.project.id), 1)
        flow.groups.attach(task, record, media.id, 1)
    assert (
        str(
            flow.library.get(
                flow.project.id, flow.project.active_workspace_id, flow.asset.id
            ).media_id
        )
        == edited_media
    )
    assert flow.groups.current("asset", flow.asset.id)["id"] == edited["id"]


def test_crop_and_nonprimary_edit_preserve_positions_and_originals(flow):
    current = fill(flow, fill(flow, group(flow, 2), 1), 2)
    original = current["items"][1]["media_id"]
    created, body = operation(flow, current, "crop", {"width": 0.5}, index=2)
    assert flow.tools.create_operation(body, created_key := str(uuid4()))["id"]
    duplicate = flow.tools.create_operation(body, created_key)
    assert duplicate["status"] == "pending"
    result = flow.tools.execute_operation(created["id"])
    assert flow.tools.execute_operation(created["id"]) == result
    updated = flow.groups.current("asset", flow.asset.id)
    assert updated["primary_index"] == 1
    assert (updated["items"][1]["width"], updated["items"][1]["height"]) == (6, 8)
    assert updated["items"][1]["history"][0]["media_id"] == original
    assert updated["items"][0]["media_id"] == current["items"][0]["media_id"]
    with pytest.raises(Conflict):
        flow.tools.create_operation({**body, "parameters": {"width": 0.25}}, created_key)


def test_split_creates_new_group_and_first_primary_with_old_group_history(flow):
    current = fill(flow, group(flow), 1, pixels((11, 7)))
    created, _ = operation(flow, current, "split", {"rows": 2, "columns": 2})
    result = flow.tools.execute_operation(created["id"])
    new = flow.groups.current("asset", flow.asset.id)
    assert result["result_group_id"] == new["id"] != current["id"]
    assert new["primary_index"] == 1 and new["expected_count"] == 4
    assert [(item["width"], item["height"]) for item in new["items"]] == [
        (5, 3),
        (6, 3),
        (5, 4),
        (6, 4),
    ]
    assert flow.groups.history("asset", flow.asset.id)["total"] == 2


def test_stale_operation_cannot_overwrite_and_upload_checks_dimensions(flow):
    current = fill(flow, group(flow), 1)
    created, _ = operation(flow, current, "annotation")
    with pytest.raises(WorkflowError, match="原图尺寸一致"):
        flow.tools.execute_operation(created["id"], BytesIO(pixels((3, 3))))
    assert (
        flow.groups.current("asset", flow.asset.id)["items"][0]["media_id"]
        == current["items"][0]["media_id"]
    )
    fill(flow, group(flow), 1)
    with pytest.raises(WorkflowError, match="图片或当前图片组已变化"):
        flow.tools.execute_operation(created["id"], BytesIO(pixels()))


def test_delayed_ai_edit_is_retained_in_history_without_overwriting(flow):
    current = fill(flow, group(flow), 1)
    created, _ = operation(flow, current, "texture", {"instructions": "皮肤纹理"})
    flow.tools.execute_operation(created["id"])
    newer = fill(flow, group(flow), 1)
    with flow.tools._transaction():
        op, row, scope, old, item = flow.tools._operation(created["id"])
        media = flow.tools._media(flow.tools._upload(pixels(color=(255, 0, 0, 255))), scope, 1)
        flow.tools.replace_locked(op, row, scope, old, item, media)
    assert flow.tools.get_operation(created["id"])["status"] == "conflict"
    assert flow.groups.current("asset", flow.asset.id)["id"] == newer["id"]
    assert flow.groups.history("asset", flow.asset.id)["total"] == 3


def test_pixel_processing_bounds_and_emotion_preserves_outside_region():
    source = pixels((100, 80))
    output = process(
        source, "resize", {"output_width": 3, "output_height": 7, "interpolation": "high"}
    )
    assert decode(output[0]).size == (3, 7)
    artifacts, geometry = emotion_artifacts(
        source, {"x": 0.4, "y": 0.3, "width": 0.2, "height": 0.3}
    )
    assert decode(artifacts[0]).size == decode(artifacts[2]).size
    result = decode(composite_emotion(source, pixels((100, 100), (255, 0, 0, 255)), geometry))
    assert result.size == (100, 80)
    assert result.getpixel((0, 0)) == decode(source).getpixel((0, 0))
    assert result.getpixel((50, 36)) != decode(source).getpixel((50, 36))
