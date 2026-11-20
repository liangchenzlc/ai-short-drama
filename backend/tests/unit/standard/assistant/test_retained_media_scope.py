"""Retained media receipts prove real workspace targets and monotonic native undo."""

from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from sqlalchemy import select

from short_drama.core.config import Settings
from short_drama.core.exceptions import Conflict, WorkflowError
from short_drama.db.access.policies.image_adoption_access import _proof_context
from short_drama.domain import (
    AIGenerationRecord,
    Asset,
    AsyncTask,
    Episode,
    ImageGroup,
    Project,
    ShotScript,
)
from short_drama.domain.assistant.operations.media import AgentMediaRequest
from short_drama.domain.assistant.undo.undo import AgentBatchUndo
from short_drama.schemas.assistant.operations.image import SetImageGroupPrimary
from short_drama.schemas.assistant.operations.media import AssistantImageRequest
from short_drama.service.assistant.operations.image import (
    AssistantImageService,
    image_adoption_state,
)
from short_drama.service.assistant.operations.media import admit_media_locked, prepare_image_locked
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.service.base import utcnow
from short_drama.service.creation.storyboard.videos.video_admission import _video_state
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.generations.runtime.business_adoption import native_adoption_changes_locked
from short_drama.service.media.image_groups.groups import ImageGroupService
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.media.library.assets import MediaAssetService
from tests.support.generation_fixtures import config, generation_session
from tests.support.retained_media_fixtures import saved_media, selected_video_change
from tests.support.workbench_fixtures import (
    assistant_image_request,
    new_asset,
    new_episode,
    new_shot,
    new_workbench,
    saved_image_request,
)
from tests.unit.shared.generation.test_workspace_sources import finish_image
from tests.unit.standard.assets.test_image_groups import Storage, pixels
from tests.unit.standard.assistant.test_creation_history_scope import (
    assistant_history,
    switch_workspace,
)


@pytest.fixture
def media():
    with generation_session() as session:
        project = new_workbench(session)
        episode = new_episode(session, project)
        shot = new_shot(session, project, episode, script="雨夜", duration_ms=6000)
        asset = new_asset(session, project, kind="scene", name="雨巷")
        yield SimpleNamespace(
            session=session,
            project=project,
            episode=episode,
            shot=shot,
            asset=asset,
            settings=Settings(_env_file=None),
            storage=Storage(),
        )


def scope(media):
    return {
        "workspace_id": str(media.project.active_workspace_id),
        "episode_id": str(media.episode.id),
        "shot_id": str(media.shot.id),
    }


@pytest.mark.parametrize("kind", ["shot", "asset"])
def test_generated_image_receipt_uses_actual_target_transition_without_project_token(media, kind):
    session, p = media.session, media.project
    target = getattr(media, kind)
    config(session)
    with session.begin():
        row = session.get(ShotScript if kind == "shot" else Asset, target.id)
        before = image_adoption_state(session, row, kind)
        source = {
            "scene": f"{kind}_image",
            "project_id": p.id,
            "workspace_id": p.active_workspace_id,
            f"{kind}_id": target.id,
            "row_version": target.row_version,
        }
        if kind == "shot":
            source.update(
                episode_id=media.episode.id,
                context_mode="saved",
                layout="single",
                context_hash=media.shot.context_hash,
            )
        task, _ = AIGenerationService(session, media.settings).create_locked(
            "image",
            saved_image_request(
                AIGenerationService(session, media.settings),
                {"source": source, "input": {"prompt": ""}},
            ),
            "retained-image",
            assistant_managed=True,
        )
    detail, _storage = finish_image(session, task, with_actor=True)
    assert detail["status"] == "succeeded"
    with session.begin():
        native = session.get(AsyncTask, int(task["generation_id"]))
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == native.id)
        )
        group = session.scalar(select(ImageGroup).where(ImageGroup.task_id == native.id))
        changes = native_adoption_changes_locked(
            session, native, record, {"kind": kind, "id": str(target.id), "before": before}
        )
        assert len(changes) == 1
        assert changes[0]["after"]["workspace_id"] == str(p.active_workspace_id)
        if kind == "shot":
            assert group.source_context["assistant_shot_transition"] == {
                **scope(media),
                "before_row_version": "1",
                "after_row_version": "2",
            }
            assert changes[0]["after"]["episode_id"] == str(media.episode.id)
        assert session.get(Episode, media.episode.id).shots_version == 2


