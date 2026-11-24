from copy import deepcopy
from dataclasses import replace

import pytest
from sqlalchemy import event, func, select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import UserCreationDraft
from short_drama.service.assistant.operations.invocation import BusinessInvocation, InvocationScope
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
)
from tests.support.workbench_fixtures import new_asset, new_subject, new_workbench_graph
from tests.unit.shared.creation.test_user_creation_drafts import next_workspace

pytestmark = pytest.mark.integration
task_workspace = harness_workspace


def identity(session, graph, *, allowed=None, episode_id=None):
    target = {
        "mode": "standard",
        "project_id": str(graph.project.id),
        "workspace_id": str(graph.project.active_workspace_id),
    }
    if episode_id:
        target["episode_id"] = str(episode_id)
    return BusinessInvocation(
        actor=session.info["actor"],
        source="assistant",
        request_id="workspace-read",
        scope=InvocationScope(
            project_ids=frozenset({graph.project.id}),
            tool_names=frozenset({"workbench__read_standard_workspace"}),
            subject_policy="selected",
            allowed_subjects=allowed
            if allowed is not None
            else {"workspace": frozenset({target["workspace_id"]})},
            execution_target=target,
            standard_workspace_scope=allowed is None,
        ),
    )


def read(session, graph, query, *, authority=None, **page):
    from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace
    from short_drama.service.assistant.operations.invocation import BusinessInvocationService
    from short_drama.service.assistant.operations.workspace import read_standard_workspace_locked

    service = BusinessInvocationService(session)
    execute = service.execute_locked if session.in_transaction() else service.execute
    return execute(
        authority or identity(session, graph),
        "workbench__read_standard_workspace",
        ReadStandardWorkspace.model_validate(
            {
                "project_id": graph.project.id,
                "workspace_id": graph.project.active_workspace_id,
                "query": query,
                **page,
            }
        ),
        read_standard_workspace_locked,
        mutating=False,
    )


def test_ten_queries_return_native_identity_versions_and_pageable_content(db_session):
    graph = new_workbench_graph(db_session)
    ep, asset, shot = graph.episodes[0], graph.assets[0], graph.shot
    context = read(db_session, graph, {"kind": "workspace_context"})
    assert context["settings"]["source_text"] == "雨夜的原始小说"
    assert context["story"]["synopsis"] == "林晚寻找来信人"
    assert context["collection_versions"]["episodes_version"] == "3"
    assert context["directory_summary"] == {"episodes": 2, "subjects": 1, "assets": 2}
    episodes = read(db_session, graph, {"kind": "episodes", "limit": 1})
    assert episodes["items"][0]["id"] == str(ep.id) and episodes["next_offset"] == 1
    second = read(db_session, graph, {"kind": "episodes", "offset": 1, "limit": 1})
    assert second["items"][0]["id"] == str(graph.episodes[1].id)
    episode = read(db_session, graph, {"kind": "episode", "episode_id": ep.id}, character_limit=3)
    assert episode["episode"]["script"] == "林晚在"
    assert episode["text_pages"]["episode.script"]["next_offset"] == 3
    continued = read(
        db_session, graph, {"kind": "episode", "episode_id": ep.id}, character_offset=3
    )
    assert continued["episode"]["script"] == "雨中打开信"
    subjects = read(db_session, graph, {"kind": "subjects"})
    assert subjects["items"][0]["name"] == "林晚"
    assert "description" not in subjects["items"][0] and "profile" not in subjects["items"][0]
    subject = read(db_session, graph, {"kind": "subject", "subject_id": graph.subject.id})
    assert subject["subject"]["description"] == "山城旅人"
    assets = read(db_session, graph, {"kind": "assets", "asset_kind": "character"})
    assert [item["id"] for item in assets["items"]] == [str(asset.id)]
    assert assets["items"][0]["subject_id"] == str(graph.subject.id)
    single_asset = read(db_session, graph, {"kind": "asset", "asset_id": asset.id})
    assert single_asset["asset"]["row_version"] == str(asset.row_version)
    shots = read(db_session, graph, {"kind": "shots", "episode_id": ep.id})
    assert shots["items"][0]["id"] == str(shot.id)
    assert set(shots["items"][0]["asset_ids"]) == {str(item.id) for item in graph.assets}
    single_shot = read(db_session, graph, {"kind": "shot", "episode_id": ep.id, "shot_id": shot.id})
    assert single_shot["shot"]["script"] == "林晚展开信纸"
    defaults = read(
        db_session,
        graph,
        {"kind": "generation_settings", "purpose": "asset_image", "object_ids": [asset.id]},
    )
    assert defaults["generation_settings"][str(asset.id)]["row_version"] is None
    assert defaults["generation_settings"][str(asset.id)]["settings_version"] is None
    assert defaults["generation_settings"][str(asset.id)]["image_settings"]["count"] == 1
    assert not defaults["scope_subjects"]
    shot_defaults = read(
        db_session,
        graph,
        {"kind": "generation_settings", "purpose": "storyboard_image", "object_ids": [shot.id]},
    )
    assert shot_defaults["generation_settings"][str(shot.id)]["object_id"] == str(shot.id)
    assert shot_defaults["generation_settings"][str(shot.id)]["row_version"] is None
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(UserCreationDraft)) == 0
    saved = UserCreationDraftService(db_session).save_for_scope(
        graph.project.id,
        graph.project.active_workspace_id,
        "asset_image",
        asset.id,
        {"input_text": "本人的雨衣生成参数"},
    )
    settings = read(
        db_session,
        graph,
        {"kind": "generation_settings", "purpose": "asset_image", "object_ids": [asset.id]},
    )
    assert settings["generation_settings"][str(asset.id)]["input_text"] == "本人的雨衣生成参数"
    assert settings["generation_settings"][str(asset.id)]["settings_version"] == str(
        saved.draft_version
    )
    assert settings["generation_settings"][str(asset.id)]["source_version"] == str(
        asset.row_version
    )
    assert settings["scope_subjects"][0]["purpose"] == "asset_image"


