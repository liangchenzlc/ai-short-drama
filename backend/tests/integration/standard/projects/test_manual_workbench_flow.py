"""One authenticated no-AI workbench lifecycle with real MySQL, MinIO and playable media."""

import hashlib
import json
import os
from contextlib import closing
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from short_drama.domain.base import Base
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from tests.api.standard.writing.test_workspace_documents_api import settings_body
from tests.integration.conftest import isolated_mysql_database
from tests.support.workbench_live import (
    authenticated_client,
    decode_video,
    live_storage,
    media_samples,
    read_http,
    request,
    write_evidence,
)
from tests.unit.standard.assets.test_image_groups import pixels
from tests.unit.standard.assets.test_manual_images import selection

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RUN_MINIO_INTEGRATION") != "1", reason="RUN_MINIO_INTEGRATION=1 is required"
    ),
]


def assert_no_ai(engine):
    # Deliberately system-wide in this disposable DB; never weaken AppSession ownership filters.
    with engine.connect() as connection:
        counts = {
            name: connection.scalar(select(func.count()).select_from(Base.metadata.tables[name]))
            for name in ("ai_model_configs", "ai_generation_records", "async_tasks")
        }
    assert counts == {name: 0 for name in counts}
    return counts


def create_manual_content(client, project):
    root = f"/api/v1/projects/{project['id']}/workspaces/{project['active_workspace_id']}"
    assert request(client, "GET", root + "/episodes")["total"] == 0
    settings = request(client, "GET", root + "/settings")
    settings = request(
        client,
        "PUT",
        root + "/settings",
        json=settings_body(
            settings,
            origin="novel",
            source_text="载入原文：林晚在车站找到信。",
            format="series",
            planned_episode_count=24,
            target_episode_duration_seconds=95,
            genre="悬疑",
        ),
    )
    assert request(client, "GET", root + "/episodes")["total"] == 0
    story = request(client, "GET", root + "/story")
    request(
        client,
        "PATCH",
        root + "/story",
        json={
            "row_version": story["row_version"],
            "synopsis": "林晚寻找失踪的父亲。",
            "world_background": "雨夜车站",
            "global_outline": "找到信，踏上旅途。",
        },
    )
    episodes, token = [], "1"
    for title in ("旧信", "归途"):
        created = request(
            client,
            "POST",
            root + "/episodes",
            status=201,
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "episodes_version": token,
                "title": title,
                "outline": f"林晚：{title}",
                "script": "林晚的初稿",
            },
        )
        episodes.append(created["episode"])
        token = created["episodes_version"]
    episodes[0] = request(
        client,
        "PATCH",
        root + f"/episodes/{episodes[0]['id']}",
        json={
            "row_version": episodes[0]["row_version"],
            "script": "手工正文",
            "change_source": "import",
        },
    )
    revisions = request(client, "GET", root + f"/episodes/{episodes[0]['id']}/script-revisions")[
        "items"
    ]
    assert len(revisions) == 1
    request(
        client,
        "PUT",
        root + "/settings",
        json=settings_body(settings, format="single", planned_episode_count=1),
    )
    assert request(client, "GET", root + "/episodes")["total"] == 2
    subject = request(
        client,
        "POST",
        root + "/subjects",
        status=201,
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "kind": "character",
            "name": "林晚",
            "summary": "调查员",
            "profile": {"gender": "女"},
        },
    )
    assets = []
    for name, kind, bound in (
        ("林晚近景", "character", True),
        ("林晚远景", "character", True),
        ("旧车站", "scene", False),
    ):
        assets.append(
            request(
                client,
                "POST",
                root + "/assets",
                status=201,
                headers={"Idempotency-Key": uuid4().hex},
                json={"kind": kind, "name": name, "subject_id": subject["id"] if bound else None},
            )
        )
    usage = request(client, "GET", root + f"/subjects/{subject['id']}/usage")
    assert usage["bound_asset_count"] == 2
    assert assets[2]["subject_id"] is None
    shots = []
    for index, episode in enumerate(episodes):
        shot = request(
            client,
            "POST",
            root + f"/episodes/{episode['id']}/shots",
            status=201,
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "shots_version": episode["shots_version"],
                "title": "雨夜车站",
                "script": "林晚读信",
                "duration_ms": 8000,
            },
        )["shot"]
        shot = request(
            client,
            "PUT",
            root + f"/episodes/{episode['id']}/shots/{shot['id']}/assets",
            json={
                "row_version": shot["row_version"],
                "asset_ids": [assets[index]["id"], assets[2]["id"]],
            },
        )
        shots.append(shot)
    for purpose, identifier in (
        ("asset_image", assets[0]["id"]),
        ("storyboard_image", shots[0]["id"]),
        ("storyboard_video", shots[0]["id"]),
    ):
        path = root + f"/creation-drafts/{purpose}/{identifier}"
        assert request(client, "GET", path) is None
        request(client, "PUT", path, json={"input_text": f"私人输入：{purpose}"})
    before = [request(client, "GET", root + f"/episodes/{episode['id']}") for episode in episodes]
    request(
        client,
        "PATCH",
        root + f"/subjects/{subject['id']}",
        json={"row_version": subject["row_version"], "name": "林晚新名"},
    )
    assert [
        request(client, "GET", root + f"/episodes/{episode['id']}") for episode in episodes
    ] == before
    assert (
        request(client, "GET", root + f"/episodes/{episodes[0]['id']}/script-revisions")["items"]
        == revisions
    )
    return root, episodes, assets, shots


