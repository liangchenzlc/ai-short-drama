from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from short_drama.schemas.generations.batches.batch import BatchPreflight
from short_drama.service.generations.batches.batch import batch_status, item_status


def test_batch_unknown_never_reports_completion_or_releases_as_normal_failure():
    task = SimpleNamespace(status="failed", error={"code": "provider_acceptance_unknown"})
    assert item_status(task, SimpleNamespace(status="unknown")) == "needs_review"
    assert batch_status(["succeeded", "needs_review"], "running") == "needs_review"
    assert batch_status(["succeeded", "failed"], "running") == "partial"
    assert batch_status(["succeeded", "waiting"], "paused") == "paused"
    assert batch_status(["succeeded", "succeeded"], "running") == "succeeded"


def test_batch_scope_and_limits_are_server_validated():
    base = {
        "scene": "shot_image",
        "config_id": "1",
        "scope": {"library": "project", "project_id": "3", "workspace_id": "4", "episode_id": "5"},
    }
    assert BatchPreflight.model_validate(base).count == 1
    for patch in [
        {"scope": {"project_id": "3"}},
        {"scope": {"project_id": "3", "workspace_id": "4"}},
        {"source_ids": ["4", "4"]},
        {"source_ids": list(map(str, range(1, 102)))},
        {"scope": {"library": "global"}},
        {"count": 5},
        {"scene": "shot_video", "count": 2},
    ]:
        with pytest.raises(ValidationError):
            BatchPreflight.model_validate({**base, **patch})


@pytest.fixture
def image_batch_flow():
    import base64

    from pydantic import SecretStr

    from short_drama.core.crypto import KeyCipher
    from short_drama.service.generations.batches.batch import GenerationBatchService
    from tests.support.generation_fixtures import config, generation_session, settings
    from tests.support.workbench_fixtures import new_asset, new_workbench

    session = generation_session()
    key = base64.b64encode(b"batch-test-key!!" * 2).decode()
    model = config(session)
    model.base_url = "https://relay.example"
    model.model_key = "gpt-image-2.5-flare"
    model.apikey = KeyCipher(key).encrypt("fixture-only")
    session.commit()
    project = new_workbench(session)
    asset = new_asset(session, project, kind="prop", name="Lantern")
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    UserCreationDraftService(session).save_for_scope(
        project.id, asset.workspace_id, "asset_image", asset.id, {"model_config_id": model.id}
    )
    batch_settings = SimpleNamespace(
        **vars(settings),
        encryption_key=SecretStr(key),
        generation_batches_enabled=True,
        generation_batch_image_concurrency=2,
    )
    service = GenerationBatchService(session, batch_settings)
    body = {
        "scene": "asset_image",
        "config_id": str(model.id),
        "scope": {"project_id": str(project.id), "workspace_id": str(project.active_workspace_id)},
        "source_ids": [str(asset.id)],
    }
    try:
        yield SimpleNamespace(
            session=session, model=model, settings=batch_settings, service=service, body=body
        )
    finally:
        session.close()
        session.get_bind().dispose()


@pytest.mark.parametrize("mode", ["explicit", "explicit_old_cache", "verified_cache"])
def test_image_batch_preflight_matches_single_protocol_and_freezes_model_version(
    image_batch_flow, mode
):
    from copy import deepcopy

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from short_drama.ai.adapters.catalog import capability_fingerprint
    from short_drama.ai.model_identity import model_credential_identity
    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AIGenerationRecord, AsyncTask, GenerationBatchJob
    from short_drama.service.generations.admission.generation import AIGenerationService
    from short_drama.service.generations.batches.batch import dispatch_batches

    flow = image_batch_flow
    model = flow.model
    if mode.startswith("explicit"):
        model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
    if mode != "explicit":
        snapshot = {key: getattr(model, key) for key in ("base_url", "model_key", "service_type")}
        model.capability_cache = {
            "adapter": "ark_images.v1" if mode == "explicit_old_cache" else "openai_images.v1",
            "fingerprint": capability_fingerprint(snapshot, model_credential_identity(model)),
        }
    flow.session.commit()
    before = model.row_version, deepcopy(model.capability_cache)
    preview = flow.service.preflight(flow.body)
    assert preview["items"][0]["state"] == "ready"
    assert preview["task_count"] == 1
    assert flow.service.preflight(flow.body)["preflight_hash"] == preview["preflight_hash"]
    assert (model.row_version, model.capability_cache) == before

    request = {
        **flow.body,
        "preflight_hash": preview["preflight_hash"],
        "accepted_ids": flow.body["source_ids"],
    }
    model.name = "Changed model"
    model.row_version += 1
    flow.session.commit()
    with pytest.raises(WorkflowError) as stale:
        flow.service.create(request, "stale-preview")
    assert stale.value.code == "batch_preflight_changed"
    fresh = flow.service.preflight(flow.body)
    assert fresh["preflight_hash"] != preview["preflight_hash"]
    request["preflight_hash"] = fresh["preflight_hash"]
    batch, created = flow.service.create(request, "relay-batch")
    replay, created_again = flow.service.create(request, "relay-batch")
    assert created and not created_again and replay["id"] == batch["id"]
    record = flow.session.scalar(select(AIGenerationRecord))
    task = flow.session.get(AsyncTask, record.task_id)
    stored = flow.session.get(GenerationBatchJob, int(batch["id"]))
    assert record.adapter == "openai_images.v1"
    assert stored.config_version == model.row_version == int(record.config_snapshot["row_version"])
    assert task.message_status == "idle"
    flow.session.commit()
    factory = sessionmaker(bind=flow.session.get_bind(), expire_on_commit=False)
    assert dispatch_batches(factory, flow.settings) == 1
    single, single_created = AIGenerationService(flow.session, flow.settings).create(
        "image", {"config_id": str(model.id), "input": {"prompt": "another image"}}, "relay-single"
    )
    single_record = flow.session.scalar(
        select(AIGenerationRecord).where(AIGenerationRecord.task_id == int(single["generation_id"]))
    )
    assert single_created and single_record.adapter == record.adapter