def primary_selection(media):
    p, e, s = media.project, media.episode, media.shot
    uploaded = ImageUploadService(media.session, media.settings, media.storage).upload_shot(
        p.id,
        p.active_workspace_id,
        e.id,
        s.id,
        [UploadFile(filename="雨夜.png", file=BytesIO(pixels()))],
    )
    values = SetImageGroupPrimary.model_validate(
        {
            "project_id": p.id,
            "target_kind": "shot",
            "target_id": s.id,
            "group_id": uploaded.id,
            "item_id": uploaded.items[0].id,
            "expected_primary_version": uploaded.primary_version,
            "expected_item_version": uploaded.items[0].item_version,
            "expected_target_version": uploaded.target_version,
        }
    )
    with media.session.begin():
        return AssistantImageService(media.session).set_primary_locked(
            1,
            p.id,
            values,
            operation_id=99,
            trusted={
                "target_kind": "shot",
                "target_id": str(s.id),
                "expected_primary_version": str(uploaded.primary_version),
                "expected_item_version": str(uploaded.items[0].item_version),
                "expected_target_version": str(uploaded.target_version),
                "is_current": False,
                "media_id": str(uploaded.items[0].media_id),
            },
        )


def test_retained_primary_receipt_records_the_shot_transition(media):
    result = primary_selection(media)
    assert result["assistant_shot_transition"] == {
        **scope(media),
        "before_row_version": "1",
        "after_row_version": "2",
    }
    assert "storyboard_version" not in result


def test_generated_video_proof_and_native_receipt_use_real_history_and_shot_versions(media):
    session, p = media.session, media.project
    config(session, "video")
    with session.begin():
        before = _video_state(session, session.get(ShotScript, media.shot.id))
    accepted, _ = AIGenerationService(session, media.settings).create(
        "video",
        {
            "source": {
                "scene": "shot_video",
                "project_id": p.id,
                **scope(media),
                "row_version": 1,
                "context_hash": media.shot.video_context_hash,
            }
        },
        "retained-video",
    )
    with session.begin():
        session.get(Project, p.id, with_for_update=True)
        task = session.get(AsyncTask, int(accepted["generation_id"]))
        task.status = "succeeded"
        task.finished_at = task.updated_at = utcnow()
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        record.status = "succeeded"
        record.response_data = {"expected_count": 1, "media_manifest": [{"saved": True}]}
        saved_media(session, p, record_id=record.id)
        result = MediaAssetService(
            session, media.settings, None
        ).confirm_generated_shot_video_locked(task, record)
        assert result["status"] == "applied"
        changes = native_adoption_changes_locked(
            session,
            task,
            record,
            {
                "kind": "shot",
                "id": str(media.shot.id),
                "before": before,
            },
        )
        assert len(changes) == 1
        assert result["assistant_shot_transition"] == {
            **scope(media),
            "before_row_version": "1",
            "after_row_version": "2",
        }
        assert changes[0]["after"]["video"]["id"]
        assert session.get(Episode, media.episode.id).shots_version == 2


@pytest.mark.parametrize("previous", [True, False])
def test_current_video_history_receipt_can_undo_without_losing_history(media, previous):
    change = selected_video_change(media.session, media.project, media.shot, previous=previous)
    history = assistant_history(
        media.session,
        media.project,
        workspace_id=media.project.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__submit_generation_batch",
        changes=[change],
    )
    service = AssistantTaskService(media.session, SimpleNamespace(agent_enabled=True))
    preview = service.undo_preview(history.operation.id)
    assert len(preview.items) == 1 and preview.items[0].allowed
    receipt = service.undo_batch(
        history.operation.id,
        {"preview_hash": preview.preview_hash, "selected_keys": [preview.items[0].key]},
        "undo-video-history",
    )
    with media.session.begin():
        state = _video_state(media.session, media.session.get(ShotScript, media.shot.id))
        assert state["video"] == change["before"]["video"]
        assert int(state["row_version"]) == int(change["after"]["row_version"]) + 1
        stored = media.session.get(AgentBatchUndo, receipt.id)
        assert stored.changes[0]["restored_from"] == change["before"]


