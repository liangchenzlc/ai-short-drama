"""离线切换保留业务与 typed 图边界；Worker 计数使用明确的受控探针。"""

import hashlib
import json
import re
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from scripts.workbench_migration import read_snapshot
from short_drama.agent.core import ENGINE_VERSION
from short_drama.core.config import Settings
from short_drama.domain.assistant.conversations.models import AgentMessage
from short_drama.domain.assistant.execution.graph import AgentGraphCheckpoint
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentTask
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    new_task,
    task_service,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)
from tests.support.assistant_tools import scope_graph

pytestmark = pytest.mark.integration

LEGACY_TOOL_NAMES = (
    "submit_generation_batch",
    "apply_standard_patch",
    "apply_canvas_patch",
    "set_image_group_primary",
    "read_current_script",
)


def offline_settings():
    return Settings(_env_file=None, auth_enabled=True, agent_enabled=False)


@pytest.fixture
def legacy_runtime_engine():
    from tests.integration.conftest import isolated_mysql_database

    path = Path(__file__).resolve().parents[3] / "fixtures/agent_runtime_legacy/schema.mysql8.sql"
    source = path.read_bytes()
    assert hashlib.sha256(source).hexdigest() == (
        "cfdd7e9b05276b7858313ba914c30d8db0f2befe6823df9568d9c738efad233c"
    )
    assert len(re.findall(rb"(?m)^CREATE TABLE", source)) == 119
    with closing(isolated_mysql_database(schema_path=path)) as databases:
        yield next(databases)


@pytest.fixture
def legacy_cutover_engine(legacy_runtime_engine):
    engine = legacy_runtime_engine
    with engine.begin() as connection:
        for sql in (
            "INSERT users (id,username,display_name,email,password_hash,status,"
            "email_verified_at,created_at) VALUES(1,'legacy','Legacy','legacy@example.test',"
            "'fixture','active',NOW(6),NOW(6))",
            "INSERT projects (id,owner_user_id,name) VALUES(2,1,'旧媒体真实迁移')",
            "INSERT ai_model_configs (id,owner_user_id,service_type,name,model_key,provider) "
            "VALUES(3,1,'text','Legacy text','fixture','compatible')",
            "INSERT ai_model_configs (id,owner_user_id,service_type,name,model_key,provider) "
            "VALUES(8,1,'image','Legacy image','fixture','ark')",
            "INSERT assets (id,project_id,kind,name,position,description) "
            "VALUES(9,2,'character','迁移前已选角色',1,'旧角色正文'),"
            "(90,2,'prop','旧批次保存的道具',2,'旧结构回执的原对象')",
            "INSERT agent_conversations (id,owner_user_id,scope_version,title,next_message_seq,"
            "next_item_seq) VALUES(4,1,3,'旧任务',2,2)",
            "INSERT agent_tasks (id,conversation_id,goal,execution_target,effective_state) "
            "VALUES(5,4,'保留已受理媒体',JSON_OBJECT('mode','standard','project_id','2'),"
            "JSON_OBJECT('engine','langgraph-harness.1','legacy_marker','preserved'))",
            "INSERT agent_messages (id,conversation_id,task_id,seq,role,content) "
            "VALUES(6,4,5,1,'user','为角色生成图片')",
            "INSERT agent_runs (id,conversation_id,task_id,trigger_message_id,initiated_by,"
            "model_config_id,status,checkpoint) VALUES(7,4,5,6,1,3,'waiting_generation',"
            "JSON_OBJECT('engine','langgraph-harness.1','accepted_request','preserved'))",
            "INSERT agent_turns(id,run_id,turn_no,status,finished_at) "
            "VALUES(10,7,1,'succeeded',NOW(6))",
        ):
            connection.exec_driver_sql(sql)
        for index, name in enumerate(LEGACY_TOOL_NAMES):
            connection.execute(
                text(
                    "INSERT agent_tool_calls(id,run_id,turn_id,call_index,provider_call_id,"
                    "tool_name,arguments_hash,idempotency_key,status,result) "
                    "VALUES(:id,7,10,:index,:provider,:name,:hash,:key,'succeeded',"
                    "JSON_OBJECT('original_receipt',:name))"
                ),
                {
                    "id": 11 + index * 2,
                    "index": index + 1,
                    "provider": f"old-{index}",
                    "name": name,
                    "hash": "a" * 64,
                    "key": str(index) * 64,
                },
            )
            connection.execute(
                text(
                    "INSERT agent_operations(id,task_id,run_id,tool_call_id,tool_name,"
                    "plan_revision,input_revision,payload_hash,status,finished_at,result,changes) "
                    "VALUES(:id,5,7,:call,:name,1,0,:hash,'succeeded',NOW(6),"
                    "JSON_OBJECT('original_receipt',:name),JSON_ARRAY())"
                ),
                {"id": 12 + index * 2, "call": 11 + index * 2, "name": name, "hash": "b" * 64},
            )
    folder = (
        Path(__file__).resolve().parents[5]
        / "docs/database/migrations/2026-10-29-assistant-runtime"
    )
    for filename in (
        "001-graph-and-scopes.sql",
        "002-business-invocations.sql",
        "003-assistant-settings.sql",
        "004-durable-waits-and-questions.sql",
        "005-mcp-access-tokens.sql",
    ):
        sql = re.sub(r"(?m)^\s*--.*$", "", (folder / filename).read_text(encoding="utf-8"))
        with engine.begin() as connection:
            for statement in sql.split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)
    return engine


