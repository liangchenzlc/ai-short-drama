"""Asset image business flow on disposable MySQL; providers/storage are local doubles."""

import base64
from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import Text, cast, func, select

from short_drama.ai import GenerationResult
from short_drama.core.config import Settings
from short_drama.core.exceptions import Conflict, GenerationRequestError, NotFound, WorkflowError
from short_drama.db.session import session_factory
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AssetVersion,
    AsyncTask,
    ImageGroup,
    ImageGroupItem,
    MediaAsset,
    MediaFile,
    ShotImage,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.references.asset import ShotAssetService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.execution.execution import GenerationExecutionService
from short_drama.service.media.files.storage import StorageService
from short_drama.service.media.library.assets import MediaAssetService
from short_drama.service.projects.management.project import ProjectService
from short_drama.storage.models import ObjectLocation, StoredObject
from tests.support.integration.identity import actor as fixture_actor
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    saved_image_request,
)

pytestmark = pytest.mark.integration


class MemoryStorage:
    def __init__(self):
        self.objects = {}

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

    def put(self, bucket, key, stream, length, mime):
        data = stream.read()
        assert len(data) == length
        self.objects[bucket, key] = data, mime
        return self.stat(bucket, key)

    @contextmanager
    def open(self, bucket, key):
        data, _ = self.objects[bucket, key]
        yield SimpleNamespace(
            stream=lambda size: (data[i : i + size] for i in range(0, len(data), size))
        )

    def presigned_get(self, bucket, key, expiry):
        return f"https://media.invalid/{bucket}/{key}"

    def remove(self, bucket, key, **_):
        self.objects.pop((bucket, key), None)


class ImageProvider:
    def __init__(self):
        self.calls = []

    def validate(self, *_):
        return {}

    def submit(self, snapshot, request, *_args, **_kwargs):
        self.calls.append(deepcopy(request))
        outputs = []
        for index in range(request.get("parameters", {}).get("count", 1)):
            stream = BytesIO()
            Image.new("RGB", (4, 4), (index * 60, 80, 140)).save(stream, "PNG")
            outputs.append({"base64": base64.b64encode(stream.getvalue()).decode()})
        return GenerationResult(status="succeeded", adapter="ark_images.v1", outputs=outputs)


@pytest.fixture
def flow(mysql_engine, db_session):
    settings = Settings(_env_file=None)
    factory = session_factory(mysql_engine)
    provider, storage = ImageProvider(), MemoryStorage()
    config = AIModelConfigService(db_session).create(
        {
            "service_type": "image",
            "name": "controlled",
            "model_key": "doubao-seedream-4-5",
            "provider": "ark",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        }
    )
    project = ProjectService(db_session).create_project({"name": "asset flow"})
    episode = new_episode(db_session, project)
    return SimpleNamespace(
        settings=settings,
        factory=factory,
        provider=provider,
        storage=storage,
        executor=GenerationExecutionService(factory, settings, provider, storage),
        generations=AIGenerationService(db_session, settings),
        library=AssetLibraryService(db_session, settings, storage),
        drafts=UserCreationDraftService(db_session, settings, storage),
        media=MediaAssetService(db_session, settings, storage),
        config=config,
        project=project,
        episode=episode,
        session=db_session,
    )


def create_asset(flow, kind="prop"):
    asset, _ = flow.library.create(
        flow.project.id,
        flow.project.active_workspace_id,
        {
            "kind": kind,
            "name": f"test {kind}",
        },
        idempotency_key=str(uuid4()),
    )
    return asset


def request(flow, asset, count=1):
    return saved_image_request(
        flow.generations,
        {
            "config_id": str(flow.config.id),
            "input": {"prompt": "natural light"},
            "parameters": {"count": count},
            "source": {
                "scene": "asset_image",
                "project_id": str(flow.project.id),
                "workspace_id": str(flow.project.active_workspace_id),
                "asset_id": str(asset.id),
                "row_version": str(asset.row_version),
            },
        },
    )


def drain(flow, task_id):
    for _ in range(6):
        with flow.factory() as session:
            task = session.get(AsyncTask, int(task_id))
            if task.status in {"succeeded", "failed", "cancelled"}:
                return task.status
            version = task.message_version
        flow.executor.execute(task_id, version)
        flow.executor.execute(task_id, version)
    with flow.factory() as session:
        task = session.get(AsyncTask, int(task_id))
        pytest.fail(
            f"Controlled image task did not finish: status={task.status}, "
            f"next_action={task.next_action}, error={task.error}"
        )


def submit(flow, asset, count=1):
    task, created = flow.generations.create(
        "image", saved_image_request(flow.generations, request(flow, asset, count)), str(uuid4())
    )
    assert created
    return task["generation_id"]