def test_image_batch_rejects_capability_cache_for_another_credential(image_batch_flow):
    from short_drama.ai.adapters.catalog import capability_fingerprint

    flow = image_batch_flow
    model = flow.model
    snapshot = {key: getattr(model, key) for key in ("base_url", "model_key", "service_type")}
    model.capability_cache = {
        "adapter": "openai_images.v1",
        "fingerprint": capability_fingerprint(snapshot, "another-credential"),
    }
    flow.session.commit()
    preview = flow.service.preflight(flow.body)
    assert preview["task_count"] == 0
    assert preview["items"][0]["state"] == "blocked"


def test_image_batch_blocks_an_invalid_explicit_protocol_without_writing_config(image_batch_flow):
    flow = image_batch_flow
    flow.model.runtime_profile = {"version": 1, "api_format": "gemini", "protocol": "openai-image"}
    flow.session.commit()
    version = flow.model.row_version
    preview = flow.service.preflight(flow.body)
    assert preview["task_count"] == 0
    assert preview["items"][0]["state"] == "blocked"
    assert flow.model.row_version == version and flow.model.capability_cache is None


def test_image_batch_preflight_hash_changes_when_cached_adapter_changes(image_batch_flow):
    from short_drama.ai.adapters.catalog import capability_fingerprint
    from short_drama.ai.model_identity import model_credential_identity
    from short_drama.core.exceptions import WorkflowError

    flow = image_batch_flow
    model = flow.model
    snapshot = {key: getattr(model, key) for key in ("base_url", "model_key", "service_type")}
    fingerprint = capability_fingerprint(snapshot, model_credential_identity(model))
    model.capability_cache = {"adapter": "openai_images.v1", "fingerprint": fingerprint}
    flow.session.commit()
    preview = flow.service.preflight(flow.body)
    assert preview["task_count"] == 1
    model.capability_cache = {"adapter": "ark_images.v1", "fingerprint": fingerprint}
    flow.session.commit()
    changed = flow.service.preflight(flow.body)
    assert changed["task_count"] == 1
    assert changed["preflight_hash"] != preview["preflight_hash"]
    request = {
        **flow.body,
        "preflight_hash": preview["preflight_hash"],
        "accepted_ids": flow.body["source_ids"],
    }
    with pytest.raises(WorkflowError) as stale:
        flow.service.create(request, "cached-adapter-changed")
    assert stale.value.code == "batch_preflight_changed"


def test_batch_setting_is_enabled_by_default_and_explicit_false_disables(monkeypatch):
    from short_drama.api.v1.generations.batches.batches import capabilities
    from short_drama.core.config import Settings
    from short_drama.service.generations.batches.batch import dispatch_batches

    monkeypatch.setenv("GENERATION_BATCHES_ENABLED", "false")
    disabled = Settings(_env_file=None)
    assert not disabled.generation_batches_enabled
    assert not capabilities(
        SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=disabled)))
    )["enabled"]
    assert (
        dispatch_batches(lambda: pytest.fail("disabled scheduler touched database"), disabled) == 0
    )
    monkeypatch.delenv("GENERATION_BATCHES_ENABLED")
    enabled = Settings(_env_file=None)
    assert enabled.generation_batches_enabled
    assert capabilities(
        SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=enabled)))
    )["enabled"]