@pytest.mark.parametrize(
    "human_edit,previously_submitted", [(False, True), (True, True), (False, False)]
)
def test_real_legacy_cutover_preserves_native_receipts_and_raw_media_without_replay(
    legacy_cutover_engine, human_edit, previously_submitted
):
    from scripts.agent_runtime_migration import apply, precheck

    engine, settings = legacy_cutover_engine, offline_settings()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT async_tasks(id,initiated_by,project_id,service_type,status,"
                "idempotency_key,request_hash,next_action,started_at) "
                "VALUES(30,1,2,'image',:status,'legacy-native',REPEAT('c',64),:action,"
                "IF(:submitted,NOW(6),NULL))"
            ),
            {
                "status": "running" if previously_submitted else "queued",
                "action": "poll" if previously_submitted else "submit",
                "submitted": previously_submitted,
            },
        )
        connection.execute(
            text(
                "INSERT ai_generation_records(id,task_id,call_no,config_id,config_snapshot,"
                "request_data,adapter,status,provider_task_id) "
                "VALUES(31,30,1,8,JSON_OBJECT('provider','ark'),:request,'ark_images.v1',"
                ":status,:provider)"
            ),
            {
                "request": json.dumps(
                    {
                        "source": {"scene": "asset_image", "asset_id": "9"},
                        "input": {"prompt": "旧授权雨夜角色"},
                    },
                    ensure_ascii=False,
                ),
                "status": "sent" if previously_submitted else "prepared",
                "provider": "legacy-accepted-request" if previously_submitted else None,
            },
        )
        for sql in (
            "INSERT projects(id,owner_user_id,name) VALUES(91,1,'其他项目的候选')",
            "UPDATE agent_conversations SET project_id=2 WHERE id=4",
            "INSERT agent_artifacts(id,project_id,tool_call_id,result_index,kind,created_by) "
            "VALUES(44,2,11,1,'image_candidate',1),(45,91,11,2,'image_candidate',1)",
            "INSERT async_tasks(id,initiated_by,project_id,service_type,status,idempotency_key,"
            "request_hash,finished_at) VALUES(40,1,2,'image','succeeded','legacy-output',"
            "REPEAT('d',64),NOW(6))",
            "INSERT ai_generation_records(id,task_id,call_no,config_id,config_snapshot,"
            "request_data,"
            "status,provider_task_id,finished_at) VALUES(41,40,1,8,JSON_OBJECT('provider','ark'),"
            "JSON_OBJECT('source',JSON_OBJECT('scene','asset_image','asset_id','9')),"
            "'succeeded','legacy-original-output',NOW(6))",
            "INSERT media_files(id,project_id,created_by,format_code,storage_locator,"
            "original_name,width,height,byte_size,checksum_sha256) "
            "VALUES(42,2,1,'image/png','minio://historical/raw.png','raw.png',4,4,100,REPEAT('e',64))",
            "INSERT media_assets(id,record_id,output_index,media_id,media_type,name) "
            "VALUES(43,41,1,42,'image','冻结原始输出')",
            "INSERT agent_media_requests(id,task_id,operation_id,item_index,media_kind,"
            "requested_count,generation_task_id,frozen_target,frozen_request,"
            "reservation_state,status) "
            "SELECT 32,5,12,1,'image',1,30,JSON_OBJECT('kind','asset','id','9','row_version','1'),"
            "request_data,'reserved','accepted' FROM ai_generation_records WHERE id=31",
            "UPDATE agent_operations SET status='waiting_media',phase='waiting_media',"
            "finished_at=NULL WHERE id=12",
            "UPDATE agent_tool_calls SET status='waiting_generation',generation_task_id=30 "
            "WHERE id=11",
            "UPDATE agent_operations SET changes=JSON_ARRAY(JSON_OBJECT('kind','asset','id','90',"
            "'before',NULL,'after',JSON_OBJECT('name','旧批次保存的道具'))) WHERE id=14",
            "UPDATE agent_tasks SET media_usage=JSON_OBJECT('images',JSON_OBJECT('reserved',1,"
            "'submitted',0,'succeeded',0)) WHERE id=5",
        ):
            connection.exec_driver_sql(sql)
        if human_edit:
            connection.exec_driver_sql(
                "UPDATE assets SET description='人工在生成期间修改',row_version=2 WHERE id=9"
            )
    with engine.connect() as connection:
        before = read_snapshot(connection).rows
    state = precheck(engine, settings, worker_probe=lambda _: 0)
    assert state["blockers"] == [] and state["old_active_runs"] == 1, state
    with engine.connect() as connection:
        assert read_snapshot(connection).rows == before
    assert apply(engine, settings, worker_probe=lambda _: 0)["status"] == "ready"
    with engine.connect() as connection:
        after = read_snapshot(connection).rows
    assert_historical_cutover_rows(before, after)
    assert apply(engine, settings, worker_probe=lambda _: 0)["status"] == "ready"
    with engine.connect() as connection:
        assert read_snapshot(connection).rows == after


