"""Business behavior with versioned in-memory storage; container regressions use real probes."""

import asyncio
import subprocess
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from fastapi import UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.pool import StaticPool

from short_drama.api.dependencies.session import get_session
from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    AIGenerationRecord,
    AIModelConfig,
    AsyncTask,
    MediaAsset,
    MediaFile,
    MediaRecycleBin,
    Project,
    ShotImage,
    ShotScript,
    ShotVideo,
)
from short_drama.main import create_app
from short_drama.service.base import utcnow
from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer, executable
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.storyboard.videos.uploads import ShotVideoUploadService
from short_drama.service.media.library.assets import MediaAssetService
from tests.support.generation_fixtures import config, generation_session
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench
from tests.unit.standard.assets.test_manual_images import VersionedStorage

# Business cases replace the probe; container regressions below restore the real implementation.
VIDEO_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42" + b"video-test"
PROBED = {
    "probe_version": 2,
    "duration_ms": 4321,
    "width": 1920,
    "height": 1080,
    "has_audio": False,
    "fps": "24/1",
}


def video_file(data=VIDEO_BYTES):
    return UploadFile(filename="雨夜.mp4", file=BytesIO(data))


def fake_probe(_renderer, path):
    if path.read_bytes() != VIDEO_BYTES:
        raise RuntimeError("invalid video")
    return dict(PROBED)


@pytest.fixture
def manual(monkeypatch):
    session = generation_session(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    settings = Settings(_env_file=None, auth_enabled=False, agent_enabled=False)
    storage = VersionedStorage()
    project = new_workbench(session)
    episode = new_episode(session, project)
    shot = new_shot(session, project, episode, script="雨夜", duration_ms=7000)
    real_probe = VideoRenderer.probe
    monkeypatch.setattr(VideoRenderer, "probe", fake_probe)
    app = create_app(settings)
    app.state.storage = storage
    app.dependency_overrides[get_session] = lambda: session
    scope = f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}"
    try:
        yield SimpleNamespace(
            session=session,
            settings=settings,
            storage=storage,
            real_probe=real_probe,
            project=project,
            episode=episode,
            shot=shot,
            app=app,
            path=f"{scope}/episodes/{episode.id}/shots/{shot.id}",
        )
    finally:
        session.close()
        session.get_bind().dispose()


def client(manual):
    return httpx.AsyncClient(transport=httpx.ASGITransport(manual.app), base_url="http://test")


def encoded_video(settings, tmp_path, container):
    path = tmp_path / f"video.{container}"
    args = [
        executable(settings.render_ffmpeg_path),
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=16x16:r=5:d=1",
        "-an",
        "-c:v",
        "libvpx-vp9" if container == "webm" else "mpeg4",
    ]
    if container != "webm":
        args += ["-movflags", "empty_moov+frag_keyframe"]
    subprocess.run(args + ["-f", container, str(path)], check=True, capture_output=True, timeout=30)
    return path


def test_real_3gp_disguised_as_mp4_is_rejected_without_storage_or_records(
    manual, monkeypatch, tmp_path
):
    path = encoded_video(manual.settings, tmp_path, "3gp")
    data = path.read_bytes()
    assert data[4:12] == b"ftyp3gp4"
    metadata = manual.real_probe(VideoRenderer(manual.settings), path)
    assert (metadata["duration_ms"], metadata["width"], metadata["height"]) == (1000, 16, 16)
    monkeypatch.setattr(VideoRenderer, "probe", manual.real_probe)

    async def run():
        async with client(manual) as http:
            response = await http.post(
                f"{manual.path}/videos", files={"file": ("disguised.mp4", data, "video/mp4")}
            )
            assert response.status_code == 422, response.text

    asyncio.run(run())
    assert not manual.storage.objects and not manual.storage.deleted
    with manual.session.begin():
        for model in (MediaFile, MediaAsset, ShotVideo):
            assert manual.session.scalar(select(func.count()).select_from(model)) == 0


