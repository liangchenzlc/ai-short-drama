"""正式图受理、原生Worker和持久业务采用；模型与媒体供应商均受控。"""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from short_drama.domain import AIGenerationRecord, AsyncTask
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.domain.canvas.document.canvas import CanvasNode
from short_drama.service.base import utcnow
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    canvas_media_flow,
    dialogue_audio_flow,
    drain_assistant_media,
    media_tool_run,
    media_worker,
    shot_video_flow,
    task_service,
    voice_design_flow,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)
from tests.support.assistant_tools import scope_graph

pytestmark = pytest.mark.integration


def submitted(flow):
    with flow.factory() as session:
        operation = session.get(AgentOperation, flow.operation_id)
        assert operation.status == "succeeded", operation.error
        assert operation.result["admitted"] and not operation.result["settled"]
        assert session.scalar(select(func.count()).select_from(AgentMediaRequest)) == 0
        return deepcopy(operation.result)


def status(flow):
    receipt = submitted(flow)
    _, _, operations = scope_graph(
        (flow.factory, flow.settings, None),
        flow.accepted,
        [
            (
                "status",
                "workbench__get_generation_status",
                {
                    "project_id": flow.reference["project_id"],
                    "generation_ids": [item["generation_id"] for item in receipt["items"]],
                },
            )
        ],
        context=flow.context,
    )
    assert operations[-1].status == "succeeded", operations[-1].error
    with flow.factory() as session:
        assert session.get(AgentOperation, flow.operation_id).result == receipt
    return operations[-1].result


@pytest.mark.parametrize("kind", ["voice", "sound"])
def test_standard_audio_requests_are_unavailable_without_native_tasks(task_workspace, kind):
    flow = {"voice": voice_design_flow, "sound": dialogue_audio_flow}[kind](task_workspace)
    with flow.factory() as session:
        operation = session.get(AgentOperation, flow.operation_id)
        assert (
            operation.status == "failed"
            and operation.error["code"] == "assistant_standard_media_only"
        )
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(AgentMediaRequest)) == 0


def test_standard_shot_video_is_admitted_with_its_explicit_reference(task_workspace):
    flow = shot_video_flow(task_workspace)
    (item,) = submitted(flow)["items"]
    with flow.factory() as session:
        request = session.get(AsyncTask, int(item["generation_id"]))
        assert request is not None
        record = session.scalar(select(AIGenerationRecord))
        assert record.request_data["input"]["reference_media_ids"] == [int(flow.image["media_id"])]


@pytest.mark.parametrize("allowed", [True, False])
def test_sent_canvas_media_uses_current_workbench_permission(task_workspace, allowed):
    from short_drama.domain import CanvasResult, CanvasTaskBinding, MediaAsset
    from short_drama.service.assistant.operations.media import _generation_status
    from short_drama.service.assistant.settings.preferences import AssistantSettingsService

    flow = canvas_media_flow(task_workspace)
    receipt = submitted(flow)
    provider, worker = media_worker(flow)
    task_id = int(receipt["items"][0]["generation_id"])
    with flow.factory() as session:
        version = session.get(AsyncTask, task_id).message_version
    worker.execute(task_id, version)
    assert len(provider.calls) == 1
    with flow.factory() as session:
        task_service(session, flow.settings)
        service = AssistantSettingsService(session, flow.settings)
        current = service.get_settings()
        if not allowed:
            service.update_settings(
                {"settings_version": str(current.settings_version), "workbench_enabled": False}
            )
        node = session.scalar(select(CanvasNode).where(CanvasNode.node_key == flow.reference["id"]))
        before_node = deepcopy(node.content_json), node.row_version
    drain_assistant_media(flow, worker)
    with flow.factory() as session:
        native = session.get(AsyncTask, task_id)
        assert native.status == "succeeded", native.error
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task_id)
        )
        output = session.scalar(select(MediaAsset).where(MediaAsset.record_id == record.id))
        assert output.media_id and record.response_data["business_adoption"]["adopted"] is allowed
        operation = session.get(AgentOperation, flow.operation_id)
        assert operation.result == receipt
        assert bool(operation.changes) is allowed
        result = session.scalar(
            select(CanvasResult)
            .join(CanvasTaskBinding, CanvasTaskBinding.id == CanvasResult.task_binding_id)
            .where(CanvasTaskBinding.async_task_id == task_id)
        )
        assert result.media_id == output.media_id
        assert result.attachment_status == ("attached" if allowed else "detached")
        projection = _generation_status(
            session,
            native,
            record,
            None,
            [{"media_id": str(output.media_id), "output_index": 1}],
        )
        assert projection["status"] == projection["generation_status"] == "succeeded"
        assert projection["result_refs"][0]["status"] == "succeeded"
        node = session.scalar(select(CanvasNode).where(CanvasNode.node_key == flow.reference["id"]))
        assert ((node.content_json, node.row_version) != before_node) is allowed


