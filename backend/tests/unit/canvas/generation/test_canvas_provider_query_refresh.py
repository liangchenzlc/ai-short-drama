"""Expired canvas outputs are refreshed from the original provider task."""

from contextlib import contextmanager, nullcontext
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from short_drama.ai import GenerationError, GenerationResult
from short_drama.core.exceptions import NotFound, StorageUnavailable, WorkflowError
from short_drama.service.canvas.generation.providers.provider_query import (
    CanvasProviderQueryService,
    QueryClaim,
    QueryRecord,
    QueryTask,
)
from short_drama.service.canvas.generation.video.video_policy import CanvasVideoDownloadError


def claim(manifest):
    return QueryClaim(
        QueryTask(10, "video", 20, 30, 30),
        QueryRecord(
            40,
            "ark_video.v1",
            "original-provider-task",
            {"credential_identity": sha256(b"").hexdigest()},
            {},
            None,
        ),
        1,
        "lease",
        deepcopy(manifest),
    )


def observation_service(manifest):
    record = SimpleNamespace(
        response_data={"media_manifest": deepcopy(manifest), "expected_count": 2},
        request_data={"parameters": {"count": 2}},
        status="succeeded",
        error=None,
        finished_at=None,
        updated_at=None,
    )

    class Factory:
        @contextmanager
        def begin(self):
            yield SimpleNamespace(get=lambda _model, _id: record)

    def prepare(_task, _record, outputs, *, asset_ids=None):
        asset_ids = asset_ids or {}
        return [
            {
                "output_index": output.get("output_index", index),
                "asset_id": asset_ids.get(output.get("output_index", index), "new-id"),
                "media_type": "video",
                "source_cipher": output.get("source_cipher", "new-encrypted-url"),
            }
            for index, output in enumerate(outputs, 1)
        ]

    service = object.__new__(CanvasProviderQueryService)
    service.factory = Factory()
    service.archive = SimpleNamespace(prepare=prepare)
    service._owned = lambda _session, _claim: None
    return service, record


def test_refresh_merges_by_output_index_and_preserves_saved_and_incomplete_identities():
    original = [
        {"output_index": 1, "asset_id": "saved-id", "saved": True, "locator": "saved-object"},
        {
            "output_index": 2,
            "asset_id": "pending-id",
            "source_cipher": "old-encrypted-url",
            "transfer": {"uploaded_bytes": 8},
            "save_error": {"code": "download_failed"},
        },
    ]
    service, record = observation_service(original)
    result = GenerationResult(
        status="succeeded",
        adapter="ark_video.v1",
        provider_task_id="original-provider-task",
        outputs=[
            {"output_index": 2, "source_cipher": "new-encrypted-url"},
            {"output_index": 1, "source_cipher": "ignored-new-url"},
        ],
    )

    merged = service._observation(claim(original), result)

    assert merged[0] == original[0]
    assert merged[1]["asset_id"] == "pending-id"
    assert merged[1]["source_cipher"] == "new-encrypted-url"
    assert merged[1]["transfer"] == {"uploaded_bytes": 8}
    assert "save_error" not in merged[1]
    assert record.response_data["media_manifest"] == merged
    assert record.response_data["expected_count"] == 2


def test_refresh_rejects_ambiguous_partial_outputs_without_explicit_indices():
    original = [
        {"output_index": 1, "asset_id": "first", "saved": True},
        {"output_index": 2, "asset_id": "second", "source_cipher": "old"},
    ]
    service, record = observation_service(original)
    result = GenerationResult(status="succeeded", adapter="ark_video.v1", outputs=[{"url": "new"}])

    with pytest.raises(GenerationError, match="provider_output_identity_unknown"):
        service._observation(claim(original), result)
    assert record.response_data["media_manifest"] == original


def test_refresh_rejects_unindexed_multiple_outputs_even_when_counts_match():
    original = [
        {"output_index": 1, "asset_id": "first", "saved": True},
        {"output_index": 2, "asset_id": "second", "source_cipher": "old"},
    ]
    service, record = observation_service(original)
    result = GenerationResult(
        status="succeeded", adapter="ark_video.v1", outputs=[{"url": "a"}, {"url": "b"}]
    )

    with pytest.raises(GenerationError, match="provider_output_identity_unknown"):
        service._observation(claim(original), result)
    assert record.response_data["media_manifest"] == original


def test_provider_failure_does_not_invalidate_already_saved_partial_output():
    original = [{"output_index": 1, "asset_id": "saved", "saved": True}]
    service, record = observation_service(original)

    service._observation(claim(original), GenerationResult(status="failed", adapter="ark_video.v1"))

    assert record.status == "succeeded"
    assert record.response_data["media_manifest"] == original
    assert record.response_data["canvas_provider_query"]["status"] == "failed"


