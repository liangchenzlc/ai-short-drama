"""Trusted business deliveries and frozen script authority cross native task boundaries."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from tests.integration.standard.assets.test_asset_image_generation import drain
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.integration.standard.assistant.test_agent_questions import QUESTION, answer, execute_next
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_agent_subtasks import (
    SubtaskTransport,
    delegation,
    new_project_task,
    submit_asset_call,
    task_service,
)
from tests.integration.standard.assistant.test_agent_subtasks import (
    task_workspace as task_workspace,
)
from tests.integration.standard.assistant.test_generation_waiting import media_task
from tests.support.assistant_primary import (
    assert_primary_adoptions,
    image_group_operation,
    prepare_primary_subjects,
    primary_operation,
    primary_state,
    selected_primary_catalog,
)
from tests.support.assistant_runtime import calls, tool_result

pytestmark = pytest.mark.integration


def test_root_and_native_children_record_only_their_own_read_observations(task_workspace):
    from tests.integration.standard.assistant.test_global_assistant_tasks import subject_assets

    factory, settings, model_id = task_workspace
    reference = subject_assets(task_workspace)[0]
    with factory() as session:
        manager = task_service(session, settings)
        conversation = manager.create_global_conversation({}, "scoped-working-notes")
        accepted = manager.send_task_message(
            conversation.id,
            {
                "content": "核对人物，并将两个独立观察交给子任务复核",
                "model_config_id": model_id,
                "execution_target": {
                    "mode": "standard",
                    "project_id": reference["project_id"],
                    "workspace_id": reference["workspace_id"],
                },
                "subject_selection": {"expected_input_revision": "0", "subjects": [reference]},
            },
            "scoped-working-notes-input",
        )
    root_note = "ROOT_PRIVATE_NOTE_根观察"
    child_rounds = {"left": 0, "right": 0}
    sources = {}

    def record(body, call_id, note):
        source = tool_result(body, call_id)
        sources[call_id] = source
        if not source.get("receipt_operation_id"):
            return {"text": "读取没有返回真实回执身份，无法记录观察"}
        return calls(
            (
                "record-" + call_id,
                "runtime__record_task_observation",
                {
                    "operation_id": source["receipt_operation_id"],
                    "source_quote": source["subjects"][0]["content"][:80],
                    "note": note,
                },
            )
        )

    def parent(body, number):
        if number == 1:
            return calls(("root-source", "runtime__read_selected_subjects", {}))
        if number == 2:
            return record(body, "root-source", root_note)
        assert root_note in json.dumps(body["messages"], ensure_ascii=False)
        if number == 3:
            return calls(
                *(
                    delegation(name, {"subjects": ["asset:" + reference["id"]]})
                    for name in child_rounds
                )
            )
        assert all(
            "CHILD_PRIVATE_NOTE_" + name not in str(body["messages"]) for name in child_rounds
        )
        return {"text": "根与两个子范围观察均已复核"}

    def child(name, body):
        child_rounds[name] += 1
        assert root_note not in json.dumps(body["messages"], ensure_ascii=False)
        other = "right" if name == "left" else "left"
        assert "CHILD_PRIVATE_NOTE_" + other not in str(body["messages"])
        if child_rounds[name] == 1:
            return calls((name + "-source", "runtime__read_selected_subjects", {}))
        note = "CHILD_PRIVATE_NOTE_" + name
        if child_rounds[name] == 2:
            return record(body, name + "-source", note)
        assert note in json.dumps(body["messages"], ensure_ascii=False)
        return {"text": "子观察已复核"}

    transport = SubtaskTransport([], child_reply=child, parent_reply=parent)
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    assert sources["root-source"].get("receipt_operation_id"), sources["root-source"]
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        notes = session.get(AgentTask, accepted.task.id).effective_state["working_set"]["items"]
        assert len(notes) == 3 and len({item["scope_id"] for item in notes}) == 3
        assert {item["note"] for item in notes} == {
            root_note,
            "CHILD_PRIVATE_NOTE_left",
            "CHILD_PRIVATE_NOTE_right",
        }
    assert child_rounds == {"left": 3, "right": 3}


@pytest.mark.parametrize("child_scope", [False, True], ids=["root", "child"])
def test_saved_business_identity_survives_runtime_rebuild_and_reads_original_results(
    task_workspace, child_scope
):
    from short_drama.domain import Asset
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation

    project_id, targets = prepare_primary_subjects(task_workspace, names=("真实保存身份",))
    accepted, _ = new_project_task(task_workspace, project_id=project_id, subjects=targets)
    factory, settings, _ = task_workspace
    catalog = selected_primary_catalog(factory, accepted, targets[0])
    before = primary_state(factory, catalog)
    saved = {}

    def save_and_read(body):
        completed = {item["tool_call_id"] for item in body["messages"] if item["role"] == "tool"}
        if "read-group" in completed:
            saved["receipt"] = tool_result(body, "read-receipt")
            saved["group"] = tool_result(body, "read-group")
            return {"text": "已按原保存身份核对真实成果"}
        if "question" in completed:
            saved["restored"] = tool_result(body, "adopt")
            source_id = saved["restored"]["receipt_operation_id"]
            return calls(
                (
                    "read-receipt",
                    "runtime__read_operation_receipt",
                    {"operation_id": source_id, "include_result": True, "character_limit": 6000},
                ),
                image_group_operation(catalog, call_id="read-group"),
            )
        if "adopt" in completed:
            saved["created"] = tool_result(body, "adopt")
            if not saved["created"].get("receipt_operation_id"):
                return {"text": "保存结果未交付可读取的原操作身份"}
            return calls(("question", "runtime__ask_user", QUESTION))
        return calls(primary_operation(catalog))

    def parent(body, _number):
        if not child_scope:
            return save_and_read(body)
        if not any(
            item["role"] == "tool" and item["tool_call_id"] == "creator"
            for item in body["messages"]
        ):
            return calls(delegation("creator", {"subjects": ["asset:" + str(targets[0].id)]}))
        saved["delivery"] = tool_result(body, "creator")
        return {"text": "父已收到原子业务身份"}

    def transport():
        return SubtaskTransport(
            [], child_reply=lambda _name, body: save_and_read(body), parent_reply=parent
        )

    runtime_for(factory, settings, transport()).execute(accepted.run.id, 1)
    assert saved["created"].get("receipt_operation_id"), saved["created"]
    source_id = saved["created"]["receipt_operation_id"]
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "waiting_input", run.error
        operation = session.scalar(
            select(AgentOperation)
            .join(AgentToolCall, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(AgentOperation.run_id == run.id, AgentToolCall.provider_call_id == "adopt")
        )
        assert operation.status == "succeeded" and source_id == str(operation.id)
        assert saved["created"]["business_invocation_id"] == str(operation.business_invocation_id)
        assert operation.business_invocation_id != operation.id
        business = session.get(BusinessToolInvocation, operation.business_invocation_id)
        assert business.status == "succeeded" and business.source == "assistant"
        asset = session.scalar(select(Asset).where(Asset.project_id == int(project_id)))
        assert asset.name == "真实保存身份"
        asset_id = str(asset.id)
        assert saved["created"]["result_refs"][0]["id"] == asset_id
        question_id = session.scalar(
            select(AgentOperation.id).where(
                AgentOperation.run_id == run.id, AgentOperation.tool_name == "runtime__ask_user"
            )
        )

    answer(factory, settings, question_id)
    execute_next(task_workspace, accepted, transport())
    assert saved["restored"] == saved["created"]
    receipt = saved["receipt"]["receipt"]
    assert receipt["id"] == source_id and receipt["outcome"] == "succeeded"
    assert receipt["result_refs"][0]["id"] == asset_id
    page = saved["receipt"]["result_page"]
    assert page["next_offset"] is None and page["total_characters"] == len(page["content"])
    result = json.loads(page["content"])
    assert result == saved["created"]
    assert result["project_id"] == project_id and result["receipt_operation_id"] == source_id
    assert result["business_invocation_id"] != source_id
    group = json.loads(saved["group"]["content"])
    assert group["target_id"] == asset_id and group["groups"][0]["primary_index"] == 1
    with factory() as session:
        assert session.get(AgentRun, accepted.run.id).status == "succeeded"
        read = session.scalar(
            select(AgentOperation)
            .join(AgentToolCall, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(
                AgentOperation.run_id == accepted.run.id,
                AgentToolCall.provider_call_id == "read-receipt",
            )
        )
        assert read.status == "succeeded" and str(read.id) != source_id
        assert read.result["receipt_operation_id"] == str(read.id)
        assert read.result["receipt"]["id"] == source_id
        assert read.result["result_page"] == page
        writes = session.scalars(
            select(AgentOperation).where(
                AgentOperation.run_id == accepted.run.id,
                AgentOperation.tool_name == "workbench__set_image_group_primary",
            )
        ).all()
        assert len(writes) == 1 and str(writes[0].id) == source_id
        assert (
            len(session.scalars(select(Asset).where(Asset.project_id == int(project_id))).all())
            == 1
        )
        if child_scope:
            expected = [
                {"operation_id": source_id, "tool_name": "workbench__set_image_group_primary"}
            ]
            assert saved["delivery"]["business_receipts"] == expected
            delegated = session.scalar(
                select(AgentOperation).where(
                    AgentOperation.run_id == accepted.run.id, AgentOperation.tool_name == "task"
                )
            )
            assert delegated.result["business_receipts"] == expected
            assert delegated.scope_id != writes[0].scope_id
    assert_primary_adoptions(factory, accepted, catalog, before)


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_child_business_delivery_can_be_read_updated_and_explicitly_handed_on(task_workspace, kind):
    project_id, targets = prepare_primary_subjects(task_workspace, kind=kind, image_count=2)
    accepted, _ = new_project_task(
        task_workspace, project_id=project_id, subjects=targets, kind=kind
    )
    factory, settings, _ = task_workspace
    catalog = selected_primary_catalog(factory, accepted, targets[0])
    before = primary_state(factory, catalog)
    assert (
        catalog["groups"][0]["items"][0]["media_id"] != catalog["groups"][0]["items"][1]["media_id"]
    )
    saved = {}

    def parent(body, number):
        if number == 1:
            return calls(delegation("creator", {"subjects": [kind + ":" + str(targets[0].id)]}))
        if number == 2:
            delivery = tool_result(body, "creator")
            saved["delivery"] = delivery
            if not delivery.get("business_receipts"):
                return {"text": "父任务尚未收到可信业务交付"}
            saved["source"] = delivery["business_receipts"][0]["operation_id"]
            saved["reference"] = next(ref for ref in delivery["result_refs"] if ref["kind"] == kind)
            return calls(
                (
                    "read-delivery",
                    "runtime__read_operation_receipt",
                    {
                        "operation_id": saved["source"],
                        "include_result": True,
                        "character_limit": 6000,
                    },
                ),
                ("receipt", "runtime__read_operation_receipt", {"operation_id": saved["source"]}),
                image_group_operation(catalog),
            )
        if number == 3:
            assert "error" not in tool_result(body, "read-delivery"), body
            assert "error" not in tool_result(body, "receipt"), body
            assert tool_result(body, "receipt")["receipt"]["id"] == saved["source"]
            raw = tool_result(body, "read-delivery")
            assert raw["receipt"]["id"] == saved["source"]
            assert raw["result_page"]["next_offset"] is None
            assert json.loads(raw["result_page"]["content"]) == saved["created"]
            current = {
                "project_id": project_id,
                **json.loads(tool_result(body, "group")["content"]),
            }
            return calls(primary_operation(current, item_index=1, call_id="update"))
        if number == 4:
            assert "error" not in tool_result(body, "update")
            return calls(image_group_operation(catalog, call_id="updated-group"))
        if number == 5:
            saved["current"] = {
                "project_id": project_id,
                **json.loads(tool_result(body, "updated-group")["content"]),
            }
            return calls(
                delegation("receiver", {"subjects": [kind + ":" + saved["reference"]["id"]]}),
                delegation("unhanded"),
            )
        saved["receiver"] = tool_result(body, "receiver")
        return {"text": "已接续子业务成果"}

    def child(name, body):
        if any(message["role"] == "tool" for message in body["messages"]):
            if name == "receiver":
                saved["selected"] = tool_result(body, "selected")
                saved["received_group"] = tool_result(body, "received-group")
            if name == "creator":
                saved["created"] = tool_result(body, "adopt")
            return {"text": "交付完成"}
        if name == "creator":
            return calls(primary_operation(catalog))
        if name == "receiver":
            return calls(
                ("selected", "runtime__read_selected_subjects", {}),
                image_group_operation(catalog, call_id="received-group"),
            )
        return calls(
            primary_operation(saved["current"], call_id="stolen-update"),
            (
                "stolen-receipt",
                "runtime__read_operation_receipt",
                {"operation_id": saved["source"]},
            ),
        )

    transport = SubtaskTransport([], child_reply=child, parent_reply=parent)
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        facts = session.execute(
            select(AgentToolCall.provider_call_id, AgentOperation.status, AgentOperation.error)
            .join(AgentOperation, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(AgentOperation.run_id == run.id)
        ).all()
        assert run.status == "succeeded", (run.error, facts)
    assert len(saved["delivery"].get("business_receipts", [])) == 1, saved["delivery"]
    assert "error" not in saved["receiver"], saved["receiver"]
    assert saved["selected"]["subjects"][0]["id"] == str(targets[0].id)
    received = json.loads(saved["received_group"]["content"])
    assert received["target_id"] == str(targets[0].id)
    assert received["groups"][0]["primary_index"] == 2
    assert (
        received["groups"][0]["items"][1]["media_id"]
        == catalog["groups"][0]["items"][1]["media_id"]
    )
    with factory() as session:
        read = session.scalar(
            select(AgentOperation)
            .join(AgentToolCall, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(AgentToolCall.provider_call_id == "read-delivery")
        )
        assert read.status == "succeeded" and str(read.id) != saved["source"]
        assert read.result["receipt_operation_id"] == str(read.id)
        assert read.result["receipt"]["id"] == saved["source"]
        stolen = session.scalar(
            select(AgentOperation)
            .join(AgentToolCall, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(AgentToolCall.provider_call_id == "stolen-receipt")
        )
        assert stolen.status == "failed"
        updates = session.scalars(
            select(AgentOperation)
            .join(AgentToolCall, AgentOperation.tool_call_id == AgentToolCall.id)
            .where(AgentToolCall.provider_call_id.in_(["update", "stolen-update"]))
        ).all()
        assert sorted(row.status for row in updates) == ["failed", "succeeded"]
        assert next(row for row in updates if row.status == "failed").error["code"] == "not_found"
        assert session.get(AgentRun, accepted.run.id).status == "succeeded"
    assert_primary_adoptions(factory, accepted, catalog, before, indices=(0, 1))


def test_child_generation_delivery_authorizes_parent_query_wait_and_result_read(flow):
    from short_drama.agent.coordinator.media_runtime import collect_media_results
    from short_drama.domain import AsyncTask

    workspace, accepted, catalog, before = primary_media_task(flow)
    factory, settings, _ = workspace
    saved = {}

    def child(_name, body):
        last = next((item for item in reversed(body["messages"]) if item["role"] == "tool"), None)
        if last is None:
            return calls(primary_operation(catalog))
        if last["tool_call_id"] == "adopt":
            saved["asset"] = tool_result(body, "adopt")["result_refs"][0]["id"]
            return submit_asset_call(flow, body)
        return {"text": "生成已受理，交给父助手等待"}

    def parent(body, number):
        if number == 1:
            return calls(delegation("generator", {"subjects": ["asset:" + catalog["target_id"]]}))
        if number == 2:
            delivery = tool_result(body, "generator")
            saved["delivery"] = delivery
            submitted = next(
                (
                    item
                    for item in delivery.get("business_receipts", [])
                    if item["tool_name"] == "workbench__submit_generation_batch"
                ),
                None,
            )
            if submitted is None:
                return {"text": "父任务尚未收到生成受理交付"}
            return calls(
                (
                    "admission",
                    "runtime__read_operation_receipt",
                    {"operation_id": submitted["operation_id"]},
                )
            )
        if number == 3:
            result = tool_result(body, "admission")
            assert "error" not in result, result
            saved["generation"] = next(
                ref["id"] for ref in result["receipt"]["result_refs"] if ref["kind"] == "generation"
            )
            return calls(
                (
                    "status",
                    "workbench__get_generation_status",
                    {"project_id": str(flow.project.id), "generation_ids": [saved["generation"]]},
                ),
                ("wait", "runtime__wait_generation", {"generation_ids": [saved["generation"]]}),
            )
        if number == 4:
            assert tool_result(body, "wait")["items"][0]["result_refs"]
            return calls(
                (
                    "images",
                    "workbench__read_image_group",
                    {
                        "project_id": str(flow.project.id),
                        "target_kind": "asset",
                        "target_id": saved["asset"],
                    },
                )
            )
        assert "error" not in tool_result(body, "images")
        return {"text": "已接收真实生成成果"}

    runtime_for(
        factory, settings, SubtaskTransport([], child_reply=child, parent_reply=parent)
    ).execute(accepted.run.id, 1)
    assert_primary_adoptions(factory, accepted, catalog, before)
    assert any(
        item["tool_name"] == "workbench__submit_generation_batch"
        for item in saved["delivery"].get("business_receipts", [])
    ), saved["delivery"]
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "waiting_generation", run.error
        status = session.scalar(
            select(AgentOperation).where(
                AgentOperation.tool_name == "workbench__get_generation_status"
            )
        )
        assert status.status == "succeeded", status.error
        assert len(session.scalars(select(AsyncTask)).all()) == 1
    assert drain(flow, int(saved["generation"])) == "succeeded"
    assert collect_media_results(factory, settings) == 1
    # 新 Worker 只需取回已保存的父等待，不再运行子业务操作。
    resumed_round = [3]

    def resumed_parent(body, _number):
        resumed_round[0] += 1
        return parent(body, resumed_round[0])

    resumed = SubtaskTransport(
        [], child_reply=lambda *_: pytest.fail("已完成子图被重复执行"), parent_reply=resumed_parent
    )
    execute_next(workspace, accepted, resumed)
    with factory() as session:
        assert session.get(AgentRun, accepted.run.id).status == "succeeded"
        assert len(session.scalars(select(AsyncTask)).all()) == 1
    assert len(flow.provider.calls) == 1


def primary_media_task(flow, *, image_count=1):
    _, targets = prepare_primary_subjects(
        (flow.factory, flow.settings, None),
        project_id=flow.project.id,
        image_count=image_count,
        settings=flow.settings,
        storage=flow.storage,
    )
    workspace, accepted = media_task(flow, subjects=targets)
    catalog = selected_primary_catalog(workspace[0], accepted, targets[0])
    return workspace, accepted, catalog, primary_state(workspace[0], catalog)


@pytest.mark.parametrize("media", [False, True])
def test_new_run_after_stop_inherits_delivered_child_business_facts(flow, media):
    from short_drama.domain import Asset, AsyncTask
    from tests.support.assistant_runtime import RuntimeTransport

    workspace, accepted, catalog, before = primary_media_task(flow, image_count=1 if media else 2)
    factory, settings, _model = workspace
    saved = {}

    def child(_name, body):
        last = next((item for item in reversed(body["messages"]) if item["role"] == "tool"), None)
        if last is None:
            return calls(primary_operation(catalog))
        if last["tool_call_id"] == "adopt" and media:
            return submit_asset_call(flow, body)
        return {"text": "已交付真实业务收据"}

    def parent(body, number):
        if number == 1:
            return calls(delegation("saved-child", {"subjects": ["asset:" + catalog["target_id"]]}))
        saved["delivery"] = tool_result(body, "saved-child")
        receipts = saved["delivery"]["business_receipts"]
        saved["source"] = next(
            item["operation_id"]
            for item in receipts
            if item["tool_name"]
            == (
                "workbench__submit_generation_batch"
                if media
                else "workbench__set_image_group_primary"
            )
        )
        with factory() as session:
            task_service(session, settings).control_task(
                accepted.task.id, {"kind": "stop"}, uuid4().hex
            )
        return {"text": "停止后的迟到文本"}

    runtime_for(
        factory,
        settings,
        SubtaskTransport(
            [],
            child_reply=child,
            parent_reply=parent,
        ),
    ).execute(accepted.run.id, 1)
    assert_primary_adoptions(factory, accepted, catalog, before)
    with factory() as session:
        assert session.get(AgentRun, accepted.run.id).status == "cancelled"
        operation = session.get(AgentOperation, int(saved["source"]))
        assert operation.status == "succeeded"
        asset = session.scalar(select(Asset).where(Asset.project_id == flow.project.id))
        reference = {"id": str(asset.id), "row_version": str(asset.row_version)}
        if media:
            saved["generation"] = operation.result["items"][0]["generation_id"]
        conversation_id = accepted.task.conversation_id
    if media:
        assert drain(flow, int(saved["generation"])) == "succeeded"
    with factory() as session:
        continued = task_service(session, settings).send_task_message(
            conversation_id,
            {
                "task_id": accepted.task.id,
                "content": "继续处理刚才子任务已交付的成果，不要重新受理",
                "confirm_unknown": True,
            },
            uuid4().hex,
        )
    assert continued.task.id == accepted.task.id and continued.run.id != accepted.run.id

    def followup(body):
        if media:
            return calls(
                (
                    "status",
                    "workbench__get_generation_status",
                    {
                        "project_id": str(flow.project.id),
                        "generation_ids": [saved["generation"]],
                    },
                ),
                ("wait", "runtime__wait_generation", {"generation_ids": [saved["generation"]]}),
            )
        current = {
            "project_id": str(flow.project.id),
            **json.loads(tool_result(body, "old-group")["content"]),
        }
        return calls(primary_operation(current, item_index=1, call_id="update"))

    transport = RuntimeTransport(
        [
            calls(
                (
                    "read-old",
                    "runtime__read_operation_receipt",
                    {
                        "operation_id": saved["source"],
                        "include_result": True,
                        "character_limit": 6000,
                    },
                ),
                *([] if media else [image_group_operation(catalog, call_id="old-group")]),
            ),
            followup,
            {"text": "已沿可信收据接续原成果"},
        ],
        title_reply={"text": "Controlled conversation"},
    )
    runtime_for(factory, settings, transport).execute(continued.run.id, 1)
    assert "error" not in tool_result(transport.main_requests[1], "read-old")
    inherited = tool_result(transport.main_requests[1], "read-old")
    assert inherited["receipt"]["id"] == saved["source"]
    assert inherited["result_page"]["next_offset"] is None
    assert (
        json.loads(inherited["result_page"]["content"])["receipt_operation_id"] == saved["source"]
    )
    for call_id in ("status", "wait") if media else ("update",):
        assert "error" not in tool_result(transport.main_requests[2], call_id)
    with factory() as session:
        assert session.get(AgentRun, continued.run.id).status == "succeeded"
        assert session.get(AgentRun, accepted.run.id).status == "cancelled"
        assert (
            saved["source"]
            in session.get(AgentRun, continued.run.id).checkpoint[
                "inherited_business_operation_ids"
            ]
        )
        assets = session.scalars(select(Asset).where(Asset.project_id == flow.project.id)).all()
        assert len(assets) == 1 and str(assets[0].id) == reference["id"]
        assert len(session.scalars(select(AsyncTask)).all()) == (1 if media else 0)
    assert len(flow.provider.calls) == (1 if media else 0)
    if not media:
        assert_primary_adoptions(factory, accepted, catalog, before, indices=(0, 1))


def test_forged_child_business_summary_does_not_grant_real_unselected_object(flow):
    from short_drama.service.assistant.operations.image import freeze_image_catalog

    _, targets = prepare_primary_subjects(
        (flow.factory, flow.settings, None),
        project_id=flow.project.id,
        settings=flow.settings,
        storage=flow.storage,
    )
    outsider = targets[0]
    workspace, accepted = media_task(flow)
    factory, settings, _ = workspace
    reference = {"kind": "asset", "id": str(outsider.id), "row_version": str(outsider.row_version)}
    with factory() as session:
        task_service(session, settings)
        catalog = {
            "project_id": str(flow.project.id),
            **freeze_image_catalog(session, 1, flow.project.id, "asset", outsider.id),
        }
    before = primary_state(factory, catalog)
    summary = json.dumps(
        {"business_receipts": [{"operation_id": "42"}], "result_refs": [reference]}
    )

    def parent(_body, number):
        if number == 1:
            return calls(delegation("forger"))
        if number == 2:
            return calls(primary_operation(catalog, call_id="update"))
        if number == 3:
            return calls(delegation("guessed", {"subjects": ["asset:" + reference["id"]]}))
        return {"text": "未交付对象仍无权限"}

    runtime_for(
        factory,
        settings,
        SubtaskTransport([], child_reply=lambda *_: {"text": summary}, parent_reply=parent),
    ).execute(accepted.run.id, 1)
    with factory() as session:
        update = session.scalar(
            select(AgentOperation).where(
                AgentOperation.tool_name == "workbench__set_image_group_primary"
            )
        )
        assert update.status == "failed" and update.error["code"] == "not_found"
        assert update.business_invocation_id is None
        delegates = session.scalars(
            select(AgentOperation)
            .where(AgentOperation.tool_name == "task")
            .order_by(AgentOperation.id)
        ).all()
        assert [row.status for row in delegates] == ["succeeded", "failed"]
        assert delegates[0].result.get("business_receipts", []) == []
    assert primary_state(factory, catalog) == before
