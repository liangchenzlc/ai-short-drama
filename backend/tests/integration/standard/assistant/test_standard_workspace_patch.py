import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain import WorkspaceSettings
from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
from short_drama.service.assistant.operations.invocation import (
    BusinessInvocation,
    BusinessInvocationService,
    InvocationScope,
)
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
)
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    new_workbench,
)
from tests.unit.standard.writing.test_workspace_settings import settings_payload

pytestmark = pytest.mark.integration
task_workspace = harness_workspace
TOOL = "workbench__apply_standard_patch"


def test_fifty_native_changes_reach_live_events_snapshot_results_and_inverse(task_workspace):
    from short_drama.domain.assistant.conversations.models import AgentEvent, AgentMessage
    from short_drama.domain.assistant.tasks.task import AgentOperation
    from tests.integration.standard.assistant.test_agent_runtime import runtime_for
    from tests.integration.standard.assistant.test_agent_subtasks import new_project_task
    from tests.integration.standard.assistant.test_global_assistant_tasks import task_service
    from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result

    factory, settings, _ = task_workspace
    accepted, project_id = new_project_task(task_workspace)
    target = accepted.task.execution_target.model_dump(mode="json")
    arguments = {
        "project_id": project_id,
        "workspace_id": target["workspace_id"],
        "actions": [
            {
                "action": "create_subject",
                "key": f"person{i}",
                "values": {"kind": "character", "name": f"角色{i}"},
            }
            for i in range(50)
        ],
    }

    def write_after_describe(body):
        described = tool_result(body, "describe")
        assert described["write_authorized"] is True
        assert TOOL in described["available_tools"]
        assert "workbench__apply_canvas_patch" not in described["available_tools"]
        return calls(("write", TOOL, arguments))

    transport = RuntimeTransport(
        [
            calls(
                (
                    "enable",
                    "runtime__enable_tools",
                    {"names": [TOOL, "runtime__describe_creation_target"]},
                )
            ),
            calls(("describe", "runtime__describe_creation_target", {})),
            write_after_describe,
            {"text": "已保存五十位角色"},
        ],
        title_reply={"text": "实时原生成果"},
    )
    runtime_for(factory, settings, transport).execute(accepted.run.id, 1)
    with factory() as session:
        service = task_service(session, settings)
        operation = session.scalar(
            select(AgentOperation).where(
                AgentOperation.run_id == accepted.run.id, AgentOperation.tool_name == TOOL
            )
        )
        assert operation.status == "succeeded", operation.error
        event = session.scalar(
            select(AgentEvent).where(
                AgentEvent.conversation_id == accepted.task.conversation_id,
                AgentEvent.event_type == "step.finished",
                AgentEvent.payload["operation_id"].as_string() == str(operation.id),
            )
        )
        final = session.scalar(
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id == accepted.task.conversation_id,
                AgentMessage.role == "assistant",
            )
            .order_by(AgentMessage.seq.desc())
        )
        assert event.created_at <= final.created_at
        operation_id, summary = operation.id, operation.result["workbench_change"]
        assert len(summary["resources"]) == 50
        assert event.payload["workbench_change"] == summary
        session.rollback()
        snapshot = service.task_runtime_state(accepted.task.conversation_id)
        saved = next(item for item in snapshot.operations if item.id == operation_id)
        assert saved.workbench_change.model_dump(mode="json", exclude_none=True) == summary
        preview = service.undo_preview(operation_id)
        assert len(preview.items) == 50 and all(item.allowed for item in preview.items)
        receipt = service.undo_batch(
            operation_id,
            {
                "preview_hash": preview.preview_hash,
                "selected_keys": [item.key for item in preview.items],
            },
            "undo-fifty",
        )
        assert receipt.workbench_change.source.id == str(receipt.id)
        assert len(receipt.workbench_change.resources) == 50
        assert SubjectService(session).list(project_id, target["workspace_id"]).total == 0


def authority(
    session, project, *, allowed=None, request_id="patch", episode_id=None, prompt_replacements=()
):
    target = {
        "mode": "standard",
        "project_id": str(project.id),
        "workspace_id": str(project.active_workspace_id),
    }
    if episode_id:
        target["episode_id"] = str(episode_id)
    return BusinessInvocation(
        actor=session.info["actor"],
        source="assistant",
        request_id=request_id,
        scope=InvocationScope(
            project_ids=frozenset({project.id}),
            tool_names=frozenset({TOOL}),
            subject_policy="selected",
            allowed_subjects=allowed or {},
            execution_target=target,
            standard_workspace_scope=allowed is None,
            prompt_replacements=frozenset(prompt_replacements),
        ),
    )


def apply(session, project, actions, *, identity=None, **versions):
    from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch
    from short_drama.service.assistant.operations.standard import apply_standard_patch_locked

    return BusinessInvocationService(session).execute(
        identity or authority(session, project),
        TOOL,
        ApplyStandardPatch.model_validate(
            {
                "project_id": project.id,
                "workspace_id": project.active_workspace_id,
                "actions": actions,
                **versions,
            }
        ),
        apply_standard_patch_locked,
        mutating=True,
    )


def test_batch_saves_native_documents_and_script_with_field_receipt_and_revision(db_session):
    p = new_workbench(db_session)
    episode = new_episode(db_session, p, script="原文")
    with db_session.begin():
        row = db_session.get(WorkspaceSettings, p.active_workspace_id)
        row.source_text, row.genre = "长原文\n" * 10000, "悬疑"
        row.target_episode_duration_seconds, row.audience_gender, row.audience_age = (
            90,
            "female",
            "senior",
        )
    settings = WorkspaceSettingsService(db_session).get(p.id, p.active_workspace_id)
    result = apply(
        db_session,
        p,
        [
            {
                "action": "save_workspace_settings",
                "values": settings_payload(settings, aspect_ratio="16:9"),
            },
            {"action": "update_story_document", "patch": {"row_version": "1", "synopsis": "梗概"}},
            {
                "action": "update_episode",
                "episode_id": episode.id,
                "patch": {"row_version": "1", "script": "助手剧本"},
            },
        ],
    )
    saved = WorkspaceSettingsService(db_session).get(p.id, p.active_workspace_id)
    assert saved.aspect_ratio == "16:9"
    assert saved.model_dump(
        exclude={"aspect_ratio", "row_version", "updated_at"}
    ) == settings.model_dump(exclude={"aspect_ratio", "row_version", "updated_at"})
    assert StoryDocumentService(db_session).get(p.id, p.active_workspace_id).synopsis == "梗概"
    episodes = EpisodeService(db_session)
    assert episodes.get(p.id, p.active_workspace_id, episode.id).script == "助手剧本"
    revision = episodes.revisions(p.id, p.active_workspace_id, episode.id)["items"][0]
    assert revision.source == "assistant" and revision.after_version == 2
    summary = result["workbench_change"]
    assert summary["workspace_id"] == str(p.active_workspace_id)
    assert summary["account_id"] == str(db_session.info["actor"].user_id)
    assert summary["resources"][-1] == {
        "kind": "episode",
        "id": str(episode.id),
        "action": "updated",
        "row_version": "2",
    }
    assert "助手剧本" not in str(summary) and "梗概" not in str(summary)
    assert {ref["kind"] for ref in result["result_refs"]} == {
        "workspace_settings",
        "story",
        "episode",
    }
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        change = next(item for item in receipt.changes if item["kind"] == "workspace_settings")
        assert change["before"] == {"row_version": "1", "aspect_ratio": "9:16"}
        assert change["after"] == {"row_version": "2", "aspect_ratio": "16:9"}
        story = next(change for change in receipt.changes if change["kind"] == "story")
        assert story["before"] == {"synopsis": "", "row_version": "1"}
        assert story["after"] == {"synopsis": "梗概", "row_version": "2"}
        assert receipt.result["workbench_change"] == summary