def test_inline_staging_only_receives_matching_unsaved_outputs_in_provider_order():
    original = [
        {"output_index": 1, "asset_id": "saved", "saved": True},
        {"output_index": 2, "asset_id": "pending"},
        {"output_index": 3, "asset_id": "ignored", "ignored": True},
    ]
    service, _ = observation_service(original)
    service.archive.stage_inline = Mock()
    result = GenerationResult(
        status="succeeded",
        adapter="ark_video.v1",
        outputs=[
            {"output_index": 3, "base64": "ignored"},
            {"output_index": 2, "base64": "pending"},
            {"output_index": 1, "base64": "saved"},
        ],
    )

    service._stage_observed(claim(original), result, original)

    staged = service.archive.stage_inline.call_args.args
    assert staged[2] == [result.outputs[1]]
    assert staged[3] == [original[1]]


def query_service(monkeypatch, error):
    import short_drama.service.canvas.generation.providers.provider_query as module

    original = [{"output_index": 1, "asset_id": "same-id", "source_cipher": "old"}]
    refreshed = [{"output_index": 1, "asset_id": "same-id", "source_cipher": "new"}]
    provider_result = GenerationResult(
        status="succeeded", adapter="ark_video.v1", outputs=[{"url": "new"}]
    )
    service = object.__new__(CanvasProviderQueryService)
    service._claim = lambda _identifier: claim(original)
    service._heartbeat = lambda _claim: nullcontext()
    service._renew = lambda _claim: True
    service._release = Mock()
    service._query_error = Mock()
    service._observation = Mock(return_value=refreshed)
    service._save = Mock(side_effect=[error, True])
    service.gateway = SimpleNamespace(poll=Mock(return_value=provider_result))
    service.archive = SimpleNamespace(stage_inline=Mock())
    service.settings = SimpleNamespace(encryption_key=None)
    service.session = SimpleNamespace(expire_all=Mock())
    service.generation = SimpleNamespace(detail=lambda _id: {"id": "10"})
    monkeypatch.setattr(
        module, "decode_canvas_credentials", lambda _snapshot, _request, value: value
    )
    return service, original, refreshed


@pytest.mark.parametrize("wrapped", [False, True])
def test_expired_output_requeries_original_task_then_retries_existing_manifest(
    monkeypatch, wrapped
):
    error = GenerationError("download_failed", http_status=403)
    if wrapped:
        error = CanvasVideoDownloadError(error)
    service, original, refreshed = query_service(monkeypatch, error)

    response = service.query(10)

    assert response["recovered"] is True
    assert service.gateway.poll.call_count == 1
    assert service.gateway.poll.call_args.args[1] == "original-provider-task"
    assert service._save.call_args_list[0].args[1] == original
    assert service._save.call_args_list[1].args[1] == refreshed
    service._query_error.assert_not_called()


def test_storage_outage_does_not_unnecessarily_query_provider(monkeypatch):
    service, _, _ = query_service(monkeypatch, StorageUnavailable("offline"))

    with pytest.raises(StorageUnavailable):
        service.query(10)
    service.gateway.poll.assert_not_called()


def test_missing_uncommitted_inline_object_requeries_original_task(monkeypatch):
    service, original, refreshed = query_service(monkeypatch, NotFound("missing object"))
    original[0]["locator"] = "minio://video-test/staging/inline.mp4"
    service._claim = lambda _identifier: claim(original)
    service.archive.storage = SimpleNamespace(stat=Mock(side_effect=NotFound("missing object")))
    service.settings.minio_image_bucket = "image-test"
    service.settings.minio_video_bucket = "video-test"
    service.settings.minio_audio_bucket = "audio-test"

    response = service.query(10)

    assert response["recovered"] is True
    assert service.gateway.poll.call_count == 1
    assert service._save.call_args_list[1].args[1] == refreshed


def test_unrelated_not_found_does_not_trigger_provider_query(monkeypatch):
    service, original, _ = query_service(monkeypatch, NotFound("permission changed"))
    original[0]["locator"] = "minio://video-test/staging/inline.mp4"
    service._claim = lambda _identifier: claim(original)
    service.archive.storage = SimpleNamespace(stat=Mock(return_value=object()))
    service.settings.minio_image_bucket = "image-test"
    service.settings.minio_video_bucket = "video-test"
    service.settings.minio_audio_bucket = "audio-test"

    with pytest.raises(NotFound):
        service.query(10)
    service.gateway.poll.assert_not_called()


def test_refresh_from_missing_inline_to_url_discards_stale_locator():
    original = [{"output_index": 1, "asset_id": "pending", "locator": "old-object"}]
    service, _ = observation_service(original)
    result = GenerationResult(
        status="succeeded",
        adapter="ark_video.v1",
        outputs=[{"output_index": 1, "source_cipher": "fresh-url"}],
    )

    merged = service._observation(claim(original), result)

    assert merged[0]["asset_id"] == "pending"
    assert merged[0]["source_cipher"] == "fresh-url"
    assert "locator" not in merged[0]


def test_a_just_refreshed_but_rejected_url_is_not_queried_twice(monkeypatch):
    error = CanvasVideoDownloadError(GenerationError("download_failed", http_status=403))
    service, _, _ = query_service(monkeypatch, error)
    service._claim = lambda _identifier: claim([])

    with pytest.raises(WorkflowError) as failure:
        service.query(10)
    assert failure.value.code == "canvas_video_recovery_failed"
    assert service.gateway.poll.call_count == 1
