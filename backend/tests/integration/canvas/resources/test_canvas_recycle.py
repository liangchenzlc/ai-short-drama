"""回收站恢复使用真实账号和 MySQL，归档回执限定恢复的作品与版本。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import select

from short_drama.core.exceptions import WorkflowError
from short_drama.dao.canvas.document.canvas import CanvasDAO
from short_drama.domain import Project, ProjectCanvas
from short_drama.domain.canvas.document.canvas import CanvasNode
from short_drama.service.canvas.resources.recycle.recycle import CanvasRecycleService
from tests.integration.canvas.projects.test_canvas_project_folders import (
    create_canvas,
    save_document,
)
from tests.integration.standard.identity.test_identity_collaboration import account
from tests.integration.standard.identity.test_identity_collaboration import (
    identity_app as identity_app,
)

pytestmark = pytest.mark.integration


def archive(client, path, document, key):
    response = client.request(
        "DELETE",
        path,
        headers={"Idempotency-Key": key},
        json={"expected_row_version": document["revision"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def restore(client, source_key, archive_key, key="recycle-restore"):
    return client.post(
        f"/api/v1/canvas-runtime/canvas-projects/{source_key}/recycle-restore",
        headers={"Idempotency-Key": key},
        json={"archive_key": archive_key},
    )


def archive_status(client, source_key, archive_key):
    return client.get(
        f"/api/v1/canvas-runtime/canvas-projects/{source_key}/recycle-status",
        params={"archive_key": archive_key},
    )


def test_unknown_archive_status_is_private_read_only_and_detects_later_restore(identity_app):
    owner, _ = account(identity_app, "archive_status_owner")
    outsider, _ = account(identity_app, "archive_status_outside")
    project, path = create_canvas(owner, "archive-status")
    before = owner.get(path + "/my-document").json()["source_document"]
    assert outsider.get(path + "/my-document").status_code == 404
    assert archive_status(owner, before["id"], "status-delete").status_code == 404
    archive(owner, path, before, "status-delete")
    response = archive_status(owner, before["id"], "status-delete")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "source_key": before["id"],
        "project_id": project["id"],
        "archive_key": "status-delete",
        "expected_row_version": before["revision"],
        "committed_row_version": str(int(before["revision"]) + 1),
        "state": "archived",
    }
    assert owner.get(path).status_code == 404
    assert archive_status(outsider, before["id"], "status-delete").status_code == 404
    assert restore(outsider, before["id"], "status-delete").status_code == 404
    assert archive_status(owner, "wrong-source", "status-delete").status_code == 404
    assert restore(owner, before["id"], "status-delete").status_code == 200
    assert archive_status(owner, before["id"], "status-delete").json()["state"] == "superseded"
    current = owner.get(path + "/my-document").json()["source_document"]
    archive(owner, path, current, "status-delete-again")
    assert archive_status(owner, before["id"], "status-delete").json()["state"] == "superseded"
    assert archive_status(owner, before["id"], "status-delete-again").json()["state"] == "archived"
    assert (
        restore(owner, before["id"], "status-delete-again", "status-restore-again").status_code
        == 200
    )
    assert archive_status(outsider, before["id"], "status-delete-again").status_code == 404


def test_restore_last_canvas_retains_identity_work_and_personal_state(identity_app):
    client, _ = account(identity_app, "recycle_owner")
    project, path = create_canvas(client, "recycle-project")
    document = client.get(path + "/my-document").json()["source_document"]
    document["title"] = "恢复的原作品"
    document["nodes"] = [
        {
            "id": "note",
            "type": "text",
            "title": "正文",
            "position": {"x": 12.125, "y": -18.5},
            "width": 320,
            "height": 220,
            "metadata": {"content": "原有作品", "prompt": "本人参数"},
        }
    ]
    assert save_document(client, path, document, "recycle-save").status_code == 200
    before = client.get(path + "/my-document").json()["source_document"]
    versions = client.get(path + "/revisions").json()["items"]
    assert archive(client, path, before, "recycle-archive")["project_archived"]
    assert client.get("/api/v1/projects/recycle-bin").json()["items"] == []
    assert client.get(path).status_code == 404
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404
    restored = restore(client, before["id"], "recycle-archive")
    assert restored.status_code == 200, restored.text
    assert restored.json()["id"] == project["primary_canvas_id"]
    assert restored.json()["row_version"] == str(int(before["revision"]) + 2)
    after = client.get(path + "/my-document").json()["source_document"]
    for field in ("id", "workspaceProjectId", "title", "nodes", "viewport", "createdAt"):
        assert after[field] == before[field]
    assert client.get(path).json()["source_document"]["nodes"][0]["metadata"] == {
        "content": "原有作品"
    }
    assert client.get(path + "/revisions").json()["items"] == versions
    assert (
        client.get(f"/api/v1/projects/{project['id']}").json()["primary_canvas_id"]
        == (project["primary_canvas_id"])
    )
    replay = restore(client, before["id"], "recycle-archive")
    assert replay.json() == restored.json()
    assert client.get(path).json()["row_version"] == restored.json()["row_version"]
    wrong_key = restore(client, before["id"], "recycle-save", "wrong-archive")
    assert wrong_key.status_code == 404


def test_restore_one_of_several_canvases_keeps_current_primary(identity_app):
    client, _ = account(identity_app, "recycle_multiple")
    project, path = create_canvas(client)
    second = client.post(
        f"/api/v1/projects/{project['id']}/canvases",
        headers={"Idempotency-Key": "recycle-secondary"},
        json={"title": "继续创作", "source_key": "recycle-secondary"},
    ).json()
    before = client.get(path + "/my-document").json()["source_document"]
    assert not archive(client, path, before, "recycle-first")["project_archived"]
    response = restore(client, before["id"], "recycle-first")
    assert response.status_code == 200, response.text
    result = client.get(f"/api/v1/projects/{project['id']}").json()
    assert result["primary_canvas_id"] == second["id"]
    assert result["canvas_count"] == 2


def test_only_owner_with_exact_archive_receipt_can_restore(identity_app):
    owner, _ = account(identity_app, "recycle_private")
    outsider, _ = account(identity_app, "recycle_outside")
    _, path = create_canvas(owner)
    before = owner.get(path + "/my-document").json()["source_document"]
    assert outsider.get(path).status_code == 404
    denied = outsider.request(
        "DELETE",
        path,
        headers={"Idempotency-Key": "outsider-archive"},
        json={"expected_row_version": before["revision"]},
    )
    assert denied.status_code == 404
    archive(owner, path, before, "owner-archive")
    assert restore(outsider, before["id"], "owner-archive").status_code == 404
    success = restore(owner, before["id"], "owner-archive")
    assert success.status_code == 200, success.text
    before = owner.get(path + "/my-document").json()["source_document"]
    archive(owner, path, before, "owner-second-archive")
    assert restore(outsider, before["id"], "owner-second-archive").status_code == 404
    assert restore(owner, before["id"], "owner-archive", "stale-generation").status_code == 409
    assert owner.get(path).status_code == 404
    assert restore(owner, before["id"], "owner-second-archive", "second-restore").status_code == 200


def test_concurrent_restore_replays_once_and_old_delete_cannot_restore_new_archive(identity_app):
    client, _ = account(identity_app, "recycle_race")
    _, path = create_canvas(client)
    before = client.get(path + "/my-document").json()["source_document"]
    archive(client, path, before, "race-archive")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: restore(client, before["id"], "race-archive"), range(2)))
    assert [item.status_code for item in results] == [200, 200], [r.text for r in results]
    assert results[0].json() == results[1].json()
    current = client.get(path + "/my-document").json()["source_document"]
    assert current["revision"] == "3"
    archive(client, path, current, "race-next-archive")
    stale = restore(client, before["id"], "race-archive", "old-generation-new-key")
    assert stale.status_code == 409, stale.text
    assert client.get(path).status_code == 404
    # An acknowledgement replay is immutable and cannot repeat its past side effect.
    assert restore(client, before["id"], "race-archive").json() == results[0].json()
    assert client.get(path).status_code == 404
    fresh = restore(client, before["id"], "race-next-archive", "new-generation")
    assert fresh.status_code == 200, fresh.text
    assert client.get(path).json()["row_version"] == "5"


def test_restore_scope_is_narrow_and_failure_rolls_back_parent_canvas_and_receipt(
    identity_app, monkeypatch
):
    client, _ = account(identity_app, "recycle_rollback")
    project, path = create_canvas(client, "restore-target")
    other_project, other_path = create_canvas(client, "other-archived")
    before = client.get(path + "/my-document").json()["source_document"]
    before["nodes"] = [
        {
            "id": "protected",
            "type": "text",
            "title": "作品",
            "position": {"x": 0, "y": 0},
            "width": 320,
            "height": 220,
            "metadata": {"content": "恢复提交前仍不可读取"},
        }
    ]
    assert save_document(client, path, before, "rollback-work").status_code == 200
    before = client.get(path + "/my-document").json()["source_document"]
    other = client.get(other_path + "/my-document").json()["source_document"]
    archive(client, path, before, "restore-rollback-archive")
    archive(client, other_path, other, "other-archive")
    original_target = CanvasDAO.recycle_target
    observed = []

    def narrow_scope(dao, project_id, canvas_id):
        assert (
            dao.session.scalar(select(Project).where(Project.id == int(other_project["id"])))
            is None
        )
        assert (
            dao.session.scalar(
                select(ProjectCanvas).where(
                    ProjectCanvas.id == int(other_project["primary_canvas_id"])
                )
            )
            is None
        )
        assert (
            dao.session.scalar(select(CanvasNode).where(CanvasNode.canvas_id == canvas_id)) is None
        )
        observed.append(dao.session)
        return original_target(dao, project_id, canvas_id)

    def fail_receipt(_service, **_kwargs):
        raise WorkflowError("restore_receipt_test_failure", "恢复回执写入失败", 409)

    monkeypatch.setattr(CanvasDAO, "recycle_target", narrow_scope)
    monkeypatch.setattr(CanvasRecycleService, "record_write", fail_receipt)
    failed = restore(client, before["id"], "restore-rollback-archive")
    assert failed.status_code == 409, failed.text
    assert failed.json()["error"]["code"] == "restore_receipt_test_failure"
    assert observed and all("canvas_recycle_scope" not in session.info for session in observed)
    assert client.get(path).status_code == 404
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404
    assert client.get("/api/v1/canvas-write-receipts/recycle-restore").status_code == 404
    assert client.get(other_path).status_code == 404
    monkeypatch.undo()
    success = restore(client, before["id"], "restore-rollback-archive")
    assert success.status_code == 200, success.text
    assert success.json()["row_version"] == str(int(before["revision"]) + 2)
    assert client.get(other_path).status_code == 404


def test_restore_rechecks_project_recycle_state_after_receipt_snapshot(identity_app, monkeypatch):
    client, _ = account(identity_app, "project_recycle_race")
    project, first_path = create_canvas(client, "project-recycle-race")
    root = f"/api/v1/projects/{project['id']}"
    second = client.post(
        root + "/canvases",
        headers={"Idempotency-Key": "race-second"},
        json={"title": "second"},
    ).json()
    second_path = root + f"/canvases/{second['id']}"
    first = client.get(first_path + "/my-document").json()["source_document"]
    later = client.get(second_path + "/my-document").json()["source_document"]
    archive(client, first_path, first, "race-first-archive")
    assert archive(client, second_path, later, "race-last-archive")["project_archived"]
    snapshot_read = Event()
    project_archived = Event()
    recycle_target = CanvasDAO.recycle_target

    def pause_before_lock(dao, project_id, canvas_id, *, lock=True):
        if lock and canvas_id == int(project["primary_canvas_id"]):
            snapshot_read.set()
            assert project_archived.wait(12)
        return recycle_target(dao, project_id, canvas_id, lock=lock)

    monkeypatch.setattr(CanvasDAO, "recycle_target", pause_before_lock)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(
            restore, client, first["id"], "race-first-archive", "race-first-restore"
        )
        try:
            assert snapshot_read.wait(12)
            assert (
                restore(client, later["id"], "race-last-archive", "race-last-restore").status_code
                == 200
            )
            version = client.get(root).json()["row_version"]
            assert client.delete(root, params={"row_version": version}).status_code == 204
        finally:
            project_archived.set()
        result = pending.result(timeout=12)
    assert result.status_code == 404, result.text
    assert client.get(root).status_code == 404