@pytest.mark.parametrize("change", ["archive", "discard", "delete", "subject"])
def test_batch_pauses_when_original_workspace_or_real_dependency_is_invalid(
    image_batch_flow, change
):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from short_drama.domain import AsyncTask, GenerationBatchItem, GenerationBatchJob
    from short_drama.service.generations.batches.batch import dispatch_batches
    from tests.unit.shared.generation.test_workspace_sources import switch_workspace

    flow = image_batch_flow
    flow.model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
    flow.session.commit()
    preview = flow.service.preflight(flow.body)
    batch, _ = flow.service.create(
        {
            **flow.body,
            "preflight_hash": preview["preflight_hash"],
            "accepted_ids": flow.body["source_ids"],
        },
        "pause-original-scope",
    )
    project_id = int(flow.body["scope"]["project_id"])
    workspace_id = int(flow.body["scope"]["workspace_id"])
    if change in {"archive", "discard"}:
        from short_drama.service.projects.management.project import ProjectService

        switch_workspace(
            flow.session, ProjectService(flow.session).get(project_id), archive=change == "archive"
        )
    elif change == "delete":
        from short_drama.service.creation.assets.management.library import AssetLibraryService

        AssetLibraryService(flow.session).delete(
            project_id, workspace_id, flow.body["source_ids"][0], row_version=1
        )
    else:
        from short_drama.service.creation.assets.management.library import AssetLibraryService
        from short_drama.service.creation.subjects.subject import SubjectService

        subject, _ = SubjectService(flow.session).create(
            project_id,
            workspace_id,
            {"kind": "prop", "name": "灯"},
            idempotency_key="batch-new-subject",
        )
        AssetLibraryService(flow.session).patch(
            project_id,
            workspace_id,
            flow.body["source_ids"][0],
            {"row_version": 1, "subject_id": subject.id},
        )
    factory = sessionmaker(bind=flow.session.get_bind(), expire_on_commit=False)
    assert dispatch_batches(factory, flow.settings) == 0
    with factory() as raw:
        assert raw.get(GenerationBatchJob, int(batch["id"])).status == "paused"
        assert raw.scalar(select(GenerationBatchItem)).status == "blocked"
        assert raw.scalar(select(AsyncTask)).message_status == "idle"
    historical = flow.service.detail(batch["id"])
    assert historical["items"][0]["name"] == "Lantern"
    assert historical["items"][0]["source_id"] == flow.body["source_ids"][0]


def test_video_batch_uses_each_shots_script_and_saved_references():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.generations.batches.batch import GenerationBatchService
    from tests.support.generation_fixtures import generation_session, settings
    from tests.unit.standard.shot_video.test_shot_video_generation import setup_video

    with generation_session() as session:
        flow = setup_video(session)
        UserCreationDraftService(session).save_for_scope(
            flow.project,
            flow.workspace,
            "storyboard_video",
            flow.shot_id,
            {
                "model_config_id": "1",
                "input_text": "镜头缓慢推进",
                "video_references": [{"type": "shot_image", "media_id": "101"}],
            },
        )
        batch_settings = SimpleNamespace(
            **vars(settings), generation_batches_enabled=True, generation_batch_video_concurrency=2
        )
        service = GenerationBatchService(session, batch_settings)
        body = {
            "scene": "shot_video",
            "config_id": "1",
            "scope": {
                "project_id": str(flow.project),
                "workspace_id": str(flow.workspace),
                "episode_id": str(flow.episode),
            },
            "source_ids": [flow.shot_id],
        }
        preview = service.preflight(body)
        assert preview["task_count"] == 1
        service.create(
            {**body, "preflight_hash": preview["preflight_hash"], "accepted_ids": [flow.shot_id]},
            "video-batch-draft",
        )
        record = session.scalar(select(AIGenerationRecord))
        assert record.request_data["input"]["reference_media_ids"] == ["101"]
        assert "镜头缓慢推进" in record.request_data["input"]["prompt"]
        assert record.request_data["input"]["prompt"].count("林晚先抬眼") == 1


def test_video_batch_defaults_to_linked_assets_when_no_draft_exists():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, MediaFile
    from short_drama.service.creation.assets.management.library import AssetLibraryService
    from short_drama.service.creation.storyboard.references.asset import ShotAssetService
    from short_drama.service.generations.batches.batch import GenerationBatchService
    from tests.support.generation_fixtures import generation_session, settings
    from tests.unit.standard.shot_video.test_shot_video_generation import current, setup_video

    with generation_session() as session:
        flow = setup_video(session)
        session.add(
            MediaFile(
                id=501,
                project_id=flow.project,
                format_code="image/png",
                storage_locator="minio://images/batch-character.png",
                original_name="",
            )
        )
        session.commit()
        asset, _ = AssetLibraryService(session).create(
            flow.project,
            flow.workspace,
            {"kind": "character", "name": "Lin"},
            idempotency_key="batch-character",
        )
        from short_drama.domain import Asset

        session.get(Asset, asset.id).media_id = 501
        session.commit()
        shot = current(flow)
        ShotAssetService(session).replace(
            flow.project,
            flow.workspace,
            flow.episode,
            flow.shot_id,
            {"row_version": shot["row_version"], "asset_ids": [str(asset.id)]},
        )
        batch_settings = SimpleNamespace(
            **vars(settings), generation_batches_enabled=True, generation_batch_video_concurrency=2
        )
        service = GenerationBatchService(session, batch_settings)
        body = {
            "scene": "shot_video",
            "config_id": "1",
            "scope": {
                "project_id": str(flow.project),
                "workspace_id": str(flow.workspace),
                "episode_id": str(flow.episode),
            },
            "source_ids": [flow.shot_id],
        }
        preview = service.preflight(body)
        assert preview["task_count"] == 1
        service.create(
            {**body, "preflight_hash": preview["preflight_hash"], "accepted_ids": [flow.shot_id]},
            "video-batch-default-assets",
        )
        record = session.scalar(select(AIGenerationRecord))
        assert record.request_data["input"]["reference_media_ids"] == ["501"]


