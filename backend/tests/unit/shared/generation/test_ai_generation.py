import pytest

from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import saved_image_request


def test_ark_chat_keeps_explicit_protocol_in_standard_task_on_custom_host():
    import base64

    from sqlalchemy import select

    from short_drama.ai.adapters.submission import build_submission
    from short_drama.core.config import Settings
    from short_drama.domain import AIGenerationRecord
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        model = config(session, kind="text")
        model.connection.api_key_cipher = None
        model.base_url = "https://relay.example/api/v3"
        model.model_key = "doubao-seed-2-1-pro-260915"
        model.runtime_profile = {
            "version": 1,
            "api_format": "openai",
            "protocol": "volcengine-ark-chat",
        }
        session.commit()
        service = AIGenerationService(
            session, Settings(_env_file=None, encryption_key=base64.b64encode(b"a" * 32).decode())
        )
        service.create(
            "text", {"input": {"messages": [{"role": "user", "content": "hello"}]}}, "ark-chat"
        )
        with session.begin():
            record = session.scalar(select(AIGenerationRecord))
            url, _, body = build_submission(
                record.config_snapshot, record.request_data, record.adapter
            )
        assert url == "https://relay.example/api/v3/chat/completions"
        assert body["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize("status", ["failed", "cancelled"])
@pytest.mark.parametrize("record_status", ["prepared", "failed", "succeeded"])
def test_disposed_canvas_execution_cannot_retry_or_resume_retained_archive(status, record_status):
    from types import SimpleNamespace

    from short_drama.service.generations.admission.task_policy import can_retry, resume_action

    task = SimpleNamespace(
        status=status,
        error={"code": "canvas_work_disposed"},
        locked_until=None,
        next_action="save",
        cancel_requested=0,
        service_type="image",
    )
    record = SimpleNamespace(
        status=record_status,
        request_data={"source": {"scene": "canvas_node"}},
        adapter="openai_images.v1",
        response_data={"media_manifest": [{"asset_id": "123", "locator": "minio://image/kept"}]},
        text_content="",
    )
    assert can_retry(task, record) is False
    assert resume_action(task, record) is None


def test_upstream_failure_explains_unknown_result_and_only_exposes_valid_http_status():
    from short_drama.service.generations.admission.task_policy import safe_error

    result = safe_error({"code": "upstream_unavailable", "http_status": 504, "message": "secret"})
    assert "模型服务或中转站" in result["message"]
    assert "504" in result["message"]
    assert "未自动重发" in result["message"]
    assert result["http_status"] == 504
    assert "secret" not in str(result)
    for invalid in ("secret", True, 999, 99):
        assert "http_status" not in safe_error(
            {"code": "upstream_unavailable", "http_status": invalid}
        )


@pytest.mark.parametrize(
    "returned,saved,message",
    [
        (1, 1, "请求 4 个结果，模型服务仅返回 1 个，已保存 1 个"),
        (4, 3, "已保存 3/4 个结果，其余结果保存失败"),
    ],
)
def test_partial_result_explains_provider_shortfall_separately_from_save_failure(
    returned, saved, message
):
    from short_drama.service.generations.admission.task_policy import safe_error

    result = safe_error(
        {
            "code": "partial_result",
            "message": "secret provider response",
            "expected_count": 4,
            "returned_count": returned,
            "saved_count": saved,
        }
    )
    assert message in result["message"]
    assert "secret" not in str(result)
    assert set(result) == {"code", "message"}


@pytest.mark.parametrize(
    "counts",
    [
        {},
        {"expected_count": 4, "returned_count": True, "saved_count": 1},
        {"expected_count": "secret", "returned_count": 1, "saved_count": 1},
        {"expected_count": 4, "returned_count": 1, "saved_count": -1},
        {"expected_count": 4, "returned_count": 1, "saved_count": 2},
    ],
)
def test_partial_result_without_valid_counts_uses_safe_chinese_message(counts):
    from short_drama.service.generations.admission.task_policy import safe_error

    result = safe_error({"code": "partial_result", "message": "secret", **counts})
    assert result == {
        "code": "partial_result",
        "message": "部分生成结果未完成，已保存的结果仍可使用。",
    }


@pytest.mark.parametrize(
    "model_key,parameters",
    [
        ("gpt-image-1", {"resolution": "2K"}),
        ("gpt-image-1", {"aspect": "16:9"}),
        ("gpt-image-1", {"aspect": "4:3", "count": 1}),
        ("gpt-image-2", {"resolution": "8K"}),
        ("gpt-image-2", {"resolution": "4K"}),
    ],
)
def test_image_size_rejection_is_actionable_and_creates_no_task(model_key, parameters):
    from sqlalchemy import select

    from short_drama.core.exceptions import BusinessError
    from short_drama.domain import AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        model = config(session)
        model.base_url = "https://relay.example"
        model.model_key = model_key
        model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
        session.commit()
        with pytest.raises(BusinessError) as error:
            AIGenerationService(session, settings).create(
                "image", {"input": {"prompt": "rain"}, "parameters": parameters}, "bad-size"
            )
        assert error.value.code == "generation_unsupported_image_size"
        assert session.scalar(select(AsyncTask)) is None


def test_saved_storyboard_gpt_image_alias_keeps_reference_and_default_2k_settings():
    import base64
    from types import SimpleNamespace

    from pydantic import SecretStr
    from sqlalchemy import select

    from short_drama.core.crypto import KeyCipher
    from short_drama.domain import AIGenerationRecord, MediaFile
    from short_drama.service.creation.assets.management.assets import AssetService
    from short_drama.service.generations.admission.generation import AIGenerationService
    from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench

    with generation_session() as session:
        model = config(session)
        key = base64.b64encode(b"gpt-alias-test!!" * 2).decode()
        model.connection.api_key_cipher = KeyCipher(key).encrypt("fixture-only")
        model.base_url = "https://relay.example"
        model.model_key = "gpt-image-2.5-flare"
        model.runtime_profile = {"version": 1, "api_format": "openai", "protocol": "openai-image"}
        session.commit()
        project = new_workbench(session)
        project_id = project.id
        episode = new_episode(session, project)
        session.add(
            MediaFile(
                id=100,
                project_id=project_id,
                format_code="image/png",
                storage_locator="minio://image/ref.png",
            )
        )
        session.commit()
        asset = AssetService(session).create(
            {"kind": "character", "name": "Actor", "media_id": 100}, project_id=project_id
        )
        shot = new_shot(
            session, project, episode, script="Actor enters the room.", asset_ids=[asset.id]
        ).model_dump(mode="json")
        payload = {
            "config_id": str(model.id),
            "input": {"prompt": "Keep the character consistent", "reference_media_ids": ["100"]},
            "parameters": {"aspect": "16:9", "resolution": "2K", "count": 1},
            "source": {
                "scene": "shot_image",
                **{key: shot[key] for key in ("project_id", "workspace_id", "episode_id")},
                "shot_id": shot["id"],
                "layout": "single",
                "context_mode": "saved",
                "row_version": shot["row_version"],
                "context_hash": shot["context_hash"],
            },
        }
        service = AIGenerationService(
            session, SimpleNamespace(**vars(settings), encryption_key=SecretStr(key))
        )
        task, created = service.create(
            "image", saved_image_request(service, payload), "generate-shot"
        )
        assert created and task["status"] == "queued"
        record = session.scalar(select(AIGenerationRecord))
        assert record.adapter == "openai_images.v1"
        assert list(map(str, record.request_data["input"]["reference_media_ids"])) == ["100"]
        assert record.request_data["resolved_parameters"] == {"n": 1, "size": "2560x1440"}
        session.commit()
        detail = service.detail(task["generation_id"])
        assert detail["parameters"] == {"aspect": "16:9", "resolution": "2K", "count": 1}
        assert detail["resolved_parameters"] == {"n": 1, "size": "2560x1440"}
        assert detail["source"]["shot_id"] == shot["id"]
        assert detail["source"]["layout"] == "single"
        replay, created = service.create(
            "image", saved_image_request(service, payload), "generate-shot"
        )
        assert not created and replay["generation_id"] == task["generation_id"]


def test_missing_default_configuration_has_distinct_error():
    from short_drama.core.exceptions import BusinessError
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        model = config(session)
        model.is_default = 0
        session.commit()
        model_id = str(model.id)
        service = AIGenerationService(session, settings)
        with pytest.raises(BusinessError) as error:
            service.create("image", {"input": {"prompt": "rain"}}, "missing-default")
        assert error.value.code == "generation_default_config_missing"
        result, created = service.create(
            "image", {"config_id": model_id, "input": {"prompt": "rain"}}, "explicit"
        )
        assert created and result["status"] == "queued"


def test_generation_domain_matches_fixed_storage_contract():
    from short_drama import domain

    assert hasattr(domain, "AsyncTask"), "Generation task mapping is missing"
    assert len(domain.AsyncTask.__table__.columns) == 22
    assert len(domain.AIGenerationRecord.__table__.columns) == 17
    assert len(domain.MediaAsset.__table__.columns) == 9
    assert "capability_cache" in domain.AIModelConfig.__table__.columns


def test_generation_input_rejects_unknown_scene_and_excess_outputs():
    from pydantic import ValidationError

    from short_drama.schemas.generations.admission.generation import (
        ImageGenerationCreate,
        TextGenerationCreate,
    )

    with pytest.raises(ValidationError):
        ImageGenerationCreate.model_validate(
            {"input": {"prompt": "hello"}, "parameters": {"count": 5}}
        )
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                "input": {"messages": [{"role": "user", "content": "hi"}]},
                "source": {"scene": "shot_image", "shot_id": "1", "layout": "single"},
            }
        )