def exercise_image_history(client, target):
    payloads = [pixels((32, 24)), pixels((40, 28))]
    group = request(
        client,
        "POST",
        target + "/images",
        status=201,
        files=[
            ("files", (f"{index}.png", data, "image/png")) for index, data in enumerate(payloads)
        ],
    )
    assert group["task_id"] is None and not group["is_current"]
    assert all(
        isinstance(group[name], str)
        for name in ("id", "target_id", "target_version", "primary_version")
    )
    group = request(client, "PUT", target + "/current-image", json=selection(group, 1))
    assert group["is_current"] and group["primary_index"] == 2
    group = request(client, "PUT", target + "/current-image", json=selection(group))
    assert group["primary_index"] == 1
    request(
        client,
        "DELETE",
        target + "/current-image",
        status=204,
        params={"row_version": group["target_version"]},
    )
    history = request(client, "GET", target + "/images")
    assert history["total"] == 1 and not history["items"][0]["is_current"]
    group = request(
        client, "PUT", target + "/current-image", json=selection(history["items"][0], 1)
    )
    media_id = group["items"][1]["media_id"]
    response = client.get(f"/api/v1/image-groups/media/{media_id}/content")
    assert response.status_code == 200 and response.content == payloads[1]
    return group


def exercise_video_history(client, target, settings, tmp_path):
    samples, results = media_samples(settings, tmp_path), []
    for index, (data, metadata) in enumerate(samples):
        video = request(
            client,
            "POST",
            target + "/videos",
            status=201,
            files={"file": (f"manual-{index}.mp4", data, "video/mp4")},
        )
        assert (
            video["record_id"] is None and video["media"]["duration_ms"] == metadata["duration_ms"]
        )
        assert (video["media"]["width"], video["media"]["height"]) == (320, 240)
        received = read_http(video["url"])
        assert received == data
        path = tmp_path / f"http-{index}.mp4"
        path.write_bytes(received)
        assert decode_video(settings, path) == metadata
        results.append(video)
    for video in results:
        shot = request(client, "GET", target)
        request(
            client,
            "PUT",
            target + "/current-video",
            json={"row_version": shot["row_version"], "video_id": video["id"]},
        )
        assert request(client, "GET", target)["duration_ms"] == 8000
    shot = request(client, "GET", target)
    request(
        client,
        "DELETE",
        target + "/current-video",
        status=204,
        params={"row_version": shot["row_version"]},
    )
    assert request(client, "GET", target)["video"] is None
    history = request(client, "GET", target + "/videos")
    assert {video["id"] for video in history["items"]} == {video["id"] for video in results}
    shot = request(client, "GET", target)
    request(
        client,
        "PUT",
        target + "/current-video",
        json={"row_version": shot["row_version"], "video_id": results[0]["id"]},
    )
    current = request(client, "GET", target)["video"]
    assert current["id"] == results[0]["id"]
    assert read_http(current["url"]) == samples[0][0]
    return {
        "ids": [video["id"] for video in results],
        "detected_duration_ms": samples[0][1]["duration_ms"],
        "sha256": [hashlib.sha256(data).hexdigest() for data, _metadata in samples],
    }