def test_native_create_reorder_delete_and_request_replay_are_atomic(db_session):
    p = new_workbench(db_session)
    first, second = new_episode(db_session, p), new_episode(db_session, p)
    asset = new_asset(db_session, p, kind="prop", name="信")
    shot = new_shot(db_session, p, first, script="本集镜头", asset_ids=[asset.id])
    actions = [
        {"action": "create_episode", "key": "new", "values": {"title": "新一集"}},
        {"action": "delete_episode", "episode_id": first.id, "row_version": "1"},
    ]
    result = apply(db_session, p, actions, episodes_version="3")
    assert apply(db_session, p, actions, episodes_version="3") == result
    created_id = result["temporary_ids"]["new"]
    assert result["collection_versions"]["episodes_version"] == "5"
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        deleted = next(change for change in receipt.changes if change["status"] == "deleted")
        assert deleted["deleted_shots"] == [
            {
                "kind": "shot",
                "id": str(shot.id),
                "episode_id": str(first.id),
                "before": {"row_version": "1", "deleted": False, "asset_ids": [str(asset.id)]},
                "after": {"row_version": "2", "deleted": True, "asset_ids": []},
            }
        ]
        shifted = next(change for change in receipt.changes if change["id"] == str(second.id))
        assert shifted["before"]["position"] == 2 and shifted["after"]["position"] == 1
    episodes = EpisodeService(db_session)
    assert [row.id for row in episodes.list(p.id, p.active_workspace_id).items] == [
        second.id,
        int(created_id),
    ]
    reordered = apply(
        db_session,
        p,
        [{"action": "reorder_episodes", "episode_ids": [created_id, second.id]}],
        identity=authority(db_session, p, request_id="order"),
        episodes_version="5",
    )
    assert reordered["workbench_change"]["collections"] == [{"kind": "episodes", "version": "6"}]
    assert episodes.list(p.id, p.active_workspace_id).items[0].id == int(created_id)
    from short_drama.domain import ShotScript

    with db_session.get_bind().connect() as connection:
        assert connection.scalar(
            select(ShotScript.__table__.c.deleted_at).where(ShotScript.__table__.c.id == shot.id)
        )
    with pytest.raises(BusinessError) as conflict:
        apply(db_session, p, actions[:-1], episodes_version="3")
    assert conflict.value.status_code == 409
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 2


@pytest.mark.parametrize("bad_version", ["1", "999"])
def test_first_stale_or_unrelated_later_version_rolls_back_entire_batch(db_session, bad_version):
    p = new_workbench(db_session)
    ep = new_episode(db_session, p)
    EpisodeService(db_session).patch(
        p.id, p.active_workspace_id, ep.id, {"row_version": 1, "title": "人工改稿"}
    )
    actions = [
        {"action": "create_episode", "key": "rollback", "values": {"title": "不能新增"}},
        {"action": "update_story_document", "patch": {"row_version": "1", "synopsis": "不能落地"}},
        {
            "action": "update_episode",
            "episode_id": ep.id,
            "patch": {"row_version": "2", "script": "第一稿"},
        },
        {
            "action": "update_episode",
            "episode_id": ep.id,
            "patch": {"row_version": bad_version, "script": "错误稿"},
        },
    ]
    if bad_version == "1":
        actions[2]["patch"]["row_version"] = "1"
    with pytest.raises(WorkflowError) as error:
        apply(db_session, p, actions, episodes_version="2")
    assert error.value.code == "entity_version_conflict"
    assert StoryDocumentService(db_session).get(p.id, p.active_workspace_id).synopsis == ""
    assert EpisodeService(db_session).get(p.id, p.active_workspace_id, ep.id).script == ""
    assert EpisodeService(db_session).list(p.id, p.active_workspace_id).total == 1
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 0


def test_batch_tracks_initial_and_current_versions_without_overwriting_external_changes(db_session):
    p = new_workbench(db_session)
    ep = new_episode(db_session, p, script="原文")
    apply(
        db_session,
        p,
        [
            {
                "action": "update_episode",
                "episode_id": ep.id,
                "patch": {"row_version": "1", "script": "一稿"},
            },
            {
                "action": "update_episode",
                "episode_id": ep.id,
                "patch": {"row_version": "1", "script": "二稿"},
            },
            {
                "action": "update_episode",
                "episode_id": ep.id,
                "patch": {"row_version": "3", "script": "导入稿", "change_source": "import"},
            },
        ],
    )
    service = EpisodeService(db_session)
    assert service.get(p.id, p.active_workspace_id, ep.id).row_version == 4
    assert [
        row.source for row in service.revisions(p.id, p.active_workspace_id, ep.id)["items"]
    ] == ["import", "assistant", "assistant"]


def test_wrong_collection_version_and_selected_entity_do_not_grant_workspace_creation(db_session):
    p = new_workbench(db_session)
    with pytest.raises(WorkflowError) as conflict:
        apply(
            db_session,
            p,
            [{"action": "create_episode", "key": "new", "values": {}}],
            episodes_version="9",
        )
    assert conflict.value.code == "collection_version_conflict"
    selected = authority(
        db_session, p, allowed={"workspace": frozenset({str(p.active_workspace_id)})}
    )
    with pytest.raises(WorkflowError) as denied:
        apply(
            db_session,
            p,
            [{"action": "create_episode", "key": "new", "values": {}}],
            identity=selected,
            episodes_version="1",
        )
    assert denied.value.status_code == 403
    assert EpisodeService(db_session).list(p.id, p.active_workspace_id).total == 0


def test_selected_episode_can_be_deleted_without_authorizing_another_episode(db_session):
    p = new_workbench(db_session)
    first, second = new_episode(db_session, p), new_episode(db_session, p)
    selected = authority(
        db_session,
        p,
        allowed={"episode": frozenset({str(first.id)})},
        episode_id=first.id,
    )
    with pytest.raises(WorkflowError) as denied:
        apply(
            db_session,
            p,
            [
                {
                    "action": "update_episode",
                    "episode_id": second.id,
                    "patch": {"row_version": "1", "script": "不能写"},
                }
            ],
            identity=selected,
        )
    assert denied.value.status_code == 403
    apply(
        db_session,
        p,
        [
            {
                "action": "delete_episode",
                "episode_id": first.id,
                "row_version": "1",
            }
        ],
        identity=selected,
        episodes_version="3",
    )
    remaining = EpisodeService(db_session).get(p.id, p.active_workspace_id, second.id)
    assert remaining.script == "" and remaining.row_version == 1 and remaining.position == 1


def test_flat_batch_rejects_old_protocol_duplicate_keys_and_oversized_content():
    from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch

    base = {"project_id": "1", "workspace_id": "2", "episodes_version": "1"}
    action = {"action": "create_episode", "key": "one", "values": {}}
    for values in (
        base | {"patch": {"actions": [action]}},
        base | {"actions": [action, action]},
        base | {"actions": [action | {"values": {"script": "界" * 350000}}]},
    ):
        with pytest.raises(ValidationError):
            ApplyStandardPatch.model_validate(values)
    for action in ("edit_dialogue", "create_sound_line", "update_sound_line"):
        with pytest.raises(ValidationError):
            ApplyStandardPatch.model_validate(base | {"actions": [{"action": action}]})