def test_batch_keeps_frozen_private_draft_when_later_edits_are_saved(image_batch_flow):
    from copy import deepcopy

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from short_drama.domain import AIGenerationRecord
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.generations.batches.batch import dispatch_batches

    flow = image_batch_flow
    flow.model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
    flow.session.commit()
    project_id, workspace_id = (
        int(flow.body["scope"][key]) for key in ("project_id", "workspace_id")
    )
    asset_id = int(flow.body["source_ids"][0])
    drafts = UserCreationDraftService(flow.session)
    draft = drafts.save_for_scope(
        project_id,
        workspace_id,
        "asset_image",
        asset_id,
        {"model_config_id": 1, "input_text": "暖色灯笼"},
    )
    preview = flow.service.preflight(flow.body)
    flow.service.create(
        {
            **flow.body,
            "preflight_hash": preview["preflight_hash"],
            "accepted_ids": flow.body["source_ids"],
        },
        "batch-frozen-private-draft",
    )
    frozen = deepcopy(flow.session.scalar(select(AIGenerationRecord)).request_data)
    flow.session.commit()
    drafts.save_for_scope(
        project_id,
        workspace_id,
        "asset_image",
        asset_id,
        {"row_version": draft.row_version, "input_text": "后来保存的冷光"},
    )
    factory = sessionmaker(bind=flow.session.get_bind(), expire_on_commit=False)
    assert dispatch_batches(factory, flow.settings) == 1
    assert flow.session.scalar(select(AIGenerationRecord)).request_data == frozen
    assert "暖色灯笼" in frozen["input"]["prompt"]


def test_legacy_batch_history_remains_readable_and_retry_refuses_missing_scope(image_batch_flow):
    from sqlalchemy import select

    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import AIGenerationRecord, AsyncTask, GenerationBatchItem
    from short_drama.service.generations.runtime.lifecycle import finish

    flow = image_batch_flow
    flow.model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
    flow.session.commit()
    preview = flow.service.preflight(flow.body)
    batch, _ = flow.service.create(
        {
            **flow.body,
            "preflight_hash": preview["preflight_hash"],
            "accepted_ids": flow.body["source_ids"],
        },
        "legacy-batch-source",
    )
    record = flow.session.scalar(select(AIGenerationRecord))
    original_source = dict(record.request_data["source"])
    source = {key: value for key, value in original_source.items() if key != "workspace_id"}
    record.request_data = {**record.request_data, "source": source}
    record.status = "failed"
    task = flow.session.scalar(select(AsyncTask))
    finish(task, "failed", {"code": "timeout"})
    task_id = task.id
    item_id = flow.session.scalar(select(GenerationBatchItem.id))
    flow.session.commit()
    history = flow.service.detail(batch["id"])
    assert history["items"][0]["name"] == "Lantern"
    assert history["items"][0]["source_id"] == original_source["asset_id"]
    with pytest.raises(WorkflowError) as mismatch:
        flow.service.retry_failed(batch["id"], {"item_ids": [str(item_id)]}, "legacy-batch-retry")
    assert mismatch.value.code == "source_mismatch"
    with pytest.raises(WorkflowError) as single_mismatch:
        flow.service.generations.retry(task_id, {}, "legacy-task-retry")
    assert single_mismatch.value.code == "source_mismatch"


def test_midjourney_batch_preflight_counts_four_outputs_for_one_task(image_batch_flow):
    flow = image_batch_flow
    flow.model.base_url = "https://aipaiai.cn"
    flow.model.model_key = "Midjourney-v8.2"
    flow.model.runtime_profile = {"protocol": "midjourney-image"}
    flow.session.commit()

    preview = flow.service.preflight(flow.body)
    assert preview["task_count"] == 1 and preview["output_count"] == 4
    assert preview["items"][0]["parameters"]["count"] == 4