def submit_shot(flow, shot_id, count=1, *, reference_media_ids=()):
    shot = ProjectStoryboardService(flow.session).get(
        flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot_id
    )
    draft = flow.drafts.save_for_scope(
        flow.project.id,
        flow.project.active_workspace_id,
        "storyboard_image",
        shot_id,
        {
            "model_config_id": flow.config.id,
            "input_text": "Render the saved shot with its reference assets",
            "reference_media_ids": list(reference_media_ids),
            "image_settings": {
                "aspect": "16:9",
                "resolution": "2K",
                "layout": "single",
                "count": count,
            },
        },
    )
    image_settings = draft.image_settings
    task, created = flow.generations.create(
        "image",
        saved_image_request(
            flow.generations,
            {
                "config_id": str(flow.config.id),
                "input": {"prompt": draft.input_text},
                "parameters": {
                    "count": count,
                    "aspect": image_settings.aspect,
                    "resolution": image_settings.resolution,
                },
                "source": {
                    "scene": "shot_image",
                    "project_id": str(flow.project.id),
                    "workspace_id": str(flow.project.active_workspace_id),
                    "episode_id": str(flow.episode.id),
                    "shot_id": str(shot_id),
                    "layout": image_settings.layout,
                    "context_mode": "saved",
                    "row_version": str(shot.row_version),
                    "context_hash": shot.context_hash,
                    "draft_id": str(draft.id),
                    "draft_version": str(draft.draft_version),
                },
            },
        ),
        str(uuid4()),
    )
    assert created
    return task["generation_id"]


def groups(flow):
    from short_drama.service.media.image_groups.groups import ImageGroupService

    return ImageGroupService(flow.session, flow.settings, flow.storage)


def assert_retained_image_outputs(flow, task_id, count):
    with flow.factory() as session:
        record = session.scalar(
            select(AIGenerationRecord)
            .where(AIGenerationRecord.task_id == int(task_id))
            .order_by(AIGenerationRecord.call_no.desc())
        )
        assert record.status == "succeeded"
        outputs = session.scalars(select(MediaAsset).where(MediaAsset.record_id == record.id)).all()
        assert len(outputs) == count
        for output in outputs:
            media = session.get(MediaFile, output.media_id)
            assert media.project_id == flow.project.id and media.created_by == 1
            with StorageService(flow.storage, flow.settings).open(media.storage_locator) as stored:
                data = b"".join(stored.stream(65536))
            with Image.open(BytesIO(data)) as image:
                image.verify()


def choose(flow, group, index):
    item = group["items"][index - 1]
    return groups(flow).primary(
        group["id"],
        {
            "item_id": item["id"],
            "expected_item_version": item["item_version"],
            "expected_primary_version": group["primary_version"],
            "expected_target_version": group["target_version"],
        },
    )


def test_shot_images_reuse_the_same_scene_with_ordered_named_pinned_references(flow):
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.unit.standard.assets.test_manual_images import upload_files

    project = flow.project
    pid, wid = project.id, project.active_workspace_id
    person = new_subject(flow.session, project, kind="character", name="林晚")
    form = new_asset(flow.session, project, kind="character", name="睡衣", subject_id=person.id)
    scene = new_asset(flow.session, project, kind="scene", name="旧车站")
    uploads = ImageUploadService(flow.session, flow.settings, flow.storage)
    results = {}
    for asset in (form, scene):
        group = uploads.upload_asset(pid, wid, asset.id, upload_files(2)).model_dump(mode="json")
        chosen = choose(flow, group, 1)
        results[asset.id] = chosen
    role, location = (results[asset.id]["items"][0]["media_id"] for asset in (form, scene))

    for order, title in (([location, role], "入口近景"), ([role, location], "站台全景")):
        shot = new_shot(flow.session, project, flow.episode, title=title, script="分镜原稿仅供归档")
        shot = ShotAssetService(flow.session).replace(
            pid,
            wid,
            flow.episode.id,
            shot.id,
            {"row_version": shot.row_version, "asset_ids": [form.id, scene.id]},
        )
        draft = flow.drafts.save_for_scope(
            pid,
            wid,
            "storyboard_image",
            shot.id,
            {
                "model_config_id": flow.config.id,
                "input_text": "结合 @图片1 和 @图片2 构图",
                "reference_media_ids": [*order, order[0]],
            },
        )
        if title == "入口近景":
            choose(flow, results[scene.id], 2)
        read = flow.drafts.get_for_scope(pid, wid, "storyboard_image", shot.id)
        assert [str(item.media_id) for item in read.reference_images] == order
        names = {role: "林晚-睡衣", location: "旧车站"}
        assert [item.name for item in read.reference_images] == [
            names[identifier] for identifier in order
        ]
        current = ProjectStoryboardService(flow.session).get(pid, wid, flow.episode.id, shot.id)
        task, _ = flow.generations.create(
            "image",
            {
                "input": {"prompt": ""},
                "source": {
                    "scene": "shot_image",
                    "project_id": pid,
                    "workspace_id": wid,
                    "episode_id": flow.episode.id,
                    "shot_id": shot.id,
                    "context_mode": "saved",
                    "row_version": current.row_version,
                    "context_hash": current.context_hash,
                    "layout": "single",
                    "draft_id": draft.id,
                    "draft_version": draft.draft_version,
                },
            },
            uuid4().hex,
        )
        assert drain(flow, task["generation_id"]) == "succeeded"
        inputs = flow.provider.calls[-1]["input"]
        assert inputs["reference_media_ids"] == order
        assert "分镜原稿" not in inputs["prompt"] and "不复制设定板布局" in inputs["prompt"]
        for index, identifier in enumerate(order, 1):
            assert f"@图片{index}：{names[identifier]}" in inputs["prompt"]

    assert len(flow.provider.calls) == 2
    assert all(call["source"]["scene"] == "shot_image" for call in flow.provider.calls)