def content_snapshot(client, root, episodes, assets, shots):
    paths = ["/settings", "/story", "/episodes", "/subjects", "/assets"]
    for episode, shot in zip(episodes, shots, strict=True):
        base = f"/episodes/{episode['id']}"
        paths += [
            base,
            base + "/script-revisions",
            base + "/shots",
            base + f"/shots/{shot['id']}",
            base + f"/shots/{shot['id']}/images",
            base + f"/shots/{shot['id']}/videos",
        ]
    paths += [f"/assets/{assets[0]['id']}/images"]
    paths += [
        f"/creation-drafts/{purpose}/{identifier}"
        for purpose, identifier in (
            ("asset_image", assets[0]["id"]),
            ("storyboard_image", shots[0]["id"]),
            ("storyboard_video", shots[0]["id"]),
        )
    ]

    def without_urls(value):
        if isinstance(value, dict):
            return {
                key: without_urls(item)
                for key, item in value.items()
                if key not in {"url", "is_current"}
            }
        if isinstance(value, list):
            return [without_urls(item) for item in value]
        return value

    return {path: without_urls(request(client, "GET", root + path)) for path in paths}


def switch_workspace(client, project, *, archive):
    project_path = f"/api/v1/projects/{project['id']}"
    current = request(client, "GET", project_path)
    settings = request(
        client, "GET", project_path + f"/workspaces/{current['active_workspace_id']}/settings"
    )
    return request(
        client,
        "POST",
        project_path + "/workspaces",
        status=201,
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "project_row_version": current["row_version"],
            "active_workspace_id": current["active_workspace_id"],
            "settings_row_version": settings["row_version"],
            "archive_current": archive,
        },
    )


def exercise_lifecycle(client, project, root, episodes, assets, shots):
    project_path, original = f"/api/v1/projects/{project['id']}", project["active_workspace_id"]
    before = content_snapshot(client, root, episodes, assets, shots)
    old_bytes = read_http(
        request(client, "GET", root + f"/episodes/{episodes[0]['id']}/shots/{shots[0]['id']}")[
            "video"
        ]["url"]
    )
    switched = switch_workspace(client, project, archive=True)
    assert [
        item["id"] for item in request(client, "GET", project_path + "/workspaces")["items"]
    ] == [original]
    assert content_snapshot(client, root, episodes, assets, shots) == before
    stale = client.patch(
        root + "/story",
        json={"row_version": before["/story"]["row_version"], "synopsis": "禁止写归档"},
    )
    assert stale.status_code == 409
    restored = request(
        client,
        "POST",
        project_path + f"/workspaces/{original}/restore",
        json={
            "project_row_version": switched["project"]["row_version"],
            "active_workspace_id": switched["workspace"]["id"],
        },
    )
    assert restored["project"]["active_workspace_id"] == original
    assert content_snapshot(client, root, episodes, assets, shots) == before
    assert (
        read_http(
            request(client, "GET", root + f"/episodes/{episodes[0]['id']}/shots/{shots[0]['id']}")[
                "video"
            ]["url"]
        )
        == old_bytes
    )
    newer = switch_workspace(client, project, archive=True)
    discarded = newer["workspace"]["id"]
    discard_root = project_path + f"/workspaces/{discarded}"
    discarded_episode = request(
        client,
        "POST",
        discard_root + "/episodes",
        status=201,
        headers={"Idempotency-Key": uuid4().hex},
        json={"episodes_version": "1", "title": "将丢弃"},
    )["episode"]
    final = switch_workspace(client, project, archive=False)
    assert client.get(discard_root + f"/episodes/{discarded_episode['id']}").status_code == 404
    assert discarded not in {
        item["id"] for item in request(client, "GET", project_path + "/workspaces")["items"]
    }
    restored = request(
        client,
        "POST",
        project_path + f"/workspaces/{original}/restore",
        json={
            "project_row_version": final["project"]["row_version"],
            "active_workspace_id": final["workspace"]["id"],
        },
    )
    assert restored["project"]["active_workspace_id"] == original
    assert content_snapshot(client, root, episodes, assets, shots) == before
    return restored["project"]


def run_manual_flow(client, project, settings, tmp_path):
    root, episodes, assets, shots = create_manual_content(client, project)
    image_target = root + f"/assets/{assets[0]['id']}"
    for invalid, status in ((b"corrupt PNG", 422), (b"x" * (20 * 1024**2 + 1), 413)):
        request(
            client,
            "POST",
            image_target + "/images",
            status=status,
            files=[
                ("files", ("valid.png", pixels(), "image/png")),
                ("files", ("invalid.png", invalid, "image/png")),
            ],
        )
        assert request(client, "GET", image_target + "/images")["total"] == 0
    asset_group = exercise_image_history(client, root + f"/assets/{assets[0]['id']}")
    target = root + f"/episodes/{episodes[0]['id']}/shots/{shots[0]['id']}"
    shot_group = exercise_image_history(client, target)
    videos = exercise_video_history(client, target, settings, tmp_path)
    restored = exercise_lifecycle(client, project, root, episodes, assets, shots)
    assert request(client, "GET", root + f"/episodes/{episodes[0]['id']}")["script"] == "手工正文"
    assert request(client, "GET", target)["video"]["duration_ms"] == videos["detected_duration_ms"]
    assert request(client, "GET", f"/api/v1/projects/{project['id']}")["cover_url"]
    return {
        "project_id": project["id"],
        "original_workspace_id": project["active_workspace_id"],
        "restored_workspace_id": restored["active_workspace_id"],
        "episode_ids": [episode["id"] for episode in episodes],
        "asset_group_id": asset_group["id"],
        "shot_group_id": shot_group["id"],
        "videos": videos,
    }