@pytest.mark.parametrize(
    "container,mime,suffix",
    [
        ("mp4", "video/mp4", ".mp4"),
        ("mov", "video/quicktime", ".mov"),
        ("webm", "video/webm", ".webm"),
    ],
)
def test_real_supported_containers_keep_correct_mime_despite_client_metadata(
    manual, monkeypatch, tmp_path, container, mime, suffix
):
    data = encoded_video(manual.settings, tmp_path, container).read_bytes()
    monkeypatch.setattr(VideoRenderer, "probe", manual.real_probe)

    async def run():
        async with client(manual) as http:
            response = await http.post(
                f"{manual.path}/videos",
                files={"file": ("misleading.3gp", data, "video/3gpp")},
            )
            assert response.status_code == 201, response.text
            media = response.json()["media"]
            assert media["format_code"] == mime
            assert (media["duration_ms"], media["width"], media["height"]) == (1000, 16, 16)

    asyncio.run(run())
    assert len(manual.storage.objects) == 1
    (_bucket, key), (stored_data, stored_mime) = next(iter(manual.storage.objects.items()))
    assert key.endswith(suffix) and stored_mime == mime and stored_data == data


def test_upload_without_image_or_ai_then_select_withdraw_and_reselect_history(manual):
    async def run():
        async with client(manual) as http:

            async def upload():
                response = await http.post(
                    f"{manual.path}/videos",
                    files={"file": ("雨夜.mp4", VIDEO_BYTES, "application/octet-stream")},
                )
                assert response.status_code == 201, response.text
                result = response.json()
                assert not result["is_current"]
                assert result["media"]["duration_ms"] == 4321
                assert result["media"]["width"] == 1920
                assert isinstance(result["id"], str) and isinstance(result["media_id"], str)
                return result

            one, two = await upload(), await upload()
            page = (await http.get(f"{manual.path}/videos")).json()
            assert page["total"] == 2 and all(not item["is_current"] for item in page["items"])
            version = manual.shot.row_version
            for candidate in (one, two):
                response = await http.put(
                    f"{manual.path}/current-video",
                    json={"row_version": str(version), "video_id": candidate["id"]},
                )
                assert response.status_code == 200, response.text
                changed = response.json()
                assert changed["video"]["id"] == candidate["id"]
                assert changed["video"]["duration_ms"] == 4321
                assert changed["duration_ms"] == 7000
                version += 1
                assert changed["row_version"] == str(version)
            response = await http.delete(
                f"{manual.path}/current-video", params={"row_version": str(version)}
            )
            assert response.status_code == 204
            version += 1
            page = (await http.get(f"{manual.path}/videos")).json()
            assert page["total"] == 2 and all(not item["is_current"] for item in page["items"])
            # The oldest result remains selectable after replacement and withdrawal.
            response = await http.put(
                f"{manual.path}/current-video",
                json={"row_version": str(version), "video_id": one["id"]},
            )
            assert response.status_code == 200, response.text
            assert response.json()["video"]["id"] == one["id"]
            with manual.session.begin():
                for model in (
                    AIModelConfig,
                    AsyncTask,
                    AIGenerationRecord,
                    ShotImage,
                    MediaRecycleBin,
                ):
                    assert manual.session.scalar(select(func.count()).select_from(model)) == 0
                assert manual.session.scalar(select(func.count()).select_from(ShotVideo)) == 2
                assert manual.session.scalar(select(func.count()).select_from(MediaFile)) == 2
                assert all(
                    row.record_id is None for row in manual.session.scalars(select(MediaAsset))
                )

    asyncio.run(run())