@pytest.mark.parametrize("failed_call", [None, 2])
def test_parallel_single_image_requests_save_fixed_group_slots(flow, monkeypatch, failed_call):
    from threading import Barrier, Lock

    from short_drama.ai import GenerationError, GenerationGateway

    barrier, lock = Barrier(4), Lock()
    calls = []
    gateway = GenerationGateway(flow.settings)

    def respond(method, url, snapshot, headers, body, **_options):
        with lock:
            calls.append(deepcopy(body))
            call_number = len(calls)
        barrier.wait(timeout=5)
        if call_number == failed_call:
            raise GenerationError("upstream_unavailable", accepted_unknown=True, http_status=503)
        stream = BytesIO()
        Image.new("RGB", (4, 4), (call_number * 40, 80, 140)).save(stream, "PNG")
        return {"data": [{"b64_json": base64.b64encode(stream.getvalue()).decode()}]}

    monkeypatch.setattr(gateway, "_json_request", respond)
    flow.executor = GenerationExecutionService(flow.factory, flow.settings, gateway, flow.storage)
    asset = create_asset(flow)
    task_id = submit(flow, asset, 4)
    assert drain(flow, task_id) == ("failed" if failed_call else "succeeded")
    current = groups(flow).current("asset", asset.id)
    assert current["status"] == ("partial" if failed_call else "completed")
    assert len(calls) == len(current["items"]) == 4
    assert all(body["sequential_image_generation"] == "disabled" for body in calls)
    expected_saved = 3 if failed_call else 4
    assert sum(item["status"] == "ready" for item in current["items"]) == expected_saved
    assert (
        len({item["media_id"] for item in current["items"] if item["media_id"]}) == expected_saved
    )
    assert len(flow.storage.objects) == expected_saved
    with flow.factory() as session:
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(task_id))
        )
        response = record.response_data
        indexes = [item["output_index"] for item in response["media_manifest"]]
        assert len(indexes) == expected_saved
        assert current["primary_index"] == 1
        assert all(current["items"][index - 1]["status"] == "ready" for index in indexes)
        assert session.scalar(select(func.count()).select_from(MediaAsset)) == expected_saved
        if failed_call:
            failures = response["image_request_errors"]
            assert len(failures) == 1
            assert failures[0]["code"] == "upstream_unavailable"
            task = session.get(AsyncTask, int(task_id))
            assert task.error["failed_output_indexes"] == [failures[0]["output_index"]]
            assert task.error["returned_count"] == expected_saved
    assert flow.generations.detail(task_id)["can_resume"] is False


@pytest.mark.parametrize("kind", ["character", "scene", "prop"])
@pytest.mark.parametrize("count", [1, 2, 4])
def test_generated_group_applies_first_image_and_supplies_shot_references(flow, kind, count):
    asset = create_asset(flow, kind)
    task_id = submit(flow, asset, count)
    pending = groups(flow).current("asset", asset.id)
    assert len(pending["items"]) == count
    assert all(item["status"] == "generating" for item in pending["items"])
    assert drain(flow, task_id) == "succeeded"
    current = groups(flow).current("asset", asset.id)
    assert current["status"] == "completed" and current["primary_index"] == 1
    saved = flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id)
    assert str(saved.media_id) == current["items"][0]["media_id"]
    assert saved.row_version == asset.row_version + 1
    current = choose(flow, current, count)
    selected = current["items"][count - 1]
    saved = flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id)
    assert str(saved.media_id) == selected["media_id"]
    assert saved.row_version > asset.row_version
    with flow.factory() as session:
        versions = list(
            session.scalars(select(AssetVersion).where(AssetVersion.asset_id == asset.id))
        )
        # 自动采用与手动改选都会追加角色版本；场景与道具不记版本快照。
        if kind == "character":
            assert versions
        else:
            assert not versions
    shot = new_shot(flow.session, flow.project, flow.episode, script="A figure enters.")
    ShotAssetService(flow.session).replace(
        flow.project.id,
        flow.project.active_workspace_id,
        flow.episode.id,
        shot.id,
        {"row_version": shot.row_version, "asset_ids": [asset.id]},
    )
    shot_task = submit_shot(flow, shot.id, 2, reference_media_ids=[selected["media_id"]])
    assert drain(flow, shot_task) == "succeeded"
    shot_group = groups(flow).current("shot", shot.id)
    board = ProjectStoryboardService(flow.session)
    before = board.get(
        flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot.id
    ).model_dump(mode="json")
    draft_before = flow.drafts.get_for_scope(
        flow.project.id, flow.project.active_workspace_id, "storyboard_image", shot.id
    )
    assert before["image"]["media_id"] == shot_group["items"][0]["media_id"]
    assert flow.provider.calls[-1]["input"]["reference_media_ids"] == [selected["media_id"]]
    choose(flow, shot_group, 2)
    after = board.get(
        flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot.id
    ).model_dump(mode="json")
    assert after["image"]["media_id"] == shot_group["items"][1]["media_id"]
    assert (
        flow.drafts.get_for_scope(
            flow.project.id, flow.project.active_workspace_id, "storyboard_image", shot.id
        )
        == draft_before
    )
    history = groups(flow).detail(shot_group["id"])
    assert history["items"][0]["media_id"] == before["image"]["media_id"]
    assert len(flow.provider.calls) == 2