def test_no_ai_authenticated_manual_workbench_round_trip(migration_mysql_engine, tmp_path):
    engine = migration_mysql_engine
    assert_no_ai(engine)
    with (
        live_storage() as (settings, storage, evidence),
        authenticated_client(engine, settings, storage) as (client, _factory),
    ):
        project = request(
            client, "POST", "/api/v1/projects", status=201, json={"name": "Task21真实手工链"}
        )
        result = run_manual_flow(client, project, settings, tmp_path)
        assert len(storage.receipts) == 6
        result["ai_counts"] = assert_no_ai(engine)
        evidence["manual_flow"] = result
        write_evidence("manual-flow", result)


@pytest.mark.parametrize("kind", ["image", "video"])
@pytest.mark.parametrize("failure", ["registration", "workspace-switch"])
def test_actual_version_compensation_preserves_previous_bytes(
    migration_mysql_engine, tmp_path, failure, kind
):
    engine = migration_mysql_engine
    with (
        live_storage(versioned=True) as (settings, storage, evidence),
        authenticated_client(engine, settings, storage) as (client, factory),
    ):
        project = request(
            client, "POST", "/api/v1/projects", status=201, json={"name": "Task21真实补偿"}
        )
        root = f"/api/v1/projects/{project['id']}/workspaces/{project['active_workspace_id']}"
        episode = request(
            client,
            "POST",
            root + "/episodes",
            status=201,
            headers={"Idempotency-Key": uuid4().hex},
            json={"episodes_version": "1"},
        )["episode"]
        shot = request(
            client,
            "POST",
            root + f"/episodes/{episode['id']}/shots",
            status=201,
            headers={"Idempotency-Key": uuid4().hex},
            json={"shots_version": "1"},
        )["shot"]
        target = root + f"/episodes/{episode['id']}/shots/{shot['id']}"
        samples = (
            media_samples(settings, tmp_path)
            if kind == "video"
            else [(pixels((32, 24)), None), (pixels((40, 28)), None)]
        )
        mime, suffix = ("video/mp4", "mp4") if kind == "video" else ("image/png", "png")
        bucket = settings.minio_video_bucket if kind == "video" else settings.minio_image_bucket
        storage.fixed_key = storage.prefix + f"same-key.{suffix}"
        old = storage.put(
            bucket,
            "ignored",
            BytesIO(samples[0][0]),
            len(samples[0][0]),
            mime,
        )
        assert old.version_id and old.version_id != "null"
        if failure == "registration":
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "CREATE TRIGGER task21_reject_media BEFORE INSERT ON media_files "
                    "FOR EACH ROW SIGNAL SQLSTATE '45000' "
                    "SET MESSAGE_TEXT='task21_registration_failure'"
                )
        else:

            def actual_switch():
                with factory() as session:
                    WorkspaceService(session).create_workspace(
                        int(project["id"]),
                        {
                            "project_row_version": project["row_version"],
                            "active_workspace_id": project["active_workspace_id"],
                            "settings_row_version": request(client, "GET", root + "/settings")[
                                "row_version"
                            ],
                            "archive_current": True,
                        },
                        idempotency_key=uuid4().hex,
                    )

            storage.after_put = actual_switch
        try:
            response = client.post(
                target + ("/videos" if kind == "video" else "/images"),
                files={
                    "file" if kind == "video" else "files": (
                        f"failed.{suffix}",
                        samples[1][0],
                        mime,
                    )
                },
            )
            assert response.status_code == (503 if failure == "registration" else 409), (
                response.text
            )
            assert response.json()["error"]["code"] == (
                "database_unavailable" if failure == "registration" else "workspace_archived"
            )
        finally:
            if failure == "registration":
                with engine.begin() as connection:
                    connection.exec_driver_sql("DROP TRIGGER task21_reject_media")
        failed = storage.receipts[-1]
        assert failed.version_id and failed.version_id != old.version_id
        assert storage.deleted == [(failed.bucket, failed.object_name, failed.version_id)]
        assert storage.stat(old.bucket, old.object_name).version_id == old.version_id
        assert read_http(storage.presigned_get(old.bucket, old.object_name, 60)) == samples[0][0]
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM shot_videos")) == 0
            assert connection.scalar(text("SELECT COUNT(*) FROM media_files")) == 0
            assert connection.scalar(text("SELECT COUNT(*) FROM image_groups")) == 0
        evidence["compensation"] = {
            "kind": kind,
            "failure": failure,
            "status": response.status_code,
            "old_version": old.version_id,
            "failed_version": failed.version_id,
            "old_sha256": hashlib.sha256(samples[0][0]).hexdigest(),
            "failed_sha256": hashlib.sha256(samples[1][0]).hexdigest(),
        }
        assert_no_ai(engine)