def generated_result(manual, index):
    """A saved provider output with a real immutable request, no provider call."""
    session, p = manual.session, manual.project
    with session.begin():
        model = session.get(AIModelConfig, 999)
    if model is None:
        model = config(session, "video", 999)
    current = ProjectStoryboardService(session).get(
        p.id, p.active_workspace_id, manual.episode.id, manual.shot.id
    )
    source = {
        "scene": "shot_video",
        "project_id": str(p.id),
        "workspace_id": str(p.active_workspace_id),
        "episode_id": str(manual.episode.id),
        "shot_id": str(current.id),
        "source_id": str(current.id),
        "row_version": str(current.row_version),
        "context_hash": current.video_context_hash,
    }
    snapshot = {
        "row_version": str(current.row_version),
        "context_hash": current.video_context_hash,
        "generation_context_hash": current.video_context_hash,
        "shot_context_hash": current.context_hash,
        "confirmed_video_media_id": str(current.video.media_id) if current.video else None,
        "reference_tracks_primary": False,
        "reference_media_id": None,
        "reference_media_ids": [],
    }
    now = utcnow()
    with session.begin():
        task = AsyncTask(
            id=1000 + index,
            project_id=p.id,
            initiated_by=1,
            service_type="video",
            status="succeeded",
            idempotency_key=f"generated-{index}",
            request_hash="a" * 64,
            created_at=now,
            updated_at=now,
            finished_at=now,
        )
        session.add(task)
        session.flush()
        record = AIGenerationRecord(
            id=2000 + index,
            task_id=task.id,
            call_no=1,
            config_id=model.id,
            config_snapshot={},
            request_data={
                "source": source,
                "source_snapshot": snapshot,
                "parameters": {"duration_ms": 6000, "resolution": "1080p"},
                "input": {"prompt": "雨中回望"},
            },
            status="succeeded",
            response_data={
                "expected_count": 1,
                "media_manifest": [{"saved": True}],
            },
            created_at=now,
            updated_at=now,
        )
        session.add(record)
        session.add(
            MediaFile(
                id=3000 + index,
                project_id=p.id,
                format_code="video/mp4",
                storage_locator=f"minio://{manual.settings.minio_video_bucket}/generated-{index}.mp4",
                original_name="generated",
                duration_ms=4321,
                width=1920,
                height=1080,
                created_by=1,
            )
        )
        session.flush()
        asset = MediaAsset(
            id=4000 + index,
            record_id=record.id,
            output_index=1,
            media_id=3000 + index,
            media_type="video",
            name="generated",
            row_version=1,
        )
        session.add(asset)
    return task, record, asset


def test_generated_apply_reuses_history_and_keeps_three_duration_facts_separate(manual):
    p, episode, shot = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    uploaded = videos.upload(p.id, p.active_workspace_id, episode.id, shot.id, video_file())
    selected = videos.select_current(
        p.id,
        p.active_workspace_id,
        episode.id,
        shot.id,
        {
            "row_version": 1,
            "video_id": uploaded.id,
        },
    )
    _task, record, asset = generated_result(manual, 1)
    service = MediaAssetService(manual.session, manual.settings, None)
    adopted = service.apply(
        asset.id,
        {
            "target": {"type": "shot_video", "id": shot.id},
            "expected_media_id": uploaded.media_id,
            "expected_row_version": selected.row_version,
            "expected_context_hash": selected.video_context_hash,
        },
    )
    assert adopted["media_id"] == str(asset.media_id)
    history = videos.list(p.id, p.active_workspace_id, episode.id, shot.id)
    assert history.total == 2
    generated = next(row for row in history.items if row.record_id == record.id)
    assert generated.is_current and generated.request_duration_ms == 6000
    assert generated.media.duration_ms == 4321
    assert generated.id != uploaded.id
    current = videos.storyboard.get(p.id, p.active_workspace_id, episode.id, shot.id)
    assert current.duration_ms == 7000 and current.video.id == generated.id
    service.apply(
        asset.id,
        {
            "target": {"type": "shot_video", "id": shot.id},
            "expected_media_id": asset.media_id,
            "expected_row_version": current.row_version,
            "expected_context_hash": current.video_context_hash,
        },
    )
    assert videos.list(p.id, p.active_workspace_id, episode.id, shot.id).total == 2


def test_batch_availability_ignores_unselected_uploaded_history(manual):
    from short_drama.service.generations.batches.preflight import PreflightOperations

    p = manual.project
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    videos.upload(p.id, p.active_workspace_id, manual.episode.id, manual.shot.id, video_file())
    with manual.session.begin():
        flow = PreflightOperations(manual.session, manual.settings)
        state, _reason, task_id = flow._availability(
            SimpleNamespace(scene="shot_video", mode="missing"),
            manual.session.get(ShotScript, manual.shot.id),
        )
    assert state == "ready" and task_id is None


