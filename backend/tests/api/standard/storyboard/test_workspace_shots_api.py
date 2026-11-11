from tests.api.standard.writing.test_episodes_api import create_episode
from tests.api.standard.writing.test_workspace_documents_api import (
    documents_http as documents_http,
)
from tests.api.standard.writing.test_workspace_documents_api import (
    workspace_path,
)


def test_stable_shot_routes_have_decimal_tokens_and_204_deletion(documents_http):
    client, project, _factory = documents_http
    episode = create_episode(client, project)["episode"]
    path = workspace_path(project) + "/episodes/" + episode["id"] + "/shots"
    empty = client.get(path)
    assert empty.status_code == 200 and empty.json()["shots_version"] == "1"
    body = {"shots_version": "1", "script": ""}
    created = client.post(path, json=body, headers={"Idempotency-Key": "manual-shot"})
    assert created.status_code == 201, created.text
    read = created.json()
    shot = read["shot"]
    assert read["shots_version"] == "2"
    assert shot["workspace_id"] == str(project.active_workspace_id)
    assert shot["episode_id"] == episode["id"]
    assert int(shot["id"]) > 2**53 and shot["row_version"] == "1"
    assert not shot["has_image"] and not shot["has_video"]
    assert shot["source_excerpt"] == "" and shot["asset_ids"] == []
    replay = client.post(path, json=body, headers={"Idempotency-Key": "manual-shot"})
    assert replay.status_code == 200 and replay.json() == read
    target = path + "/" + shot["id"]
    assert client.get(target).json() == shot
    edited = client.patch(target, json={"row_version": "1", "title": "Station"})
    assert edited.status_code == 200 and edited.json()["row_version"] == "2"
    assert client.get(path).json()["shots_version"] == "2"
    assert (
        client.put(target + "/assets", json={"row_version": "2", "asset_ids": []}).json()
        == edited.json()
    )
    assert (
        client.delete(target, params={"row_version": "1", "shots_version": "2"}).status_code == 409
    )
    deleted = client.delete(target, params={"row_version": "2", "shots_version": "2"})
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.get(path).json()["shots_version"] == "3"
    assert client.get(target).status_code == 404
    assert client.get(f"/api/v1/projects/{project.id}/shots").status_code == 404


def test_nested_asset_set_and_order_errors_keep_http_contract(documents_http):
    client, project, _factory = documents_http
    episode = create_episode(client, project)["episode"]
    path = workspace_path(project) + "/episodes/" + episode["id"] + "/shots"
    first = client.post(
        path, json={"shots_version": "1"}, headers={"Idempotency-Key": "first"}
    ).json()["shot"]
    second = client.post(
        path, json={"shots_version": "2"}, headers={"Idempotency-Key": "second"}
    ).json()["shot"]
    invalid = client.put(
        path + "/order", json={"shots_version": "3", "shot_ids": [first["id"], first["id"]]}
    )
    assert invalid.status_code == 422
    assert (
        client.put(
            path + "/order", json={"shots_version": "3", "shot_ids": [first["id"]]}
        ).status_code
        == 422
    )
    assert (
        client.put(
            path + "/order", json={"shots_version": "3", "shot_ids": [first["id"], "9"]}
        ).status_code
        == 404
    )
    reordered = client.put(
        path + "/order", json={"shots_version": "3", "shot_ids": [second["id"], first["id"]]}
    )
    assert reordered.status_code == 200 and reordered.json()["shots_version"] == "4"
    target = path + "/" + first["id"] + "/assets"
    assert client.put(target, json={"row_version": "1", "asset_ids": ["9"]}).status_code == 404
    assert client.put(target, json={"row_version": "1", "asset_ids": ["9", "9"]}).status_code == 422
    assert (
        client.post(
            path,
            json={"shots_version": "4", "episode_number": 1},
            headers={"Idempotency-Key": "old"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            path,
            json={"shots_version": "4", "details": {"sound": "old"}},
            headers={"Idempotency-Key": "old-details"},
        ).status_code
        == 422
    )