def test_subject_asset_batch_uses_real_bindings_versions_and_replays(db_session):
    p = new_workbench(db_session)
    actions = [
        {
            "action": "create_subject",
            "key": "person",
            "values": {
                "kind": "character",
                "name": "林晚",
                "profile": {"identity": "记者"},
            },
        },
        {
            "action": "create_asset",
            "key": "coat",
            "values": {
                "kind": "character",
                "subject_id": "$person",
            },
        },
        {
            "action": "create_asset",
            "key": "shirt",
            "values": {
                "kind": "character",
                "name": "便装",
                "subject_id": "$person",
            },
        },
        {
            "action": "update_subject",
            "subject": "$person",
            "patch": {
                "row_version": "1",
                "description": "短发，深色外套",
                "archived": True,
            },
        },
        {
            "action": "update_subject",
            "subject": "$person",
            "patch": {
                "row_version": "1",
                "archived": False,
            },
        },
        {
            "action": "update_asset",
            "asset": "$coat",
            "patch": {
                "row_version": "1",
                "name": "冬装",
            },
        },
        {
            "action": "create_subject",
            "key": "cafe",
            "values": {
                "kind": "scene",
                "name": "咖啡馆",
                "profile": {
                    "location": "内景",
                    "place": "老城区",
                    "role": "主要场景",
                },
            },
        },
        {
            "action": "create_asset",
            "key": "cafe_asset",
            "values": {
                "kind": "scene",
                "subject_id": "$cafe",
            },
        },
        {
            "action": "create_subject",
            "key": "letter",
            "values": {
                "kind": "prop",
                "name": "密信",
                "profile": {
                    "owner": "林晚",
                    "role": "线索道具",
                },
            },
        },
        {
            "action": "create_asset",
            "key": "letter_asset",
            "values": {
                "kind": "prop",
                "subject_id": "$letter",
            },
        },
    ]
    result = apply(db_session, p, actions)
    assert apply(db_session, p, actions) == result
    ids = result["temporary_ids"]
    subject = SubjectService(db_session).get(p.id, p.active_workspace_id, ids["person"])
    assert subject.row_version == 3 and not subject.archived
    assert subject.description == "短发，深色外套" and subject.profile["identity"] == "记者"
    library = AssetLibraryService(db_session)
    coat = library.get(p.id, p.active_workspace_id, ids["coat"])
    shirt = library.get(p.id, p.active_workspace_id, ids["shirt"])
    assert coat.name == "冬装" and coat.row_version == 2
    assert coat.subject.id == shirt.subject.id == subject.id
    assert coat.subject.description == subject.description
    cafe = library.get(p.id, p.active_workspace_id, ids["cafe_asset"])
    letter = library.get(p.id, p.active_workspace_id, ids["letter_asset"])
    assert cafe.subject.profile == {
        "location": "内景",
        "time": "",
        "place": "老城区",
        "role": "主要场景",
    }
    assert (
        letter.subject.profile["owner"] == "林晚" and letter.subject.profile["role"] == "线索道具"
    )
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        created = next(change for change in receipt.changes if change["id"] == ids["coat"])
    assert created["after"]["name"] == "未命名资产"
    assert {entry["kind"] for entry in result["workbench_change"]["collections"]} == {
        "subjects",
        "assets",
    }
    assert "短发" not in str(result["workbench_change"])


@pytest.mark.parametrize("foreign, kind", [(False, "scene"), (True, "character")])
def test_invalid_subject_binding_rolls_back_created_objects_and_receipt(db_session, foreign, kind):
    p = new_workbench(db_session)
    target = new_workbench(db_session) if foreign else p
    subject = new_subject(db_session, target, kind=kind, name="不能绑定")
    with pytest.raises(BusinessError):
        apply(
            db_session,
            p,
            [
                {
                    "action": "create_subject",
                    "key": "rollback",
                    "values": {
                        "kind": "prop",
                        "name": "应回滚",
                    },
                },
                {
                    "action": "create_asset",
                    "key": "bad",
                    "values": {
                        "kind": "character",
                        "subject_id": str(subject.id),
                    },
                },
            ],
        )
    assert SubjectService(db_session).list(p.id, p.active_workspace_id, kind="prop").total == 0
    assert AssetLibraryService(db_session).list(p.id, p.active_workspace_id)["total"] == 0
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 0


def test_asset_delete_receipt_preserves_native_shot_relation_effects(db_session):
    p = new_workbench(db_session)
    episode = new_episode(db_session, p)
    asset = new_asset(db_session, p, kind="prop", name="信")
    shot = new_shot(db_session, p, episode, asset_ids=[asset.id])
    result = apply(
        db_session,
        p,
        [
            {
                "action": "delete_asset",
                "asset": str(asset.id),
                "row_version": "1",
            }
        ],
    )
    assert AssetLibraryService(db_session).list(p.id, p.active_workspace_id)["total"] == 0
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        removed = receipt.changes[0]
    assert removed["before"]["deleted"] is False and removed["after"]["deleted"] is True
    assert removed["affected_shots"][0]["before"]["asset_ids"] == [str(asset.id)]
    assert removed["affected_shots"][0]["after"]["asset_ids"] == []
    assert {entry["kind"] for entry in result["workbench_change"]["resources"]} == {"asset", "shot"}
    assert any(entry["id"] == str(shot.id) for entry in result["result_refs"])


def test_subject_reference_validation_rejects_forward_duplicate_and_wrong_kind():
    from short_drama.schemas.assistant.operations.standard import ApplyStandardPatch

    subject = {
        "action": "create_subject",
        "key": "person",
        "values": {
            "kind": "character",
            "name": "林晚",
        },
    }
    asset = {
        "action": "create_asset",
        "key": "coat",
        "values": {
            "kind": "character",
            "subject_id": "$person",
        },
    }
    for actions in (
        [asset, subject],
        [subject, subject],
        [
            subject,
            asset,
            {
                "action": "update_subject",
                "subject": "$coat",
                "patch": {
                    "row_version": "1",
                    "summary": "错误类型",
                },
            },
        ],
    ):
        with pytest.raises(ValidationError):
            ApplyStandardPatch.model_validate(
                {
                    "project_id": "1",
                    "workspace_id": "2",
                    "actions": actions,
                }
            )


def test_same_value_asset_save_keeps_native_version_fence_in_receipt(db_session):
    p = new_workbench(db_session)
    asset = new_asset(db_session, p, kind="prop", name="信")
    result = apply(
        db_session,
        p,
        [{"action": "update_asset", "asset": asset.id, "patch": {"row_version": 1, "name": "信"}}],
    )
    assert result["result_refs"][0]["row_version"] == "2"
    assert result["workbench_change"]["resources"][0]["row_version"] == "2"
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        assert receipt.changes[0]["before"] == {"row_version": "1"}
        assert receipt.changes[0]["after"] == {"row_version": "2"}
    with pytest.raises(WorkflowError) as stale:
        AssetLibraryService(db_session).patch(
            p.id, p.active_workspace_id, asset.id, {"row_version": 1, "name": "延迟旧稿"}
        )
    assert stale.value.code == "asset_version_conflict"


