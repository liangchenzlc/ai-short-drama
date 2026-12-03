"""Current context directories follow accepted inputs in the real agent graph."""

import asyncio
import hashlib
import json
from io import BytesIO
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from sqlalchemy import select

from short_drama.agent.gateway.contracts import AgentGatewayError
from short_drama.agent.runtime.agent import build_agent
from short_drama.agent.runtime.middleware import ContextMiddleware, SkillSummarizationMiddleware
from short_drama.core.time import utcnow
from short_drama.domain import Episode, Project
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall, AgentTurn
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.service.assistant.context.attachment import AgentAttachmentService
from short_drama.service.assistant.execution.tools import AgentToolExecutionService
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assistant.test_agent_context_compaction import runtime
from tests.integration.standard.assistant.test_agent_runtime import runtime_for
from tests.integration.standard.assistant.test_creative_assistant import (
    execute as execute_creative,
)
from tests.integration.standard.assistant.test_creative_assistant import (
    script_ref,
    send,
    setup_episodes,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import new_task, task_service
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)
from tests.support.assistant_model import ScriptedModel
from tests.support.assistant_primary import prepare_primary_subjects, primary_references
from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result

pytestmark = pytest.mark.integration


def task_directory(request):
    entries = [
        json.loads(message["content"])
        for message in request["messages"]
        if isinstance(message.get("content"), str) and message["content"].startswith('{"task_id":')
    ]
    assert len(entries) == 1
    return entries[0]


def test_creative_text_attachments_follow_the_chat_across_tasks_and_pages(
    task_workspace, monkeypatch
):
    from short_drama.agent.context import graph
    from short_drama.agent.context.attachments import TEXT_ATTACHMENT_INDEX

    monkeypatch.setattr(graph, "TEXT_ATTACHMENT_PAGE", 1)
    factory, settings, _ = task_workspace
    project, first, second, conversation = setup_episodes(task_workspace)
    original_answer = "林夏在药房工作。"
    long_text = (
        original_answer
        + "\n"
        + "客人只登记桌椅，不记录人物。\n" * 600
        + "林夏第一次没有回家，是为了守住账本。\n"
        + "客人只登记桌椅，不记录人物。\n" * 300
        + "备用证据：LATE-Q5Z3。"
    )
    with factory() as session:
        service = task_service(session, settings)
        attachments = AgentAttachmentService(session, settings)
        short = attachments.upload(
            conversation.id, BytesIO(original_answer.encode()), "人物小传.txt", "short"
        )
        long = attachments.upload(
            conversation.id, BytesIO(long_text.encode()), "情节记录.txt", "long"
        )
        pending = attachments.upload(
            conversation.id, BytesIO(b"UNSENT-FILE"), "未发送.txt", "pending"
        )
        another_chat = service.create_global_conversation({"project_id": project.id}, "elsewhere")

    first_turn = send(
        task_workspace,
        project,
        conversation,
        "start",
        "林夏在哪工作？",
        active=script_ref(project, first),
        attachment_ids=[short.id, long.id],
    )
    initial = execute_creative(
        task_workspace, first_turn, {"action": "read"}, {"text": original_answer}
    ).main_requests[1]
    assert "守住账本" not in json.dumps(initial, ensure_ascii=False)

    followup = send(
        task_workspace,
        project,
        conversation,
        "followup",
        "她第一次为什么没有回家？",
        active=script_ref(project, second),
        attachment_selection={"expected_input_revision": "0", "retain_ids": []},
    )
    assert followup.task.id != first_turn.task.id
    read = "runtime__read_resource"
    transport = execute_creative(
        task_workspace,
        followup,
        {"action": "read"},
        calls(("enable", "runtime__enable_tools", {"names": [read]})),
        calls(
            (
                "directory",
                read,
                {"ref_id": TEXT_ATTACHMENT_INDEX, "purpose": "找前文资料", "offset": 1},
            )
        ),
        calls(
            (
                "read",
                read,
                {"ref_id": str(long.id), "purpose": "核对原因", "offset": len(long_text) - 50},
            )
        ),
        {"text": "她是为了守住账本。"},
    )
    request = transport.main_requests[1]  # First answer-model call, after intent routing.
    directory = task_directory(request)
    assert [item["ref_id"] for item in directory["resources"]] == [str(long.id)]
    assert directory["attachment_evidence"]["more_files"] == {
        "ref_id": TEXT_ATTACHMENT_INDEX,
        "offset": 1,
    }
    listed = tool_result(transport.main_requests[-2], "directory")
    assert [item["ref_id"] for item in listed["text_files"]] == [str(short.id)]
    assert listed["next_offset"] is None
    assert str(pending.id) not in json.dumps(request, ensure_ascii=False)
    assert original_answer in [message["content"] for message in request["messages"]]
    assert "为了守住账本" in json.dumps(request, ensure_ascii=False)
    assert "LATE-Q5Z3" not in json.dumps(request, ensure_ascii=False)
    assert "LATE-Q5Z3" in tool_result(transport.main_requests[-1], "read")["content"]
    assert "workbench__apply_standard_patch" not in {
        tool["function"]["name"] for tool in transport.main_requests[-1]["tools"]
    }

    with factory() as session:
        task_service(session, settings)
        AgentAttachmentService(session, settings).delete(conversation.id, long.id)
        receipt = session.scalar(
            select(AgentToolCall)
            .join(AgentTurn, AgentTurn.id == AgentToolCall.turn_id)
            .where(AgentTurn.run_id == followup.run.id, AgentToolCall.provider_call_id == "read")
        )
        assert f"attachment:{long.id}" in receipt.result["source_context"]["subject_keys"]
        assert session.get(Episode, first.id).script == first.script
        assert session.get(Episode, second.id).script == second.script

    for chat, key, expected in (
        (another_chat, "other", set()),
        (conversation, "removed", {str(short.id)}),
    ):
        turn = send(
            task_workspace,
            project,
            chat,
            key,
            "再说一下那件事。",
            active=script_ref(project, second),
        )
        routing, answer = execute_creative(
            task_workspace,
            turn,
            {"action": "read"},
            {"text": "没有可确认的新线索。"},
        ).main_requests
        assert {item["ref_id"] for item in task_directory(answer)["resources"]} == expected
        assert "守住账本" not in json.dumps(routing, ensure_ascii=False)
        assert "守住账本" not in json.dumps(answer, ensure_ascii=False)


