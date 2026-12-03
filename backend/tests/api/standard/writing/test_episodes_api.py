import pytest

from short_drama.core.time import utcnow
from short_drama.domain import ProjectWorkspace
from tests.api.standard.writing.test_workspace_documents_api import (
    documents_http as documents_http,
)
from tests.api.standard.writing.test_workspace_documents_api import (
    workspace_path,
)


def create_episode(client, project, key="episode-a", **values):
    response = client.post(
        workspace_path(project) + "/episodes",
        headers={"Idempotency-Key": key},
        json={"episodes_version": "1"} | values,
    )
    assert response.status_code == 201, response.text[:500]
    return response.json()


def test_empty_list_is_read_only_and_create_returns_stable_decimal_identity(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/episodes"
    empty = client.get(path)
    assert empty.status_code == 200, empty.text
    assert empty.json() == {
        "items": [],
        "total": 0,
        "offset": 0,
        "limit": 20,
        "episodes_version": "1",
    }
    created = create_episode(client, project, outline="  先写大纲\n")
    episode = created["episode"]
    assert int(episode["id"]) > 2**53
    assert episode["workspace_id"] == str(project.active_workspace_id)
    assert episode["row_version"] == episode["shots_version"] == "1"
    assert episode["position"] == 1 and created["episodes_version"] == "2"
    assert episode["title"] == episode["script"] == ""
    assert episode["outline"] == "  先写大纲\n"
    assert episode["created_by"] == episode["updated_by"] == "1"
    assert episode["created_at"].endswith("Z") and episode["updated_at"].endswith("Z")
    assert client.get(path + "/" + episode["id"]).json() == episode
    page = client.get(path).json()
    assert page["total"] == 1 and page["episodes_version"] == "2"
    assert page["items"] == [
        {
            "id": episode["id"],
            "position": 1,
            "title": "",
            "outline_excerpt": "  先写大纲\n",
            "has_outline": True,
            "has_script": False,
            "has_storyboard": False,
            "row_version": "1",
            "shots_version": "1",
        }
    ]


def test_partial_patch_preserves_whitespace_and_uses_only_episode_version(documents_http):
    client, project, _factory = documents_http
    created = create_episode(client, project, title="初稿", outline="旧大纲", script="原文")
    path = workspace_path(project) + "/episodes/" + created["episode"]["id"]
    script = "  \r\n\t  "
    saved = client.patch(path, json={"row_version": "1", "script": script})
    assert saved.status_code == 200, saved.text
    assert saved.json()["script"] == script
    assert saved.json()["outline"] == "旧大纲" and saved.json()["title"] == "初稿"
    assert saved.json()["row_version"] == "2"
    assert client.patch(path, json={"row_version": "2", "script": script}).json() == saved.json()
    stale = client.patch(path, json={"row_version": "1", "script": script})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "entity_version_conflict"
    page = client.get(workspace_path(project) + "/episodes").json()
    assert page["episodes_version"] == "2"
    assert page["items"][0]["has_script"] is True
    assert client.get(path + "/script-revisions").json() == {"items": []}


def test_create_is_idempotent_and_rejects_another_intent(documents_http):
    client, project, _factory = documents_http
    first = create_episode(client, project, title="甲")
    path = workspace_path(project) + "/episodes"
    repeated = client.post(
        path,
        headers={"Idempotency-Key": "episode-a"},
        json={"episodes_version": "1", "title": "甲"},
    )
    assert repeated.status_code == 200 and repeated.json() == first
    different = client.post(
        path,
        headers={"Idempotency-Key": "episode-a"},
        json={"episodes_version": "2", "title": "乙"},
    )
    assert different.status_code == 409
    assert different.json()["error"]["code"] == "idempotency_conflict"
    missing = client.post(path, json={"episodes_version": "2"})
    assert missing.status_code == 422


def test_reorder_delete_preserve_other_content_and_separate_conflict_codes(documents_http):
    client, project, _factory = documents_http
    a = create_episode(client, project, script="甲正文")["episode"]
    b = create_episode(client, project, "episode-b", episodes_version="2", script="乙正文")[
        "episode"
    ]
    c = create_episode(client, project, "episode-c", episodes_version="3", script="丙正文")[
        "episode"
    ]
    path = workspace_path(project) + "/episodes"
    ordered = client.put(
        path + "/order", json={"episodes_version": "4", "episode_ids": [c["id"], a["id"], b["id"]]}
    )
    assert ordered.status_code == 200, ordered.text
    assert ordered.json()["episodes_version"] == "5"
    assert [item["id"] for item in ordered.json()["items"]] == [c["id"], a["id"], b["id"]]
    stale = client.delete(
        path + "/" + a["id"], params={"episodes_version": "4", "row_version": "99"}
    )
    assert (
        stale.status_code == 409 and stale.json()["error"]["code"] == "collection_version_conflict"
    )
    stale_row = client.delete(
        path + "/" + a["id"], params={"episodes_version": "5", "row_version": "99"}
    )
    assert (
        stale_row.status_code == 409
        and stale_row.json()["error"]["code"] == "entity_version_conflict"
    )
    deleted = client.delete(
        path + "/" + a["id"], params={"episodes_version": "5", "row_version": "1"}
    )
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.get(path + "/" + a["id"]).status_code == 404
    assert client.get(path + "/" + a["id"] + "/script-revisions").status_code == 404
    page = client.get(path).json()
    assert page["episodes_version"] == "6" and page["total"] == 2
    assert [(item["id"], item["position"], item["row_version"]) for item in page["items"]] == [
        (c["id"], 1, "1"),
        (b["id"], 2, "1"),
    ]
    assert client.get(path + "/" + b["id"]).json()["script"] == "乙正文"


def test_import_revisions_are_scoped_to_the_episode_and_old_read_path_is_retired(documents_http):
    client, project, _factory = documents_http
    first = create_episode(client, project, script="前文")["episode"]
    path = workspace_path(project) + "/episodes/" + first["id"]
    saved = client.patch(
        path, json={"row_version": "1", "script": "后文", "change_source": "import"}
    )
    assert saved.status_code == 200, saved.text
    summaries = client.get(path + "/script-revisions")
    assert summaries.status_code == 200, summaries.text
    revision = summaries.json()["items"][0]
    assert revision["episode_id"] == first["id"]
    assert revision["before_version"] == "1" and revision["after_version"] == "2"
    assert revision["source"] == "import" and revision["created_at"].endswith("Z")
    assert "before_content" not in revision and "after_content" not in revision
    detail = client.get(path + "/script-revisions/" + revision["id"])
    assert detail.status_code == 200
    assert detail.json()["before_content"] == "前文" and detail.json()["after_content"] == "后文"
    second = create_episode(client, project, "episode-b", episodes_version="2")["episode"]
    wrong = (
        workspace_path(project)
        + "/episodes/"
        + second["id"]
        + "/script-revisions/"
        + revision["id"]
    )
    assert client.get(wrong).status_code == 404
    assert client.get(f"/api/v1/projects/{project.id}/script-revisions").status_code == 404


@pytest.mark.parametrize("field", ["outline", "script"])
def test_utf8_limit_and_invalid_partial_patch_are_atomic(documents_http, field):
    client, project, _factory = documents_http
    episode = create_episode(client, project)["episode"]
    path = workspace_path(project) + "/episodes/" + episode["id"]
    boundary = "🙂" * (1024**2 // 4)
    saved = client.patch(path, json={"row_version": "1", field: boundary})
    assert saved.status_code == 200, saved.text[:500]
    assert saved.json()[field] == boundary
    for change in [
        {field: boundary + "a"},
        {field: None},
        {"title": "字" * 256},
        {"position": 2},
        {"row_version": True},
    ]:
        rejected = client.patch(path, json={"row_version": "2", "title": "不应保存"} | change)
        assert rejected.status_code == 422, rejected.text[:500]
        assert client.get(path).json() == saved.json()


def test_read_and_writes_keep_cookie_csrf_and_archived_workspace_rules(documents_http):
    client, project, factory = documents_http
    episode = create_episode(client, project)["episode"]
    path = workspace_path(project) + "/episodes"
    for headers in [{"X-CSRF-Token": "wrong"}, {"Origin": "https://other.test"}]:
        assert (
            client.patch(
                path + "/" + episode["id"], json={"row_version": "1"}, headers=headers
            ).status_code
            == 403
        )
    with factory.begin() as session:
        session.get(ProjectWorkspace, project.active_workspace_id).archived_at = utcnow()
    assert client.get(path).status_code == 200
    assert client.get(path + "/" + episode["id"]).status_code == 200
    archived = client.patch(path + "/" + episode["id"], json={"row_version": "1"})
    assert archived.status_code == 409 and archived.json()["error"]["code"] == "workspace_archived"
    assert (
        client.post(
            path, headers={"Idempotency-Key": "archived"}, json={"episodes_version": "2"}
        ).status_code
        == 409
    )
    wrong = path.replace(str(project.active_workspace_id), "9007199254740993")
    assert client.get(wrong + "/" + episode["id"]).status_code == 404
    client.cookies.clear()
    assert client.get(path).status_code == 401