def test_frozen_workspace_and_selected_objects_do_not_expand_from_model_ids(db_session):
    graph = new_workbench_graph(db_session)
    authority = identity(db_session, graph)
    next_workspace(db_session, graph.project)
    assert (
        read(db_session, graph, {"kind": "workspace_context"}, authority=authority)["story"][
            "logline"
        ]
        == "雨夜来信"
    )
    selected = identity(db_session, graph, allowed={"subject": frozenset({str(graph.subject.id)})})
    assert (
        read(
            db_session,
            graph,
            {"kind": "subject", "subject_id": graph.subject.id},
            authority=selected,
        )["subject"]["name"]
        == "林晚"
    )
    for query in (
        {"kind": "workspace_context"},
        {"kind": "asset", "asset_id": graph.assets[0].id},
        {"kind": "episode", "episode_id": graph.episodes[0].id},
    ):
        with pytest.raises(WorkflowError) as caught:
            read(db_session, graph, query, authority=selected)
        assert caught.value.status_code == 403
    page = read(db_session, graph, {"kind": "subjects"}, authority=selected)
    assert page["total"] == 1
    empty_child = replace(selected, scope=replace(selected.scope, allowed_subjects={}))
    assert read(db_session, graph, {"kind": "subjects"}, authority=empty_child)["items"] == []
    wrong = replace(
        authority,
        scope=replace(
            authority.scope,
            execution_target={**authority.scope.execution_target, "workspace_id": "123"},
        ),
    )
    with pytest.raises(WorkflowError):
        read(db_session, graph, {"kind": "workspace_context"}, authority=wrong)


def test_episode_target_limits_episode_directory_and_shots(db_session):
    graph = new_workbench_graph(db_session)
    authority = identity(db_session, graph, episode_id=graph.episodes[0].id)
    page = read(db_session, graph, {"kind": "episodes"}, authority=authority)
    assert [item["id"] for item in page["items"]] == [str(graph.episodes[0].id)]
    with pytest.raises(WorkflowError):
        read(
            db_session,
            graph,
            {"kind": "episode", "episode_id": graph.episodes[1].id},
            authority=authority,
        )
    with pytest.raises(WorkflowError):
        read(
            db_session,
            graph,
            {"kind": "shots", "episode_id": graph.episodes[1].id},
            authority=authority,
        )
    assert read(db_session, graph, {"kind": "assets"}, authority=authority)["total"] == 2