@pytest.mark.parametrize("change", ["archive", "discard", "delete_episode", "delete_shot"])
@pytest.mark.parametrize("kind", ["image", "video"])
def test_unavailable_media_target_cannot_offer_undo(media, change, kind):
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    changes = (
        primary_selection(media)["changes"]
        if kind == "image"
        else [selected_video_change(media.session, media.project, media.shot)]
    )
    history = assistant_history(
        media.session,
        media.project,
        workspace_id=media.project.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__set_image_group_primary",
        changes=deepcopy(changes),
    )
    p, e, s = media.project, media.episode, media.shot
    if change in {"archive", "discard"}:
        switch_workspace(media.session, p, archive=change == "archive")
    elif change == "delete_episode":
        EpisodeService(media.session).delete(
            p.id, p.active_workspace_id, e.id, row_version=1, episodes_version=2
        )
    else:
        ProjectStoryboardService(media.session).delete(
            p.id,
            p.active_workspace_id,
            e.id,
            s.id,
            row_version=int(changes[-1]["after"]["row_version"]),
            shots_version=2,
        )
    preview = AssistantTaskService(media.session, SimpleNamespace(agent_enabled=True)).undo_preview(
        history.operation.id
    )
    assert preview.items and not any(item.allowed for item in preview.items)


@pytest.mark.parametrize("previous", [True, False])
def test_image_undo_uses_original_group_and_item_and_keeps_both_histories(media, previous):
    if previous:
        primary_selection(media)
    result = primary_selection(media)
    change = next(item for item in result["changes"] if item.get("media_role") == "image")
    history = assistant_history(
        media.session,
        media.project,
        workspace_id=media.project.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__set_image_group_primary",
        changes=result["changes"],
    )
    service = AssistantTaskService(media.session, SimpleNamespace(agent_enabled=True))
    preview = service.undo_preview(history.operation.id)
    assert len(preview.items) == 1 and preview.items[0].allowed
    service.undo_batch(
        history.operation.id,
        {
            "preview_hash": preview.preview_hash,
            "selected_keys": [preview.items[0].key],
        },
        "image-history-undo",
    )
    with media.session.begin():
        state = image_adoption_state(
            media.session, media.session.get(ShotScript, media.shot.id), "shot"
        )
        assert state["image"] == change["before"]["image"]
        assert int(state["row_version"]) > int(change["after"]["row_version"])
        assert len(state["image_groups"]) == (2 if previous else 1)
        assert all(group["items"][0]["media_id"] for group in state["image_groups"].values())


def test_scope_mismatched_receipt_cannot_restore_to_another_episode(media):
    result = primary_selection(media)
    change = next(item for item in result["changes"] if item.get("media_role") == "image")
    another = new_episode(media.session, media.project)
    change["before"]["episode_id"] = str(another.id)
    history = assistant_history(
        media.session,
        media.project,
        workspace_id=media.project.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__set_image_group_primary",
        changes=[change],
    )
    preview = AssistantTaskService(media.session, SimpleNamespace(agent_enabled=True)).undo_preview(
        history.operation.id
    )
    assert not preview.items[0].allowed


def image_intent(media):
    model = config(media.session)
    values = AssistantImageRequest.model_validate(
        assistant_image_request(
            media.session,
            media.project.id,
            {
                "target_kind": "shot",
                "target_id": media.shot.id,
                "row_version": 1,
                "model_config_id": model.id,
                "model_version": 1,
                "prompt": "雨夜",
            },
        )
    )
    with media.session.begin():
        return prepare_image_locked(media.session, 1, media.project.id, values, 1)


def test_retained_image_preparation_freezes_the_actual_workspace_and_episode(media):
    payload, target = image_intent(media)
    assert payload["source"]["workspace_id"] == str(media.project.active_workspace_id)
    assert payload["source"]["episode_id"] == str(media.episode.id)
    assert target["before"]["shot_id"] == str(media.shot.id)


def test_retained_admission_preserves_the_accepted_native_source_snapshot(media):
    payload, target = image_intent(media)
    payload["source"].update(scope(media), project_id=str(media.project.id))
    history = assistant_history(
        media.session,
        media.project,
        workspace_id=media.project.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__submit_generation_batch",
        changes=[],
    )
    with media.session.begin():
        intent = AgentMediaRequest(
            id=500,
            task_id=history.task.id,
            operation_id=history.operation.id,
            item_index=1,
            media_kind="image",
            requested_count=1,
            frozen_request=payload,
            frozen_target=target,
            status="reserved",
            reservation_state="reserved",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        media.session.add(intent)
        media.session.flush()
        admitted = admit_media_locked(media.session, 1, intent, media.settings)
        record = media.session.scalar(
            select(AIGenerationRecord).where(
                AIGenerationRecord.task_id == int(admitted["generation_id"])
            )
        )
        snapshot = record.request_data["source_snapshot"]
        assert snapshot["workspace_id"] == str(media.project.active_workspace_id)
        assert snapshot["source_row_version"] == "1"


def two_image_task_locked(media, kind):
    session, p = media.session, media.project
    target = session.get(ShotScript if kind == "shot" else Asset, getattr(media, kind).id)
    source = {
        "scene": f"{kind}_image",
        "project_id": p.id,
        "workspace_id": p.active_workspace_id,
        f"{kind}_id": target.id,
        "row_version": target.row_version,
    }
    if kind == "shot":
        source.update(
            episode_id=target.episode_id,
            context_hash=ImageGroupService(session).context(kind, target),
            context_mode="saved",
            layout="single",
        )
    accepted, _ = AIGenerationService(session, media.settings).create_locked(
        "image",
        saved_image_request(
            AIGenerationService(session, media.settings),
            {
                "source": source,
                "input": {"prompt": ""},
                "parameters": {"count": 2},
            },
        ),
        "two-real-slots",
        assistant_managed=True,
    )
    task = session.get(AsyncTask, int(accepted["generation_id"]))
    record = session.scalar(select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id))
    return task, record