def test_idempotency_freezes_config_and_conflicts_on_changed_input():
    from sqlalchemy import select

    from short_drama.core.exceptions import BusinessError, Conflict
    from short_drama.domain import AIGenerationRecord
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        model = config(session)
        service = AIGenerationService(session, settings)
        payload = {"input": {"prompt": "rain"}}
        with pytest.raises(BusinessError):
            service.create("image", saved_image_request(service, payload), "")
        first, created = service.create("image", saved_image_request(service, payload), "original")
        assert created is True
        model.enabled = 0
        model.is_default = 0
        session.commit()
        replay, created = service.create("image", saved_image_request(service, payload), "original")
        assert replay["generation_id"] == first["generation_id"]
        assert created is False
        with pytest.raises(Conflict):
            service.create("image", {"input": {"prompt": "sun"}}, "original")
        record = session.scalar(select(AIGenerationRecord))
        assert record.credential_cipher == "encrypted-secret"
        assert record.status == "prepared" and record.call_no == 1
        assert record.config_snapshot["archive_budget_seconds"] == 86400


def test_cancel_prepared_invalidates_message_but_running_only_records_intent():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        first, _ = service.create("image", {"input": {"prompt": "rain"}}, "cancel")
        assert service.cancel(first["generation_id"])["status"] == "cancelled"
        second, _ = service.create("image", {"input": {"prompt": "rain"}}, "running")
        task = session.get(AsyncTask, int(second["generation_id"]))
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        task.status = "running"
        record.status = "sent"
        session.commit()
        assert service.cancel(second["generation_id"])["status"] == "running"
        assert task.cancel_requested == 1