def test_changed_source_keeps_the_generated_group_without_overwriting_saved_facts(flow):
    asset = create_asset(flow)
    task_id = submit(flow, asset, 2)
    changed = flow.library.patch(
        flow.project.id,
        flow.project.active_workspace_id,
        asset.id,
        {"row_version": str(asset.row_version), "name": "new input"},
    )
    assert drain(flow, task_id) == "succeeded"
    current = groups(flow).current("asset", asset.id)
    assert current["primary_index"] is None
    assert (
        flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id
        is None
    )
    assert "natural light" in flow.provider.calls[0]["input"]["prompt"]
    assert "new input" not in flow.provider.calls[0]["input"]["prompt"]
    choose(flow, current, 2)
    assert (
        str(flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id)
        == current["items"][1]["media_id"]
    )
    assert changed.name == "new input"


def test_deleted_asset_retains_late_group_but_hides_it_and_disallows_primary(flow):
    asset = create_asset(flow, "character")
    task_id = submit(flow, asset, 2)
    pending = groups(flow).current("asset", asset.id)
    flow.library.delete(
        flow.project.id, flow.project.active_workspace_id, asset.id, str(asset.row_version)
    )
    assert drain(flow, task_id) == "succeeded"
    with pytest.raises(NotFound):
        groups(flow).detail(pending["id"])
    with flow.factory() as session:
        raw = session.connection()
        archived = (
            raw.execute(select(ImageGroup.__table__).where(ImageGroup.id == int(pending["id"])))
            .mappings()
            .one()
        )
        items = (
            raw.execute(
                select(ImageGroupItem.__table__).where(ImageGroupItem.group_id == archived["id"])
            )
            .mappings()
            .all()
        )
        deleted = raw.execute(select(Asset.__table__).where(Asset.id == asset.id)).mappings().one()
        assert archived["status"] == pending["status"] == "generating"
        assert archived["primary_index"] is None
        assert archived["primary_version"] == int(pending["primary_version"])
        assert len(items) == 2
        assert all(item["media_id"] is None and item["item_version"] == 1 for item in items)
        assert deleted["deleted_at"] is not None
        assert deleted["media_id"] is None and deleted["row_version"] == asset.row_version + 1
        assert (
            raw.scalar(
                select(func.count())
                .select_from(AssetVersion.__table__)
                .where(AssetVersion.asset_id == asset.id)
            )
            == 1
        )
    with pytest.raises(NotFound):
        choose(flow, pending, 1)
    with pytest.raises(NotFound):
        flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id)
    detail = flow.generations.detail(task_id)
    assert detail["status"] == "succeeded"
    assert detail["source"]["asset_id"] == str(asset.id)
    assert detail["source"]["workspace_id"] == str(flow.project.active_workspace_id)
    assert_retained_image_outputs(flow, task_id, 2)
    with flow.factory() as outsider:
        from short_drama.service.media.image_groups.groups import ImageGroupService

        outsider.info["actor"] = fixture_actor(2)
        with pytest.raises(NotFound):
            ImageGroupService(outsider, flow.settings, flow.storage).detail(pending["id"])
    assert len(flow.provider.calls) == 1


