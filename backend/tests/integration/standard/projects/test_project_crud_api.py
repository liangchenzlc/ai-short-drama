"""项目删除在隔离 MySQL 中校验所有者、版本和保留历史的边界。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import (
    AsyncTask,
    Episode,
    MediaFile,
    Project,
    ProjectCanvas,
    ProjectWorkspace,
)
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from short_drama.service.generations.runtime.access import may_submit
from short_drama.service.projects.management.project import ProjectService
from tests.integration.standard.identity.test_identity_collaboration import account, identity_app
from tests.support.integration.identity import actor

pytestmark = pytest.mark.integration
__all__ = ["identity_app"]


def test_standard_project_creation_replays_only_for_same_account_and_payload(identity_app):
    owner, _ = account(identity_app, "standard_create_owner")
    other, _ = account(identity_app, "standard_create_other")
    root = "/api/v1/projects"
    name = "codex-audit-c03-replay"
    headers = {"Idempotency-Key": "standard-create-replay"}
    payload = {"name": name, "workspace_mode": "standard"}

    committed = owner.post(root, json=payload, headers=headers)
    # The retry uses only the original intent, not the first response or its ID.
    replay = owner.post(root, json={"name": f" {name} "}, headers=headers)
    assert committed.status_code == replay.status_code == 201
    assert replay.json() == committed.json()
    changed = owner.post(root, json={"name": f"{name}-different"}, headers=headers)
    assert changed.status_code == 409, changed.text
    assert changed.json()["error"]["code"] == "idempotency_conflict"

    independent = other.post(root, json=payload, headers=headers)
    assert independent.status_code == 201, independent.text
    assert independent.json()["id"] != replay.json()["id"]
    assert [project["id"] for project in owner.get(root).json()["items"]] == [replay.json()["id"]]
    assert [project["id"] for project in other.get(root).json()["items"]] == [
        independent.json()["id"]
    ]

    original = replay.json()
    archived = owner.delete(
        f"{root}/{original['id']}", params={"row_version": original["row_version"]}
    )
    assert archived.status_code == 204, archived.text
    assert owner.post(root, json=payload, headers=headers).status_code == 404
    assert owner.get(root).json()["total"] == 0


def test_standard_project_creation_rolls_back_receipt_on_initialization_failure(
    identity_app, monkeypatch
):
    owner, _ = account(identity_app, "standard_create_rollback")
    root = "/api/v1/projects"
    payload = {"name": "codex-audit-c03-rollback", "workspace_mode": "standard"}
    headers = {"Idempotency-Key": "standard-create-rollback"}
    initialize = WorkspaceService.initialize_locked

    def fail_after_initialization(self, project, **kwargs):
        initialize(self, project, **kwargs)
        raise WorkflowError("test_initialization_failed", "Test abort before commit", 503)

    with monkeypatch.context() as patch:
        patch.setattr(WorkspaceService, "initialize_locked", fail_after_initialization)
        failed = owner.post(root, json=payload, headers=headers)
    assert failed.status_code == 503, failed.text
    assert owner.get(root).json()["total"] == 0
    retry = owner.post(root, json=payload, headers=headers)
    assert retry.status_code == 201, retry.text
    assert [project["id"] for project in owner.get(root).json()["items"]] == [retry.json()["id"]]


def test_concurrent_standard_project_creation_initializes_workspace_once(
    identity_app, db_session, monkeypatch
):
    owner, _ = account(identity_app, "standard_create_concurrent")
    first_initializing = Event()
    second_arrived = Event()
    initialized = []
    create = ProjectService.create_project
    initialize = WorkspaceService.initialize_locked

    def observe_create(self, payload, **kwargs):
        if first_initializing.is_set():
            second_arrived.set()
        return create(self, payload, **kwargs)

    def observe_initialize(self, project, **kwargs):
        initialized.append(str(project.id))
        if len(initialized) == 1:
            first_initializing.set()
            assert second_arrived.wait(10), "second request did not overlap the first transaction"
        return initialize(self, project, **kwargs)

    monkeypatch.setattr(ProjectService, "create_project", observe_create)
    monkeypatch.setattr(WorkspaceService, "initialize_locked", observe_initialize)
    root = "/api/v1/projects"
    payload = {"name": "codex-audit-c03-concurrent", "workspace_mode": "standard"}
    headers = {"Idempotency-Key": "standard-create-concurrent"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(owner.post, root, json=payload, headers=headers)
        assert first_initializing.wait(10), "first request did not reach workspace initialization"
        second = pool.submit(owner.post, root, json=payload, headers=headers)
        committed, replay = first.result(timeout=15), second.result(timeout=15)

    assert committed.status_code == replay.status_code == 201
    assert committed.json() == replay.json()
    project_id = committed.json()["id"]
    workspace_id = committed.json()["active_workspace_id"]
    assert initialized == [project_id]
    assert [project["id"] for project in owner.get(root).json()["items"]] == [project_id]
    with db_session.get_bind().connect() as connection:
        workspace_ids = list(
            connection.scalars(
                select(ProjectWorkspace.id).where(ProjectWorkspace.project_id == int(project_id))
            )
        )
    assert workspace_ids == [int(workspace_id)]


def test_project_crud_delete_permissions_versions_and_retained_history(identity_app, db_session):
    owner, user = account(identity_app, "project_delete_owner")
    other, _ = account(identity_app, "project_delete_other")
    db_session.info["actor"] = actor(int(user["id"]))
    root = "/api/v1/projects"
    first = owner.post(root, json={"name": "story%one"})
    second = owner.post(root, json={"name": "other"})
    assert first.status_code == second.status_code == 201
    project_id, other_id = first.json()["id"], second.json()["id"]
    path = f"{root}/{project_id}"
    listing = owner.get(root, params={"q": "%", "limit": 1}).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == project_id
    assert owner.get(root, params={"offset": 1, "limit": 1}).json()["total"] == 2
    assert owner.post(path + "/open").status_code == 200
    assert owner.get(root).json()["items"][0]["id"] == project_id
    workspace_id = first.json()["active_workspace_id"]
    workspace_root = f"{path}/workspaces/{workspace_id}"
    episode = owner.post(
        workspace_root + "/episodes",
        json={"episodes_version": "1", "script": "preserved script"},
        headers={"Idempotency-Key": "project-delete-episode"},
    )
    assert episode.status_code == 201, episode.text
    episode_id = episode.json()["episode"]["id"]
    shots_root = f"{workspace_root}/episodes/{episode_id}/shots"
    renamed = owner.patch(path, json={"name": "renamed", "row_version": "1"})
    assert renamed.status_code == 200 and renamed.json()["row_version"] == "2"
    assert owner.delete(path).status_code == 422
    conflict = owner.delete(path, params={"row_version": "1"})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "project_version_conflict"
    assert other.delete(path, params={"row_version": "2"}).status_code == 404
    assert (
        owner.delete(
            path, headers={"X-CSRF-Token": "wrong"}, params={"row_version": "2"}
        ).status_code
        == 403
    )
    shot = owner.post(
        shots_root,
        json={"shots_version": "1", "script": "belongs to this project"},
        headers={"Idempotency-Key": "project-delete-shot"},
    )
    assert shot.status_code == 201, shot.text
    shot_id = shot.json()["shot"]["id"]
    assert (
        other.delete(
            f"{shots_root}/{shot_id}",
            params={"row_version": "1", "shots_version": "2"},
        ).status_code
        == 404
    )
    assert (
        owner.delete(
            f"{root}/{other_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots/{shot_id}",
            params={"row_version": "1", "shots_version": "1"},
        ).status_code
        == 404
    )
    with db_session.begin():
        task = AsyncTask(
            id=8001,
            project_id=int(project_id),
            initiated_by=int(user["id"]),
            service_type="image",
            status="running",
            idempotency_key="project-delete-task",
            request_hash="a" * 64,
        )
        media = MediaFile(
            id=8002,
            project_id=int(project_id),
            created_by=int(user["id"]),
            format_code="image/png",
            storage_locator="minio://test/keep.png",
            original_name="keep.png",
        )
        db_session.add_all([task, media])
        source = SimpleNamespace(initiated_by=int(user["id"]), project_id=int(project_id))
        assert may_submit(db_session, source)
    deleted = owner.delete(path, params={"row_version": "2"})
    assert deleted.status_code == 204 and deleted.content == b""
    assert owner.get(path).status_code == owner.post(path + "/open").status_code == 404
    assert owner.get(workspace_root + "/episodes").status_code == 404
    assert owner.get(shots_root).status_code == 404
    assert owner.delete(path, params={"row_version": "2"}).status_code == 404
    assert [item["id"] for item in owner.get(root).json()["items"]] == [other_id]
    with db_session.get_bind().connect() as connection:
        project = (
            connection.execute(select(Project.__table__).where(Project.id == int(project_id)))
            .mappings()
            .one()
        )
        assert project["archived_at"] is not None and project["row_version"] == 3
        assert (
            connection.scalar(select(Episode.script).where(Episode.id == int(episode_id)))
            == "preserved script"
        )
        assert connection.scalar(select(AsyncTask.status).where(AsyncTask.id == 8001)) == "running"
        assert (
            connection.scalar(select(MediaFile.storage_locator).where(MediaFile.id == 8002))
            == "minio://test/keep.png"
        )
    with db_session.begin():
        assert not may_submit(db_session, source)

    recycle = root + "/recycle-bin"
    restore = f"{recycle}/{project_id}/restore"
    assert TestClient(identity_app[0]).get(recycle).status_code == 401
    assert other.get(recycle).json()["total"] == 0
    assert other.post(restore, params={"row_version": "3"}).status_code == 404
    page = owner.get(recycle, params={"limit": 1})
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 1
    assert page.json()["items"] == [
        {
            "id": project_id,
            "name": "renamed",
            "workspace_mode": "standard",
            "archived_at": project["archived_at"].isoformat() + "Z",
            "row_version": "3",
        }
    ]
    assert owner.get(recycle, params={"offset": 1, "limit": 1}).json()["items"] == []
    assert owner.post(restore, params={"row_version": "2"}).status_code == 409
    restored = owner.post(restore, params={"row_version": "3"})
    assert restored.status_code == 204, restored.text
    assert owner.get(recycle).json()["total"] == 0
    reopened = owner.post(path + "/open").json()
    assert (reopened["id"], reopened["active_workspace_id"], reopened["row_version"]) == (
        project_id,
        workspace_id,
        "4",
    )
    assert (
        owner.get(f"{workspace_root}/episodes/{episode_id}").json()["script"] == "preserved script"
    )
    assert owner.get(f"{shots_root}/{shot_id}").status_code == 200
    assert owner.delete(path, params={"row_version": "4"}).status_code == 204
    assert owner.post(restore, params={"row_version": "3"}).status_code == 409


def test_canvas_project_recycle_preserves_single_canvas_archive(identity_app, db_session):
    owner, _ = account(identity_app, "canvas_project_delete")
    root = "/api/v1/projects"
    created = owner.post(
        root,
        json={"name": "canvas", "workspace_mode": "infinite_canvas"},
        headers={"Idempotency-Key": "canvas-project-delete"},
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    canvas_root = f"{root}/{project_id}/canvases"
    first = owner.get(canvas_root).json()["items"][0]
    second = owner.post(
        canvas_root, json={"title": "second"}, headers={"Idempotency-Key": "delete-second"}
    )
    assert second.status_code == 201, second.text
    archive = owner.request(
        "DELETE",
        f"{canvas_root}/{first['id']}",
        json={"expected_row_version": first["row_version"]},
        headers={"Idempotency-Key": "archive-before-project-delete"},
    )
    assert archive.status_code == 200, archive.text
    assert len(owner.get("/api/v1/canvas-runtime/recycle-bin").json()["items"]) == 1
    deleted = owner.delete(f"{root}/{project_id}", params={"row_version": "1"})
    assert deleted.status_code == 204, deleted.text
    assert owner.get(root).json()["total"] == 0
    assert owner.get(canvas_root).status_code == 404
    assert owner.get("/api/v1/canvas-runtime/recycle-bin").json()["items"] == []
    recycle = root + "/recycle-bin"
    page = owner.get(recycle)
    assert page.status_code == 200, page.text
    assert [item["id"] for item in page.json()["items"]] == [project_id]
    canvas_recycle = f"/api/v1/canvas-runtime/canvas-projects/{first['source_key']}"
    key = "archive-before-project-delete"
    assert (
        owner.get(canvas_recycle + "/recycle-status", params={"archive_key": key}).status_code
        == 404
    )
    for action in ("restore", "purge"):
        denied = owner.post(
            f"{canvas_recycle}/recycle-{action}",
            json={"archive_key": key},
            headers={"Idempotency-Key": f"{action}-deleted-project"},
        )
        assert denied.status_code == 404, denied.text
    assert owner.get(root).json()["total"] == 0
    with db_session.get_bind().connect() as connection:
        canvases = {
            str(row.id): (row.archived_at, row.row_version)
            for row in connection.execute(
                select(
                    ProjectCanvas.id, ProjectCanvas.archived_at, ProjectCanvas.row_version
                ).where(ProjectCanvas.project_id == int(project_id))
            )
        }
    assert canvases[first["id"]][0] is not None
    assert canvases[first["id"]][1] == int(first["row_version"]) + 1
    assert canvases[second.json()["id"]] == (None, int(second.json()["row_version"]) + 1)

    restored = owner.post(f"{recycle}/{project_id}/restore", params={"row_version": "2"})
    assert restored.status_code == 204, restored.text
    assert owner.get(recycle).json()["total"] == 0
    assert [item["id"] for item in owner.get(canvas_root).json()["items"]] == [second.json()["id"]]
    assert owner.get(f"{canvas_root}/{first['id']}").status_code == 404
    reopened = owner.post(f"{root}/{project_id}/open").json()
    assert reopened["id"] == project_id and reopened["primary_canvas_id"] == second.json()["id"]
    assert [
        item["archive_key"]
        for item in owner.get("/api/v1/canvas-runtime/recycle-bin").json()["items"]
    ] == [key]