def test_shots_and_personal_settings_share_native_reads_and_batch_versions(db_session):
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    p = new_workbench(db_session)
    ep = new_episode(db_session, p)
    actions = [
        {"action": "create_asset", "key": "letter", "values": {"kind": "prop"}},
        {"action": "create_shot", "key": "first", "values": {"asset_ids": ["$letter"]}},
        {
            "action": "create_shot",
            "key": "second",
            "values": {"title": "抵达", "script": "进入旧站", "duration_ms": 3000},
        },
        {
            "action": "create_shot",
            "key": "third",
            "values": {"title": "来信", "details": {"camera_angle": "平视"}},
        },
        {
            "action": "update_shot",
            "shot": "$first",
            "patch": {"row_version": "1", "script": "发现来信"},
        },
        {
            "action": "set_shot_assets",
            "shot": "$second",
            "row_version": "1",
            "asset_ids": ["$letter"],
        },
        {"action": "reorder_shots", "shot_ids": ["$third", "$first", "$second"]},
        *[
            {
                "action": "save_generation_settings",
                "purpose": "storyboard_image",
                "object": f"${key}",
                "values": {
                    "row_version": None,
                    "input_text": f"画面 {key}",
                    "image_settings": {"count": 2},
                },
            }
            for key in ("first", "second", "third")
        ],
        {
            "action": "save_generation_settings",
            "purpose": "asset_image",
            "object": "$letter",
            "values": {"input_text": "泛黄的信纸"},
        },
    ]
    result = apply(db_session, p, actions, episode_id=ep.id, shots_version="1")
    ids = result["temporary_ids"]
    service = ProjectStoryboardService(db_session)
    page = service.list(p.id, p.active_workspace_id, ep.id)
    assert [str(row.id) for row in page.items] == [ids[key] for key in ("third", "first", "second")]
    first = service.get(p.id, p.active_workspace_id, ep.id, ids["first"])
    assert first.title == "未命名分镜" and first.script == "发现来信"
    assert first.asset_ids == [int(ids["letter"])] and first.duration_ms == 3000
    assert first.generation_settings.prompt_summary == "画面 first"
    assert first.generation_settings.settings_version == 1
    assert page.items[1].generation_settings == first.generation_settings
    asset = AssetLibraryService(db_session).get(p.id, p.active_workspace_id, ids["letter"])
    assert asset.generation_settings.prompt_summary == "泛黄的信纸"
    assert result["collection_versions"]["shots_version"] == "5"
    settings = [ref for ref in result["result_refs"] if ref["kind"] == "generation_settings"]
    assert len(settings) == 4 and all(ref["settings_version"] == "1" for ref in settings)
    assert "画面" not in str(result["workbench_change"])
    assert apply(db_session, p, actions, episode_id=ep.id, shots_version="1") == result
    deleted = apply(
        db_session,
        p,
        [{"action": "delete_shot", "shot": ids["first"], "row_version": "2"}],
        identity=authority(db_session, p, request_id="delete-shot"),
        episode_id=ep.id,
        shots_version="5",
    )
    remaining = service.list(p.id, p.active_workspace_id, ep.id)
    assert [(str(row.id), row.position) for row in remaining.items] == [
        (ids["third"], 1),
        (ids["second"], 2),
    ]
    assert remaining.shots_version == 6
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(deleted["business_invocation_id"]))
        removed = next(change for change in receipt.changes if change["status"] == "deleted")
        assert removed["before"]["script"] == "发现来信"
        assert removed["before"]["asset_ids"] == [ids["letter"]]
        assert removed["after"]["deleted"] and removed["after"]["asset_ids"] == []
        shifted = next(change for change in receipt.changes if change["id"] == ids["second"])
        assert shifted["before"]["position"] == 3 and shifted["after"]["position"] == 2


def test_shot_scope_or_settings_conflict_rolls_back_batch_and_receipt(db_session):
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    p = new_workbench(db_session)
    first, other = new_episode(db_session, p), new_episode(db_session, p)
    shot = new_shot(db_session, p, first)
    service = UserCreationDraftService(db_session)
    saved = service.save_for_scope(
        p.id, p.active_workspace_id, "storyboard_image", shot.id, {"input_text": "人工输入"}
    )
    for index, (episode_id, version) in enumerate(
        ((other.id, saved.row_version), (first.id, None))
    ):
        with pytest.raises(BusinessError):
            apply(
                db_session,
                p,
                [
                    {"action": "create_shot", "key": "rollback", "values": {}},
                    {
                        "action": "save_generation_settings",
                        "purpose": "storyboard_image",
                        "object": shot.id,
                        "values": {"row_version": version, "input_text": "不能覆盖"},
                    },
                ],
                episode_id=episode_id,
                shots_version="1" if episode_id == other.id else "2",
                identity=authority(db_session, p, request_id=f"bad-{index}"),
            )
    assert (
        service.get_for_scope(p.id, p.active_workspace_id, "storyboard_image", shot.id).input_text
        == "人工输入"
    )
    assert (
        ProjectStoryboardService(db_session).list(p.id, p.active_workspace_id, other.id).total == 0
    )
    assert (
        ProjectStoryboardService(db_session).list(p.id, p.active_workspace_id, first.id).total == 1
    )
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 0


def test_native_shot_create_persists_default_title(db_session):
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    p = new_workbench(db_session)
    ep = new_episode(db_session, p)
    service = ProjectStoryboardService(db_session)
    result, created = service.create(
        p.id, p.active_workspace_id, ep.id, {"shots_version": "1"}, idempotency_key="default-shot"
    )
    assert created
    assert service.get(p.id, p.active_workspace_id, ep.id, result.shot.id).title == "未命名分镜"


def test_selected_episode_can_create_but_selected_shot_cannot_expand_container(db_session):
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    p = new_workbench(db_session)
    ep = new_episode(db_session, p)
    shot = new_shot(db_session, p, ep)
    action = {"action": "create_shot", "key": "new", "values": {}}
    selected = authority(db_session, p, allowed={"shot": frozenset({str(shot.id)})})
    with pytest.raises(WorkflowError) as denied:
        apply(db_session, p, [action], identity=selected, episode_id=ep.id, shots_version="2")
    assert denied.value.status_code == 403
    selected = authority(db_session, p, allowed={"episode": frozenset({str(ep.id)})})
    result = apply(db_session, p, [action], identity=selected, episode_id=ep.id, shots_version="2")
    assert result["temporary_ids"]["new"]
    assert ProjectStoryboardService(db_session).list(p.id, p.active_workspace_id, ep.id).total == 2


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_clear_current_image_preserves_history_and_receipt_binding(db_session, kind):
    from short_drama.core.config import Settings
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.unit.standard.assets.test_manual_images import (
        VersionedStorage,
        selection,
        upload_files,
    )

    p = new_workbench(db_session)
    ep = new_episode(db_session, p)
    target = (
        new_asset(db_session, p, kind="prop") if kind == "asset" else new_shot(db_session, p, ep)
    )
    images = ImageUploadService(
        db_session, Settings(_env_file=None, auth_enabled=False), VersionedStorage()
    )
    group = (
        images.upload_asset(p.id, p.active_workspace_id, target.id, upload_files())
        if kind == "asset"
        else images.upload_shot(p.id, p.active_workspace_id, ep.id, target.id, upload_files())
    )
    images.primary(
        group.id,
        {
            key: value
            for key, value in selection(group.model_dump(mode="json")).items()
            if key != "group_id"
        },
    )
    result = apply(
        db_session,
        p,
        [
            {
                "action": "clear_current_image",
                "target_kind": kind,
                "target": target.id,
                "row_version": "2",
            }
        ],
        episode_id=ep.id if kind == "shot" else None,
    )
    old = images.detail(group.id)
    assert not old["is_current"] and len(old["items"]) == 2
    assert old["items"][0]["media_id"] == str(group.items[0].media_id)
    with db_session.begin():
        changes = db_session.get(
            BusinessToolInvocation, int(result["business_invocation_id"])
        ).changes
        assert changes[0]["before"]["image_groups"][str(group.id)]["is_current"]
        assert not changes[0]["after"]["image_groups"][str(group.id)]["is_current"]
    if kind == "asset":
        assert (
            AssetLibraryService(db_session).get(p.id, p.active_workspace_id, target.id).media_id
            is None
        )
    else:
        assert (
            ProjectStoryboardService(db_session)
            .get(p.id, p.active_workspace_id, ep.id, target.id)
            .image
            is None
        )


