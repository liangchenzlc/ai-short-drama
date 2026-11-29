"""Real MySQL business receipts share account keys without creating assistant runs."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from importlib import import_module, util
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from short_drama.core.exceptions import BusinessError, WorkflowError
from short_drama.domain.assistant.conversations.models import AgentConversation
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.service.projects.management.project import ProjectService
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.support.workbench_fixtures import assistant_image_request

pytestmark = pytest.mark.integration


def invocation_api():
    assert util.find_spec("short_drama.service.assistant.operations.invocation") is not None, (
        "Task-independent business invocation boundary is missing"
    )
    return import_module("short_drama.service.assistant.operations.invocation")


def business_identity(
    api,
    factory,
    actor,
    project_id,
    request_id="create-asset",
    token_id=None,
    policy="project",
    allowed=None,
):
    return api.BusinessInvocation(
        actor=actor,
        source="mcp",
        request_id=request_id,
        token_id=token_id if token_id is not None else issued_mcp_token(factory, actor),
        scope=api.InvocationScope(
            project_ids=frozenset({project_id}),
            tool_names=frozenset({"workbench__apply_canvas_patch", "workbench__read_project"}),
            subject_policy=policy,
            allowed_subjects=allowed or {},
        ),
    )


def issued_mcp_token(factory, actor):
    from short_drama.agent.tools.registry import TOOL_SPECS
    from short_drama.schemas.identity.accounts.mcp_token import McpTokenCreate
    from short_drama.service.identity.accounts.mcp_token import McpTokenService

    with factory() as session:
        session.info["actor"] = actor
        return (
            McpTokenService(session, tool_specs=TOOL_SPECS)
            .create(
                McpTokenCreate(
                    name="业务幂等令牌",
                    workbench_enabled=True,
                    media_generation_enabled=True,
                ),
                uuid4().hex,
            )
            .id
        )


def canvas_receipt_context(session):
    from short_drama.schemas.assistant.operations.canvas import ApplyCanvasPatch
    from short_drama.service.canvas.document.canvas import CanvasService

    actor = session.info["actor"]
    project = ProjectService(session).create_project(
        {"name": "receipt canvas", "workspace_mode": "infinite_canvas"},
        idempotency_key=uuid4().hex,
    )
    document = CanvasService(session).read(project.id, project.primary_canvas_id, private=True)[
        "source_document"
    ]
    values = ApplyCanvasPatch(
        project_id=project.id,
        canvas_id=document["id"],
        patch={
            "expected_revision": document["revision"],
            "actions": [
                {
                    "action": "create_node",
                    "key": "one",
                    "values": {"type": "text", "content": "saved"},
                }
            ],
        },
    )
    return (
        sessionmaker(session.get_bind(), expire_on_commit=False, autoflush=False),
        actor,
        project,
        values,
    )


def invoke_canvas(factory, identity, values):
    from short_drama.service.assistant.operations.canvas import apply_canvas_patch_locked

    with factory() as session:
        return (
            invocation_api()
            .BusinessInvocationService(session)
            .execute(
                identity,
                "workbench__apply_canvas_patch",
                values,
                apply_canvas_patch_locked,
                mutating=True,
            )
        )


def test_same_account_canvas_receipt_replays_across_tokens_and_conflicts_on_changed_arguments(
    db_session,
):
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.domain.canvas.document.canvas import CanvasNode

    factory, actor, project, values = canvas_receipt_context(db_session)
    api = invocation_api()
    identity = business_identity(api, factory, actor, project.id)
    original = invoke_canvas(factory, identity, values)
    second_token = replace(identity, token_id=issued_mcp_token(factory, actor))
    assert invoke_canvas(factory, second_token, values) == original
    changed = values.model_copy(deep=True)
    changed.patch.actions[0].values.content = "changed"
    with pytest.raises(BusinessError) as error:
        invoke_canvas(factory, second_token, changed)
    assert error.value.status_code == 409
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(CanvasNode)) == 1
        assert session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 1
        for model in (AgentConversation, AgentTask, AgentRun, AgentOperation):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_concurrent_canvas_tokens_share_one_write_and_failed_patch_rolls_back(db_session):
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.domain.canvas.document.canvas import CanvasNode
    from short_drama.schemas.assistant.operations.canvas import ApplyCanvasPatch

    factory, actor, project, values = canvas_receipt_context(db_session)
    api, barrier = invocation_api(), Barrier(2)
    identities = [business_identity(api, factory, actor, project.id) for _ in range(2)]

    def write(identity):
        barrier.wait(timeout=10)
        return invoke_canvas(factory, identity, values)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, identities))
    assert results[0] == results[1]
    invalid = ApplyCanvasPatch(
        project_id=project.id,
        canvas_id=values.canvas_id,
        patch={
            "expected_revision": "2",
            "actions": [
                {
                    "action": "create_node",
                    "key": "temporary",
                    "values": {"type": "text", "content": "rolled back"},
                },
                {
                    "action": "delete_node",
                    "node": "missing-node",
                    "row_version": "1",
                    "private_revision": "0",
                },
            ],
        },
    )
    with pytest.raises(BusinessError):
        invoke_canvas(factory, replace(identities[0], request_id="late-failure"), invalid)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(CanvasNode)) == 1
        assert session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 1


def test_different_accounts_concurrent_first_receipts_do_not_lock_empty_index_gap(
    db_session, monkeypatch
):
    from short_drama.core.time import utcnow
    from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
    from short_drama.domain import User
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.domain.canvas.document.canvas import CanvasNode
    from short_drama.schemas.assistant.operations.canvas import ApplyCanvasPatch
    from short_drama.service.canvas.document.canvas import CanvasService
    from tests.support.integration.identity import actor

    factory, first_owner, first, first_values = canvas_receipt_context(db_session)
    with factory.begin() as session:
        session.add(
            User(
                id=2,
                username="other-writer",
                email="other-writer@example.test",
                display_name="Other",
                password_hash="test-only",
                status="active",
                email_verified_at=utcnow(),
                created_at=utcnow(),
            )
        )
    with factory() as session:
        session.info["actor"] = actor(2)
        _, second_owner, second, second_values = canvas_receipt_context(session)
    api, barrier = invocation_api(), Barrier(2)
    pairs = []
    for owner, project, initial in (
        (first_owner, first, first_values),
        (second_owner, second, second_values),
    ):
        with factory() as session:
            session.info["actor"] = owner
            native = CanvasService(session)
            document = native.read(project.id, project.primary_canvas_id, private=True)[
                "source_document"
            ]
            document["nodes"] = [
                {
                    "id": "existing",
                    "type": "text",
                    "title": "Existing text",
                    "position": {"x": 0, "y": 0},
                    "width": 280,
                    "height": 240,
                    "metadata": {"content": "before"},
                }
            ]
            native.commit(
                project.id,
                project.primary_canvas_id,
                {"expected_row_version": document["revision"], "source_document": document},
                uuid4().hex,
            )
            current = native.read(project.id, project.primary_canvas_id, private=True)[
                "source_document"
            ]
            with session.begin():
                versions = BusinessInvocationDAO(session).canvas_versions(
                    project.id, initial.canvas_id, owner.user_id
                )["existing"]
        values = ApplyCanvasPatch(
            project_id=project.id,
            canvas_id=initial.canvas_id,
            patch={
                "expected_revision": current["revision"],
                "actions": [
                    {
                        "action": "update_node",
                        "node": "existing",
                        **versions,
                        "patch": {"content": f"updated-{owner.user_id}"},
                    }
                ],
            },
        )
        pairs.append((business_identity(api, factory, owner, project.id, "same-request"), values))
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 0
    original = BusinessInvocationDAO.receipt

    def overlap(dao, *args):
        receipt = original(dao, *args)
        barrier.wait(timeout=10)
        return receipt

    monkeypatch.setattr(BusinessInvocationDAO, "receipt", overlap)

    def write(pair):
        identity, values = pair
        return invoke_canvas(factory, identity, values)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, pairs))
    assert len({result["business_invocation_id"] for result in results}) == 2
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(CanvasNode)) == 2
        assert session.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 2
    for owner, project in ((first_owner, first), (second_owner, second)):
        with factory() as session:
            session.info["actor"] = owner
            current = CanvasService(session).read(
                project.id, project.primary_canvas_id, private=True
            )
            assert current["source_document"]["nodes"][0]["metadata"]["content"] == (
                f"updated-{owner.user_id}"
            )


def test_locked_canvas_receipt_replay_uses_current_read_after_an_earlier_snapshot(db_session):
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.service.assistant.operations.canvas import apply_canvas_patch_locked

    factory, actor, project, values = canvas_receipt_context(db_session)
    api = invocation_api()
    identity = business_identity(api, factory, actor, project.id)
    with factory.begin() as reading:
        assert reading.scalar(select(func.count()).select_from(BusinessToolInvocation)) == 0
        result = invoke_canvas(factory, identity, values)
        replay = api.BusinessInvocationService(reading).execute_locked(
            identity,
            "workbench__apply_canvas_patch",
            values,
            apply_canvas_patch_locked,
            mutating=True,
        )
        assert replay == result


def test_canvas_invocation_rechecks_project_scope_and_account_status(db_session):
    from short_drama.domain import User

    factory, actor, project, values = canvas_receipt_context(db_session)
    api = invocation_api()
    identity = business_identity(api, factory, actor, project.id)
    outside = replace(identity, scope=replace(identity.scope, project_ids=frozenset()))
    with pytest.raises(WorkflowError) as forbidden:
        invoke_canvas(factory, outside, values)
    assert forbidden.value.code == "business_project_scope"
    with factory.begin() as session:
        session.get(User, actor.user_id).email_verified_at = None
    with pytest.raises(WorkflowError) as unauthenticated:
        invoke_canvas(factory, identity, values)
    assert unauthenticated.value.status_code == 401


def test_selected_image_slot_reads_real_bytes_and_adopts_only_its_frozen_slot(flow):
    import json
    from contextlib import contextmanager
    from io import BytesIO
    from types import SimpleNamespace

    from short_drama.agent.context.business_scope import selected_scope_subjects
    from short_drama.agent.tools.registry import TOOL_SPECS
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.schemas.assistant.operations.image import (
        ReadImageContent,
        ReadImageGroup,
        SetImageGroupPrimary,
    )
    from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
    from short_drama.service.assistant.context.subject import freeze_subject
    from short_drama.service.assistant.operations.image import (
        read_business_image_bytes,
        read_image_content_business_locked,
        read_image_group_business_locked,
        set_image_group_primary_business_locked,
    )
    from short_drama.service.media.image_groups.groups import ImageGroupService
    from short_drama.storage.models import ObjectLocation
    from tests.integration.standard.assets.test_asset_image_generation import (
        create_asset,
        drain,
        submit,
    )

    api = invocation_api()
    actor = flow.session.info["actor"]
    asset = create_asset(flow)
    assert drain(flow, submit(flow, asset, 2)) == "succeeded"
    current = ImageGroupService(flow.session).current("asset", asset.id)
    slot = current["items"][1]
    with flow.factory.begin() as session:
        session.info["actor"] = actor
        subject = freeze_subject(
            AssistantContextDAO(session),
            actor.user_id,
            TaskSubjectReference(
                project_id=flow.project.id,
                workspace_id=asset.workspace_id,
                source_kind="project",
                source_id=str(flow.project.id),
                kind="image_slot",
                id=slot["id"],
                revision=slot["item_version"],
            ),
        )
    allowed, catalogs, snapshots = selected_scope_subjects([subject], str(flow.project.id), [])
    assert not allowed["asset"]
    identity = api.BusinessInvocation(
        actor=actor,
        source="mcp",
        request_id="adopt-slot",
        token_id=issued_mcp_token(flow.factory, actor),
        scope=api.InvocationScope(
            frozenset({flow.project.id}),
            frozenset(spec.name for spec in TOOL_SPECS if spec.expose_mcp),
            "selected",
            allowed,
            image_catalogs=catalogs,
            subject_snapshots=snapshots,
        ),
    )
    target = {
        "project_id": str(flow.project.id),
        "target_kind": "asset",
        "target_id": str(asset.id),
    }
    with flow.factory() as session:
        result = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__read_image_group",
            ReadImageGroup(**target),
            read_image_group_business_locked,
            mutating=False,
        )
    visible = json.loads(result["content"])["groups"]
    assert len(visible) == 1 and [item["id"] for item in visible[0]["items"]] == [slot["id"]]
    content = ReadImageContent(
        **target,
        group_id=current["id"],
        item_id=slot["id"],
        media_id=slot["media_id"],
        purpose="核对第二图位",
    )
    unselected = current["items"][0]
    with flow.factory() as session, pytest.raises(BusinessError):
        api.BusinessInvocationService(session).execute(
            identity,
            "workbench__read_image_content",
            ReadImageContent(
                **target,
                group_id=current["id"],
                item_id=unselected["id"],
                media_id=unselected["media_id"],
                purpose="越界读取",
            ),
            read_image_content_business_locked,
            mutating=False,
        )

    @contextmanager
    def open_image(bucket, key):
        assert not flow.session.in_transaction()
        yield BytesIO(flow.storage.objects[bucket, key][0])

    storage = SimpleNamespace(settings=flow.settings, open=open_image)
    data, mime = read_business_image_bytes(flow.factory, identity, content, storage)
    assert mime == "image/png" and data.startswith(b"\x89PNG")
    with flow.factory() as session:
        result = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__set_image_group_primary",
            SetImageGroupPrimary(
                **target,
                group_id=current["id"],
                item_id=slot["id"],
                expected_primary_version=current["primary_version"],
                expected_item_version=slot["item_version"],
                expected_target_version=current["target_version"],
            ),
            set_image_group_primary_business_locked,
            mutating=True,
        )
    assert result["adopted"] is True
    assert ImageGroupService(flow.session).current("asset", asset.id)["primary_index"] == 2
    with flow.factory() as session:
        from short_drama.domain import MediaFile

        location = ObjectLocation.parse(
            session.get(MediaFile, int(slot["media_id"])).storage_locator,
            {flow.settings.minio_image_bucket},
        )
    flow.storage.objects[location.bucket, location.object_name] = (b"corrupt", mime)
    with pytest.raises(BusinessError):
        read_business_image_bytes(flow.factory, identity, content, storage)


@pytest.mark.parametrize("partial", [False, True], ids=["all-outputs", "some-outputs"])
def test_business_media_admission_creates_native_tasks_and_status_without_assistant_records(
    flow, monkeypatch, partial
):
    from short_drama.agent.tools.registry import TOOL_SPECS
    from short_drama.domain import AsyncTask
    from short_drama.domain.assistant.operations.media import AgentMediaRequest
    from short_drama.schemas.assistant.operations.media import (
        GetGenerationStatus,
        SubmitGenerationBatch,
    )
    from short_drama.service.assistant.operations.media import (
        get_generation_status_locked,
        submit_generation_batch_locked,
    )
    from tests.integration.standard.assets.test_asset_image_generation import create_asset, drain

    api = invocation_api()
    actor = flow.session.info["actor"]
    asset = create_asset(flow)
    identity = replace(
        business_identity(api, flow.factory, actor, flow.project.id),
        scope=api.InvocationScope(
            frozenset({flow.project.id}),
            frozenset(spec.name for spec in TOOL_SPECS if spec.expose_mcp),
            "project",
            {},
        ),
    )
    values = SubmitGenerationBatch(
        project_id=flow.project.id,
        requests=[
            assistant_image_request(
                flow.session,
                flow.project.id,
                {
                    "target_kind": "asset",
                    "target_id": str(asset.id),
                    "row_version": str(asset.row_version),
                    "model_config_id": str(flow.config.id),
                    "model_version": str(flow.config.row_version),
                    "prompt": "明确的模型提示词",
                    "count": 2,
                },
            )
        ],
    )
    with flow.factory() as session:
        result = api.BusinessInvocationService(session, flow.settings).execute(
            identity,
            "workbench__submit_generation_batch",
            values,
            submit_generation_batch_locked,
            mutating=True,
        )
    assert result["admitted"] and not result["settled"] and not flow.provider.calls
    generation_id = int(result["items"][0]["generation_id"])
    with flow.factory() as session:
        replay = api.BusinessInvocationService(session, flow.settings).execute(
            replace(
                identity,
                source="mcp",
                token_id=issued_mcp_token(flow.factory, actor),
            ),
            "workbench__submit_generation_batch",
            values,
            submit_generation_batch_locked,
            mutating=True,
        )
        assert replay == result
    status = GetGenerationStatus(project_id=flow.project.id, generation_ids=[generation_id])
    with flow.factory() as session:
        pending = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            status,
            get_generation_status_locked,
            mutating=False,
        )
    assert not pending["settled"] and pending["items"][0]["status"] == "submitted"
    assert pending["result_refs"] == []
    if partial:
        submit = flow.provider.submit

        def single_output(*args, **kwargs):
            result = submit(*args, **kwargs)
            return replace(result, outputs=result.outputs[:1])

        monkeypatch.setattr(flow.provider, "submit", single_output)
    assert drain(flow, generation_id) == ("failed" if partial else "succeeded")
    with flow.factory() as session:
        ready = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            status,
            get_generation_status_locked,
            mutating=False,
        )
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 1
        for model in (AgentConversation, AgentTask, AgentRun, AgentOperation, AgentMediaRequest):
            assert session.scalar(select(func.count()).select_from(model)) == 0
    item, ref = ready["items"][0], ready["result_refs"][0]
    assert ready["settled"] and len(item["result_refs"]) == (1 if partial else 2)
    assert item["status"] == ref["status"] == ("partial" if partial else "adopted")
    assert ref["generated_count"] == len(item["result_refs"])
    assert ref["adopted"] == any(output["status"] == "adopted" for output in item["result_refs"])
    assert len(flow.provider.calls) == 1


@pytest.mark.parametrize("record_status", ["sent", "unknown"])
def test_status_query_does_not_treat_unverified_provider_acceptance_as_failed(flow, record_status):
    from short_drama.agent.tools.registry import TOOL_SPECS
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.schemas.assistant.operations.media import (
        GetGenerationStatus,
        SubmitGenerationBatch,
    )
    from short_drama.schemas.media.image_groups.groups import ImageGroupRead
    from short_drama.service.assistant.execution.waiting import _generation_result_available
    from short_drama.service.assistant.operations.media import (
        get_generation_status_locked,
        submit_generation_batch_locked,
    )
    from short_drama.service.generations.runtime.lifecycle import finish
    from tests.integration.standard.assets.test_asset_image_generation import create_asset, groups

    api = invocation_api()
    asset = create_asset(flow)
    identity = replace(
        business_identity(api, flow.factory, flow.session.info["actor"], flow.project.id),
        scope=api.InvocationScope(
            frozenset({flow.project.id}),
            frozenset(spec.name for spec in TOOL_SPECS if spec.expose_mcp),
            "project",
            {},
        ),
    )
    values = SubmitGenerationBatch(
        project_id=flow.project.id,
        requests=[
            assistant_image_request(
                flow.session,
                flow.project.id,
                {
                    "target_kind": "asset",
                    "target_id": str(asset.id),
                    "row_version": str(asset.row_version),
                    "model_config_id": str(flow.config.id),
                    "model_version": str(flow.config.row_version),
                    "prompt": "背景图",
                    "count": 2,
                },
            )
        ],
    )
    with flow.factory() as session:
        result = api.BusinessInvocationService(session, flow.settings).execute(
            identity,
            "workbench__submit_generation_batch",
            values,
            submit_generation_batch_locked,
            mutating=True,
        )
    identifier = int(result["items"][0]["generation_id"])
    with flow.factory.begin() as session:
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == identifier)
        )
        record.status = record_status
        finish(session.get(AsyncTask, identifier), "failed")
    with flow.factory() as session:
        snapshot = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            GetGenerationStatus(project_id=flow.project.id, generation_ids=[identifier]),
            get_generation_status_locked,
            mutating=False,
        )
    assert snapshot["items"][0]["status"] == "needs_review" and not snapshot["settled"]
    assert snapshot["result_refs"][0]["status"] == "needs_review"
    assert snapshot["result_refs"][0]["generated_count"] == 0
    assert _generation_result_available(snapshot)
    group = ImageGroupRead.model_validate(
        groups(flow).detail(snapshot["result_refs"][0]["image_group_id"])
    )
    assert group.status == "needs_review" and "待核实" in group.notice
    assert all(item.status == "needs_review" for item in group.items)
    assert not flow.provider.calls


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_saved_settings_admit_default_named_targets_and_report_real_image_adoption(flow, kind):
    from short_drama.domain import AIGenerationRecord, ImageGroup, ImageGroupItem
    from short_drama.schemas.assistant.operations.media import (
        GetGenerationStatus,
        SubmitGenerationBatch,
    )
    from short_drama.service.assistant.operations.media import (
        get_generation_status_locked,
        submit_generation_batch_locked,
    )
    from tests.integration.standard.assets.test_asset_image_generation import drain
    from tests.support.workbench_fixtures import new_asset, new_shot

    target = (
        new_asset(flow.session, flow.project, kind="prop", name="未命名资产")
        if kind == "asset"
        else new_shot(flow.session, flow.project, flow.episode, title="未命名分镜")
    )
    settings = flow.drafts.save_for_scope(
        flow.project.id,
        target.workspace_id,
        "asset_image" if kind == "asset" else "storyboard_image",
        target.id,
        {
            "model_config_id": flow.config.id,
            "input_text": "雨中蓝色信封",
            "image_settings": {"count": 1},
        },
    )
    # A no-op save advances the write fence but not the generation settings version.
    settings = flow.drafts.save_for_scope(
        flow.project.id,
        target.workspace_id,
        settings.purpose,
        target.id,
        {"row_version": settings.row_version},
    )
    assert settings.row_version != settings.draft_version
    api = invocation_api()
    identity = replace(
        business_identity(api, flow.factory, flow.session.info["actor"], flow.project.id),
        scope=api.InvocationScope(
            frozenset({flow.project.id}),
            frozenset({"workbench__submit_generation_batch", "workbench__get_generation_status"}),
            "selected",
            {},
            execution_target={
                "mode": "standard",
                "project_id": str(flow.project.id),
                "workspace_id": str(target.workspace_id),
                "episode_id": str(flow.episode.id),
            },
            standard_workspace_scope=True,
        ),
    )
    values = SubmitGenerationBatch(
        project_id=flow.project.id,
        requests=[
            {
                "target_kind": kind,
                "target_id": target.id,
                "expected_settings_version": settings.draft_version,
            }
        ],
    )
    stale = values.model_copy(deep=True)
    stale.requests[0].expected_settings_version += 1
    with flow.factory() as session, pytest.raises(WorkflowError) as error:
        api.BusinessInvocationService(session, flow.settings).execute(
            replace(identity, request_id="stale-settings"),
            "workbench__submit_generation_batch",
            stale,
            submit_generation_batch_locked,
            mutating=True,
        )
    assert error.value.code == "generation_settings_conflict"
    with flow.factory() as session:
        service = api.BusinessInvocationService(session, flow.settings)
        receipt = service.execute(
            identity,
            "workbench__submit_generation_batch",
            values,
            submit_generation_batch_locked,
            mutating=True,
        )
        assert (
            service.execute(
                identity,
                "workbench__submit_generation_batch",
                values,
                submit_generation_batch_locked,
                mutating=True,
            )
            == receipt
        )
    identifier = int(receipt["items"][0]["generation_id"])
    identity = replace(
        identity, scope=replace(identity.scope, generation_ids=frozenset({identifier}))
    )
    status = GetGenerationStatus(project_id=flow.project.id, generation_ids=[identifier])
    with flow.factory() as session:
        result = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            status,
            get_generation_status_locked,
            mutating=False,
        )
        assert result["items"][0]["status"] == "submitted" and not result["settled"]
    assert drain(flow, identifier) == "succeeded"
    with flow.factory() as session:
        result = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            status,
            get_generation_status_locked,
            mutating=False,
        )
        item = result["items"][0]
        assert item["status"] == "adopted" and item["generation_status"] == "succeeded"
        ref = item["result_refs"][0]
        assert ref["target_kind"] == kind and ref["target_id"] == str(target.id)
        assert ref["workspace_id"] == str(target.workspace_id)
        group = session.get(ImageGroup, int(ref["image_group_id"]))
        slot = session.get(ImageGroupItem, int(ref["item_id"]))
        assert group.status == "completed"
        assert (
            ref["target_version"]
            == group.source_context["assistant_adoption_snapshot"]["row_version"]
        )
        assert group.task_id == identifier and slot.group_id == group.id
        assert str(slot.media_id) == ref["media_id"] and ref["output_index"] == 1
        if kind == "shot":
            assert ref["episode_id"] == str(flow.episode.id)
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == identifier)
        )
        frozen = record.request_data["source_snapshot"]["creation_draft"]
        assert frozen["input_text"] == settings.input_text
        assert frozen["draft_version"] == str(settings.draft_version)
        assert "未命名" not in flow.provider.calls[0]["input"]["prompt"]
    with flow.factory.begin() as session:
        from short_drama.domain import Asset, ShotScript

        row = session.get(Asset if kind == "asset" else ShotScript, target.id)
        row.row_version += 1
    with flow.factory() as session:
        changed = api.BusinessInvocationService(session).execute(
            identity,
            "workbench__get_generation_status",
            status,
            get_generation_status_locked,
            mutating=False,
        )
        assert changed["items"][0]["status"] == "adoption_conflict"
        assert changed["result_refs"][0]["generated_count"] == 1
        assert changed["result_refs"][0]["adopted"] is False
        assert changed["items"][0]["result_refs"][0]["media_id"] == ref["media_id"]
    assert len(flow.provider.calls) == 1


@pytest.mark.parametrize("kind", ["asset", "shot"])
def test_default_title_alone_cannot_create_a_paid_image_task(flow, kind):
    from short_drama.core.exceptions import WorkflowError
    from tests.support.workbench_fixtures import new_asset, new_shot

    target = (
        new_asset(flow.session, flow.project, kind="prop", name="未命名资产")
        if kind == "asset"
        else new_shot(flow.session, flow.project, flow.episode, title="未命名分镜")
    )
    settings = flow.drafts.save_for_scope(
        flow.project.id,
        target.workspace_id,
        "asset_image" if kind == "asset" else "storyboard_image",
        target.id,
        {"model_config_id": flow.config.id, "image_settings": {"count": 1}},
    )
    source = {
        "scene": f"{kind}_image",
        "project_id": str(flow.project.id),
        "workspace_id": str(target.workspace_id),
        f"{kind}_id": str(target.id),
        "row_version": str(target.row_version),
        "draft_id": str(settings.id),
        "draft_version": str(settings.draft_version),
    }
    if kind == "shot":
        source.update(
            episode_id=str(flow.episode.id),
            layout="single",
            context_mode="saved",
            context_hash=target.context_hash,
        )
    with pytest.raises(WorkflowError, match="画面要求"):
        flow.generations.create("image", {"source": source, "input": {"prompt": ""}}, uuid4().hex)
    assert not flow.provider.calls
    with flow.factory() as session:
        from short_drama.domain import AsyncTask

        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0


def test_generation_policy_uses_the_execution_scene_instead_of_only_configured_models(flow):
    from short_drama.service.assistant.tasks.policy import generation_policy_locked
    from tests.support.model_config import ModelConfigFixture as AIModelConfigService

    for kind in ("video", "audio"):
        AIModelConfigService(flow.session).create(
            {
                "service_type": kind,
                "name": kind,
                "model_key": "fixture",
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
            }
        )
    with flow.session.begin():
        standard = generation_policy_locked(flow.session, 1, execution_target={"mode": "standard"})
        canvas = generation_policy_locked(
            flow.session, 1, execution_target={"mode": "infinite_canvas"}
        )
        assert standard.configured_media == canvas.configured_media == ["image", "video", "audio"]
        assert standard.available_media == ["image"]
        assert canvas.available_media == ["image", "video", "audio"]


def test_project_media_without_references_does_not_scan_all_subject_image_catalogs(
    flow, monkeypatch
):
    from short_drama.schemas.assistant.operations.media import SubmitGenerationBatch
    from short_drama.service.assistant.operations import image
    from short_drama.service.assistant.operations.media import submit_generation_batch_locked
    from tests.integration.standard.assets.test_asset_image_generation import create_asset

    asset = create_asset(flow)
    create_asset(flow, kind="scene")
    calls = []
    original = image.freeze_image_catalog

    def observed(*args, **kwargs):
        calls.append(args[3:5])
        return original(*args, **kwargs)

    monkeypatch.setattr(image, "freeze_image_catalog", observed)
    api = invocation_api()
    identity = replace(
        business_identity(api, flow.factory, flow.session.info["actor"], flow.project.id),
        scope=api.InvocationScope(
            frozenset({flow.project.id}),
            frozenset({"workbench__submit_generation_batch"}),
            "project",
            {},
        ),
    )
    values = SubmitGenerationBatch(
        project_id=flow.project.id,
        requests=[
            assistant_image_request(
                flow.session,
                flow.project.id,
                {
                    "target_kind": "asset",
                    "target_id": str(asset.id),
                    "row_version": str(asset.row_version),
                    "model_config_id": str(flow.config.id),
                    "model_version": str(flow.config.row_version),
                    "prompt": "only target",
                    "count": 1,
                },
            )
        ],
    )
    with flow.factory() as session:
        result = api.BusinessInvocationService(session, flow.settings).execute(
            identity,
            "workbench__submit_generation_batch",
            values,
            submit_generation_batch_locked,
            mutating=True,
        )
    assert result["admitted"] and len(result["items"]) == 1 and not flow.provider.calls
    assert calls == [], "project-scoped admission enumerated unrelated image catalogs"


def scope_operation(factory, accepted, scope_id, name, arguments=None, *, input_revision=1):
    """Persist the graph's call registration boundary without invoking any model."""
    from short_drama.domain.assistant.execution.models import AgentToolCall, AgentTurn
    from short_drama.utils.snowflake import next_id

    with factory.begin() as session:
        turn = AgentTurn(
            id=next_id(),
            run_id=accepted.run.id,
            scope_id=scope_id,
            turn_no=session.scalar(select(func.count()).select_from(AgentTurn)) + 1,
            request_messages=[],
            usage={},
        )
        session.add(turn)
        session.flush()
        call = AgentToolCall(
            id=next_id(),
            run_id=accepted.run.id,
            scope_id=scope_id,
            turn_id=turn.id,
            call_index=1,
            provider_call_id=f"call-{next_id()}",
            tool_name=name,
            arguments=arguments or {},
            arguments_hash="a" * 64,
            idempotency_key=f"{next_id():064d}",
        )
        session.add(call)
        session.flush()
        operation = AgentOperation(
            id=next_id(),
            task_id=accepted.task.id,
            run_id=accepted.run.id,
            scope_id=scope_id,
            tool_call_id=call.id,
            tool_name=name,
            plan_revision=1,
            input_revision=input_revision,
            payload_hash="a" * 64,
            arguments=arguments or {},
            result_refs=[],
            changes=[],
        )
        session.add(operation)
        return operation.id