def test_deleted_text_is_rechecked_at_model_entry(task_workspace, monkeypatch):
    factory, settings, _ = task_workspace
    project, first, second, conversation = setup_episodes(task_workspace)
    marker = "PRE-CALL-WITHDRAWAL-Z9"
    with factory() as session:
        task_service(session, settings)
        attachment = AgentAttachmentService(session, settings).upload(
            conversation.id, BytesIO(marker.encode()), "临时线索.txt", "withdrawn"
        )
    initial = send(
        task_workspace,
        project,
        conversation,
        "seed",
        "请读资料。",
        active=script_ref(project, first),
        attachment_ids=[attachment.id],
    )
    execute_creative(task_workspace, initial, {"action": "read"}, {"text": marker})
    followup = send(
        task_workspace,
        project,
        conversation,
        "next",
        "请再确认一次。",
        active=script_ref(project, second),
    )
    original = AgentToolExecutionService.model_input
    entry_attempts = []

    def delete_between_context_and_model(service, state, execution_identity):
        entry_attempts.append(state)
        if len(entry_attempts) == 1:
            assert any(message.content == marker for message in state["messages"])
            with factory() as session:
                task_service(session, settings)
                AgentAttachmentService(session, settings).delete(conversation.id, attachment.id)
        return original(service, state, execution_identity)

    monkeypatch.setattr(AgentToolExecutionService, "model_input", delete_between_context_and_model)
    request = execute_creative(
        task_workspace, followup, {"action": "read"}, {"text": "没有可核对的资料。"}
    ).main_requests[1]
    assert len(entry_attempts) == 2
    assert task_directory(request)["resources"] == []
    assert marker not in json.dumps(request, ensure_ascii=False)