def test_generation_setting_content_version_is_not_save_row_version_and_media_is_scoped(db_session):
    from short_drama.core.config import Settings
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.unit.standard.assets.test_manual_images import VersionedStorage, upload_files

    p = new_workbench(db_session)
    asset = new_asset(db_session, p, kind="prop")
    service = UserCreationDraftService(db_session)
    saved = service.save_for_scope(
        p.id, p.active_workspace_id, "asset_image", asset.id, {"input_text": "原稿"}
    )
    saved = service.save_for_scope(
        p.id,
        p.active_workspace_id,
        "asset_image",
        asset.id,
        {"row_version": saved.row_version, "input_text": "原稿"},
    )
    assert saved.row_version == 2 and saved.draft_version == 1
    result = apply(
        db_session,
        p,
        [
            {
                "action": "save_generation_settings",
                "purpose": "asset_image",
                "object": asset.id,
                "values": {"row_version": "2", "input_text": "修改稿"},
            }
        ],
        identity=authority(
            db_session, p, prompt_replacements=[f"generation_settings:{asset.id}:asset_image"]
        ),
    )
    assert result["result_refs"][0]["settings_version"] == "2"
    assert result["result_refs"][0]["row_version"] == "3"
    other = new_workbench(db_session)
    foreign = new_asset(db_session, other, kind="scene")
    images = ImageUploadService(
        db_session, Settings(_env_file=None, auth_enabled=False), VersionedStorage()
    )
    group = images.upload_asset(other.id, other.active_workspace_id, foreign.id, upload_files())
    with pytest.raises(BusinessError):
        apply(
            db_session,
            p,
            [
                {"action": "create_asset", "key": "rollback", "values": {"kind": "prop"}},
                {
                    "action": "save_generation_settings",
                    "purpose": "asset_image",
                    "object": asset.id,
                    "values": {
                        "row_version": "3",
                        "reference_media_ids": [str(group.items[0].media_id)],
                    },
                },
            ],
            identity=authority(db_session, p, request_id="foreign-media"),
        )
    assert AssetLibraryService(db_session).list(p.id, p.active_workspace_id)["total"] == 1
    assert (
        service.get_for_scope(p.id, p.active_workspace_id, "asset_image", asset.id).input_text
        == "修改稿"
    )


def test_assistant_saves_role_preset_and_matching_primary_without_overwriting_existing_prompt(
    db_session,
):
    from short_drama.core.config import Settings
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.media.image_groups.groups import ImageGroupService
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.unit.standard.assets.test_manual_images import (
        VersionedStorage,
        selection,
        upload_files,
    )

    project = new_workbench(db_session)
    pid, wid = project.id, project.active_workspace_id
    person = new_subject(db_session, project, kind="character", name="林晚")
    coat = new_asset(db_session, project, kind="character", name="雨衣", subject_id=person.id)
    settings, storage = Settings(_env_file=None, auth_enabled=False), VersionedStorage()
    group = ImageUploadService(db_session, settings, storage).upload_asset(
        pid, wid, coat.id, upload_files(1)
    )
    selected = selection(group.model_dump(mode="json"))
    ImageGroupService(db_session, settings, storage).primary(selected.pop("group_id"), selected)
    response = apply(
        db_session,
        project,
        [
            {
                "action": "create_asset",
                "key": "pajamas",
                "values": {
                    "kind": "character",
                    "name": "睡衣",
                    "subject_id": person.id,
                },
            },
            {
                "action": "save_generation_settings",
                "purpose": "asset_image",
                "object": "$pajamas",
                "values": {"input_text": "米色棉质睡衣"},
                "preset_id": "character_four_views",
                "reference_asset_ids": [coat.id, coat.id],
            },
        ],
    )
    target = response["result_refs"][0]["id"]
    target_asset = AssetLibraryService(db_session).get(pid, wid, target)
    service = UserCreationDraftService(db_session)
    draft = service.get_for_scope(pid, wid, "asset_image", target)
    assert target_asset.subject_id == coat.subject_id == person.id
    assert draft.input_text == "米色棉质睡衣\n[角色四视图]\n@图片1：林晚-雨衣"
    assert draft.reference_media_ids == [group.items[0].media_id]

    service.save_for_scope(pid, wid, "asset_image", coat.id, {"input_text": "保留的提示词"})
    with pytest.raises(WorkflowError) as preserved:
        apply(
            db_session,
            project,
            [
                {
                    "action": "save_generation_settings",
                    "purpose": "asset_image",
                    "object": coat.id,
                    "values": {"row_version": 1},
                    "preset_id": "character_four_views",
                }
            ],
            identity=authority(db_session, project, request_id="attempt-replace-prompt"),
        )
    assert preserved.value.code == "generation_prompt_preserved"
    assert service.get_for_scope(pid, wid, "asset_image", coat.id).input_text == "保留的提示词"