def test_same_primary_preserves_changed_asset_facts_without_regeneration(flow):
    asset = create_asset(flow, "character")
    assert drain(flow, submit(flow, asset)) == "succeeded"
    choose(flow, groups(flow).current("asset", asset.id), 1)
    saved = flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id)
    changed = flow.library.patch(
        flow.project.id,
        flow.project.active_workspace_id,
        asset.id,
        {"row_version": str(saved.row_version), "name": "核对后沿用原图的新设定"},
    )
    assert changed.media_id == saved.media_id
    current = groups(flow).current("asset", asset.id)
    choose(flow, current, 1)
    confirmed = flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id)
    assert confirmed.media_id == saved.media_id
    assert confirmed.row_version == changed.row_version
    assert confirmed.name == changed.name
    with flow.factory() as session:
        versions = list(
            session.scalars(
                select(AssetVersion)
                .where(AssetVersion.asset_id == asset.id)
                .order_by(AssetVersion.created_at, AssetVersion.id)
            )
        )
        assert len(versions) == 3
        assert versions[-1].source_row_version == changed.row_version
    assert len(flow.provider.calls) == 1


def test_same_shot_primary_refreshes_context_without_changing_generation_settings(flow):
    shot = new_shot(flow.session, flow.project, flow.episode, script="旅人进入庭院。")
    task_id = submit_shot(flow, shot.id)
    assert drain(flow, task_id) == "succeeded"
    frozen = flow.generations.detail(task_id)["source_snapshot"]
    with flow.factory() as session:
        frozen_request = session.scalar(
            select(cast(AIGenerationRecord.request_data, Text)).where(
                AIGenerationRecord.task_id == int(task_id)
            )
        ).encode("utf-8")
    choose(flow, groups(flow).current("shot", shot.id), 1)
    board = ProjectStoryboardService(flow.session)
    before = board.get(
        flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot.id
    ).model_dump(mode="json")
    draft_before = flow.drafts.get_for_scope(
        flow.project.id, flow.project.active_workspace_id, "storyboard_image", shot.id
    )
    changed = board.update(
        flow.project.id,
        flow.project.active_workspace_id,
        flow.episode.id,
        shot.id,
        {"row_version": before["row_version"], "script": "旅人走入雨夜庭院。"},
    ).model_dump(mode="json")
    assert changed["image"]["is_stale"]
    with flow.factory() as session:
        previous_hash = session.scalar(
            select(ShotImage.context_hash).where(ShotImage.shot_id == shot.id)
        )
        assert previous_hash != changed["context_hash"]
    choose(flow, groups(flow).current("shot", shot.id), 1)
    confirmed = board.get(
        flow.project.id, flow.project.active_workspace_id, flow.episode.id, shot.id
    ).model_dump(mode="json")
    assert confirmed["image"]["media_id"] == before["image"]["media_id"]
    assert not confirmed["image"]["is_stale"]
    with flow.factory() as session:
        assert (
            session.scalar(select(ShotImage.context_hash).where(ShotImage.shot_id == shot.id))
            == confirmed["context_hash"]
        )
    assert (
        flow.drafts.get_for_scope(
            flow.project.id, flow.project.active_workspace_id, "storyboard_image", shot.id
        )
        == draft_before
    )
    assert len(flow.provider.calls) == 1
    assert flow.generations.detail(task_id)["source_snapshot"] == frozen
    changed_again = board.update(
        flow.project.id,
        flow.project.active_workspace_id,
        flow.episode.id,
        shot.id,
        {"row_version": confirmed["row_version"], "script": "旅人在新雪覆盖的庭院停步。"},
    ).model_dump(mode="json")
    assert changed_again["image"]["is_stale"]
    assert changed_again["image"]["media_id"] == confirmed["image"]["media_id"]
    with flow.factory() as session:
        assert (
            session.scalar(
                select(cast(AIGenerationRecord.request_data, Text)).where(
                    AIGenerationRecord.task_id == int(task_id)
                )
            ).encode("utf-8")
            == frozen_request
        )


def test_new_generation_retains_whole_previous_group_and_history_can_restore_primary(flow):
    asset = create_asset(flow)
    first = submit(flow, asset, 4)
    assert drain(flow, first) == "succeeded"
    old = groups(flow).current("asset", asset.id)
    old = choose(flow, old, 1)
    second = submit(
        flow, flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id), 2
    )
    assert groups(flow).current("asset", asset.id)["expected_count"] == 2
    assert drain(flow, second) == "succeeded"
    history = groups(flow).history("asset", asset.id)
    assert history["total"] == 2
    # 历史组的目标版本必须重新读取，不能复用生成前旧版本。
    old = groups(flow).detail(old["id"])
    restored = choose(flow, old, 3)
    assert restored["is_current"] and restored["primary_index"] == 3
    assert (
        str(flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id)
        == old["items"][2]["media_id"]
    )


