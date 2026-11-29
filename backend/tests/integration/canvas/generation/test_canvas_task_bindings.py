"""真实 MySQL 事务/权限验证；供应商完成记录由测试替身写入，不发模型请求。"""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    AsyncTask,
    CanvasLibraryAsset,
    CanvasResult,
    CanvasTaskBinding,
    MediaAsset,
    MediaFile,
    ProjectCanvas,
)
from short_drama.domain.canvas.document.canvas import (
    CanvasNode,
    CanvasNodeUserState,
    CanvasRevision,
    CanvasRevisionUserState,
    CanvasUserState,
    CanvasWriteReceipt,
)
from short_drama.domain.identity.audit.models import AuditEvent
from short_drama.schemas.canvas.generation.generation import (
    CanvasTaskBindOperation,
    CanvasTaskRegistration,
)
from short_drama.service.base import utcnow
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.canvas.generation.generation import CanvasGenerationService
from short_drama.service.canvas.generation.tasks.task import CanvasTaskService
from short_drama.service.canvas.generation.tasks.task_outputs import generated_asset_id
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.utils.snowflake import next_id
from tests.integration.canvas.document.test_canvas_workspace import actor, add_user, create, node
from tests.support.model_config import ModelConfigFixture as AIModelConfigService

pytestmark = pytest.mark.integration


def test_bind_waiting_for_project_lock_preserves_the_latest_graph(db_session, monkeypatch):
    from short_drama.dao.canvas.generation.tasks.task import CanvasTaskDAO

    project_id, canvas_id, task_id, _, op = prepared(db_session)
    complete(db_session, task_id)
    original = CanvasTaskDAO.canvas
    snapshot_read, moved = Event(), Event()

    def wait_after_snapshot(self, key):
        value = original(self, key)
        snapshot_read.set()
        assert moved.wait(10)
        return value

    monkeypatch.setattr(CanvasTaskDAO, "canvas", wait_after_snapshot)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(CanvasTaskService(db_session).bind, op)
        assert snapshot_read.wait(10)
        try:
            with Session(db_session.get_bind(), expire_on_commit=False, autoflush=False) as other:
                other.info["actor"] = actor()

                def move(doc):
                    doc["nodes"][0].update(
                        title="并发修改的标题", position={"x": 400.25, "y": -30.5}
                    )

                latest = edit_document(other, project_id, canvas_id, move)
        finally:
            moved.set()
        receipt = pending.result()
    assert receipt["result"]["node"]["title"] == "并发修改的标题"
    assert receipt["result"]["node"]["position"] == {"x": 400.25, "y": -30.5}
    persisted = CanvasService(db_session).read(project_id, canvas_id, private=True)
    assert persisted["row_version"] == str(int(latest["row_version"]) + 1)
    assert receipt["result"]["revision"] == persisted["row_version"]
    assert persisted["source_document"]["nodes"][0] == receipt["result"]["node"]
    assert persisted["source_document"]["nodes"][0]["metadata"]["content"] == "生成的正文"
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(CanvasResult)) == 1
        assert (
            db_session.scalar(
                select(func.count())
                .select_from(CanvasWriteReceipt)
                .where(CanvasWriteReceipt.operation_kind == "canvas.task.bind")
            )
            == 1
        )


def persisted_bind_state(engine, canvas_id):
    """无 Actor 的被动检查覆盖共享图、个人状态、历史、结果及写回执。"""
    with Session(engine) as observed:
        canvas = dict(
            observed.execute(select(ProjectCanvas.__table__).where(ProjectCanvas.id == canvas_id))
            .mappings()
            .one()
        )
        return {
            "canvas": canvas,
            "children": {
                model.__tablename__: [
                    dict(row)
                    for row in observed.execute(
                        select(model.__table__)
                        .where(model.canvas_id == canvas_id)
                        .order_by(model.id)
                    ).mappings()
                ]
                for model in (
                    CanvasNode,
                    CanvasNodeUserState,
                    CanvasUserState,
                    CanvasRevision,
                    CanvasRevisionUserState,
                    CanvasResult,
                    CanvasWriteReceipt,
                )
            },
        }


def test_replay_after_canvas_archive_keeps_historical_receipt_without_reviving_canvas(db_session):
    project_id, canvas_id, task_id, _, op = prepared(db_session)
    complete(db_session, task_id)
    first = CanvasTaskService(db_session).bind(op)
    CanvasService(db_session).archive(
        project_id, canvas_id, int(first["result"]["revision"]), "archive-bound-canvas"
    )
    replay = CanvasTaskService(db_session).bind(op)
    assert replay["replayed"] and replay["result"]["bindingStatus"] == "deleted"
    assert "canvas" not in replay["result"] and "node" not in replay["result"]
    with pytest.raises(NotFound):
        CanvasService(db_session).read(project_id, canvas_id)