def test_scoped_selection_rejects_foreign_result_and_stale_version_and_preserves_tokens(manual):
    p, e, s = manual.project, manual.episode, manual.shot
    uploads = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    one = uploads.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    another = new_shot(manual.session, p, e)
    alien = uploads.upload(p.id, p.active_workspace_id, e.id, another.id, video_file())
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    token = EpisodeService(manual.session).get(p.id, p.active_workspace_id, e.id).shots_version
    with pytest.raises(NotFound):
        uploads.select_current(
            p.id,
            p.active_workspace_id,
            e.id,
            s.id,
            {
                "row_version": 1,
                "video_id": alien.id,
            },
        )
    with pytest.raises(WorkflowError) as stale:
        uploads.select_current(
            p.id,
            p.active_workspace_id,
            e.id,
            s.id,
            {
                "row_version": 2,
                "video_id": one.id,
            },
        )
    assert stale.value.code == "shot_version_conflict"
    selected = uploads.select_current(
        p.id,
        p.active_workspace_id,
        e.id,
        s.id,
        {
            "row_version": 1,
            "video_id": one.id,
        },
    )
    unchanged = uploads.select_current(
        p.id,
        p.active_workspace_id,
        e.id,
        s.id,
        {
            "row_version": selected.row_version,
            "video_id": one.id,
        },
    )
    assert unchanged.row_version == 2
    with pytest.raises(WorkflowError):
        uploads.withdraw_current(p.id, p.active_workspace_id, e.id, s.id, row_version=1)
    uploads.withdraw_current(p.id, p.active_workspace_id, e.id, s.id, row_version=2)
    uploads.withdraw_current(p.id, p.active_workspace_id, e.id, s.id, row_version=3)
    assert uploads.storyboard.get(p.id, p.active_workspace_id, e.id, s.id).row_version == 3
    assert (
        EpisodeService(manual.session).get(p.id, p.active_workspace_id, e.id).shots_version == token
    )
    with manual.session.begin():
        assert manual.session.get(ShotVideo, one.id).updated_by == 1


@pytest.mark.parametrize(
    "data,status",
    [
        pytest.param(b"not-a-video", 422, id="unsupported"),
        pytest.param(VIDEO_BYTES[:-1], 422, id="corrupt-container"),
        pytest.param(b"x" * 1025, 413, id="oversized"),
    ],
)
def test_invalid_or_oversized_upload_registers_nothing(manual, data, status):
    manual.settings.render_max_source_bytes = 1024

    async def run():
        async with client(manual) as http:
            response = await http.post(
                f"{manual.path}/videos", files={"file": ("fake.mp4", data, "video/mp4")}
            )
            assert response.status_code == status, response.text

    asyncio.run(run())
    assert not manual.storage.objects
    with manual.session.begin():
        for model in (MediaFile, MediaAsset, ShotVideo):
            assert manual.session.scalar(select(func.count()).select_from(model)) == 0


def test_wrong_nested_paths_are_404_for_every_video_entry(manual):
    p, e, s = manual.project, manual.episode, manual.shot
    uploads = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    result = uploads.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    other_episode = new_episode(manual.session, p)
    wrong = manual.path.replace(f"/episodes/{e.id}/", f"/episodes/{other_episode.id}/")

    async def run():
        async with client(manual) as http:
            requests = [
                http.get(f"{wrong}/videos"),
                http.post(
                    f"{wrong}/videos", files={"file": ("video.mp4", VIDEO_BYTES, "video/mp4")}
                ),
                http.put(
                    f"{wrong}/current-video", json={"row_version": "1", "video_id": str(result.id)}
                ),
                http.delete(f"{wrong}/current-video", params={"row_version": "1"}),
            ]
            for request in requests:
                response = await request
                assert response.status_code == 404, response.text

    asyncio.run(run())


@pytest.mark.parametrize("actor", [True, False])
def test_internal_registration_rejects_cross_project_file_even_without_actor(manual, actor):
    other = new_workbench(manual.session)
    episode = new_episode(manual.session, other)
    shot = new_shot(manual.session, other, episode)
    p = manual.project
    uploads = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    result = uploads.upload(
        p.id, p.active_workspace_id, manual.episode.id, manual.shot.id, video_file()
    )
    if not actor:
        manual.session.info.pop("actor")
    with pytest.raises(NotFound), manual.session.begin():
        _project, target = uploads.scoped_target(
            other.id, other.active_workspace_id, episode.id, shot.id, writable=True
        )
        uploads.record_result_locked(target, result.media_id)
    with manual.session.begin():
        assert manual.session.scalar(select(func.count()).select_from(ShotVideo)) == 1