def assert_historical_cutover_rows(before, after):
    from scripts.agent_runtime_migration import AUDIT_KEY, ERROR

    expected = deepcopy(before)
    assert expected.pop("agent_task_requirements") == []
    for table, dropped in (
        (
            "agent_tool_calls",
            (
                "review_payload",
                "review_hash",
                "review_version",
                "review_decision",
                "reviewed_by",
                "reviewed_at",
            ),
        ),
        ("agent_operations", ("result_digest", "evidence_kind")),
    ):
        for row in expected[table]:
            for column in dropped:
                row.pop(column)
            if row["tool_name"] in LEGACY_TOOL_NAMES[:4]:
                row["result"][AUDIT_KEY] = {"tool_name": row["tool_name"]}
                row["tool_name"] = "workbench__" + row["tool_name"]
    task, current_task = expected["agent_tasks"][0], after["agent_tasks"][0]
    assert current_task["updated_at"] >= task["updated_at"]
    task.update(
        status="stopped",
        phase="terminal",
        error=ERROR,
        row_version=task["row_version"] + 1,
        updated_at=current_task["updated_at"],
    )
    task["effective_state"].update(engine=ENGINE_VERSION, agent_policy={"stop": "boundary.v1"})
    run, current_run = expected["agent_runs"][0], after["agent_runs"][0]
    assert current_run["finished_at"] == current_run["updated_at"] >= run["updated_at"]
    run.update(
        status="cancelled",
        phase="wait",
        error=ERROR,
        finished_at=current_run["finished_at"],
        updated_at=current_run["updated_at"],
        next_run_at=None,
        message_status="idle",
        message_version=run["message_version"] + 1,
        row_version=run["row_version"] + 1,
        lease_token=None,
        lease_until=None,
        cancel_requested=1,
        active_conversation_id=None,
    )
    conversation = expected["agent_conversations"][0]
    notices = [row for row in after["agent_messages"] if row["id"] != 6]
    assert len(notices) == 1
    notice = notices[0]
    assert notice["id"] > 90 and notice["created_at"] >= run["created_at"]
    expected["agent_messages"].append(
        {
            "id": notice["id"],
            "conversation_id": 4,
            "task_id": None,
            "seq": 2,
            "item_seq": 2,
            "row_version": 1,
            "role": "assistant",
            "kind": "notice",
            "content": "执行引擎已更新，请重新发送继续",
            "references": [],
            "artifacts": [{"artifact_id": "44", "kind": "image_candidate"}],
            "idempotency_key": None,
            "request_hash": None,
            "created_at": notice["created_at"],
        }
    )
    events = sorted(after["agent_events"], key=lambda row: row["seq"])
    assert len(events) == 2
    for index, (event_type, payload) in enumerate(
        (
            (
                "message.created",
                {
                    "id": str(notice["id"]),
                    "run_id": "7",
                    "seq": 2,
                    "role": "assistant",
                    "content": notice["content"],
                    "artifacts": [{"artifact_id": "44", "kind": "image_candidate"}],
                },
            ),
            ("run.finished", {"run_id": "7", "status": "cancelled", "error": ERROR}),
        )
    ):
        event = events[index]
        assert event["id"] > 90 and event["created_at"] >= notice["created_at"]
        expected["agent_events"].append(
            {
                "id": event["id"],
                "conversation_id": 4,
                "run_id": 7,
                "seq": index + 1,
                "event_type": event_type,
                "payload": payload,
                "created_at": event["created_at"],
            }
        )
    conversation.update(
        next_message_seq=3, next_item_seq=3, next_event_seq=3, updated_at=events[-1]["created_at"]
    )
    assert after == expected