def test_legacy_real_files_backup_restore_migration_and_new_manual_flow(tmp_path):
    from scripts.workbench_migration import fingerprint, read_snapshot
    from short_drama.service.media.files.storage import StorageService
    from tests.integration.standard.projects.test_workbench_migration import (
        SCHEMA,
        cli,
        mysql_dump,
        restore_dump,
        seed_legacy,
        target_contract_snapshot,
    )

    with (
        live_storage() as (settings, storage, evidence),
        closing(isolated_mysql_database(schema_path=SCHEMA)) as databases,
    ):
        engine = next(databases)
        objects = []
        for identifier in (401, 402, 403):
            data = pixels((identifier - 380, 24))
            receipt = storage.put(
                settings.minio_image_bucket,
                f"legacy-{identifier}.png",
                BytesIO(data),
                len(data),
                "image/png",
            )
            objects.append((identifier, receipt.storage_locator, data))
        with engine.begin() as connection:
            seed_legacy(connection)
            for identifier, locator, _data in objects:
                connection.execute(
                    text("UPDATE media_files SET storage_locator=:locator WHERE id=:id"),
                    {"locator": locator, "id": identifier},
                )
        primitive = StorageService(storage, settings)
        for _identifier, locator, data in objects:
            assert read_http(primitive.download_url(locator)) == data
        manifest, backup = tmp_path / "real-preview.json", tmp_path / "real-backup.sql"
        preview = cli(engine, "--preview", "--output", manifest)
        assert preview.returncode == 0, preview.stdout
        with engine.connect() as connection:
            expected_rows = fingerprint(read_snapshot(connection).rows)
            expected_schema = target_contract_snapshot(connection)
        container = mysql_dump(engine, backup)
        with closing(isolated_mysql_database(schema_path=SCHEMA)) as restores:
            restored = next(restores)
            restore_dump(restored, backup, container)
            with restored.connect() as connection:
                assert fingerprint(read_snapshot(connection).rows) == expected_rows
                assert target_contract_snapshot(connection) == expected_schema
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM information_schema.processlist "
                        "WHERE DB=:db AND ID<>CONNECTION_ID() AND COMMAND<>'Sleep'"
                    ),
                    {"db": engine.url.database},
                )
                == 0
            )
        args = ("--expected-database", engine.url.database, "--manifest", manifest)
        before = cli(engine, "--verify", *args)
        assert before.returncode == 0, before.stdout
        applied = cli(engine, "--apply", *args, "--backup-file", backup)
        assert applied.returncode == 0, applied.stdout
        after = cli(engine, "--verify", *args)
        assert after.returncode == 0, after.stdout
        before_report, after_report = json.loads(before.stdout), json.loads(after.stdout)
        assert after_report["preserved_fingerprints"] == before_report["preserved_fingerprints"]
        assert after_report["active_workspace_invariant_violations"] == 0
        assert after_report["legacy_retryable_sources"] == 0
        for _identifier, locator, data in objects:
            assert read_http(primitive.download_url(locator)) == data
        with authenticated_client(engine, settings, storage) as (client, _factory):
            project = request(client, "GET", "/api/v1/projects/100")
            flow = run_manual_flow(client, project, settings, tmp_path)
        for _identifier, locator, data in objects:
            assert read_http(primitive.download_url(locator)) == data
        evidence["migration"] = {
            "source_database": engine.url.database,
            "backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
            "restored_rows_and_schema_equal": True,
            "no_legacy_writer": True,
            "preserved_fingerprints": after_report["preserved_fingerprints"],
            "historical_file_hashes": {
                str(identifier): hashlib.sha256(data).hexdigest()
                for identifier, _locator, data in objects
            },
            "new_manual_flow": flow,
        }