def test_registration_failure_rolls_back_and_compensates_exact_object_version(manual, monkeypatch):
    p = manual.project
    uploads = ShotVideoUploadService(manual.session, manual.settings, manual.storage)

    def fail(*_args):
        raise RuntimeError("registration failure")

    monkeypatch.setattr(uploads, "record_result_locked", fail)
    with pytest.raises(RuntimeError, match="registration failure"):
        uploads.upload(p.id, p.active_workspace_id, manual.episode.id, manual.shot.id, video_file())
    assert not manual.storage.objects
    assert len(manual.storage.deleted) == 1 and manual.storage.deleted[0][1] == "test-version"
    with manual.session.begin():
        for model in (MediaFile, MediaAsset, ShotVideo):
            assert manual.session.scalar(select(func.count()).select_from(model)) == 0


def settle(manual, task, record):
    with manual.session.begin():
        manual.session.get(Project, manual.project.id, with_for_update=True)
        return MediaAssetService(
            manual.session, manual.settings, None
        ).confirm_generated_shot_video_locked(task, record)


def test_auto_completion_registers_and_selects_same_history_and_replay_does_not_duplicate(manual):
    task, record, asset = generated_result(manual, 10)
    receipt = settle(manual, task, record)
    assert receipt["status"] == "applied" and receipt["media_id"] == str(asset.media_id)
    assert settle(manual, task, record) == receipt
    p = manual.project
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    history = videos.list(p.id, p.active_workspace_id, manual.episode.id, manual.shot.id)
    assert history.total == 1 and history.items[0].is_current
    # Another completed request is valid history after a later edit, but cannot replace current.
    second, second_record, _second_asset = generated_result(manual, 11)
    current = videos.storyboard.get(p.id, p.active_workspace_id, manual.episode.id, manual.shot.id)
    videos.storyboard.update(
        p.id,
        p.active_workspace_id,
        manual.episode.id,
        manual.shot.id,
        {
            "row_version": current.row_version,
            "script": "后来修改的正文",
        },
    )
    stale = settle(manual, second, second_record)
    assert stale["status"] == "skipped" and stale["code"] == "shot_version_conflict"
    history = videos.list(p.id, p.active_workspace_id, manual.episode.id, manual.shot.id)
    assert history.total == 2 and sum(row.is_current for row in history.items) == 1
    assert next(row for row in history.items if row.is_current).media_id == asset.media_id


@pytest.mark.parametrize("delete_owner", ["shot", "episode"])
def test_deleted_owners_keep_slots_and_history_but_all_normal_entries_are_404(manual, delete_owner):
    from short_drama.service.creation.writing.episodes.episode import EpisodeService

    p, e, s = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    result = videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    selected = videos.select_current(
        p.id, p.active_workspace_id, e.id, s.id, {"row_version": 1, "video_id": result.id}
    )
    episodes = EpisodeService(manual.session)
    if delete_owner == "shot":
        token = episodes.get(p.id, p.active_workspace_id, e.id).shots_version
        videos.storyboard.delete(
            p.id,
            p.active_workspace_id,
            e.id,
            s.id,
            row_version=selected.row_version,
            shots_version=token,
        )
    else:
        page = episodes.list(p.id, p.active_workspace_id)
        episodes.delete(
            p.id,
            p.active_workspace_id,
            e.id,
            row_version=e.row_version,
            episodes_version=page.episodes_version,
        )
    for call in (
        lambda: videos.list(p.id, p.active_workspace_id, e.id, s.id),
        lambda: videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file()),
        lambda: videos.select_current(
            p.id,
            p.active_workspace_id,
            e.id,
            s.id,
            {"row_version": selected.row_version, "video_id": result.id},
        ),
        lambda: videos.withdraw_current(
            p.id, p.active_workspace_id, e.id, s.id, row_version=selected.row_version
        ),
    ):
        with pytest.raises(NotFound):
            call()
    # Audit retention is inspected without the ordinary owner-visibility filter.
    manual.session.info.pop("actor")
    with manual.session.begin():
        assert manual.session.get(ShotVideo, result.id).active_slot == 1
        assert manual.session.get(MediaFile, result.media_id) is not None