def test_subject_directory_omits_large_bodies_and_pages_before_granting(db_session):
    graph = new_workbench_graph(db_session)
    for index in range(4):
        new_subject(
            db_session,
            graph.project,
            kind="character",
            name=f"配角{index}",
            description="长正文" * 10000,
        )
    page = read(db_session, graph, {"kind": "subjects", "limit": 2})
    assert page["total"] == 5 and page["next_offset"] == 2
    assert len(page["scope_subjects"]) == 2
    assert all("description" not in item for item in page["items"])


def test_generation_settings_batch_reads_eleven_assets_without_per_object_queries(db_session):
    graph = new_workbench_graph(db_session)
    assets = [graph.assets[0]] + [
        new_asset(db_session, graph.project, kind="prop", name=f"素材 {index}")
        for index in range(10)
    ]
    prompt = "本人的图片提示词"
    service = UserCreationDraftService(db_session)
    for asset in assets[:-1]:
        service.save_for_scope(
            graph.project.id,
            graph.project.active_workspace_id,
            "asset_image",
            asset.id,
            {"input_text": prompt},
        )
    query = {
        "kind": "generation_settings",
        "purpose": "asset_image",
        "object_ids": [asset.id for asset in assets],
    }
    statements = []

    def observe(_conn, _cursor, statement, *_args):
        if statement.lstrip().startswith("SELECT"):
            statements.append(statement.lower().replace("`", ""))

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", observe)
    try:
        read(db_session, graph, query | {"object_ids": [assets[0].id]}, character_limit=3)
        single_queries = len(statements)
        statements.clear()
        result = read(db_session, graph, query, character_limit=3)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert 0 < len(statements) <= single_queries
    assert sum("from user_creation_drafts" in statement for statement in statements) == 1
    settings = result["generation_settings"]
    assert list(settings) == [str(asset.id) for asset in assets]
    assert len(result["scope_subjects"]) == 10
    one, last = map(str, (assets[0].id, assets[-1].id))
    assert settings[one]["input_text"] == prompt[:3]
    assert result["text_pages"][f"generation_settings.{one}.input_text"]["next_offset"] == 3
    assert settings[last]["row_version"] is None
    assert settings[last]["image_settings"]["count"] == 1
    selected = identity(db_session, graph, allowed={"asset": frozenset({one})})
    with pytest.raises(WorkflowError) as error:
        read(db_session, graph, query, authority=selected)
    assert error.value.code == "business_subject_scope"


def test_generation_settings_never_read_another_users_private_row(db_session):
    from short_drama.core.time import utcnow
    from short_drama.domain.identity.accounts.user import User
    from short_drama.utils.snowflake import next_id

    graph = new_workbench_graph(db_session)
    saved = UserCreationDraftService(db_session).save_for_scope(
        graph.project.id,
        graph.project.active_workspace_id,
        "asset_image",
        graph.assets[0].id,
        {},
    )
    with db_session.begin():
        row = db_session.get(UserCreationDraft, saved.id)
        data = {
            column.name: deepcopy(getattr(row, column.name))
            for column in UserCreationDraft.__table__.columns
        }
        db_session.delete(row)
    with db_session.get_bind().begin() as connection:
        connection.execute(
            User.__table__.insert().values(
                id=2,
                username="other",
                display_name="Other",
                email="other@test.dev",
                password_hash="test",
                status="active",
                created_at=utcnow(),
            )
        )
        connection.execute(
            UserCreationDraft.__table__.insert().values(
                data | {"id": next_id(), "user_id": 2, "input_text": "他人的私密参数"}
            )
        )
    result = read(
        db_session,
        graph,
        {
            "kind": "generation_settings",
            "purpose": "asset_image",
            "object_ids": [graph.assets[0].id],
        },
    )
    assert result["generation_settings"][str(graph.assets[0].id)]["row_version"] is None
    assert result["generation_settings"][str(graph.assets[0].id)]["input_text"] == ""