def test_idempotent_replay_after_edit_keeps_frozen_input_and_one_group(flow):
    from short_drama.domain import ImageGroup

    asset = create_asset(flow)
    body, key = request(flow, asset), str(uuid4())
    task, _ = flow.generations.create("image", saved_image_request(flow.generations, body), key)
    changed = flow.library.patch(
        flow.project.id,
        flow.project.active_workspace_id,
        asset.id,
        {"row_version": str(asset.row_version), "name": "new green material"},
    )
    replay, created = flow.generations.create(
        "image", saved_image_request(flow.generations, body), key
    )
    assert not created and replay["generation_id"] == task["generation_id"]
    with pytest.raises(Conflict):
        flow.generations.create(
            "image", saved_image_request(flow.generations, request(flow, changed)), key
        )
    assert drain(flow, task["generation_id"]) == "succeeded"
    with flow.factory() as session:
        assert session.scalar(select(func.count()).select_from(ImageGroup)) == 1
    assert "new green material" not in flow.provider.calls[0]["input"]["prompt"]
    filters = {"source_scene": "asset_image", "source_id": str(asset.id)}
    assert flow.generations.list(filters=filters)["total"] == 1
    assert flow.media.list(filters=filters)["total"] == 1
    other = create_asset(flow, "character")
    assert flow.generations.list(filters={**filters, "source_id": str(other.id)})["total"] == 0


def test_group_failure_rolls_back_archive_and_recovers_without_provider_call(flow, monkeypatch):
    from short_drama.service.media.image_groups.groups import ImageGroupService

    asset = create_asset(flow)
    task_id = submit(flow, asset)
    flow.executor.execute(task_id, 1)
    original = ImageGroupService.attach

    def unavailable(*_args):
        raise RuntimeError("controlled image group write failure")

    monkeypatch.setattr(ImageGroupService, "attach", unavailable)
    with flow.factory() as session:
        version = session.get(AsyncTask, int(task_id)).message_version
    flow.executor.execute(task_id, version)
    with flow.factory() as session:
        assert session.scalar(select(func.count()).select_from(MediaAsset)) == 0
    assert (
        flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id
        is None
    )
    monkeypatch.setattr(ImageGroupService, "attach", original)
    with flow.factory.begin() as session:
        session.get(AsyncTask, int(task_id)).next_run_at = utcnow()
    assert drain(flow, task_id) == "succeeded"
    current = groups(flow).current("asset", asset.id)
    assert current["primary_index"] == 1
    assert (
        str(flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id)
        == current["items"][0]["media_id"]
    )
    assert len(flow.provider.calls) == 1


@pytest.mark.parametrize("saved_flag", [False, True])
@pytest.mark.parametrize("count", [1, 4])
def test_existing_output_repairs_group_without_storage_or_provider_call(
    flow, saved_flag, count, monkeypatch
):
    from short_drama.domain import ImageGroupItem

    original = flow.provider.submit

    def single_output(*args, **kwargs):
        result = original(*args, **kwargs)
        return GenerationResult(
            status=result.status, adapter=result.adapter, outputs=result.outputs[:1]
        )

    monkeypatch.setattr(flow.provider, "submit", single_output)
    asset = create_asset(flow)
    task_id = submit(flow, asset, count)
    expected_status = "succeeded" if count == 1 else "failed"
    assert drain(flow, task_id) == expected_status
    current = groups(flow).current("asset", asset.id)
    with flow.factory.begin() as session:
        session.get(ImageGroupItem, int(current["items"][0]["id"])).media_id = None
        task = session.get(AsyncTask, int(task_id))
        task.status, task.error = "failed", {"code": "archive_failed"}
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        response = deepcopy(record.response_data)
        response["media_manifest"][0].pop("image_group_saved", None)
        response["media_manifest"][0]["saved"] = saved_flag
        record.response_data = response

    def unavailable(*_args):
        raise AssertionError("Database-only archive recovery must not read storage")

    monkeypatch.setattr(flow.storage, "stat", unavailable)
    assert flow.generations.detail(task_id)["can_resume"] is True
    flow.generations.resume(task_id)
    assert drain(flow, task_id) == expected_status
    assert (
        groups(flow).detail(current["id"])["items"][0]["media_id"]
        == current["items"][0]["media_id"]
    )
    if count == 4:
        detail = flow.generations.detail(task_id)
        assert detail["can_resume"] is False
        assert "模型服务仅返回 1 个" in detail["error"]["message"]
    assert len(flow.provider.calls) == 1


@pytest.mark.parametrize("returned_count", [1, 2])
def test_partial_result_keeps_fixed_slots_as_candidates(flow, monkeypatch, returned_count):
    asset = create_asset(flow)
    original = flow.provider.submit

    def fewer_outputs(*args, **kwargs):
        result = original(*args, **kwargs)
        return GenerationResult(
            status=result.status, adapter=result.adapter, outputs=result.outputs[:returned_count]
        )

    monkeypatch.setattr(flow.provider, "submit", fewer_outputs)
    task_id = submit(flow, asset, 4)
    assert drain(flow, task_id) == "failed"
    current = groups(flow).current("asset", asset.id)
    assert current["status"] == "partial" and len(current["items"]) == 4
    assert [item["status"] for item in current["items"]] == ["ready"] * returned_count + [
        "failed"
    ] * (4 - returned_count)
    assert current["primary_index"] == 1
    assert (
        str(flow.library.get(flow.project.id, flow.project.active_workspace_id, asset.id).media_id)
        == current["items"][0]["media_id"]
    )
    detail = flow.generations.detail(task_id)
    assert detail["error"]["code"] == "partial_result"
    assert f"模型服务仅返回 {returned_count} 个" in detail["error"]["message"]
    assert detail["can_resume"] is False
    with flow.factory() as session:
        task = session.get(AsyncTask, int(task_id))
        assert task.error["saved_count"] == task.error["returned_count"] == returned_count
        assert task.error["expected_count"] == 4
        assert task.error["failed_output_indexes"] == list(range(returned_count + 1, 5))
    assert len(flow.provider.calls) == 1