def test_manual_media_library_apply_uses_existing_video_history_without_generation(manual):
    p, e, s = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    uploaded = videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    media = MediaAssetService(manual.session, manual.settings, None)
    page = media.list(filters={"project_id": p.id, "media_type": "video"})
    assert page["total"] == 1 and page["items"][0]["record_id"] is None
    media.apply(
        page["items"][0]["id"],
        {
            "target": {"type": "shot_video", "id": s.id},
            "expected_media_id": None,
            "expected_row_version": 1,
            "expected_context_hash": s.video_context_hash,
        },
    )
    chosen = videos.storyboard.get(p.id, p.active_workspace_id, e.id, s.id)
    assert chosen.video.id == uploaded.id and chosen.duration_ms == 7000
    assert videos.list(p.id, p.active_workspace_id, e.id, s.id).total == 1


def test_video_adoption_rejects_obsolete_request_parameter_overrides(manual):
    p, e, s = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    media = MediaAssetService(manual.session, manual.settings, None)
    asset = media.list(filters={"project_id": p.id})["items"][0]
    with pytest.raises(ValidationError):
        media.apply(
            asset["id"],
            {
                "target": {"type": "shot_video", "id": s.id},
                "expected_media_id": None,
                "expected_row_version": 1,
                "expected_context_hash": s.video_context_hash,
                "parameters": {"duration": 9999, "resolution": "fake"},
            },
        )


def test_current_state_uses_selected_result_only_and_native_quality_blocks_adoption(manual):
    from short_drama.service.assistant.operations.standard import AssistantStandardService
    from short_drama.service.creation.storyboard.videos.video_admission import _video_state
    from short_drama.service.generations.admission.context import GenerationContextService

    p, e, s = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    one = videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    two = videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    with manual.session.begin():
        assert _video_state(manual.session, manual.session.get(ShotScript, s.id))["video"] is None
        manual.session.get(MediaFile, two.media_id).video_metadata = {
            "native_quality": {"technical_pass": False}
        }
    with pytest.raises(WorkflowError) as invalid:
        videos.select_current(
            p.id, p.active_workspace_id, e.id, s.id, {"row_version": 1, "video_id": two.id}
        )
    assert invalid.value.code == "native_audio_invalid"
    videos.select_current(
        p.id, p.active_workspace_id, e.id, s.id, {"row_version": 1, "video_id": one.id}
    )
    current = videos.storyboard.get(p.id, p.active_workspace_id, e.id, s.id)
    with manual.session.begin():
        manual.session.get(Project, p.id, with_for_update=True)
        row = manual.session.get(ShotScript, s.id)
        assert _video_state(manual.session, row)["video"] == {
            "id": str(one.id),
            "media_id": str(one.media_id),
        }
        state = AssistantStandardService._snapshot(row, "shot", videos.storyboard)
        assert state["media_state"]["videos"] == [
            {"id": str(one.id), "media_id": str(one.media_id)}
        ]
        prepared = GenerationContextService(manual.session, manual.settings).prepare_shot_video(
            {
                "source": {
                    "shot_id": str(s.id),
                    "row_version": str(current.row_version),
                    "context_hash": current.video_context_hash,
                },
                "parameters": {},
            }
        )
        assert prepared["source_snapshot"]["confirmed_video_media_id"] == str(one.media_id)
        assert prepared["parameters"]["duration_ms"] == 7000


def test_legacy_video_recycle_and_undo_fail_before_mutating_history(manual):
    from short_drama.service.assistant.undo.media_undo import restore_media_locked
    from short_drama.service.media.recycle.recycle import MediaRecycleBinService

    p, e, s = manual.project, manual.episode, manual.shot
    videos = ShotVideoUploadService(manual.session, manual.settings, manual.storage)
    one = videos.upload(p.id, p.active_workspace_id, e.id, s.id, video_file())
    with pytest.raises(WorkflowError) as recycle:
        MediaRecycleBinService(manual.session).create(
            {
                "shot_id": s.id,
                "media_id": one.media_id,
                "duration": 4321,
                "resolution": "1080p",
                "reason": "discarded",
            }
        )
    assert recycle.value.code == "video_history_required"
    service = SimpleNamespace(session=manual.session, _actor=lambda: SimpleNamespace(user_id=1))
    with pytest.raises(WorkflowError) as undo, manual.session.begin():
        restore_media_locked(
            service, manual.session.get(Project, p.id), {"shot": {"media_role": "video"}}, {"shot"}
        )
    assert undo.value.code == "video_undo_deferred"
    assert videos.list(p.id, p.active_workspace_id, e.id, s.id).total == 1