def test_selected_workspace_settings_stay_precise_after_real_read_and_receipt(task_workspace):
    import json
    from types import SimpleNamespace

    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.agent.context.operation_receipts import _read_result_locked
    from short_drama.agent.runtime.read_tools import _describe
    from short_drama.agent.task.state import apply_inputs_locked
    from short_drama.core.time import utcnow
    from short_drama.domain.assistant.conversations.models import AgentConversation
    from short_drama.domain.assistant.execution.models import AgentRun, AgentToolCall
    from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
    from short_drama.schemas.assistant.operations.tool_inputs import DescribeTarget, ReadReceipt
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from tests.integration.standard.assistant.test_agent_subtasks import new_project_task
    from tests.integration.standard.assistant.test_business_invocations import scope_operation
    from tests.integration.standard.assistant.test_graph_checkpointer import bound

    factory, _settings, _model = task_workspace
    with factory() as session:
        from tests.integration.standard.assistant.test_global_assistant_tasks import task_service

        task_service(session, _settings)
        graph = new_workbench_graph(session)
    accepted, _ = new_project_task(
        task_workspace,
        project_id=graph.project.id,
        subjects=[
            SimpleNamespace(
                id=graph.project.active_workspace_id,
                workspace_id=graph.project.active_workspace_id,
                row_version=2,
            )
        ],
        kind="workspace",
    )
    root = AgentExecutionScopeService(bound(task_workspace, accepted)).root()
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        assert apply_inputs_locked(
            session,
            session.get(AgentConversation, task.conversation_id),
            task,
            session.get(AgentRun, accepted.run.id),
        )
    operation_id = scope_operation(factory, accepted, root.id, "workbench__read_standard_workspace")
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        operation = session.get(AgentOperation, operation_id)
        authority = assistant_invocation_locked(session, conversation, task, run, operation)
        assert not authority.scope.standard_workspace_scope
        assert authority.scope.allowed_subjects["workspace"] == frozenset(
            {str(graph.project.active_workspace_id)}
        ), task.context_snapshot
        result = read(session, graph, {"kind": "workspace_context"}, authority=authority)
        assert result["settings"]["source_text"] == "雨夜的原始小说"
        assert "story" not in result
        assert result["directory_summary"] == {"episodes": 0, "subjects": 0, "assets": 0}
        operation.result, operation.status, operation.finished_at = result, "succeeded", utcnow()
        call = session.get(AgentToolCall, operation.tool_call_id)
        call.result = {
            "codec": "agent.graph-tool-result",
            "source_context": {
                "memory_epoch": 0,
                "subject_keys": [],
                "source_message_ids": [],
                "skill_activation_ids": [],
            },
            "message": {"data": {"content": json.dumps(result, ensure_ascii=False)}},
        }
    next_id = scope_operation(factory, accepted, root.id, "runtime__describe_creation_target")
    with factory.begin() as session:
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        operation = session.get(AgentOperation, next_id)
        authority = assistant_invocation_locked(session, conversation, task, run, operation)
        assert not authority.scope.standard_workspace_scope
        assert authority.scope.allowed_subjects["workspace"] == frozenset(
            {str(graph.project.active_workspace_id)}
        )
        description = _describe(session, conversation, task, operation, DescribeTarget())
        assert description["target"]["workspace_id"] == str(graph.project.active_workspace_id)
        assert description["available_queries"] == ["workspace_context"]
        assert description["collection_versions"] == {"episodes_version": "3"}
        assert not description["write_authorized"]
        for query in (
            {"kind": "asset", "asset_id": graph.assets[0].id},
            {"kind": "subject", "subject_id": graph.subject.id},
        ):
            with pytest.raises(WorkflowError):
                read(
                    session,
                    graph,
                    query,
                    authority=replace(
                        authority,
                        scope=replace(
                            authority.scope,
                            tool_names=frozenset({"workbench__read_standard_workspace"}),
                        ),
                    ),
                )
        receipt = _read_result_locked(
            session,
            conversation,
            task,
            operation,
            session.get(AgentOperation, operation_id),
            ReadReceipt(operation_id=operation_id, include_result=True, character_limit=6000),
            None,
        )
        public = json.loads(receipt["result_page"]["content"])
        assert (
            "scope_subjects" not in public and public["settings"]["source_text"] == "雨夜的原始小说"
        )