def test_concurrent_primary_allows_one_version_writer(flow):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    asset = create_asset(flow)
    task_id = submit(flow, asset, 4)
    assert drain(flow, task_id) == "succeeded"
    current = groups(flow).current("asset", asset.id)
    barrier = Barrier(2)

    def write(index):
        from short_drama.service.media.image_groups.groups import ImageGroupService

        with flow.factory() as session:
            item = current["items"][index - 1]
            body = {
                "item_id": item["id"],
                "expected_item_version": item["item_version"],
                "expected_primary_version": current["primary_version"],
                "expected_target_version": current["target_version"],
            }
            barrier.wait()
            try:
                return ImageGroupService(session).primary(current["id"], body)["primary_index"]
            except WorkflowError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, [2, 3]))
    assert sum(isinstance(value, int) for value in results) == 1
    assert "image_version_conflict" in results


def test_connect_timeout_closes_asset_slots_and_allows_explicit_retry(flow, monkeypatch):
    from pydantic import SecretStr
    from urllib3 import HTTPSConnectionPool
    from urllib3.exceptions import ConnectTimeoutError

    from short_drama.ai import GenerationGateway

    flow.settings.encryption_key = SecretStr(base64.b64encode(b"t" * 32).decode())
    flow.settings.model_discovery_allowed_hosts.append("127.0.0.1")
    flow.config = AIModelConfigService(flow.session).create(
        {
            "service_type": "image",
            "name": "unreachable image provider",
            "model_key": "gpt-image-1",
            "provider": "openai",
            "base_url": "https://127.0.0.1/v1",
            "interface_type": "openai-image",
        }
    )
    calls = []

    def connect_timeout(_pool, method, path, **_):
        calls.append((method, path))
        raise ConnectTimeoutError("controlled TCP connect timeout")

    monkeypatch.setattr(HTTPSConnectionPool, "request", connect_timeout)
    gateway = GenerationGateway(flow.settings)
    flow.executor = GenerationExecutionService(flow.factory, flow.settings, gateway, flow.storage)
    asset = create_asset(flow)
    task_id = submit(flow, asset)

    assert drain(flow, task_id) == "failed"
    assert calls == [("POST", "/v1/images/generations")]
    current = groups(flow).current("asset", asset.id)
    assert current["status"] == "failed" and current["items"][0]["status"] == "failed"
    detail = flow.generations.detail(task_id)
    assert detail["can_retry"] is True
    assert detail["error"]["code"] == "connection_error"


def test_queued_cancel_closes_shared_placeholders(flow):
    asset = create_asset(flow)
    task_id = submit(flow, asset, 2)
    flow.generations.cancel(task_id)
    current = groups(flow).current("asset", asset.id)
    assert current["status"] == "failed"
    assert all(item["status"] == "failed" for item in current["items"])
    assert len(flow.provider.calls) == 0


@pytest.mark.parametrize("problem", ["missing", "version"])
def test_invalid_asset_admission_creates_no_task(flow, problem):
    asset = create_asset(flow)
    body = request(flow, asset)
    if problem == "missing":
        body["source"]["asset_id"] = "1"
    elif problem == "version":
        body["source"]["row_version"] = "999"
    with pytest.raises((NotFound, WorkflowError, GenerationRequestError)) as error:
        flow.generations.create("image", saved_image_request(flow.generations, body), str(uuid4()))
    expected = {
        "missing": ("not_found", 404),
        "version": ("asset_version_conflict", 409),
    }
    assert (error.value.code, error.value.status_code) == expected[problem]
    with flow.factory() as session:
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0


def test_empty_supplement_still_uses_the_saved_asset_content(flow):
    asset = create_asset(flow)
    body = request(flow, asset)
    body["input"]["prompt"] = ""
    task, _ = flow.generations.create(
        "image", saved_image_request(flow.generations, body), str(uuid4())
    )
    assert drain(flow, task["generation_id"]) == "succeeded"
    assert asset.name in flow.provider.calls[0]["input"]["prompt"]
    assert groups(flow).current("asset", asset.id)["primary_index"] == 1


