import pytest

from tests.api.standard.writing.test_workspace_documents_api import documents_http as documents_http


def test_create_workspace_archives_current_and_replays_without_switching(documents_http):
    client, project, _factory = documents_http
    path = f"/api/v1/projects/{project.id}/workspaces"
    payload = {
        "project_row_version": str(project.row_version),
        "active_workspace_id": str(project.active_workspace_id),
        "settings_row_version": "1",
        "archive_current": True,
    }
    headers = {"Idempotency-Key": "archive-workspace"}
    first = client.post(path, json=payload, headers=headers)
    assert first.status_code == 201, first.text
    switched = first.json()
    assert switched["workspace"]["id"] != str(project.active_workspace_id)
    assert switched["project"]["active_workspace_id"] == switched["workspace"]["id"]
    assert switched["project"]["row_version"] == "2"
    assert switched["project"]["capabilities"] == {"edit": True}
    assert switched["project"]["cover_url"] is None
    assert switched["workspace"]["created_by"] == switched["workspace"]["updated_by"] == "1"
    replay = client.post(
        path,
        json=payload
        | {
            name: int(payload[name])
            for name in ("project_row_version", "active_workspace_id", "settings_row_version")
        },
        headers=headers,
    )
    assert replay.status_code == 200, replay.text
    assert replay.json() == switched
    archives = client.get(path)
    assert archives.status_code == 200, archives.text
    assert archives.json()["total"] == 1
    archived = archives.json()["items"][0]
    assert archived["id"] == str(project.active_workspace_id)
    assert archived["archived_at"].endswith("Z")
    assert {
        name: archived[name]
        for name in ("episode_count", "subject_count", "asset_count", "shot_count")
    } == {"episode_count": 0, "subject_count": 0, "asset_count": 0, "shot_count": 0}


def test_restore_is_lifecycle_command_with_nested_scope_and_current_conflicts(documents_http):
    client, project, factory = documents_http
    path = f"/api/v1/projects/{project.id}/workspaces"
    first = client.post(
        path,
        json={
            "project_row_version": "1",
            "active_workspace_id": str(project.active_workspace_id),
            "settings_row_version": "1",
            "archive_current": True,
        },
        headers={"Idempotency-Key": "restore-api"},
    )
    assert first.status_code == 201, first.text
    b = first.json()["workspace"]["id"]
    old = f"{path}/{project.active_workspace_id}"
    assert client.get(old + "/story").status_code == 200
    assert (
        client.patch(old + "/story", json={"row_version": "1", "logline": "只读"}).status_code
        == 409
    )
    payload = {"project_row_version": "2", "active_workspace_id": b}
    restored = client.post(old + "/restore", json=payload)
    assert restored.status_code == 200, restored.text
    assert restored.json()["project"]["active_workspace_id"] == str(project.active_workspace_id)
    assert restored.json()["project"]["row_version"] == "3"
    assert restored.json()["workspace"]["archived_at"] is None
    assert (
        client.patch(old + "/story", json={"row_version": "1", "logline": "恢复后可写"}).status_code
        == 200
    )
    payload = {"project_row_version": "3", "active_workspace_id": str(project.active_workspace_id)}
    assert (
        client.post(old + "/restore", json=payload).json()["error"]["code"]
        == "workspace_already_current"
    )
    assert client.post(f"{path}/9007199254740993/restore", json=payload).status_code == 404
    from short_drama.service.projects.management.project import ProjectService
    from tests.support.integration.identity import actor

    with factory() as session:
        session.info["actor"] = actor()
        other = ProjectService(session).create_project({"name": "另一项目"})
    assert (
        client.post(
            f"/api/v1/projects/{other.id}/workspaces/{b}/restore",
            json={
                "project_row_version": "1",
                "active_workspace_id": str(other.active_workspace_id),
            },
        ).status_code
        == 404
    )
    assert client.get(f"{path}/{b}").status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"archive_current": None},
        {"archive_current": "true"},
        {"archive_current": 1},
        {"settings_row_version": "0"},
        {"project_row_version": True},
        {"active_workspace_id": "18446744073709551616"},
        {"owner_user_id": "2"},
    ],
)
def test_invalid_lifecycle_payload_is_rejected_before_switch(documents_http, changes):
    client, project, _factory = documents_http
    path = f"/api/v1/projects/{project.id}/workspaces"
    payload = {
        "project_row_version": "1",
        "active_workspace_id": str(project.active_workspace_id),
        "settings_row_version": "1",
        "archive_current": True,
    }
    response = client.post(path, json=payload | changes, headers={"Idempotency-Key": "invalid"})
    assert response.status_code == 422, response.text
    assert client.get(path).json()["total"] == 0
    unchanged = client.get(f"/api/v1/projects/{project.id}")
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["active_workspace_id"] == str(project.active_workspace_id)
    assert unchanged.json()["row_version"] == str(project.row_version)


def test_lifecycle_requires_explicit_archive_key_and_preserves_http_auth(documents_http):
    client, project, _factory = documents_http
    path = f"/api/v1/projects/{project.id}/workspaces"
    payload = {
        "project_row_version": "1",
        "active_workspace_id": str(project.active_workspace_id),
        "settings_row_version": "1",
        "archive_current": False,
    }
    assert client.post(path, json=payload).status_code == 422
    assert (
        client.post(
            path,
            json={k: v for k, v in payload.items() if k != "archive_current"},
            headers={"Idempotency-Key": "missing-flag"},
        ).status_code
        == 422
    )
    for bad in ({"Origin": "https://wrong.example"}, {"X-CSRF-Token": "wrong"}):
        assert (
            client.post(path, json=payload, headers={"Idempotency-Key": "auth"} | bad).status_code
            == 403
        )
        assert (
            client.post(
                f"{path}/{project.active_workspace_id}/restore",
                json={
                    "project_row_version": "1",
                    "active_workspace_id": str(project.active_workspace_id),
                },
                headers=bad,
            ).status_code
            == 403
        )
    for query in ("?offset=-1", "?limit=0", "?limit=101"):
        assert client.get(path + query).status_code == 422
    client.cookies.clear()
    assert client.get(path).status_code == 401
    assert client.post(path, json=payload, headers={"Idempotency-Key": "auth"}).status_code == 401