def test_resume_never_resubmits_unknown_acceptance_and_advances_once():
    from sqlalchemy import select

    from short_drama.core.exceptions import Conflict
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        summary, _ = service.create("image", {"input": {"prompt": "rain"}}, "resume")
        task_id = int(summary["generation_id"])
        task = session.get(AsyncTask, int(summary["generation_id"]))
        record = session.scalar(select(AIGenerationRecord))
        task.status = "failed"
        task.finished_at = task.updated_at
        task.message_status = "idle"
        task.error = {"code": "message_delivery_unknown"}
        record.status = "sent"
        session.commit()
        with pytest.raises(Conflict):
            service.resume(task_id)
        record.status = "prepared"
        session.commit()
        assert service.resume(task_id)["status"] == "queued"
        assert task.message_version == 2 and task.publish_count == 0
        service.resume(task_id)
        assert task.message_version == 2


def test_retry_creates_new_history_and_unknown_cannot_retry():
    from short_drama.core.exceptions import Conflict
    from short_drama.domain import AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        first, _ = service.create("image", {"input": {"prompt": "rain"}}, "old")
        service.cancel(first["generation_id"])
        retry, created = service.retry(first["generation_id"], {}, "new")
        assert created and retry["generation_id"] != first["generation_id"]
        assert retry["retry_of_id"] == first["generation_id"]
        assert service.retry(first["generation_id"], {}, "new")[1] is False
        task = session.get(AsyncTask, int(retry["generation_id"]))
        task.status = "failed"
        task.finished_at = task.updated_at
        task.error = {"code": "upstream_unavailable"}
        from sqlalchemy import select

        from short_drama.domain import AIGenerationRecord

        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == task.id)
        )
        record.status = "unknown"
        session.commit()
        assert service.detail(task.id)["can_retry"] is False
        with pytest.raises(Conflict):
            service.retry(retry["generation_id"], {}, "unsafe")