def test_expired_worker_cannot_change_group_from_saved_output(flow):
    from short_drama.dao.generations.runtime.lifecycle import LeaseLost

    asset = create_asset(flow)
    task_id = submit(flow, asset)
    assert drain(flow, task_id) == "succeeded"
    before = groups(flow).current("asset", asset.id)
    with flow.factory() as session:
        task = session.get(AsyncTask, int(task_id))
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        entry = deepcopy(record.response_data["media_manifest"][0])
    with pytest.raises(LeaseLost):
        flow.executor.archive.save_one(task, record, entry, task.message_version, "expired-token")
    assert groups(flow).current("asset", asset.id) == before


@pytest.mark.parametrize(
    "protocol,model,submit_path,poll_path,count",
    [
        (
            "aipai-image-async",
            "gpt-image-2",
            "/v1/images/edits/tasks",
            "/v1/images/edits/tasks/task_1",
            1,
        ),
        ("nano-banana-image", "Nano Banana Pro", "/v1/images/edits", None, 1),
        ("midjourney-image", "Midjourney-v8.2", "/mj/submit/imagine", "/mj/task/task_1/fetch", 4),
    ],
)
def test_aipai_image_worker_archives_authorized_reference_jobs(
    flow, monkeypatch, protocol, model, submit_path, poll_path, count
):
    import json
    from datetime import timedelta
    from urllib.parse import urlsplit

    from pydantic import SecretStr

    from short_drama.ai import GenerationGateway
    from short_drama.ai.gateway.transport import MultipartBody

    asset = create_asset(flow)
    assert drain(flow, submit(flow, asset)) == "succeeded"
    media_id = groups(flow).current("asset", asset.id)["items"][0]["media_id"]
    flow.settings.encryption_key = SecretStr(base64.b64encode(b"i" * 32).decode())
    flow.config = AIModelConfigService(flow.session, settings=flow.settings).create(
        {
            "service_type": "image",
            "provider": "fixture",
            "base_url": "https://images.example",
            "name": protocol,
            "model_key": model,
            "interface_type": protocol,
            "apikey": "test-aipai-token",
        }
    )
    output = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(output, "PNG")
    png = output.getvalue()
    replies = {
        "aipai-image-async": {"task_id": "task_1", "status": "queued"},
        "nano-banana-image": {"data": [{"b64_json": base64.b64encode(png).decode()}]},
        "midjourney-image": {"code": 1, "result": "task_1"},
    }
    urls = [f"https://cdn.example/{i}.png" for i in range(1, count + 1)]
    calls = []

    def request_provider(method, url, *, headers=None, body=None, **_):
        parts = urlsplit(url)
        calls.append((method, parts.path))
        if parts.hostname == "cdn.example":
            assert not (headers or {}).get("Authorization")
            return 200, {"Content-Type": "image/png"}, png
        assert (
            parts.hostname == "images.example"
            and headers["Authorization"] == "Bearer test-aipai-token"
        )
        if method == "POST":
            assert parts.path == submit_path
            if protocol == "aipai-image-async":
                assert isinstance(body, MultipartBody) and headers.get("Idempotency-Key")
                assert [name for name, value in body.fields if isinstance(value, tuple)] == [
                    "image[]"
                ]
            else:
                key = "image" if protocol == "nano-banana-image" else "base64Array"
                assert len(body[key]) == 1 and body[key][0].startswith("data:image/png;base64,")
            reply = replies[protocol]
        else:
            assert parts.path == poll_path
            reply = (
                {
                    "task_id": "task_1",
                    "status": "completed",
                    "response": {"data": [{"url": urls[0]}]},
                }
                if protocol == "aipai-image-async"
                else {
                    "id": "task_1",
                    "status": "SUCCESS",
                    "splitStatus": "succeeded",
                    "images": [{"index": i, "url": urls[i - 1]} for i in (4, 3, 2, 1)],
                }
            )
        return 200, {"Content-Type": "application/json"}, json.dumps(reply).encode()

    gateway = GenerationGateway(flow.settings)
    monkeypatch.setattr(gateway.transport, "request", request_provider)
    flow.executor = GenerationExecutionService(flow.factory, flow.settings, gateway, flow.storage)
    shot = new_shot(flow.session, flow.project, flow.episode, script="A figure enters.")
    task_id = submit_shot(flow, shot.id, reference_media_ids=[media_id])
    assert groups(flow).current("shot", shot.id)["expected_count"] == count
    flow.executor.execute(task_id, 1)
    if poll_path:
        with flow.factory.begin() as session:
            task = session.get(AsyncTask, int(task_id))
            assert task.next_action == "poll"
            task.next_run_at = utcnow() - timedelta(seconds=1)
    assert drain(flow, task_id) == "succeeded"
    assert calls[0] == ("POST", submit_path)
    if poll_path:
        assert calls[1] == ("GET", poll_path)
        assert calls[2:] == [("GET", urlsplit(url).path) for url in urls]
    else:
        assert len(calls) == 1
    assert_retained_image_outputs(flow, task_id, count)
    current = groups(flow).current("shot", shot.id)
    assert current["status"] == "completed" and len(current["items"]) == count