def test_offline_cutover_keeps_messages_and_current_typed_graph_and_does_not_replay(task_workspace):
    from scripts.agent_runtime_migration import apply, precheck

    factory, _settings, _model = task_workspace
    _conversation, old = new_task(task_workspace)
    context, _transport, operations = scope_graph(
        task_workspace, old, [("read", "runtime__get_generation_policy", {})]
    )
    with factory.begin() as session:
        run = session.get(AgentRun, old.run.id)
        run.checkpoint = {**run.checkpoint, "engine": "langgraph-harness.1"}
        run.lease_token = run.lease_until = None
        task = session.get(AgentTask, old.task.id)
        task.effective_state = {**task.effective_state, "engine": "langgraph-harness.1"}
        old_graphs = session.scalar(
            select(func.count())
            .select_from(AgentGraphCheckpoint)
            .where(AgentGraphCheckpoint.run_id == run.id)
        )
    assert old_graphs > 0 and operations[0].status == "succeeded"
    with factory() as session:
        service = task_service(session, _settings)
        conversation = service.create_global_conversation({}, "current-conversation")
        current = service.send_task_message(
            conversation.id,
            {"content": "当前引擎的独立任务", "model_config_id": _model},
            "current-message",
        )
    scope_graph(task_workspace, current, [("current", "runtime__get_generation_policy", {})])
    with factory.begin() as session:
        run = session.get(AgentRun, current.run.id)
        run.lease_token = run.lease_until = None
        messages = [(row.id, row.content) for row in session.scalars(select(AgentMessage))]
        current_graphs = session.scalar(
            select(func.count())
            .select_from(AgentGraphCheckpoint)
            .where(AgentGraphCheckpoint.run_id == current.run.id)
        )
    engine = factory.kw["bind"]
    with engine.connect() as connection:
        before = read_snapshot(connection).rows
    checked = precheck(engine, offline_settings(), worker_probe=lambda _settings: 0)
    assert checked["blockers"] == ["unknown_schema"] and checked["phase"] is None, checked
    with engine.connect() as connection:
        assert read_snapshot(connection).rows == before
    for _ in range(2):
        with pytest.raises(RuntimeError, match="Offline cutover refused: unknown_schema"):
            apply(engine, offline_settings(), worker_probe=lambda _settings: 0)
        with engine.connect() as connection:
            assert read_snapshot(connection).rows == before
    with factory() as session:
        old_run = session.get(AgentRun, old.run.id)
        assert old_run.checkpoint["engine"] == "langgraph-harness.1"
        assert (
            session.get(AgentTask, old.task.id).effective_state["engine"] == "langgraph-harness.1"
        )
        all_messages = list(session.scalars(select(AgentMessage)))
        assert [(row.id, row.content) for row in all_messages] == messages
        assert (
            session.scalar(
                select(func.count())
                .select_from(AgentGraphCheckpoint)
                .where(AgentGraphCheckpoint.run_id == old_run.id)
            )
            == old_graphs
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AgentGraphCheckpoint)
                .where(AgentGraphCheckpoint.run_id == current.run.id)
            )
            == current_graphs
        )
        assert session.get(AgentRun, current.run.id).checkpoint["engine"] == ENGINE_VERSION