@pytest.mark.parametrize(
    "action_name",
    [
        "save_workspace_settings",
        "update_story_document",
        "create_episode",
        "update_episode",
        "delete_episode",
        "reorder_episodes",
        "create_subject",
        "update_subject",
        "create_asset",
        "update_asset",
        "delete_asset",
        "create_shot",
        "update_shot",
        "delete_shot",
        "reorder_shots",
        "set_shot_assets",
        "save_generation_settings",
        "clear_current_image",
    ],
)
def test_native_eighteen_action_inverses_restore_fields_and_domain_relationships(
    db_session, action_name
):
    from types import SimpleNamespace

    from short_drama.core.config import Settings
    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        native_state,
        preview_standard_change,
        restore_standard_locked,
    )
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.support.workbench_fixtures import new_workbench_graph
    from tests.unit.standard.assets.test_manual_images import (
        VersionedStorage,
        selection,
        upload_files,
    )

    graph = new_workbench_graph(db_session)
    project, episode, subject, asset, shot = (
        graph.project,
        graph.episodes[0],
        graph.subject,
        graph.assets[0],
        graph.shot,
    )
    extra = new_shot(db_session, project, episode, title="second")
    wid = project.active_workspace_id
    episodes = EpisodeService(db_session).list(project.id, wid)
    shots = ProjectStoryboardService(db_session).list(project.id, wid, episode.id)
    settings = WorkspaceSettingsService(db_session).get(project.id, wid)
    story = StoryDocumentService(db_session).get(project.id, wid)
    actions = {
        "save_workspace_settings": {"values": settings_payload(settings, format="single")},
        "update_story_document": {
            "patch": {"row_version": story.row_version, "synopsis": "changed"}
        },
        "create_episode": {"key": "newEpisode", "values": {"title": "new"}},
        "update_episode": {
            "episode_id": episode.id,
            "patch": {"row_version": episode.row_version, "script": "changed"},
        },
        "delete_episode": {"episode_id": episode.id, "row_version": episode.row_version},
        "reorder_episodes": {"episode_ids": [graph.episodes[1].id, episode.id]},
        "create_subject": {"key": "person", "values": {"kind": "character", "name": "new"}},
        "update_subject": {
            "subject": subject.id,
            "patch": {"row_version": subject.row_version, "name": "renamed", "archived": True},
        },
        "create_asset": {
            "key": "asset",
            "values": {"kind": "character", "name": "new", "subject_id": subject.id},
        },
        "update_asset": {
            "asset": asset.id,
            "patch": {"row_version": asset.row_version, "name": "renamed", "subject_id": None},
        },
        "delete_asset": {"asset": asset.id, "row_version": asset.row_version},
        "create_shot": {"key": "shot", "values": {"title": "new", "asset_ids": [asset.id]}},
        "update_shot": {
            "shot": shot.id,
            "patch": {"row_version": shot.row_version, "script": "changed"},
        },
        "delete_shot": {"shot": shot.id, "row_version": shot.row_version},
        "reorder_shots": {"shot_ids": [extra.id, shot.id]},
        "set_shot_assets": {
            "shot": shot.id,
            "row_version": shot.row_version,
            "asset_ids": [graph.assets[1].id],
        },
        "save_generation_settings": {
            "purpose": "asset_image",
            "object": asset.id,
            "values": {"input_text": "new prompt"},
        },
        "clear_current_image": {
            "target_kind": "asset",
            "target": asset.id,
            "row_version": asset.row_version,
        },
    }
    if action_name == "clear_current_image":
        images = ImageUploadService(
            db_session, Settings(_env_file=None, auth_enabled=False), VersionedStorage()
        )
        group = images.upload_asset(project.id, wid, asset.id, upload_files())
        images.primary(
            group.id,
            {
                key: value
                for key, value in selection(group.model_dump(mode="json")).items()
                if key != "group_id"
            },
        )
        actions[action_name]["row_version"] = "2"
    result = apply(
        db_session,
        project,
        [{"action": action_name, **actions[action_name]}],
        episode_id=episode.id,
        episodes_version=episodes.episodes_version,
        shots_version=shots.shots_version,
    )
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        operation = SimpleNamespace(id=receipt.id, result=result)
        changes = consolidated_changes(receipt.changes)
        if action_name == "save_workspace_settings":
            assert receipt.changes[0]["before"]["planned_episode_count"] == 10
            assert receipt.changes[0]["after"]["planned_episode_count"] == 1
        service = SimpleNamespace(session=db_session)
        previews = [
            preview_standard_change(service, project, operation, change, changes, [])
            for change in changes.values()
        ]
        assert all(reason is None for reason, _current, _requires in previews), previews
        inverse, refs = restore_standard_locked(service, project, operation, changes, set(changes))
        assert inverse and refs
        refs_by_key = {(ref["kind"], ref["id"]): ref for ref in refs}
        for change in changes.values():
            before = change["before"]
            assert refs_by_key[change["kind"], change["id"]]["status"] == (
                "deleted" if before is None and change["kind"] != "subject" else "restored"
            )
            if before is None:
                if change["kind"] == "generation_settings":
                    assert (
                        UserCreationDraftService(db_session).get_for_scope_locked(
                            project.id, wid, change["target"]["purpose"], change["id"]
                        )
                        is None
                    )
                    continue
                expected = {"archived" if change["kind"] == "subject" else "deleted": True}
                if change["kind"] == "subject":
                    assert (
                        SubjectService(db_session)
                        .get_locked(project.id, wid, change["id"])
                        .archived
                    )
            else:
                expected = {
                    key: value
                    for key, value in before.items()
                    if key not in {"row_version", "shots_version"}
                }
            current = native_state(db_session, project, wid, change, expected)
            if action_name == "clear_current_image":
                assert current["media_id"] == expected["media_id"]
                assert current["current_version_id"] != expected["current_version_id"]
                assert current["image_groups"].keys() == expected["image_groups"].keys()
                for group_id, group in expected["image_groups"].items():
                    restored = current["image_groups"][group_id]
                    assert {
                        key: value for key, value in restored.items() if key != "primary_version"
                    } == {key: value for key, value in group.items() if key != "primary_version"}
                    assert int(restored["primary_version"]) > int(group["primary_version"])
            else:
                assert current == expected
            for nested in [*change.get("deleted_shots", []), *change.get("affected_shots", [])]:
                expected = {
                    key: value for key, value in nested["before"].items() if key != "row_version"
                }
                assert native_state(db_session, project, wid, nested, expected) == expected