@pytest.mark.parametrize("kind", ["shot", "asset"])
@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
def test_multi_image_completion_keeps_the_actual_adoption_proof_after_later_slots_save(
    media, kind, order
):
    session, p = media.session, media.project
    config(session)
    with session.begin():
        task, record = two_image_task_locked(media, kind)
        groups = ImageGroupService(session)
        for index in order:
            output, _asset = saved_media(
                session, p, "image", record_id=record.id, output_index=index
            )
            groups.attach(task, record, output.id, index)
        task.status = record.status = "succeeded"
        task.finished_at = task.updated_at = utcnow()
        session.flush()
        groups.finalize(task.id)
        changes = native_adoption_changes_locked(
            session,
            task,
            record,
            {
                "kind": kind,
                "id": str(getattr(media, kind).id),
            },
        )
        assert changes[0]["before"]["row_version"] == "1"
        assert changes[0]["after"]["row_version"] == "2"
        group = next(iter(changes[0]["after"]["image_groups"].values()))
        assert len(group["items"]) == 2 and all(item["media_id"] for item in group["items"])


def test_later_generated_slot_does_not_certify_a_manual_primary_change(media):
    session, p = media.session, media.project
    config(session)
    with session.begin():
        task, record = two_image_task_locked(media, "shot")
        groups = ImageGroupService(session)
        first, _asset = saved_media(session, p, "image", record_id=record.id)
        groups.attach(task, record, first.id, 1)
        group = session.scalar(select(ImageGroup).where(ImageGroup.task_id == task.id))
        proof = deepcopy(group.source_context["assistant_adoption_snapshot"])
        item = groups.groups.items(group.id)[0]
        groups.primary_locked(
            group.id,
            {
                "item_id": item.id,
                "expected_primary_version": group.primary_version,
                "expected_item_version": item.item_version,
                "expected_target_version": 2,
            },
        )
        second, _asset = saved_media(session, p, "image", record_id=record.id, output_index=2)
        groups.attach(task, record, second.id, 2)
        assert group.source_context["assistant_adoption_snapshot"] == proof
        with pytest.raises(Conflict):
            native_adoption_changes_locked(
                session,
                task,
                record,
                {
                    "kind": "shot",
                    "id": str(media.shot.id),
                },
            )


def test_generated_image_undo_restores_previous_group_and_keeps_all_generated_slots(media):
    session, p = media.session, media.project
    primary_selection(media)
    config(session)
    with session.begin():
        original = image_adoption_state(session, session.get(ShotScript, media.shot.id), "shot")
        task, record = two_image_task_locked(media, "shot")
        groups = ImageGroupService(session)
        pending = session.scalar(select(ImageGroup).where(ImageGroup.task_id == task.id))
        assert pending.active_slot is None and pending.primary_mode == "pending"
        state = image_adoption_state(session, session.get(ShotScript, media.shot.id), "shot")
        assert state["image"] == original["image"]
        assert all(state["image_groups"][key]["is_current"] for key in original["image_groups"])
        for index in (1, 2):
            output, _asset = saved_media(
                session, p, "image", record_id=record.id, output_index=index
            )
            groups.attach(task, record, output.id, index)
        task.status = record.status = "succeeded"
        task.finished_at = task.updated_at = utcnow()
        session.flush()
        groups.finalize(task.id)
        changes = native_adoption_changes_locked(
            session,
            task,
            record,
            {
                "kind": "shot",
                "id": str(media.shot.id),
            },
        )
        assert changes[0]["before"]["image"] == original["image"]
        assert changes[0]["after"]["image_groups"][str(pending.id)]["is_current"]
    history = assistant_history(
        session,
        p,
        workspace_id=p.active_workspace_id,
        episode_id=media.episode.id,
        tool_name="workbench__submit_generation_batch",
        changes=changes,
    )
    service = AssistantTaskService(session, SimpleNamespace(agent_enabled=True))
    preview = service.undo_preview(history.operation.id)
    assert preview.items[0].allowed
    service.undo_batch(
        history.operation.id,
        {
            "preview_hash": preview.preview_hash,
            "selected_keys": [preview.items[0].key],
        },
        "generated-image-undo",
    )
    with session.begin():
        restored = image_adoption_state(session, session.get(ShotScript, media.shot.id), "shot")
        assert restored["image"]["media_id"] == original["image"]["media_id"]
        assert all(restored["image_groups"][key]["is_current"] for key in original["image_groups"])
        assert not restored["image_groups"][str(pending.id)]["is_current"]
        assert restored["image_groups"][str(pending.id)]["primary_index"] == 1
        assert restored["image_groups"][str(pending.id)]["primary_mode"] == "auto"
        assert restored["image_groups"][str(pending.id)]["primary_version"] == "2"
        assert all(
            int(restored["image_groups"][key]["primary_version"])
            == int(group["primary_version"]) + 1
            for key, group in original["image_groups"].items()
        )
        assert sum(len(group["items"]) for group in restored["image_groups"].values()) == 3
        assert all(
            item["media_id"]
            for group in restored["image_groups"].values()
            for item in group["items"]
        )