def test_supplemental_attachment_directory_updates_on_add_and_remove(task_workspace):
    factory, settings, _ = task_workspace
    conversation, accepted = new_task(task_workspace)
    attachment_id = next_id()
    marker = "supplemental-document.txt"

    def supplement(_body, number):
        if number not in {1, 2}:
            return
        with factory() as session:
            service = task_service(session, settings)
            if number == 1:
                session.add(
                    AgentAttachment(
                        id=attachment_id,
                        owner_user_id=1,
                        conversation_id=conversation.id,
                        kind="text",
                        name=marker,
                        mime_type="text/plain",
                        text_content="supplement evidence",
                        checksum_sha256=hashlib.sha256(b"supplement evidence").hexdigest(),
                        byte_size=19,
                        input_metadata={},
                        created_at=utcnow(),
                    )
                )
                session.commit()
            service.send_task_message(
                conversation.id,
                {
                    "task_id": accepted.task.id,
                    "content": "Inspect the new attachment." if number == 1 else "Remove it.",
                    "attachment_ids": [str(attachment_id)] if number == 1 else [],
                    **(
                        {
                            "attachment_selection": {
                                "expected_input_revision": "2",
                                "retain_ids": [],
                            }
                        }
                        if number == 2
                        else {}
                    ),
                },
                uuid4().hex,
            )

    transport = RuntimeTransport(
        [
            calls(("policy-before", "runtime__get_generation_policy", {})),
            calls(("policy-after", "runtime__get_generation_policy", {})),
            {"text": "Done"},
        ],
        before_reply=supplement,
        title_reply={"text": "Context updates"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        assert run.status == "succeeded", run.error
        assert session.get(AgentTask, accepted.task.id).applied_input_revision == 3
    assert len(transport.main_requests) == 3
    assert task_directory(transport.main_requests[0])["resources"] == []
    resource = task_directory(transport.main_requests[1])["resources"][0]
    assert resource["ref_id"] == str(attachment_id)
    assert resource["metadata"]["name"] == marker
    assert task_directory(transport.main_requests[2])["resources"] == []


def test_current_subject_directory_survives_compaction_and_drops_unavailable_sources(
    task_workspace,
):
    from tests.integration.standard.assistant.test_assistant_skills import (
        _Storage,
        create_skill,
        new_skill_task,
    )

    factory, settings, model_id = task_workspace
    settings.minio_image_bucket = "fixture-context-updates"
    workspace = factory, settings, model_id, _Storage(factory)
    skill = create_skill(workspace)
    conversation, accepted = new_skill_task(workspace, skill)
    project_id, targets = prepare_primary_subjects(task_workspace, names=("first", "replacement"))

    def replace_subject(index, revision, *, remove_skill=False):
        with factory() as session:
            task_service(session, settings).send_task_message(
                conversation.id,
                {
                    "task_id": accepted.task.id,
                    "content": f"Inspect selection {index}.",
                    "subject_selection": {
                        "expected_input_revision": str(revision),
                        "subjects": primary_references(project_id, [targets[index]]),
                    },
                    **({"skills": []} if remove_skill else {}),
                },
                uuid4().hex,
            )

    replace_subject(0, 1)
    saver, context = runtime(task_workspace, accepted)
    model = ScriptedModel(replies=[AIMessage(content="Done") for _ in range(3)])
    summary = ScriptedModel(replies=[AIMessage(content="Background summary") for _ in range(3)])
    graph = build_agent(
        model=model,
        tools=[],
        middleware=[
            ContextMiddleware(),
            SkillSummarizationMiddleware(
                model=summary, trigger=("messages", 4), keep=("messages", 2)
            ),
        ],
        checkpointer=saver,
        system_prompt="Inspect the current selected sources.",
    )

    async def invoke():
        directories = []
        for index in range(3):
            if index == 1:
                replace_subject(1, 2, remove_skill=True)
            elif index == 2:
                with factory.begin() as session:
                    session.get(Project, int(project_id)).archived_at = utcnow()
            state = await graph.ainvoke(
                {"messages": [HumanMessage(content=f"Background {value}") for value in range(8)]},
                {"configurable": {"thread_id": saver.thread_id}},
                context=context,
            )
            identifier = f"task-context:{accepted.task.id}"
            assert sum(message.id == identifier for message in state["messages"]) == 1
            directory = next(message for message in model.requests[-1] if message.id == identifier)
            assert directory.additional_kwargs["task_context_pinned"]
            directories.append(json.loads(directory.content))
        return directories

    first, second, unavailable = asyncio.run(invoke())
    assert len(summary.requests) == 3
    assert [item["id"] for item in first["subjects"]["subjects"]] == [str(targets[0].id)]
    assert [item["id"] for item in second["subjects"]["subjects"]] == [str(targets[1].id)]
    assert unavailable["subjects"]["subjects"] == []
    assert unavailable["resources"] == []
    assert any(item["id"] == skill.id for item in first["skill_catalog"]["items"])
    assert all(item["id"] != skill.id for item in second["skill_catalog"]["items"])
    assert "fields" not in first["subjects"]["subjects"][0]
    assert "media" not in first["subjects"]["subjects"][0]


@pytest.mark.parametrize("provider", ["deepseek", "claude", "missing"])
def test_mixed_rejected_skill_group_restores_durable_ai_and_real_error(task_workspace, provider):
    from copy import deepcopy

    from tests.integration.standard.assistant.test_assistant_skills import (
        _Storage,
        create_skill,
        new_skill_task,
    )
    from tests.integration.standard.assistant.test_graph_skills import skill_graph

    factory, settings, model_id = task_workspace
    workspace = factory, settings, model_id, _Storage(factory)
    skill = create_skill(workspace, instructions="RESTORED_SKILL_BODY", resources=[])
    _, accepted = new_skill_task(workspace)
    graph, context, saver, _transport, resources = skill_graph(
        task_workspace,
        accepted,
        [
            calls(
                (
                    "load",
                    "runtime__load_skill",
                    {"name": skill.id, "content_version": "1", "purpose": "Inspect method"},
                ),
                ("typo", "runtime__not_a_real_tool", {}),
            ),
            {"text": "Loaded"},
        ],
    )
    config = {"configurable": {"thread_id": saver.thread_id}}
    try:
        loaded = asyncio.run(graph.ainvoke({"messages": []}, config, context=context))
        with factory.begin() as session:
            rejected = session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.run_id == context.run_id, AgentToolCall.provider_call_id == "typo"
                )
            )
            assert rejected.status == "rejected"
            assert (
                session.scalar(
                    select(AgentOperation.id).where(AgentOperation.tool_call_id == rejected.id)
                )
                is None
            )
            saved_error = deepcopy(rejected.result["message"]["data"])
            turn = session.get(AgentTurn, rejected.turn_id)
            receipt = deepcopy(turn.response)
            original = receipt["graph_message"]["data"]
            if provider == "deepseek":
                original["additional_kwargs"]["reasoning_content"] = "original reasoning"
            elif provider == "claude":
                original["content"] = [
                    {"type": "thinking", "thinking": "original reasoning", "signature": "signed"}
                ]
            else:
                receipt.pop("graph_message")
            turn.response = receipt
            saved_ai = deepcopy(original)
        asyncio.run(
            graph.aupdate_state(
                config,
                {
                    "messages": [
                        RemoveMessage(id=message.id)
                        for message in loaded["messages"]
                        if isinstance(message, ToolMessage)
                        or isinstance(message, AIMessage)
                        and message.tool_calls
                    ]
                },
            )
        )
        model = ScriptedModel(replies=[AIMessage(content="Restored")])
        restored = build_agent(
            model=model,
            tools=[],
            middleware=[ContextMiddleware()],
            checkpointer=saver,
            system_prompt="Restore the active method.",
        )
        if provider == "missing":
            with pytest.raises(AgentGatewayError, match="agent_skill_context_missing"):
                asyncio.run(restored.ainvoke({"messages": []}, config, context=context))
            return
        state = asyncio.run(restored.ainvoke({"messages": []}, config, context=context))
    finally:
        resources.close()
    group = next(
        message
        for message in model.requests[0]
        if isinstance(message, AIMessage) and message.tool_calls == saved_ai["tool_calls"]
    )
    assert group.content == saved_ai["content"]
    assert group.additional_kwargs == saved_ai["additional_kwargs"]
    assert group.tool_calls == saved_ai["tool_calls"]
    rejected = next(
        message
        for message in model.requests[0]
        if isinstance(message, ToolMessage) and message.tool_call_id == "typo"
    )
    assert rejected.content == saved_error["content"] and rejected.status == "error"
    body = next(
        message
        for message in state["messages"]
        if isinstance(message, ToolMessage) and message.tool_call_id == "load"
    )
    assert json.loads(body.content)["instructions"] == "RESTORED_SKILL_BODY"