def test_safe_history_keeps_text_and_usage_but_never_raw_response_or_credentials():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session, "text")
        service = AIGenerationService(session, settings)
        created, _ = service.create(
            "text", {"input": {"messages": [{"role": "user", "content": "hi"}]}}, "text"
        )
        record = session.scalar(select(AIGenerationRecord))
        record.text_content = "A scene"
        record.response_data = {
            "usage": None,
            "raw": "secret-value",
            "download_credential": "secret-value",
        }
        record.error = {"code": "provider_auth", "message": "secret-value"}
        session.commit()
        assert service.detail(created["generation_id"])["result"]["text"]["content"] == "A scene"
        history = service.records(created["generation_id"])
        assert "secret-value" not in str(history)
        assert "encrypted-secret" not in str(history)
        assert history["items"][0]["usage"] == {}


def test_archive_resume_preserves_cancel_intent_and_never_resubmits_generation():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        created, _ = service.create("image", {"input": {"prompt": "rain"}}, "archive")
        identifier = int(created["generation_id"])
        task = session.get(AsyncTask, identifier)
        record = session.scalar(select(AIGenerationRecord))
        record.status = "succeeded"
        record.response_data = {
            "media_manifest": [{"asset_id": "123", "source_cipher": "encrypted-download-source"}]
        }
        task.status, task.finished_at = "failed", utcnow()
        task.cancel_requested = 1
        session.commit()
        assert service.resume(identifier)["next_action"] == "save"
        assert task.cancel_requested == 1
        assert task.message_version == 2


def test_unknown_video_protocol_rejected_before_task_creation():
    from sqlalchemy import func, select

    from short_drama.core.exceptions import BusinessError
    from short_drama.domain import AsyncTask
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        model = config(session, "video")
        model.base_url = "https://private.example/v1"
        session.commit()
        with pytest.raises(BusinessError, match="not supported"):
            AIGenerationService(session, settings).create(
                "video", {"input": {"prompt": "rain"}}, "video"
            )
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0


def test_history_recovery_uses_latest_call_evidence():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        result, _ = service.create("image", {"input": {"prompt": "rain"}}, "two-calls")
        task = session.get(AsyncTask, int(result["generation_id"]))
        record = session.scalar(select(AIGenerationRecord))
        now = utcnow()
        record.status = "failed"
        task.status, task.finished_at = "failed", now
        session.add(
            AIGenerationRecord(
                id=77,
                task_id=task.id,
                call_no=2,
                config_id=record.config_id,
                config_snapshot=record.config_snapshot,
                request_data=record.request_data,
                status="succeeded",
                response_data={
                    "media_manifest": [
                        {"asset_id": "1", "source_cipher": "encrypted-download-source"}
                    ]
                },
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        assert service.list()["items"][0]["can_resume"] is True


def test_irrecoverable_inline_result_is_not_offered_as_resumable():
    from sqlalchemy import select

    from short_drama.core.exceptions import Conflict
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        service = AIGenerationService(session, settings)
        created, _ = service.create("image", {"input": {"prompt": "rain"}}, "lost-inline")
        identifier = int(created["generation_id"])
        task = session.get(AsyncTask, identifier)
        record = session.scalar(select(AIGenerationRecord))
        record.status = "succeeded"
        record.response_data = {
            "media_manifest": [{"asset_id": "1", "save_error": {"code": "result_unavailable"}}]
        }
        task.status, task.finished_at = "failed", utcnow()
        session.commit()
        assert service.detail(identifier)["can_resume"] is False
        with pytest.raises(Conflict):
            service.resume(identifier)