def test_exact_episode_read_grants_existing_shot_result_read_after_native_write(task_workspace):
    import json

    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.agent.task.state import apply_inputs_locked
    from short_drama.agent.tools.results import read_results_locked
    from short_drama.core.time import utcnow
    from short_drama.domain.assistant.conversations.models import AgentConversation
    from short_drama.domain.assistant.execution.models import AgentRun
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
    from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch
    from short_drama.schemas.assistant.operations.tool_inputs import ReadTaskResults
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from short_drama.service.assistant.operations.invocation import BusinessInvocationService
    from short_drama.service.assistant.operations.standard import apply_standard_patch_locked
    from tests.integration.standard.assistant.test_business_invocations import scope_operation
    from tests.integration.standard.assistant.test_global_assistant_tasks import task_service
    from tests.integration.standard.assistant.test_graph_checkpointer import bound

    factory, settings, _ = task_workspace
    from uuid import uuid4

    with factory() as session:
        service = task_service(session, settings)
        graph = new_workbench_graph(session)
        project, episode = graph.project, graph.episodes[0]
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "read and edit only this episode",
                "model_config_id": task_workspace[2],
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    "episode_id": str(episode.id),
                },
                "subject_selection": {
                    "expected_input_revision": "0",
                    "subjects": [
                        {
                            "project_id": str(project.id),
                            "workspace_id": str(project.active_workspace_id),
                            "episode_id": str(episode.id),
                            "source_kind": "project",
                            "source_id": str(project.id),
                            "kind": "episode",
                            "id": str(episode.id),
                            "revision": str(episode.row_version),
                        }
                    ],
                },
            },
            uuid4().hex,
        )
    root = AgentExecutionScopeService(bound(task_workspace, accepted)).root()
    with factory.begin() as session:
        task_service(session, settings)
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        assert apply_inputs_locked(session, conversation, task, run)
    read_id = scope_operation(factory, accepted, root.id, "workbench__read_standard_workspace")
    with factory.begin() as session:
        task_service(session, settings)
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        operation = session.get(AgentOperation, read_id)
        identity = assistant_invocation_locked(session, conversation, task, run, operation)
        assert not identity.scope.standard_workspace_scope
        assert not identity.scope.allowed_subjects["shot"]
        result = read(
            session,
            graph,
            {"kind": "shot", "episode_id": graph.episodes[0].id, "shot_id": graph.shot.id},
            authority=identity,
        )
        operation.result, operation.status, operation.finished_at = result, "succeeded", utcnow()
    write_id = scope_operation(factory, accepted, root.id, "workbench__apply_standard_patch")
    with factory.begin() as session:
        task_service(session, settings)
        task = session.get(AgentTask, accepted.task.id)
        conversation = session.get(AgentConversation, task.conversation_id)
        run = session.get(AgentRun, accepted.run.id)
        operation = session.get(AgentOperation, write_id)
        identity = assistant_invocation_locked(session, conversation, task, run, operation)
        assert identity.scope.allowed_subjects["shot"] == frozenset({str(graph.shot.id)})
        result = BusinessInvocationService(session).execute_locked(
            identity,
            operation.tool_name,
            ApplyStandardPatch.model_validate(
                {
                    "project_id": graph.project.id,
                    "workspace_id": graph.project.active_workspace_id,
                    "episode_id": graph.episodes[0].id,
                    "actions": [
                        {
                            "action": "update_shot",
                            "shot": graph.shot.id,
                            "patch": {
                                "row_version": graph.shot.row_version,
                                "script": "query authorized native result",
                            },
                        }
                    ],
                }
            ),
            apply_standard_patch_locked,
            mutating=True,
        )
        operation.result, operation.status, operation.finished_at = result, "succeeded", utcnow()
        operation.result_refs = result["result_refs"]
        operation.changes = session.get(
            BusinessToolInvocation, int(result["business_invocation_id"])
        ).changes
    results_id = scope_operation(factory, accepted, root.id, "runtime__read_task_results")
    with factory.begin() as session:
        task_service(session, settings)
        task = session.get(AgentTask, accepted.task.id)
        operation = session.get(AgentOperation, results_id)
        page = read_results_locked(
            session,
            session.get(AgentConversation, task.conversation_id),
            task,
            operation,
            ReadTaskResults(operation_id=write_id, ids=[f"shot:{graph.shot.id}"]),
            settings,
        )
        result = page["results"][0]
        assert result["kind"] == "shot" and not result["source_changed"]
        assert json.loads(result["content"])["script"] == "query authorized native result"