def test_seven_result_kinds_read_current_native_content_and_paginate(db_session):
    import json
    from collections import defaultdict

    from short_drama.agent.context.standard_results import read_standard_results_locked
    from short_drama.domain.assistant.conversations.models import AgentConversation
    from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
    from short_drama.schemas.assistant.operations.tool_inputs import ReadTaskResults
    from tests.support.workbench_fixtures import new_workbench_graph
    from tests.unit.standard.assistant.test_creation_history_scope import assistant_history

    graph = new_workbench_graph(db_session)
    p, wid = graph.project, graph.project.active_workspace_id
    settings = WorkspaceSettingsService(db_session).get(p.id, wid)
    first = apply(
        db_session,
        p,
        [
            {
                "action": "save_workspace_settings",
                "values": settings_payload(settings, visual_style="国风水墨"),
            },
            {"action": "update_story_document", "patch": {"row_version": "2", "synopsis": "first"}},
            {
                "action": "update_episode",
                "episode_id": graph.episodes[0].id,
                "patch": {"row_version": graph.episodes[0].row_version, "script": "first"},
            },
            {
                "action": "update_subject",
                "subject": graph.subject.id,
                "patch": {"row_version": "1", "summary": "first"},
            },
            {
                "action": "update_asset",
                "asset": graph.assets[0].id,
                "patch": {"row_version": "1", "name": "first"},
            },
            {
                "action": "update_shot",
                "shot": graph.shot.id,
                "patch": {"row_version": graph.shot.row_version, "script": "first"},
            },
            {
                "action": "save_generation_settings",
                "purpose": "asset_image",
                "object": graph.assets[0].id,
                "values": {"input_text": "first"},
            },
        ],
        episode_id=graph.episodes[0].id,
    )
    history = assistant_history(
        db_session, p, workspace_id=wid, episode_id=graph.episodes[0].id, tool_name=TOOL
    )
    with db_session.begin():
        task = db_session.get(AgentTask, history.task.id)
        task.effective_state = {"standard_workspace_scope": True}
        operation = db_session.get(AgentOperation, history.operation.id)
        operation.result = first
        operation.result_refs = first["result_refs"]
        operation.changes = db_session.get(
            BusinessToolInvocation, int(first["business_invocation_id"])
        ).changes
    settings = WorkspaceSettingsService(db_session).get(p.id, wid)
    apply(
        db_session,
        p,
        [
            {
                "action": "save_workspace_settings",
                "values": settings_payload(settings, visual_style="Q 版"),
            },
            {
                "action": "update_story_document",
                "patch": {"row_version": "3", "synopsis": "current"},
            },
            {
                "action": "update_episode",
                "episode_id": graph.episodes[0].id,
                "patch": {"row_version": graph.episodes[0].row_version + 1, "script": "current"},
            },
            {
                "action": "update_subject",
                "subject": graph.subject.id,
                "patch": {"row_version": "2", "summary": "current"},
            },
            {
                "action": "update_asset",
                "asset": graph.assets[0].id,
                "patch": {"row_version": "2", "name": "current"},
            },
            {
                "action": "update_shot",
                "shot": graph.shot.id,
                "patch": {"row_version": graph.shot.row_version + 1, "script": "current"},
            },
            {
                "action": "save_generation_settings",
                "purpose": "asset_image",
                "object": graph.assets[0].id,
                "values": {"row_version": "1", "input_text": "current"},
            },
        ],
        episode_id=graph.episodes[0].id,
        identity=authority(
            db_session,
            p,
            request_id="current-native",
            prompt_replacements=[f"generation_settings:{graph.assets[0].id}:asset_image"],
        ),
    )
    with db_session.begin():
        task = db_session.get(AgentTask, history.task.id)
        conversation = db_session.get(AgentConversation, task.conversation_id)
        values = ReadTaskResults(operation_id=history.operation.id, character_limit=137)
        pages, texts = [], defaultdict(str)
        while True:
            page = read_standard_results_locked(db_session, conversation, task, values)
            pages.extend(page["results"])
            for item in page["results"]:
                assert item["range"]["offset"] == len(texts[item["result_key"]])
                assert item["source_changed"] is True
                assert int(item["current_revision"]) > int(item["row_version"])
                texts[item["result_key"]] += item["content"]
            if page["next"] is None:
                break
            values = ReadTaskResults.model_validate({**page["next"], "character_limit": 137})
        content = {key.split(":", 1)[0]: json.loads(value) for key, value in texts.items()}
        assert set(content) == {
            "workspace_settings",
            "story",
            "episode",
            "subject",
            "asset",
            "shot",
            "generation_settings",
        }
        for kind, field in [
            ("story", "synopsis"),
            ("episode", "script"),
            ("subject", "summary"),
            ("asset", "name"),
            ("shot", "script"),
            ("generation_settings", "input_text"),
        ]:
            assert content[kind][field] == "current"
        assert content["workspace_settings"]["visual_style"] == "Q 版"
        assert content["generation_settings"]["settings_version"] == "2"
        with pytest.raises(WorkflowError) as caught:
            read_standard_results_locked(
                db_session,
                conversation,
                task,
                ReadTaskResults(operation_id=history.operation.id, ids=[str(wid)]),
            )
        assert caught.value.code == "assistant_result_scope"
        scoped = read_standard_results_locked(
            db_session,
            conversation,
            task,
            ReadTaskResults(operation_id=history.operation.id, ids=[f"story:{wid}"]),
        )
        assert scoped["results"][0]["kind"] == "story"
    AssetLibraryService(db_session).delete(p.id, wid, graph.assets[0].id, 3)
    with db_session.begin():
        task = db_session.get(AgentTask, history.task.id)
        deleted = read_standard_results_locked(
            db_session,
            db_session.get(AgentConversation, task.conversation_id),
            task,
            ReadTaskResults(operation_id=history.operation.id, ids=[f"asset:{graph.assets[0].id}"]),
        )
        assert json.loads(deleted["results"][0]["content"])["deleted"] is True
        assert deleted["results"][0]["source_changed"] is True


@pytest.mark.parametrize("deleted_kind", ["asset", "episode"])
def test_inverse_coalesces_shot_edit_with_same_batch_parent_deletion(db_session, deleted_kind):
    from types import SimpleNamespace

    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        native_state,
        preview_standard_change,
        restore_standard_locked,
    )
    from tests.support.workbench_fixtures import new_workbench_graph

    graph = new_workbench_graph(db_session)
    project, episode, shot, asset = graph.project, graph.episodes[0], graph.shot, graph.assets[0]
    collection = EpisodeService(db_session).list(project.id, project.active_workspace_id)
    deletion = (
        {"action": "delete_asset", "asset": asset.id, "row_version": asset.row_version}
        if deleted_kind == "asset"
        else {
            "action": "delete_episode",
            "episode_id": episode.id,
            "row_version": episode.row_version,
        }
    )
    result = apply(
        db_session,
        project,
        [
            {
                "action": "update_shot",
                "shot": shot.id,
                "patch": {"row_version": shot.row_version, "script": "changed before unlink"},
            },
            deletion,
        ],
        episode_id=episode.id,
        episodes_version=collection.episodes_version,
    )
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        operation = SimpleNamespace(id=receipt.id, result=result)
        changes = consolidated_changes(receipt.changes)
        service = SimpleNamespace(session=db_session)
        previews = [
            preview_standard_change(service, project, operation, change, changes, [])
            for change in changes.values()
        ]
        assert all(reason is None for reason, _current, _requires in previews), previews
        restore_standard_locked(service, project, operation, changes, set(changes))
        restored = native_state(
            db_session,
            project,
            project.active_workspace_id,
            {"kind": "shot", "id": str(shot.id)},
            {
                "script": shot.script,
                "asset_ids": [str(item.id) for item in graph.assets],
                "deleted": False,
            },
        )
        assert restored == {
            "script": shot.script,
            "asset_ids": [str(item.id) for item in graph.assets],
            "deleted": False,
        }


def test_standard_inverse_blocks_later_fields_dependencies_and_collection_edits(db_session):
    from types import SimpleNamespace

    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        preview_standard_change,
    )
    from tests.support.workbench_fixtures import new_workbench_graph

    graph = new_workbench_graph(db_session)
    project, wid = graph.project, graph.project.active_workspace_id
    episodes = EpisodeService(db_session).list(project.id, wid)
    result = apply(
        db_session,
        project,
        [
            {
                "action": "update_subject",
                "subject": graph.subject.id,
                "patch": {"row_version": graph.subject.row_version, "summary": "assistant"},
            },
            {
                "action": "create_subject",
                "key": "newSubject",
                "values": {"kind": "character", "name": "new"},
            },
            {"action": "create_episode", "key": "newEpisode", "values": {"title": "new"}},
        ],
        episodes_version=episodes.episodes_version,
    )
    SubjectService(db_session).patch(
        project.id,
        wid,
        graph.subject.id,
        {"row_version": graph.subject.row_version + 1, "summary": "later native edit"},
    )
    new_asset(
        db_session,
        project,
        kind="character",
        name="later dependency",
        subject_id=result["temporary_ids"]["newSubject"],
    )
    new_episode(db_session, project, title="later collection member")
    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        operation = SimpleNamespace(id=receipt.id, result=result)
        changes = consolidated_changes(receipt.changes)
        service = SimpleNamespace(session=db_session)
        reasons = {
            key: preview_standard_change(service, project, operation, change, changes, [])[0]
            for key, change in changes.items()
        }
        assert reasons[f"subject:{graph.subject.id}"] == "内容、关联或实体版本已有后续变化"
        assert reasons[f"subject:{result['temporary_ids']['newSubject']}"] == "存在未撤销的后续依赖"
        assert (
            reasons[f"episode:{result['temporary_ids']['newEpisode']}"]
            == "原生集合已有后续新增、删除或排序"
        )