def prepared(session, *, kind="text", project=None, key="create-one", user_id=1):
    project_id, canvas_id = project or create(session, key)
    session.info["actor"] = actor(user_id)
    canvases = CanvasService(session)
    document = canvases.read(project_id, canvas_id, private=True)["source_document"]
    document["nodes"] = [node("a")]
    document["nodes"][0]["type"] = kind
    document["nodes"][0]["metadata"] = {"prompt": "本人提示词", "content": ""}
    canvases.commit(
        project_id,
        canvas_id,
        {"expected_row_version": document["revision"], "source_document": document},
        "prepare-" + uuid4().hex,
    )
    config = AIModelConfigService(session).create(
        {
            "service_type": kind,
            "name": "画布契约测试",
            "provider": "openai" if kind != "video" else "ark",
            "model_key": "fixture",
            "base_url": "https://api.openai.com/v1"
            if kind != "video"
            else "https://ark.cn-beijing.volces.com/api/v3",
        }
    )
    payload = {
        "project_id": str(project_id),
        "config_id": str(config.id),
        "input": {"messages": [{"role": "user", "content": "source"}]}
        if kind == "text"
        else {"text": "source"}
        if kind == "audio"
        else {"prompt": "source"},
    }
    if kind == "audio":
        payload["parameters"] = {"voice": "alloy"}
    service = CanvasTaskService(session)
    with session.begin():
        canvases.require_canvas(project_id, canvas_id, lock=True)
        summary, fresh = AIGenerationService(session, SimpleNamespace()).create_locked(
            kind, payload, uuid4().hex
        )
        assert fresh
        task_id = int(summary["generation_id"])
        registration = CanvasTaskRegistration(
            project_id=project_id,
            canvas_id=canvas_id,
            task_id=task_id,
            node_key="a",
            source_node_key="a",
            client_operation_id="operation-" + uuid4().hex,
        )
        binding = service.register_locked(registration)
        assert service.register_locked(registration).id == binding.id
    document = canvases.read(project_id, canvas_id, private=True)["source_document"]
    document["nodes"][0]["metadata"]["taskId"] = str(task_id)
    canvases.commit(
        project_id,
        canvas_id,
        {"expected_row_version": document["revision"], "source_document": document},
        "task-state-" + uuid4().hex,
    )
    operation = CanvasTaskBindOperation.model_validate(
        {
            "opId": f"attach-node:{task_id}:a:0",
            "params": {"canvasId": document["id"], "taskId": str(task_id), "nodeId": "a"},
        }
    )
    return project_id, canvas_id, task_id, binding.id, operation