def test_generated_images_follow_scope_lineage_without_sibling_or_later_media_access(flow):
    import json

    from short_drama.agent.context.business_scope import assistant_invocation_locked
    from short_drama.agent.task.state import apply_inputs_locked
    from short_drama.core.time import utcnow
    from short_drama.domain import AgentToolCall, ImageGroupItem
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.schemas.assistant.operations.image import ReadImageContent, ReadImageGroup
    from short_drama.schemas.assistant.operations.media import (
        GetGenerationStatus,
        SubmitGenerationBatch,
    )
    from short_drama.service.assistant.execution.scope import AgentExecutionScopeService
    from short_drama.service.assistant.operations.image import (
        read_image_content_business_locked,
        read_image_group_business_locked,
    )
    from short_drama.service.assistant.operations.media import (
        get_generation_status_locked,
        submit_generation_batch_locked,
    )
    from tests.integration.standard.assets.test_asset_image_generation import create_asset, drain
    from tests.integration.standard.assistant.test_global_assistant_tasks import (
        _workspace,
        task_service,
    )
    from tests.integration.standard.assistant.test_graph_checkpointer import bound

    api = invocation_api()
    asset = create_asset(flow)
    workspace = _workspace(flow.session)
    factory, settings, model = workspace
    with factory() as session:
        service = task_service(session, settings)
        conversation = service.create_global_conversation({}, uuid4().hex)
        accepted = service.send_task_message(
            conversation.id,
            {
                "content": "为已选素材生成图片并核对成果",
                "model_config_id": model,
                "execution_target": {
                    "mode": "standard",
                    "project_id": str(flow.project.id),
                    "workspace_id": str(flow.project.active_workspace_id),
                },
                "subject_selection": {
                    "expected_input_revision": "0",
                    "subjects": [
                        {
                            "project_id": str(flow.project.id),
                            "workspace_id": str(asset.workspace_id),
                            "source_kind": "project",
                            "source_id": str(flow.project.id),
                            "kind": "asset",
                            "id": str(asset.id),
                            "revision": str(asset.row_version),
                        }
                    ],
                },
            },
            uuid4().hex,
        )
    with factory.begin() as session:
        apply_inputs_locked(
            session,
            session.get(AgentConversation, conversation.id),
            session.get(AgentTask, accepted.task.id),
            session.get(AgentRun, accepted.run.id),
        )
    graph = bound(workspace, accepted)
    scopes = AgentExecutionScopeService(graph)
    root = scopes.root()

    def identity(session, operation_id):
        return assistant_invocation_locked(
            session,
            session.get(AgentConversation, conversation.id),
            session.get(AgentTask, accepted.task.id),
            session.get(AgentRun, accepted.run.id),
            session.get(AgentOperation, operation_id),
        )

    def generate(scope):
        operation_id = scope_operation(
            factory, accepted, scope.id, "workbench__submit_generation_batch"
        )
        with factory.begin() as session:
            invocation = identity(session, operation_id)
            session.info["actor"] = invocation.actor
            values = SubmitGenerationBatch(
                project_id=flow.project.id,
                requests=[
                    assistant_image_request(
                        session,
                        flow.project.id,
                        {
                            "target_kind": "asset",
                            "target_id": str(asset.id),
                            "row_version": invocation.scope.subject_snapshots[f"asset:{asset.id}"][
                                "revision"
                            ],
                            "model_config_id": str(flow.config.id),
                            "model_version": str(flow.config.row_version),
                            "prompt": "明确的模型提示词",
                            "count": 1,
                        },
                    )
                ],
            )
            result = api.BusinessInvocationService(session, flow.settings).execute_locked(
                invocation,
                "workbench__submit_generation_batch",
                values,
                submit_generation_batch_locked,
                mutating=True,
            )
            assert "invocation_scope" not in session.info
            operation = session.get(AgentOperation, operation_id)
            operation.result, operation.status = result, "succeeded"
            operation.business_invocation_id = int(result["business_invocation_id"])
            receipt = session.get(BusinessToolInvocation, operation.business_invocation_id)
            operation.changes, operation.result_refs = receipt.changes, receipt.result_refs
            operation.finished_at = utcnow()
        generation_id = int(result["items"][0]["generation_id"])
        assert drain(flow, generation_id) == "succeeded"
        return generation_id

    root_generation = generate(root)

    def delegated_scope(name):
        handoff = {
            "subjects": [f"asset:{asset.id}"],
            "generation_ids": [str(root_generation)],
        }
        delegated = scope_operation(
            factory,
            accepted,
            root.id,
            "task",
            {
                "parsed": {
                    "description": name + "\n```workbench-inputs\n" + json.dumps(handoff) + "\n```",
                    "subagent_type": "workbench-task",
                }
            },
        )
        with factory() as session:
            operation = session.get(AgentOperation, delegated)
            provider_id = session.get(AgentToolCall, operation.tool_call_id).provider_call_id
        return scopes.get(
            scopes.for_delegation(
                accepted.run.id, root.id, provider_id, fence=graph.fence, memory_epoch=0
            )
        )

    left, right = delegated_scope("left"), delegated_scope("right")
    left_generation = generate(left)
    target = {
        "project_id": str(flow.project.id),
        "target_kind": "asset",
        "target_id": str(asset.id),
    }
    for scope, expected in (
        (root, [root_generation]),
        (left, [root_generation, left_generation]),
        (right, [root_generation]),
    ):
        operation_id = scope_operation(factory, accepted, scope.id, "workbench__read_image_group")
        with factory.begin() as session:
            invocation = identity(session, operation_id)
            assert invocation.scope.generation_ids == frozenset(expected)
            result = api.BusinessInvocationService(session).execute_locked(
                invocation,
                "workbench__read_image_group",
                ReadImageGroup(**target, view="history"),
                read_image_group_business_locked,
                mutating=False,
            )
        groups = json.loads(result["content"])["groups"]
        assert len(groups) == len(expected)
        if scope.id == left.id:
            produced = groups
    status_reader = scope_operation(factory, accepted, right.id, "workbench__get_generation_status")
    with factory.begin() as session, pytest.raises(BusinessError):
        api.BusinessInvocationService(session).execute_locked(
            identity(session, status_reader),
            "workbench__get_generation_status",
            GetGenerationStatus(project_id=flow.project.id, generation_ids=[left_generation]),
            get_generation_status_locked,
            mutating=False,
        )
    first, second = sorted(produced, key=lambda item: int(item["id"]))
    first_item, second_item = first["items"][0], second["items"][0]
    with factory.begin() as session:
        row = session.get(ImageGroupItem, int(first_item["id"]))
        row.media_id, row.origin = (
            int(second_item["media_id"]),
            {"history": [first_item["media_id"]]},
        )
        row.item_version += 1
    reader = scope_operation(factory, accepted, right.id, "workbench__read_image_content")
    with factory.begin() as session:
        invocation = identity(session, reader)
        result = api.BusinessInvocationService(session).execute_locked(
            invocation,
            "workbench__read_image_content",
            ReadImageContent(
                **target,
                group_id=first["id"],
                item_id=first_item["id"],
                media_id=first_item["media_id"],
                purpose="读取本范围原生成图片",
            ),
            read_image_content_business_locked,
            mutating=False,
        )
        assert result["media_id"] == first_item["media_id"]
        with pytest.raises(BusinessError):
            api.BusinessInvocationService(session).execute_locked(
                invocation,
                "workbench__read_image_content",
                ReadImageContent(
                    **target,
                    group_id=first["id"],
                    item_id=first_item["id"],
                    media_id=second_item["media_id"],
                    purpose="不能读取后来换入的 sibling 图片",
                ),
                read_image_content_business_locked,
                mutating=False,
            )