def test_old_settings_receipt_can_restore_retired_fields(db_session):
    from types import SimpleNamespace

    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        preview_standard_change,
        restore_standard_locked,
    )

    project = new_workbench(db_session)
    wid = project.active_workspace_id
    change = {
        "kind": "workspace_settings",
        "id": str(wid),
        "before": {"origin": "outline", "genre": "都市", "row_version": "1"},
        "after": {"origin": "idea", "genre": "悬疑", "row_version": "2"},
    }
    changes = consolidated_changes([change])
    operation = SimpleNamespace(id=1, result={"workspace_id": wid})
    service = SimpleNamespace(session=db_session)
    with db_session.begin():
        row = db_session.get(WorkspaceSettings, wid)
        row.origin, row.genre, row.row_version = "idea", "悬疑", 2
        db_session.flush()
        reason, _, _ = preview_standard_change(service, project, operation, change, changes, [])
        assert reason is None
        inverse, _ = restore_standard_locked(service, project, operation, changes, set(changes))
        assert inverse[0]["after"] == {**change["before"], "row_version": "3"}
    saved = WorkspaceSettingsService(db_session).get(project.id, wid)
    assert (saved.genre, saved.origin) == ("都市", "outline")


def test_generation_settings_inverse_uses_current_version_after_proven_later_undo(db_session):
    from copy import deepcopy
    from types import SimpleNamespace

    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        preview_standard_change,
        restore_standard_locked,
    )
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="prop", name="letter")
    wid = project.active_workspace_id
    drafts = UserCreationDraftService(db_session)
    drafts.save_for_scope(project.id, wid, "asset_image", asset.id, {"input_text": "initial"})
    results = []
    for index, prompt in enumerate(["first", "second"], 1):
        results.append(
            apply(
                db_session,
                project,
                [
                    {
                        "action": "save_generation_settings",
                        "purpose": "asset_image",
                        "object": asset.id,
                        "values": {"row_version": str(index), "input_text": prompt},
                    }
                ],
                identity=authority(
                    db_session,
                    project,
                    request_id=prompt,
                    prompt_replacements=[f"generation_settings:{asset.id}:asset_image"],
                ),
            )
        )
    with db_session.begin():
        service = SimpleNamespace(session=db_session)
        operations = [
            SimpleNamespace(id=int(result["business_invocation_id"]), result=result)
            for result in results
        ]
        changes = [
            consolidated_changes(db_session.get(BusinessToolInvocation, operation.id).changes)
            for operation in operations
        ]
        inverse, _ = restore_standard_locked(
            service, project, operations[1], changes[1], set(changes[1])
        )
        from short_drama.schemas.creation.workspaces.changes import workbench_resource_key

        for item in inverse:
            item["restored_from"] = deepcopy(changes[1][workbench_resource_key(item)]["before"])
        proofs = [SimpleNamespace(operation_id=operations[1].id, changes=inverse)]
        previews = [
            preview_standard_change(service, project, operations[0], change, changes[0], proofs)
            for change in changes[0].values()
        ]
        assert all(reason is None for reason, _state, _requires in previews), previews
        restore_standard_locked(service, project, operations[0], changes[0], set(changes[0]))
        settings = drafts.get_for_scope_locked(project.id, wid, "asset_image", asset.id)
        assert settings.input_text == "initial" and settings.row_version == 5


def test_same_shot_private_drafts_write_read_and_undo_by_purpose(db_session):
    from dataclasses import replace
    from types import SimpleNamespace

    from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace
    from short_drama.schemas.creation.workspaces.changes import workbench_key
    from short_drama.service.assistant.operations.workspace import read_standard_workspace_locked
    from short_drama.service.assistant.undo.standard_undo import (
        consolidated_changes,
        preview_standard_change,
        restore_standard_locked,
    )
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    project = new_workbench(db_session)
    episode = new_episode(db_session, project)
    shot = new_shot(db_session, project, episode, script="共享脚本")
    vid, img = "storyboard_video", "storyboard_image"
    values = {vid: "往前推进", img: "低机位静态构图"}
    keys = {purpose: workbench_key("generation_settings", shot.id, purpose) for purpose in values}
    settings_ids = {purpose: f"{shot.id}:{purpose}" for purpose in values}
    selected = authority(
        db_session,
        project,
        allowed={"generation_settings": {settings_ids[vid]}},
        request_id="video-only",
        episode_id=episode.id,
    )
    selected = replace(
        selected,
        scope=replace(
            selected.scope, subject_snapshots={keys[vid]: {"purpose": vid, "id": str(shot.id)}}
        ),
    )
    both = replace(
        selected,
        request_id="both",
        scope=replace(
            selected.scope,
            allowed_subjects={"generation_settings": frozenset(settings_ids.values())},
            subject_snapshots={
                key: {"purpose": purpose, "id": str(shot.id)} for purpose, key in keys.items()
            },
        ),
    )

    def draft_action(purpose, text, version=None):
        return {
            "action": "save_generation_settings",
            "purpose": purpose,
            "object": shot.id,
            "values": {"row_version": version, "input_text": text},
        }

    with pytest.raises(WorkflowError) as caught:
        apply(
            db_session,
            project,
            [draft_action(img, "不应保存")],
            episode_id=episode.id,
            identity=selected,
        )
    assert caught.value.code == "business_subject_scope"
    result = apply(
        db_session,
        project,
        [draft_action(p, text) for p, text in values.items()],
        episode_id=episode.id,
        identity=both,
    )
    assert {ref["target"]["purpose"] for ref in result["result_refs"]} == {img, vid}

    read_tool = "workbench__read_standard_workspace"
    for purpose, expected in values.items():
        read_identity = replace(
            both,
            request_id=f"read-{purpose}",
            scope=replace(both.scope, tool_names=frozenset({read_tool})),
        )
        response = BusinessInvocationService(db_session).execute(
            read_identity,
            read_tool,
            ReadStandardWorkspace.model_validate(
                {
                    "project_id": project.id,
                    "workspace_id": project.active_workspace_id,
                    "query": {
                        "kind": "generation_settings",
                        "purpose": purpose,
                        "object_ids": [shot.id],
                    },
                }
            ),
            read_standard_workspace_locked,
            mutating=False,
        )
        assert response["generation_settings"][str(shot.id)]["input_text"] == expected
    for name, version, code, replacements in (
        ("preserve", 1, "generation_prompt_preserved", ()),
        ("stale", 9, "entity_version_conflict", (keys[vid],)),
    ):
        identity = replace(
            both,
            request_id=name,
            scope=replace(both.scope, prompt_replacements=frozenset(replacements)),
        )
        with pytest.raises(WorkflowError) as caught:
            apply(
                db_session,
                project,
                [draft_action(vid, "不应覆盖", version)],
                episode_id=episode.id,
                identity=identity,
            )
        assert caught.value.code == code

    with db_session.begin():
        receipt = db_session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
        operation = SimpleNamespace(id=receipt.id, result=result)
        service = SimpleNamespace(session=db_session)
        changes = consolidated_changes(receipt.changes)
        assert set(changes) == set(keys.values())
        reason, _, _ = preview_standard_change(
            service, project, operation, changes[keys[img]], changes, []
        )
        assert reason is None
        restore_standard_locked(service, project, operation, changes, {keys[img]})
        drafts = UserCreationDraftService(db_session)
        scope = project.id, project.active_workspace_id
        assert drafts.get_for_scope_locked(*scope, img, shot.id) is None
        assert drafts.get_for_scope_locked(*scope, vid, shot.id).input_text == values[vid]