def complete(session, task_id, *, content="生成的正文"):
    with session.begin():
        task = session.get(AsyncTask, task_id)
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        record.status = "succeeded"
        record.text_content = content if task.service_type == "text" else None
        record.updated_at = record.finished_at = utcnow()
        task.status = "succeeded"
        task.next_action = None
        task.message_status = "idle"
        task.updated_at = task.finished_at = utcnow()
        media_id = None
        if task.service_type != "text":
            media_id = next_id()
            media = MediaFile(
                id=media_id,
                project_id=task.project_id,
                scope_user_id=None,
                created_by=task.initiated_by,
                updated_by=task.initiated_by,
                storage_locator=f"minio://fixture/{media_id}",
                format_code={"image": "image/png", "video": "video/mp4", "audio": "audio/mpeg"}[
                    task.service_type
                ],
                byte_size=100,
                width=64 if task.service_type != "audio" else None,
                height=32 if task.service_type != "audio" else None,
                duration_ms=2000 if task.service_type != "image" else None,
                published_at=None,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(media)
            session.flush()
            session.add(
                MediaAsset(
                    id=next_id(),
                    record_id=record.id,
                    output_index=1,
                    media_id=media.id,
                    media_type=task.service_type,
                    name="生成产物",
                    row_version=1,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
    return media_id


def edit_document(session, project_id, canvas_id, change):
    service = CanvasService(session)
    doc = service.read(project_id, canvas_id, private=True)["source_document"]
    change(doc)
    return service.commit(
        project_id,
        canvas_id,
        {"expected_row_version": doc["revision"], "source_document": doc},
        "edit-" + uuid4().hex,
    )


def test_bind_replay_projects_current_edits_and_never_reapplies_old_content(db_session):
    project_id, canvas_id, task_id, _, op = prepared(db_session)
    complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    first = service.bind(op)
    assert first["result"]["node"]["metadata"]["content"] == "生成的正文"
    assert first["result"]["node"]["position"] == node("a")["position"]
    assert first["result"]["node"]["metadata"]["prompt"] == "本人提示词"

    def change(doc):
        doc["nodes"][0].update(title="新标题", position={"x": 123.875, "y": -75.25})
        doc["nodes"][0]["metadata"]["content"] = "后来手动编辑的作品"

    edit_document(db_session, project_id, canvas_id, change)
    replay = service.bind(op)
    assert replay["replayed"] and replay["result"]["content"] == "后来手动编辑的作品"
    assert replay["result"]["historical"]["content"] == "生成的正文"
    assert replay["result"]["node"]["title"] == "新标题"
    again = service.bind(op.model_copy(update={"op_id": "different-operation"}))
    assert (
        again["result"]["alreadyBound"]
        and again["result"]["revision"] == replay["result"]["revision"]
    )
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(CanvasResult)) == 1


@pytest.mark.parametrize("kind", ["image", "video", "audio"])
def test_replaying_media_binding_after_restore_preserves_current_empty_node(db_session, kind):
    project_id, canvas_id, task_id, _, operation = prepared(db_session, kind=kind)
    complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    historical = service.bind(operation)["result"]["historical"]

    def restore_previous_state(document):
        document["nodes"][0]["metadata"] = {"taskId": str(task_id), "content": ""}

    edit_document(db_session, project_id, canvas_id, restore_previous_state)
    before = CanvasService(db_session).read(project_id, canvas_id, private=True)
    replay = service.bind(operation)
    repeated = service.bind(operation.model_copy(update={"op_id": "restored-new-operation"}))

    for response in (replay, repeated):
        result = response["result"]
        assert result["bindingStatus"] == "replaced"
        assert result["historical"]["storageKey"] == historical["storageKey"]
        assert result["node"]["metadata"].get("storageKey") is None
        assert "storageKey" not in result and "assetId" not in result and "content" not in result
    assert CanvasService(db_session).read(project_id, canvas_id, private=True) == before


@pytest.mark.parametrize("node_type", ["text", "script"])
def test_text_and_script_replay_preserve_edits_while_matching_effect_remains(db_session, node_type):
    project_id, canvas_id, task_id, _, operation = prepared(db_session)
    complete(db_session, task_id)
    if node_type == "script":
        edit_document(
            db_session, project_id, canvas_id, lambda doc: doc["nodes"][0].update(type="script")
        )
    service = CanvasTaskService(db_session)
    assert service.bind(operation)["result"]["bindingStatus"] == "bound"

    def update_text(document):
        document["nodes"][0]["metadata"]["content"] = "后来编辑的正文"

    edit_document(db_session, project_id, canvas_id, update_text)
    result = service.bind(operation)["result"]
    assert result["bindingStatus"] == "bound" and result["content"] == "后来编辑的正文"

    def restore_old_node(document):
        document["nodes"][0]["metadata"] = {"taskId": str(task_id), "content": "之前的正文"}

    edit_document(db_session, project_id, canvas_id, restore_old_node)
    result = service.bind(operation)["result"]
    assert result["bindingStatus"] == "replaced" and "content" not in result
    assert result["node"]["metadata"]["content"] == "之前的正文"


@pytest.mark.parametrize("kind", ["image", "video", "audio"])
def test_media_bind_uses_archived_metadata_and_publishes_only_work(db_session, kind):
    project_id, canvas_id, task_id, _, op = prepared(db_session, kind=kind)
    media_id = complete(db_session, task_id)
    with db_session.begin():
        assert db_session.get(MediaFile, media_id).published_at is None
    receipt = CanvasTaskService(db_session).bind(op)
    result = receipt["result"]
    assert result["storageKey"] == f"resource:{media_id}"
    assert result["node"]["metadata"]["bytes"] == 100
    with db_session.begin():
        assert db_session.get(MediaFile, media_id).published_at is not None
        frozen = db_session.scalar(select(CanvasResult))
        assert frozen.media_id == media_id and frozen.attachment_status == "attached"
        assert (
            db_session.scalar(select(CanvasLibraryAsset)).source_key
            == result["node"]["metadata"]["assetId"]
        )
    shared = CanvasService(db_session).read(project_id, canvas_id, private=True)["source_document"]
    metadata = shared["nodes"][0]["metadata"]
    assert metadata["storageKey"] == f"resource:{media_id}"
    published = CanvasService(db_session).read(project_id, canvas_id)["source_document"]
    public_metadata = published["nodes"][0]["metadata"]
    assert "taskId" not in public_metadata and "prompt" not in public_metadata
    add_user(db_session)
    db_session.info["actor"] = actor(2)
    with pytest.raises(NotFound):
        CanvasService(db_session).read(project_id, canvas_id, private=True)
    with db_session.begin():
        assert db_session.scalar(select(CanvasResult)) is None
        assert db_session.scalar(select(CanvasTaskBinding)) is None
        assert db_session.scalar(select(CanvasLibraryAsset)) is None
    with pytest.raises(NotFound):
        CanvasTaskService(db_session).bind(op)


@pytest.mark.parametrize("kind", ["image", "video", "audio"])
def test_materialize_before_bind_reuses_private_output_and_keeps_asset_edits(db_session, kind):
    project_id, canvas_id, task_id, _, op = prepared(db_session, kind=kind)
    media_id = complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    with db_session.begin():
        canvas = service.canvases.require_canvas(project_id, canvas_id, lock=True)
        task = service.tasks.task(task_id)
        binding = service.tasks.binding(task_id)
        results = service.materialize_locked(canvas, binding, task)
        assert [result.result_index for result in results] == [0]
        assert results[0].attachment_status == "detached"
        asset_key = results[0].content_json["assetId"]
        assert asset_key.startswith("generation_") and len(asset_key) == 75
        asset = db_session.scalar(select(CanvasLibraryAsset))
        assert asset.source_key == asset_key
        assert asset.title == {"image": "生成图片", "video": "生成视频", "audio": "生成音频"}[kind]
        assert asset.payload_json["tags"] == ["生成"]
        assert asset.payload_json["coverUrl"].endswith(f"/{media_id}/file")
        assert asset.payload_json["metadata"]["generationEffectKey"] == f"materialize:{task_id}:0"
        assert asset.payload_json["metadata"]["source"] == "generation-task"
        assert db_session.get(MediaFile, media_id).published_at is None
        asset.title = "本人修改的标题"
        asset.payload_json = {**asset.payload_json, "title": asset.title, "note": "本人备注"}
        frozen_id = results[0].id
    with db_session.begin():
        canvas = service.canvases.require_canvas(project_id, canvas_id, lock=True)
        again = service.materialize_locked(
            canvas, service.tasks.binding(task_id), service.tasks.task(task_id)
        )
        assert [result.id for result in again] == [frozen_id]
    receipt = service.bind(op)
    assert receipt["result"]["assetId"] == asset_key
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(CanvasLibraryAsset)) == 1
        assert db_session.scalar(select(func.count()).select_from(CanvasResult)) == 1
        asset = db_session.scalar(select(CanvasLibraryAsset))
        assert asset.title == "本人修改的标题" and asset.payload_json["note"] == "本人备注"
        assert db_session.get(MediaFile, media_id).published_at is not None


def test_materialize_uses_real_output_slots_without_filling_missing_slots(db_session):
    project_id, canvas_id, task_id, _, _ = prepared(db_session, kind="image")
    media_id = complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    with db_session.begin():
        task = service.tasks.task(task_id)
        record = service.tasks.records(task_id)[-1]
        original = db_session.get(MediaFile, media_id)
        second = MediaFile(
            id=next_id(),
            project_id=original.project_id,
            scope_user_id=None,
            created_by=original.created_by,
            updated_by=original.updated_by,
            storage_locator="minio://fixture/sparse-image-output",
            format_code="image/png",
            byte_size=200,
            width=128,
            height=64,
            published_at=None,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db_session.add(second)
        db_session.flush()
        db_session.add(
            MediaAsset(
                id=next_id(),
                record_id=record.id,
                output_index=3,
                media_id=second.id,
                media_type="image",
                name="实际第三个输出",
                row_version=1,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        db_session.flush()
        canvas = service.canvases.require_canvas(project_id, canvas_id, lock=True)
        results = service.materialize_locked(canvas, service.tasks.binding(task_id), task)
        assert [result.result_index for result in results] == [0, 2]
        assert [result.media_id for result in results] == [media_id, second.id]
        assert results[1].content_json["naturalWidth"] == 128
        assert results[1].content_json["bytes"] == 200


def test_materialize_unfinished_task_has_no_ready_outputs(db_session):
    project_id, canvas_id, task_id, _, _ = prepared(db_session, kind="image")
    service = CanvasTaskService(db_session)
    with db_session.begin():
        canvas = service.canvases.require_canvas(project_id, canvas_id, lock=True)
        assert (
            service.materialize_locked(
                canvas, service.tasks.binding(task_id), service.tasks.task(task_id)
            )
            == []
        )
        assert db_session.scalar(select(func.count()).select_from(CanvasResult)) == 0
        assert db_session.scalar(select(func.count()).select_from(CanvasLibraryAsset)) == 0


def test_materialize_rejects_existing_asset_with_different_resource_without_overwrite(db_session):
    project_id, canvas_id, task_id, _, _ = prepared(db_session, kind="image")
    media_id = complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    asset_key = generated_asset_id(task_id, 0)
    payload = {"id": asset_key, "data": {"storageKey": "resource:999"}, "note": "保留本人素材"}
    with db_session.begin():
        db_session.add(
            CanvasLibraryAsset(
                **service.canvases.audit(),
                user_id=service.canvases.actor_id,
                project_id=project_id,
                source_key=asset_key,
                kind="image",
                title="既有素材",
                category="material",
                status="confirmed",
                payload_json=payload,
            )
        )
    with pytest.raises(WorkflowError) as error:
        with db_session.begin():
            canvas = service.canvases.require_canvas(project_id, canvas_id, lock=True)
            service.materialize_locked(
                canvas, service.tasks.binding(task_id), service.tasks.task(task_id)
            )
    assert error.value.code == "resource_mismatch" and error.value.status_code == 409
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(CanvasResult)) == 0
        assert db_session.scalar(select(func.count()).select_from(CanvasLibraryAsset)) == 1
        asset = db_session.scalar(select(CanvasLibraryAsset))
        assert asset.title == "既有素材" and asset.payload_json == payload
        assert db_session.get(MediaFile, media_id).published_at is None


@pytest.mark.parametrize("before_bind", [True, False])
@pytest.mark.parametrize("deleted", [True, False])
def test_deleted_or_rebound_node_is_not_resurrected_or_overwritten(
    db_session, before_bind, deleted
):
    project_id, canvas_id, task_id, _, op = prepared(db_session)
    complete(db_session, task_id)
    service = CanvasTaskService(db_session)
    if not before_bind:
        service.bind(op)

    def change(doc):
        if deleted:
            doc["nodes"] = []
        else:
            doc["nodes"][0]["metadata"].update(taskId="999", content="新的生成内容")

    edit_document(db_session, project_id, canvas_id, change)
    if before_bind:
        with pytest.raises(WorkflowError) as error:
            service.bind(op)
        assert error.value.code == ("node_deleted" if deleted else "node_task_mismatch")
    else:
        receipt = service.bind(op)["result"]
        assert receipt["bindingStatus"] == ("deleted" if deleted else "replaced")
    doc = CanvasService(db_session).read(project_id, canvas_id, private=True)["source_document"]
    assert (
        doc["nodes"] == [] if deleted else doc["nodes"][0]["metadata"]["content"] == "新的生成内容"
    )


def test_bind_failure_rolls_back_graph_result_library_and_publication(db_session, monkeypatch):
    project_id, canvas_id, task_id, _, op = prepared(db_session, kind="image")
    media_id = complete(db_session, task_id)
    service = CanvasTaskService(db_session)

    def fail_receipt(**_kwargs):
        raise RuntimeError("injected durable receipt failure")

    monkeypatch.setattr(service.canvases, "record_write", fail_receipt)
    with pytest.raises(RuntimeError, match="durable receipt failure"):
        service.bind(op)
    with db_session.begin():
        assert db_session.get(MediaFile, media_id).published_at is None
        assert db_session.scalar(select(CanvasResult)) is None
        assert db_session.scalar(select(CanvasLibraryAsset)) is None
    assert (
        CanvasService(db_session).read(project_id, canvas_id, private=True)["source_document"][
            "nodes"
        ][0]["metadata"]["content"]
        == ""
    )


def test_registration_and_results_are_private_immutable_and_not_in_shared_audit(db_session):
    project_id, _, task_id, binding_id, op = prepared(db_session)
    complete(db_session, task_id)
    CanvasTaskService(db_session).bind(op)
    with db_session.begin():
        binding = db_session.get(CanvasTaskBinding, binding_id)
        result = db_session.scalar(select(CanvasResult))
        assert not list(
            db_session.scalars(
                select(AuditEvent).where(
                    AuditEvent.object_type.in_(
                        ["canvas_task_bindings", "canvas_results", "canvas_task_media_references"]
                    )
                )
            )
        )
    for row, field, value in [
        (binding, "node_key", "forged"),
        (binding, "source_snapshot", {}),
        (result, "content_json", {"content": "forged"}),
        (result, "attachment_receipt_id", None),
    ]:
        with pytest.raises(WorkflowError):
            with db_session.begin():
                setattr(row, field, value)
                db_session.flush()
    with pytest.raises(WorkflowError):
        with db_session.begin():
            db_session.delete(result)
            db_session.flush()
    with pytest.raises(WorkflowError, match="checked entity writes"):
        with db_session.begin():
            db_session.execute(update(CanvasResult).values(content_json={}))
    add_user(db_session)
    db_session.info["actor"] = actor(2)
    with pytest.raises(NotFound):
        with db_session.begin():
            binding.context_hash = "f" * 64
            db_session.flush()


def test_foreign_owner_cannot_bind_or_read_private_history(db_session):
    _, _, task_id, _, op = prepared(db_session)
    complete(db_session, task_id)
    add_user(db_session)
    db_session.info["actor"] = actor(2)
    with pytest.raises(NotFound):
        CanvasTaskService(db_session).bind(op)
    with db_session.begin():
        assert db_session.scalar(select(CanvasTaskBinding)) is None


@pytest.mark.parametrize("state", ["pending", "empty", "bad_index"])
def test_unready_and_invalid_outputs_do_not_change_graph(db_session, state):
    project_id, canvas_id, task_id, _, op = prepared(db_session)
    if state != "pending":
        complete(db_session, task_id, content="" if state == "empty" else "ready")
    if state == "bad_index":
        op.params.output_index = 1
    before = CanvasService(db_session).read(project_id, canvas_id, private=True)
    with pytest.raises(WorkflowError):
        CanvasTaskService(db_session).bind(op)
    assert CanvasService(db_session).read(project_id, canvas_id, private=True) == before
    with db_session.begin():
        assert db_session.scalar(select(CanvasResult)) is None


def partial_image(session, task_id, status):
    media_id = complete(session, task_id)
    with session.begin():
        task = session.get(AsyncTask, task_id)
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        asset = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        task.status = status
        task.next_action = "save" if status == "running" else None
        task.finished_at = None if status == "running" else utcnow()
        task.error = (
            {"code": "download_failed", "message": "其他产物保存失败"}
            if status == "failed"
            else None
        )
        record.request_data = {
            **record.request_data,
            "canvas_request": {
                "type": "canvas_image",
                "operation": "image",
                "prompt": "本人提示词",
                "input": {"metadata": {}},
            },
        }
        record.response_data = {
            "expected_count": 2,
            "media_manifest": [
                {
                    "output_index": 1,
                    "asset_id": str(asset.id),
                    "media_type": "image",
                    "saved": True,
                },
                {"output_index": 2, "asset_id": str(next_id()), "media_type": "image"},
            ],
        }
    return media_id


def two_partial_images(session, task_id, status):
    first_id = partial_image(session, task_id, status)
    with session.begin():
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        original = session.get(MediaFile, first_id)
        second_id, second_asset_id = next_id(), next_id()
        session.add(
            MediaFile(
                id=second_id,
                project_id=original.project_id,
                scope_user_id=None,
                created_by=original.created_by,
                updated_by=original.updated_by,
                storage_locator=f"minio://fixture/{second_id}",
                format_code="image/png",
                byte_size=200,
                width=128,
                height=64,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        session.flush()
        session.add(
            MediaAsset(
                id=second_asset_id,
                record_id=record.id,
                output_index=2,
                media_id=second_id,
                media_type="image",
                name="第二个已交付产物",
                row_version=1,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        manifest = list(record.response_data["media_manifest"])
        manifest[1] = {
            "output_index": 2,
            "asset_id": str(second_asset_id),
            "media_type": "image",
            "saved": True,
        }
        record.response_data = {**record.response_data, "media_manifest": manifest}
    return first_id, second_id


@pytest.mark.parametrize("status", ["running", "failed"])
@pytest.mark.parametrize("first_index", [0, 1])
def test_partial_bind_keeps_first_output_and_other_result_in_private_library(
    db_session, status, first_index
):
    project_id, canvas_id, task_id, _, operation = prepared(db_session, kind="image")
    media_ids = two_partial_images(db_session, task_id, status)
    detail = CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    assert [output["outputIndex"] for output in detail["outputs"]] == [0, 1]
    service = CanvasTaskService(db_session)
    operation.params.output_index = first_index
    first = service.bind(operation)
    assert first["result"]["storageKey"] == f"resource:{media_ids[first_index]}"
    repeated = service.bind(operation.model_copy(update={"op_id": "same-slot-new-operation"}))
    assert repeated["result"]["alreadyBound"]
    other = operation.model_copy(deep=True, update={"op_id": "other-slot"})
    other.params.output_index = 1 - first_index

    with pytest.raises(WorkflowError) as error:
        service.bind(other)

    assert error.value.code == "node_output_mismatch" and error.value.status_code == 409
    document = CanvasService(db_session).read(project_id, canvas_id, private=True)[
        "source_document"
    ]
    assert document["nodes"][0]["metadata"]["storageKey"] == f"resource:{media_ids[first_index]}"
    with db_session.begin():
        results = list(db_session.scalars(select(CanvasResult).order_by(CanvasResult.result_index)))
        assert [item.attachment_status for item in results] == [
            "attached" if index == first_index else "detached" for index in (0, 1)
        ]
        assert db_session.scalar(select(func.count()).select_from(CanvasLibraryAsset)) == 2
        assert db_session.get(MediaFile, media_ids[1 - first_index]).published_at is None


def test_competing_partial_binds_from_separate_sessions_attach_only_one_output(db_session):
    project_id, canvas_id, task_id, _, operation = prepared(db_session, kind="image")
    media_ids = two_partial_images(db_session, task_id, "running")
    CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    gate = Barrier(2)
    engine = db_session.get_bind()

    def bind_output(index):
        other = operation.model_copy(deep=True, update={"op_id": f"concurrent-slot-{index}"})
        other.params.output_index = index
        with Session(engine, expire_on_commit=False, autoflush=False) as session:
            session.info["actor"] = actor()
            gate.wait(timeout=10)
            try:
                return index, CanvasTaskService(session).bind(other)
            except WorkflowError as error:
                return index, error

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(bind_output, (0, 1)))

    successes = [(index, value) for index, value in outcomes if isinstance(value, dict)]
    failures = [value for _, value in outcomes if isinstance(value, WorkflowError)]
    assert len(successes) == len(failures) == 1
    assert failures[0].code == "node_output_mismatch"
    winner = successes[0][0]
    document = CanvasService(db_session).read(project_id, canvas_id, private=True)[
        "source_document"
    ]
    assert document["nodes"][0]["metadata"]["storageKey"] == f"resource:{media_ids[winner]}"


@pytest.mark.parametrize("status", ["running", "failed", "cancelled"])
def test_partial_image_is_projected_and_bound_without_claiming_task_success(db_session, status):
    _, _, task_id, _, op = prepared(db_session, kind="image")
    media_id = partial_image(db_session, task_id, status)
    generation = CanvasGenerationService(db_session, SimpleNamespace())
    detail = generation.detail(task_id)
    assert detail["status"] == status and detail["id"] == str(task_id)
    assert detail["resultState"] == "READY"
    assert detail["outputs"] == [
        {
            "outputIndex": 0,
            "mediaType": "image",
            "materializedAssetId": generated_asset_id(task_id, 0),
        }
    ]
    result = json.loads(detail["resultJson"])
    assert result["images"][0]["outputIndex"] == 0
    assert result["images"][0]["storageKey"] == f"resource:{media_id}"
    assert generation.list()[0]["outputs"] == detail["outputs"]

    service = CanvasTaskService(db_session)
    receipt = service.bind(op)
    metadata = receipt["result"]["node"]["metadata"]
    assert metadata["taskId"] == str(task_id) and metadata["taskStatus"] == status
    assert metadata["assetId"] == detail["outputs"][0]["materializedAssetId"]
    assert metadata["storageKey"] == f"resource:{media_id}"
    assert service.bind(op)["replayed"]
    repeated = service.bind(op.model_copy(update={"op_id": "partial-repeat"}))
    assert (
        repeated["result"]["alreadyBound"]
        and repeated["result"]["storageKey"] == f"resource:{media_id}"
    )


def test_partial_output_replay_after_failure_keeps_bound_media_and_rejects_unsaved_slot(db_session):
    project_id, canvas_id, task_id, _, op = prepared(db_session, kind="image")
    media_id = partial_image(db_session, task_id, "running")
    service = CanvasTaskService(db_session)
    receipt = service.bind(op)
    with db_session.begin():
        task = db_session.get(AsyncTask, task_id)
        task.status = "failed"
        task.next_action = None
        task.finished_at = utcnow()
        task.error = {"code": "download_failed", "message": "其他产物保存失败"}
    detail = CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    assert detail["status"] == "failed" and detail["outputs"][0]["outputIndex"] == 0
    replay = service.bind(op)
    assert replay["replayed"] and replay["result"]["storageKey"] == f"resource:{media_id}"
    assert replay["result"]["historical"]["assetId"] == receipt["result"]["assetId"]
    unsaved = op.model_copy(deep=True, update={"op_id": "partial-missing-slot"})
    unsaved.params.output_index = 1
    with pytest.raises(WorkflowError) as error:
        service.bind(unsaved)
    assert error.value.code == "output_not_ready"
    document = CanvasService(db_session).read(project_id, canvas_id, private=True)[
        "source_document"
    ]
    assert document["nodes"][0]["metadata"]["storageKey"] == f"resource:{media_id}"


@pytest.mark.parametrize("deleted", [True, False])
def test_partial_output_never_overwrites_deleted_or_replaced_node(db_session, deleted):
    project_id, canvas_id, task_id, _, op = prepared(db_session, kind="image")
    partial_image(db_session, task_id, "failed")

    def change(document):
        if deleted:
            document["nodes"] = []
        else:
            document["nodes"][0]["metadata"].update(taskId="999", content="更新的任务")

    edit_document(db_session, project_id, canvas_id, change)
    with pytest.raises(WorkflowError) as error:
        CanvasTaskService(db_session).bind(op)
    assert error.value.code == ("node_deleted" if deleted else "node_task_mismatch")


def test_partial_outputs_and_receipts_remain_private(db_session):
    _, _, task_id, _, op = prepared(db_session, kind="image")
    partial_image(db_session, task_id, "running")
    CanvasTaskService(db_session).bind(op)
    add_user(db_session)
    db_session.info["actor"] = actor(2)
    with pytest.raises(NotFound):
        CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    with pytest.raises(NotFound):
        CanvasTaskService(db_session).bind(op)


@pytest.mark.parametrize("unconfirmed", ["not_saved", "wrong_asset"])
def test_partial_output_without_matching_confirmation_cannot_be_bound(db_session, unconfirmed):
    _, _, task_id, _, op = prepared(db_session, kind="image")
    partial_image(db_session, task_id, "running")
    with db_session.begin():
        record = db_session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        response = dict(record.response_data)
        manifest = [dict(item) for item in response["media_manifest"]]
        if unconfirmed == "not_saved":
            manifest[0].pop("saved")
        else:
            manifest[0]["asset_id"] = str(next_id())
        record.response_data = {**response, "media_manifest": manifest}
    detail = CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    assert detail["status"] == "running" and detail["outputs"] == []
    with pytest.raises(WorkflowError) as error:
        CanvasTaskService(db_session).bind(op)
    assert error.value.code == "output_not_ready"
    with db_session.begin():
        assert db_session.scalar(select(CanvasResult)) is None
        assert db_session.scalar(select(CanvasLibraryAsset)) is None


def test_partial_output_with_another_owner_is_not_delivered_or_bound(db_session):
    _, _, task_id, _, op = prepared(db_session, kind="image")
    media_id = partial_image(db_session, task_id, "running")
    add_user(db_session)
    with db_session.get_bind().begin() as connection:
        connection.execute(
            update(MediaFile.__table__)
            .where(MediaFile.id == media_id)
            .values(created_by=2, updated_by=2)
        )
    db_session.expire_all()
    detail = CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    assert detail["outputs"] == []
    with pytest.raises(WorkflowError) as error:
        CanvasTaskService(db_session).bind(op)
    assert error.value.code == "output_not_ready"


def test_partial_output_from_another_record_is_not_delivered_or_bound(db_session):
    _, _, task_id, _, op = prepared(db_session, kind="image")
    partial_image(db_session, task_id, "running")
    _, _, other_task_id, _, _ = prepared(db_session, kind="image", key="another-project")
    with db_session.begin():
        record = db_session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        other_record = db_session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == other_task_id)
        )
        asset = db_session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        asset_id, other_record_id = asset.id, other_record.id
    with db_session.get_bind().begin() as connection:
        connection.execute(
            update(MediaAsset.__table__)
            .where(MediaAsset.id == asset_id)
            .values(record_id=other_record_id)
        )
    db_session.expire_all()
    detail = CanvasGenerationService(db_session, SimpleNamespace()).detail(task_id)
    assert detail["outputs"] == []
    with pytest.raises(WorkflowError) as error:
        CanvasTaskService(db_session).bind(op)
    assert error.value.code == "output_not_ready"