def test_generated_reference_origin_is_rechecked_before_next_native_paid_send(task_workspace):
    flow = canvas_media_flow(task_workspace, nodes=2, target_indices=[0])
    first = submitted(flow)
    _, worker = media_worker(flow)
    drain_assistant_media(flow, worker)
    saved = status(flow)
    media_id = saved["items"][0]["result_refs"][0]["media_id"]
    target = flow.references[1]
    with flow.factory() as session:
        task = session.get(AgentTask, flow.accepted.task.id)
        frozen = next(
            item for item in task.context_snapshot["subjects"] if item["id"] == target["id"]
        )
    request = {
        **flow.body["requests"][0],
        "target_id": target["id"],
        "row_version": target["revision"],
        "private_revision": frozen["write_versions"]["private_revision"],
        "reference_media_ids": [media_id],
    }
    _, _, operations = scope_graph(
        task_workspace,
        flow.accepted,
        [("followup", "workbench__submit_generation_batch", {**flow.body, "requests": [request]})],
        context=flow.context,
    )
    operation = operations[-1]
    assert operation.status == "succeeded", operation.error
    with flow.factory.begin() as session:
        origin = session.scalar(select(CanvasNode).where(CanvasNode.node_key == "original-a"))
        origin.archived_at = utcnow()
    next_flow = SimpleNamespace(**{**vars(flow), "operation_id": operation.id})
    provider, next_worker = media_worker(next_flow)
    drain_assistant_media(next_flow, next_worker)
    assert provider.calls == []
    with flow.factory() as session:
        native = session.get(AsyncTask, int(operation.result["items"][0]["generation_id"]))
        assert native.status in {"cancelled", "failed"}
        assert native.error["code"] == "assistant_generation_reference_changed"
        assert session.get(AgentOperation, flow.operation_id).result == first


def test_media_catalog_uses_owned_real_versions_and_bounded_pages(task_workspace):
    from short_drama.domain import AIModelConfig
    from short_drama.domain.identity.accounts.user import User
    from tests.integration.standard.assistant.test_global_assistant_tasks import task_actor
    from tests.support.model_config import ModelConfigFixture as AIModelConfigService

    flow = media_tool_run(task_workspace)
    with flow.factory() as session:
        task_service(session, flow.settings)
        extra = AIModelConfigService(session).create(
            {
                "service_type": "image",
                "name": "Second image fixture",
                "model_key": "fixture",
                "provider": "ark",
                "base_url": "https://ark.cn-beijing.volces.com/api/v3",
            }
        )
    with flow.factory.begin() as session:
        session.get(AIModelConfig, extra.id).row_version = 7
        session.get(
            AIModelConfig, extra.id
        ).connection.api_key_cipher = "test-only-private-credential"
        session.add(
            User(
                id=2,
                username="catalog-other",
                display_name="Other",
                email="other@example.test",
                password_hash="test-only",
                status="active",
                email_verified_at=utcnow(),
                created_at=utcnow(),
            )
        )
    with flow.factory() as session:
        session.info["actor"] = task_actor(2)
        foreign = AIModelConfigService(session).create(
            {
                "service_type": "image",
                "name": "Foreign image",
                "model_key": "foreign",
                "provider": "ark",
                "base_url": "https://model.invalid/private",
            }
        )
    _, transport, operations = scope_graph(
        task_workspace,
        flow.accepted,
        [
            ("catalog-1", "runtime__describe_creation_target", {"model_limit": 1}),
            (
                "catalog-2",
                "runtime__describe_creation_target",
                {"model_limit": 1, "model_offset": 1},
            ),
            ("catalog-limit", "runtime__describe_creation_target", {"model_limit": 21}),
        ],
        context=flow.context,
    )
    first, second, invalid = operations
    assert first.status == second.status == "succeeded"
    assert first.result["image_models"] == [
        {
            "id": flow.model_config_id,
            "name": "Assistant image fixture",
            "model_key": "fixture",
            "row_version": "1",
        }
    ]
    assert first.result["next_model_offset"] == 1
    assert second.result["image_models"][0]["id"] == str(extra.id)
    assert second.result["image_models"][0]["row_version"] == "7"
    assert second.result["next_model_offset"] is None and invalid.status == "failed"
    delivered = json.dumps(transport.main_requests, ensure_ascii=False)
    assert str(foreign.id) not in delivered and "test-only-private-credential" not in delivered
    assert "base_url" not in str(first.result) and "apikey" not in str(first.result)