def test_canvas_images_use_real_node_media_and_frozen_versions_without_canvas_wide_access(
    db_session,
):
    import hashlib
    from contextlib import contextmanager
    from io import BytesIO
    from types import SimpleNamespace

    from PIL import Image

    from short_drama.agent.context.business_scope import selected_scope_subjects
    from short_drama.core.config import Settings
    from short_drama.core.time import utcnow
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.domain import MediaFile
    from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
    from short_drama.schemas.assistant.operations.canvas import ApplyCanvasPatch
    from short_drama.schemas.assistant.operations.image import ReadImageContent
    from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
    from short_drama.service.assistant.context.subject import freeze_subject
    from short_drama.service.assistant.operations.canvas import apply_canvas_patch_locked
    from short_drama.service.assistant.operations.image import (
        read_business_image_bytes,
        read_image_content_business_locked,
    )
    from short_drama.service.canvas.document.canvas import CanvasService
    from short_drama.utils.snowflake import next_id
    from tests.integration.canvas.document.test_canvas_workspace import create, node

    api = invocation_api()
    actor = db_session.info["actor"]
    project_id, canvas_id = create(db_session)
    service = CanvasService(db_session)
    document = service.read(project_id, canvas_id, private=True)["source_document"]
    configured = Settings(_env_file=None)
    media_ids, objects = [], {}
    with db_session.begin():
        for index in range(2):
            stream = BytesIO()
            Image.new("RGB", (4, 4), (index * 60, 80, 140)).save(stream, "PNG")
            data, identifier = stream.getvalue(), next_id()
            key = f"canvas/fixture/{identifier}.png"
            objects[configured.minio_image_bucket, key] = data
            db_session.add(
                MediaFile(
                    id=identifier,
                    project_id=project_id,
                    scope_user_id=None,
                    created_by=actor.user_id,
                    updated_by=actor.user_id,
                    format_code="image/png",
                    storage_locator=f"minio://{configured.minio_image_bucket}/{key}",
                    original_name="canvas fixture.png",
                    width=4,
                    height=4,
                    byte_size=len(data),
                    checksum_sha256=hashlib.sha256(data).hexdigest(),
                    published_at=utcnow(),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            media_ids.append(str(identifier))
    document["nodes"] = []
    for key, identifier in zip(("image-a", "image-b"), media_ids, strict=True):
        value = node(key)
        value["type"], value["metadata"] = "image", {"storageKey": f"resource:{identifier}"}
        document["nodes"].append(value)
    service.commit(
        project_id,
        canvas_id,
        {"expected_row_version": document["revision"], "source_document": document},
        "canvas-images",
    )
    factory = sessionmaker(db_session.get_bind(), expire_on_commit=False, autoflush=False)
    with factory.begin() as session:
        session.info["actor"] = actor
        dao = AssistantContextDAO(session)
        selected = freeze_subject(
            dao,
            actor.user_id,
            TaskSubjectReference(
                project_id=project_id,
                source_kind="canvas",
                source_id=document["id"],
                kind="node",
                id="image-a",
                revision=str(dao.canvas_node(canvas_id, "image-a").row_version),
            ),
        )
    assert [item["media_id"] for item in selected["media"]] == media_ids[:1]

    def invocation(prior=()):
        allowed, catalogs, snapshots = selected_scope_subjects([selected], str(project_id), prior)
        return api.BusinessInvocation(
            actor,
            "assistant",
            "canvas-read",
            api.InvocationScope(
                frozenset({project_id}),
                frozenset({"workbench__read_image_content", "workbench__apply_canvas_patch"}),
                "selected",
                allowed,
                image_catalogs=catalogs,
                subject_snapshots=snapshots,
            ),
        )

    target = {
        "project_id": str(project_id),
        "target_kind": "canvas_node",
        "target_id": "image-a",
        "canvas_id": document["id"],
        "media_id": media_ids[0],
        "purpose": "核对已选节点的图片",
    }

    @contextmanager
    def open_image(bucket, key):
        assert factory.kw["bind"].pool.checkedout() == 0
        yield BytesIO(objects[bucket, key])

    storage = SimpleNamespace(settings=configured, open=open_image)
    data, mime = read_business_image_bytes(
        factory, invocation(), ReadImageContent(**target), storage
    )
    assert data.startswith(b"\x89PNG") and mime == "image/png"
    for change in (
        {"target_id": "image-b", "media_id": media_ids[1]},
        {"media_id": media_ids[1]},
        {"canvas_id": "unselected-canvas"},
    ):
        with factory() as session, pytest.raises(BusinessError):
            api.BusinessInvocationService(session).execute(
                invocation(),
                "workbench__read_image_content",
                ReadImageContent(**{**target, **change}),
                read_image_content_business_locked,
                mutating=False,
            )
    project_identity = replace(
        invocation(), scope=replace(invocation().scope, subject_policy="project")
    )
    with factory() as session:
        result = api.BusinessInvocationService(session).execute(
            project_identity,
            "workbench__read_image_content",
            ReadImageContent(**target),
            read_image_content_business_locked,
            mutating=False,
        )
        assert result["media_id"] == media_ids[0]
    with factory() as session, pytest.raises(BusinessError):
        api.BusinessInvocationService(session).execute(
            project_identity,
            "workbench__read_image_content",
            ReadImageContent(**{**target, "media_id": media_ids[1]}),
            read_image_content_business_locked,
            mutating=False,
        )
    prior = []
    for index in range(2):
        identity = replace(invocation(prior), request_id=f"canvas-update-{index}")
        current = service.read(project_id, canvas_id, private=True)["source_document"]
        version = identity.scope.subject_snapshots["canvas_node:image-a"]["write_versions"]
        with factory() as session:
            result = api.BusinessInvocationService(session).execute(
                identity,
                "workbench__apply_canvas_patch",
                ApplyCanvasPatch(
                    project_id=project_id,
                    canvas_id=document["id"],
                    patch={
                        "expected_revision": current["revision"],
                        "actions": [
                            {
                                "action": "update_node",
                                "node": "image-a",
                                **version,
                                "patch": {"prompt": f"本范围第{index}次私人参数修改"},
                            }
                        ],
                    },
                ),
                apply_canvas_patch_locked,
                mutating=True,
            )
            receipt = session.get(BusinessToolInvocation, int(result["business_invocation_id"]))
            prior.append(SimpleNamespace(result=result, changes=receipt.changes))
    assert (
        invocation(prior).scope.subject_snapshots["canvas_node:image-a"]["write_versions"][
            "private_revision"
        ]
        == "2"
    )
    current = service.read(project_id, canvas_id, private=True)["source_document"]
    current["nodes"][0]["title"] = "用户后续修改"
    service.commit(
        project_id,
        canvas_id,
        {"expected_row_version": current["revision"], "source_document": current},
        "external-canvas-edit",
    )
    current = service.read(project_id, canvas_id, private=True)["source_document"]
    with factory() as session, pytest.raises(BusinessError):
        api.BusinessInvocationService(session).execute(
            replace(invocation(prior), request_id="stale-canvas"),
            "workbench__apply_canvas_patch",
            ApplyCanvasPatch(
                project_id=project_id,
                canvas_id=document["id"],
                patch={
                    "expected_revision": current["revision"],
                    "actions": [
                        {
                            "action": "update_node",
                            "node": "image-a",
                            "row_version": "2",
                            "private_revision": "2",
                            "patch": {"title": "猜中最新版本也不能覆盖用户修改"},
                        }
                    ],
                },
            ),
            apply_canvas_patch_locked,
            mutating=True,
        )