def test_pending_generated_group_keeps_prior_primary_when_workspace_becomes_unwritable(media):
    session, p = media.session, media.project
    primary_selection(media)
    config(session)
    with session.begin():
        original = image_adoption_state(session, session.get(ShotScript, media.shot.id), "shot")
        task, record = two_image_task_locked(media, "shot")
        group = session.scalar(select(ImageGroup).where(ImageGroup.task_id == task.id))
        assert group.active_slot is None
    switch_workspace(session, p)
    with session.begin():
        output, asset = saved_media(session, p, "image", record_id=record.id)
        ImageGroupService(session).attach(task, record, output.id, 1)
        state = image_adoption_state(session, session.get(ShotScript, media.shot.id), "shot")
        assert state["image"] == original["image"]
        assert all(state["image_groups"][key]["is_current"] for key in original["image_groups"])
        assert not state["image_groups"][str(group.id)]["is_current"]
        assert not group.source_context.get("assistant_adoption_snapshot")
        assert asset.media_id == output.id


def test_actor_bound_adoption_proof_preserves_the_frozen_source(media):
    session, p = media.session, media.project
    config(session)
    with session.begin():
        task, record = two_image_task_locked(media, "asset")
        groups = ImageGroupService(session)
        group = session.scalar(select(ImageGroup).where(ImageGroup.task_id == task.id))
        frozen = deepcopy(group.source_context)
        output, _asset = saved_media(session, p, "image", record_id=record.id)
        groups.attach(task, record, output.id, 1)
        assert group.source_context["assistant_adoption_before"]["row_version"] == "1"
        assert group.source_context["assistant_adoption_snapshot"]["row_version"] == "2"
        assert {
            key: value for key, value in group.source_context.items() if key in frozen
        } == frozen


@pytest.mark.parametrize(
    "mutation", ["source", "proof", "permitted_source", "frozen_column", "wrong_group"]
)
def test_actor_cannot_change_frozen_image_source_or_proof_outside_the_domain_permit(
    media, mutation
):
    session = media.session
    config(session)
    with session.begin():
        task, _record = two_image_task_locked(media, "asset")
        group_id = session.scalar(select(ImageGroup.id).where(ImageGroup.task_id == task.id))
    with pytest.raises(WorkflowError) as error, session.begin():
        group = session.get(ImageGroup, group_id)
        if mutation in {"source", "proof"}:
            group.source_context = {
                **group.source_context,
                **(
                    {"hash": "changed"}
                    if mutation == "source"
                    else {"assistant_adoption_snapshot": {}}
                ),
            }
            session.flush()
        else:
            with _proof_context(session, group_id + 1 if mutation == "wrong_group" else group_id):
                group.source_context = {
                    **group.source_context,
                    "assistant_adoption_snapshot": {},
                    **({"hash": "changed"} if mutation == "permitted_source" else {}),
                }
                if mutation == "frozen_column":
                    group.expected_count += 1
                session.flush()
    assert error.value.code == "image_source_immutable"
    # A failed permitted flush must also remove the permit before the next operation.
    with pytest.raises(WorkflowError) as error, session.begin():
        group = session.get(ImageGroup, group_id)
        group.source_context = {**group.source_context, "assistant_adoption_snapshot": {}}
        session.flush()
    assert error.value.code == "image_source_immutable"