@pytest.mark.parametrize("blocker", ["workers", "lease", "schema", "enabled"])
def test_offline_cutover_refuses_observed_workers_live_lease_unknown_schema_and_enabled_agent(
    legacy_cutover_engine, blocker
):
    from scripts.agent_runtime_migration import apply, precheck

    engine = legacy_cutover_engine
    settings = offline_settings()
    initial = precheck(engine, settings, worker_probe=lambda _: 0)
    assert initial["blockers"] == [] and initial["phase"] == 0, initial
    if blocker == "enabled":
        settings.agent_enabled = True
    if blocker == "lease":
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE agent_runs SET lease_token=REPEAT('a',32), "
                    "lease_until=DATE_ADD(UTC_TIMESTAMP(6),INTERVAL 10 MINUTE) WHERE id=7"
                )
            )
    if blocker == "schema":
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE agent_tasks ADD unexpected_runtime_column INT")
    try:

        def probe(_settings):
            return int(blocker == "workers")

        with engine.connect() as connection:
            before = read_snapshot(connection).rows
        state = precheck(engine, settings, worker_probe=probe)
        assert state["blockers"] == [
            {
                "workers": "agent_workers_running",
                "lease": "live_leases",
                "schema": "unknown_schema",
                "enabled": "agent_enabled",
            }[blocker]
        ], state
        assert state["phase"] == (None if blocker == "schema" else 0)
        with engine.connect() as connection:
            assert read_snapshot(connection).rows == before
        with pytest.raises(RuntimeError, match="Offline cutover refused"):
            apply(engine, settings, worker_probe=probe)
        with engine.connect() as connection:
            assert read_snapshot(connection).rows == before
            assert connection.scalar(text("SELECT status FROM agent_runs WHERE id=7")) == (
                "waiting_generation"
            )
            assert connection.scalar(text("SELECT content FROM agent_messages WHERE id=6")) == (
                "为角色生成图片"
            )
    finally:
        if blocker == "schema":
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE agent_tasks DROP COLUMN unexpected_runtime_column"
                )