@pytest.mark.parametrize("withdraw_source", [True, False], ids=["forgotten", "epoch_only"])
def test_forgotten_reasoning_source_reloads_selected_skill_without_replaying_secret(
    task_workspace, withdraw_source
):
    from copy import deepcopy

    from tests.integration.standard.assistant.test_assistant_memory import (
        create_sourced_memory,
        memory,
    )
    from tests.integration.standard.assistant.test_assistant_memory import (
        service as memory_service,
    )
    from tests.integration.standard.assistant.test_assistant_skills import _Storage, create_skill
    from tests.integration.standard.assistant.test_graph_skills import skill_graph

    factory, settings, model_id = task_workspace
    skill = create_skill(
        (factory, settings, model_id, _Storage(factory)),
        instructions="Use only current eligible sources.",
        resources=[],
    )
    secret = "FORGOTTEN_REASONING_SOURCE_A"
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id, {"content": secret, "model_config_id": model_id}, uuid4().hex
        )
        source_b = service.send_task_message(
            conversation.id,
            {
                "task_id": accepted.task.id,
                "content": "Use the selected method independently.",
                "skills": [{"id": skill.id, "content_version": skill.content_version}],
            },
            uuid4().hex,
        )
    arguments = {"name": skill.id, "content_version": "1", "purpose": "Use selected method"}
    with factory.begin() as session:
        run = session.get(AgentRun, accepted.run.id)
        run.config_snapshot = {
            **run.config_snapshot,
            "provider": "deepseek",
        }
    graph, context, saver, transport, resources = skill_graph(
        task_workspace,
        accepted,
        [
            calls(("original-load", "runtime__load_skill", arguments)),
            calls(("policy", "runtime__get_generation_policy", {})),
            calls(("current-load", "runtime__load_skill", arguments)),
            {"text": "Completed with the current sources."},
        ],
        required=("runtime__get_generation_policy",),
    )

    def forget(_body, number):
        if number == 2:
            with factory.begin() as session:
                call = session.scalar(
                    select(AgentToolCall).where(
                        AgentToolCall.run_id == context.run_id,
                        AgentToolCall.provider_call_id == "original-load",
                    )
                )
                turn = session.get(AgentTurn, call.turn_id)
                receipt = deepcopy(turn.response)
                receipt["graph_message"]["data"]["additional_kwargs"]["reasoning_content"] = secret
                turn.response = receipt
                if not withdraw_source:
                    run = session.get(AgentRun, context.run_id)
                    run.checkpoint = {
                        **run.checkpoint,
                        "memory_epoch": run.checkpoint.get("memory_epoch", 0) + 1,
                    }
            if withdraw_source:
                with factory() as session:
                    manager = memory_service(session)
                    remembered = create_sourced_memory(
                        manager,
                        memory(
                            source_conversation_id=conversation.id,
                            source_message_ids=[accepted.message.id],
                        ),
                    )
                    manager.forget_item(remembered.id, {"content_version": "1"})

    transport.before_reply = forget
    try:
        state = asyncio.run(
            graph.ainvoke(
                {"messages": []},
                {"configurable": {"thread_id": saver.thread_id}},
                context=context,
            )
        )
    finally:
        resources.close()
    assert len(transport.main_requests) == 4
    for request in transport.main_requests[2:]:
        reasoning = [
            message.get("reasoning_content", "")
            for message in request["messages"]
            if message["role"] == "assistant"
        ]
        assert (secret in reasoning) is not withdraw_source
        if withdraw_source:
            assert secret not in json.dumps(request, ensure_ascii=False)
    active = [item for item in state["skill_activations"] if item["active"]]
    assert len(active) == 1 and active[0]["source_message_id"] == str(source_b.message.id)
    with factory() as session:
        loads = session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.run_id == context.run_id,
                AgentOperation.tool_name == "runtime__load_skill",
            )
            .order_by(AgentOperation.id)
        ).all()
        assert len(loads) == 2 and all(item.status == "succeeded" for item in loads)
        assert (
            loads[0].result["body_operation_id"] != loads[1].result["body_operation_id"]
        ) is withdraw_source


def test_restored_skill_reasoning_is_revoked_after_subject_change_without_epoch_reset(
    task_workspace,
):
    from copy import deepcopy

    from tests.integration.standard.assistant.test_assistant_skills import (
        _Storage,
        create_skill,
        new_skill_task,
    )
    from tests.integration.standard.assistant.test_graph_skills import skill_graph

    factory, settings, model_id = task_workspace
    workspace = factory, settings, model_id, _Storage(factory)
    skill = create_skill(workspace, instructions="SUBJECT_DEPENDENT_SKILL_BODY", resources=[])
    conversation, accepted = new_skill_task(workspace, skill)
    project_id, targets = prepare_primary_subjects(task_workspace, names=("first", "replacement"))

    def replace_subject(index, revision):
        with factory() as session:
            task_service(session, settings).send_task_message(
                conversation.id,
                {
                    "task_id": accepted.task.id,
                    "content": f"Inspect subject {index}.",
                    "subject_selection": {
                        "expected_input_revision": str(revision),
                        "subjects": primary_references(project_id, [targets[index]]),
                    },
                },
                uuid4().hex,
            )

    replace_subject(0, 1)
    graph, context, saver, _transport, resources = skill_graph(
        task_workspace,
        accepted,
        [
            calls(
                (
                    "load",
                    "runtime__load_skill",
                    {"name": skill.id, "content_version": "1", "purpose": "Inspect subject"},
                )
            ),
            {"text": "Loaded"},
        ],
    )
    config = {"configurable": {"thread_id": saver.thread_id}}
    secret = "WITHDRAWN_SUBJECT_REASONING"
    try:
        loaded = asyncio.run(graph.ainvoke({"messages": []}, config, context=context))
        with factory.begin() as session:
            call = session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.run_id == context.run_id,
                    AgentToolCall.provider_call_id == "load",
                )
            )
            turn = session.get(AgentTurn, call.turn_id)
            receipt = deepcopy(turn.response)
            receipt["graph_message"]["data"]["additional_kwargs"]["reasoning_content"] = secret
            turn.response = receipt
        asyncio.run(
            graph.aupdate_state(
                config,
                {
                    "messages": [
                        RemoveMessage(id=message.id)
                        for message in loaded["messages"]
                        if isinstance(message, ToolMessage)
                        or isinstance(message, AIMessage)
                        and message.tool_calls
                    ]
                },
            )
        )
        model = ScriptedModel(replies=[AIMessage(content="Restored"), AIMessage(content="Changed")])
        restored = build_agent(
            model=model,
            tools=[],
            middleware=[ContextMiddleware()],
            checkpointer=saver,
            system_prompt="Inspect the current subject.",
        )
        before = asyncio.run(restored.ainvoke({"messages": []}, config, context=context))
        assert secret in json.dumps([message.model_dump() for message in model.requests[-1]])
        replace_subject(1, 2)
        after = asyncio.run(restored.ainvoke({"messages": []}, config, context=context))
    finally:
        resources.close()
    assert before["memory_epoch"] == after["memory_epoch"]
    request = json.dumps([message.model_dump() for message in model.requests[-1]])
    assert secret not in request and "SUBJECT_DEPENDENT_SKILL_BODY" not in request
    assert not any(item["active"] for item in after["skill_activations"])
    assert after["selected_skills"][0]["id"] == skill.id
