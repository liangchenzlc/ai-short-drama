import pytest

from short_drama.core.time import utcnow
from short_drama.domain import ProjectWorkspace
from tests.api.standard.writing.test_workspace_documents_api import (
    documents_http as documents_http,
)
from tests.api.standard.writing.test_workspace_documents_api import workspace_path


def test_manual_subject_creation_archive_edit_and_restore_without_usage(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    payload = {
        "kind": "character",
        "name": "  林晚  ",
        "summary": "记者",
        "description": "追寻真相",
        "profile": {"gender": "女", "age": "30 岁左右", "identity": "记者", "role": "主角"},
    }
    created = client.post(path, headers={"Idempotency-Key": "subject-a"}, json=payload)
    assert created.status_code == 201, created.text[:500]
    subject = created.json()
    assert subject["name"] == "林晚" and subject["archived"] is False
    assert int(subject["id"]) > 2**53
    assert subject["workspace_id"] == str(project.active_workspace_id)
    assert subject["row_version"] == "1"
    assert subject["created_by"] == subject["updated_by"] == "1"
    assert subject["created_at"].endswith("Z") and subject["updated_at"].endswith("Z")
    assert "name_key" not in subject and "creation_key" not in subject
    detail_path = path + "/" + subject["id"]
    assert client.get(detail_path).json() == subject
    archived = client.patch(detail_path, json={"row_version": "1", "archived": True})
    assert archived.status_code == 200, archived.text
    assert archived.json()["archived"] is True
    assert client.get(path).json()["total"] == 0
    assert client.get(path, params={"archived": True}).json()["items"] == [archived.json()]
    renamed = client.patch(detail_path, json={"row_version": "2", "name": "林晓"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["archived"] is True and renamed.json()["name"] == "林晓"
    restored = client.patch(detail_path, json={"row_version": "3", "archived": False})
    assert restored.status_code == 200, restored.text
    assert restored.json()["archived"] is False and restored.json()["row_version"] == "4"
    assert client.get(path).json()["items"] == [restored.json()]
    assert client.delete(detail_path).status_code == 405


@pytest.mark.parametrize(
    ("kind", "profile"),
    [
        ("character", {"gender": "未知", "age": "30 岁左右", "identity": "", "role": "群像角色"}),
        ("scene", {"location": "内外景", "time": "不限", "place": "候车厅", "role": "过渡场景"}),
        (
            "prop",
            {"role": "线索道具", "owner": "林晚、多人共用", "material": "纸", "size": "掌心大小"},
        ),
    ],
)
def test_profile_is_closed_kind_specific_and_summary_is_separate(documents_http, kind, profile):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    body = {
        "kind": kind,
        "name": "主体",
        "profile": profile,
        "summary": "概括",
        "description": "详情",
    }
    created = client.post(path, headers={"Idempotency-Key": "profile"}, json=body)
    assert created.status_code == 201, created.text[:500]
    subject = created.json()
    assert subject["profile"] == profile
    assert subject["summary"] == "概括" and subject["description"] == "详情"
    detail_path = path + "/" + subject["id"]
    invalid_profiles = [
        profile | {"summary": "重复"},
        profile | {"description": "重复"},
        {"role": "错误选项"},
    ]
    for invalid in invalid_profiles:
        rejected = client.patch(detail_path, json={"row_version": "1", "profile": invalid})
        assert rejected.status_code == 422, rejected.text[:500]
    assert client.get(detail_path).json() == subject
    cleared = client.patch(detail_path, json={"row_version": "1", "profile": {}})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["profile"] == {}


def test_normalized_name_conflict_returns_authorized_archived_identity(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    created = client.post(
        path,
        headers={"Idempotency-Key": "original"},
        json={"kind": "character", "name": " Ａ l I c e "},
    )
    assert created.status_code == 201, created.text
    subject = created.json()
    assert (
        client.patch(
            path + "/" + subject["id"], json={"row_version": "1", "archived": True}
        ).status_code
        == 200
    )
    conflict = client.post(
        path, headers={"Idempotency-Key": "duplicate"}, json={"kind": "character", "name": "alice"}
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "subject_name_conflict"
    assert conflict.json()["error"]["details"] == {
        "existing_subject_id": subject["id"],
        "archived": True,
    }
    distinct_kind = client.post(
        path, headers={"Idempotency-Key": "scene"}, json={"kind": "scene", "name": "alice"}
    )
    assert distinct_kind.status_code == 201, distinct_kind.text
    for invalid in [" ", "ﬃ" * 86, "a" * 256]:
        rejected = client.post(
            path, headers={"Idempotency-Key": "invalid"}, json={"kind": "prop", "name": invalid}
        )
        assert rejected.status_code == 422, rejected.text[:500]


def test_creation_replay_filters_and_stale_patch_preserve_data(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    body = {"kind": "prop", "name": "旧信"}
    created = client.post(path, headers={"Idempotency-Key": "subject"}, json=body)
    assert created.status_code == 201, created.text
    subject = created.json()
    repeated = client.post(path, headers={"Idempotency-Key": "subject"}, json=body)
    assert repeated.status_code == 200 and repeated.json() == subject
    changed_intent = client.post(
        path, headers={"Idempotency-Key": "subject"}, json=body | {"name": "新信"}
    )
    assert (
        changed_intent.status_code == 409
        and changed_intent.json()["error"]["code"] == "idempotency_conflict"
    )
    assert client.post(path, json=body).status_code == 422
    detail_path = path + "/" + subject["id"]
    saved = client.patch(detail_path, json={"row_version": "1", "description": "  详情\n"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["description"] == "  详情\n" and saved.json()["row_version"] == "2"
    assert (
        client.patch(detail_path, json={"row_version": 2, "description": "  详情\n"}).json()
        == saved.json()
    )
    stale = client.patch(detail_path, json={"row_version": "1"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "entity_version_conflict"
    assert client.get(path, params={"kind": "character"}).json()["total"] == 0
    assert client.get(path, params={"kind": "prop", "limit": 1}).json() == {
        "items": [saved.json()],
        "total": 1,
        "offset": 0,
        "limit": 1,
    }
    for change in [
        {"kind": "scene"},
        {"archived_at": "2026-11-11"},
        {"name_key": "other"},
        {"profile": {"gender": "女"}},
        {"name": None},
        {"profile": None},
        {"archived": None},
        {"rename_mode": "keep_text"},
        {"name": "新信", "rename_mode": "unknown"},
    ]:
        rejected = client.patch(detail_path, json={"row_version": "2"} | change)
        assert rejected.status_code == 422, rejected.text[:500]
        assert client.get(detail_path).json() == saved.json()


@pytest.mark.parametrize(("field", "limit"), [("summary", 65535), ("description", 1024**2)])
def test_subject_text_utf8_byte_limits_are_atomic(documents_http, field, limit):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    boundary = "🙂" * (limit // 4) + "a" * (limit % 4)
    created = client.post(
        path,
        headers={"Idempotency-Key": "text"},
        json={"kind": "character", "name": "人物", field: boundary},
    )
    assert created.status_code == 201, created.text[:500]
    subject = created.json()
    assert subject[field] == boundary
    detail_path = path + "/" + subject["id"]
    for value in [boundary + "a", None]:
        rejected = client.patch(
            detail_path, json={"row_version": "1", "name": "不可写入", field: value}
        )
        assert rejected.status_code == 422, rejected.text[:500]
        assert client.get(detail_path).json() == subject


def test_profile_free_text_has_one_mib_limit_and_allows_empty_choices(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/subjects"
    boundary = "🙂" * (1024**2 // 4)
    created = client.post(
        path,
        headers={"Idempotency-Key": "profile-text"},
        json={"kind": "prop", "name": "道具", "profile": {"owner": boundary, "role": ""}},
    )
    assert created.status_code == 201, created.text[:500]
    subject = created.json()
    assert subject["profile"] == {"owner": boundary, "role": ""}
    detail_path = path + "/" + subject["id"]
    rejected = client.patch(
        detail_path, json={"row_version": "1", "profile": {"owner": boundary + "a"}}
    )
    assert rejected.status_code == 422, rejected.text[:500]
    assert client.get(detail_path).json() == subject
    cleared = client.patch(
        detail_path, json={"row_version": "1", "profile": {"owner": "", "role": ""}}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["profile"] == {"owner": "", "role": ""}


def test_subject_usage_rename_and_workspace_access_rules(documents_http):
    client, project, factory = documents_http
    root = workspace_path(project)
    episode = client.post(
        root + "/episodes",
        headers={"Idempotency-Key": "episode"},
        json={
            "episodes_version": "1",
            "script": "林晚来到车站，林晚回头。",
            "outline": "林晚的大纲",
        },
    ).json()["episode"]
    path = root + "/subjects"
    created = client.post(
        path, headers={"Idempotency-Key": "subject"}, json={"kind": "character", "name": "林晚"}
    )
    assert created.status_code == 201, created.text
    detail_path = path + "/" + created.json()["id"]
    assert client.get(detail_path + "/usage").json() == {
        "bound_asset_count": 0,
        "script_match_episode_count": 1,
    }
    saved = client.patch(detail_path, json={"row_version": "1", "name": "林晓"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["name"] == "林晓" and saved.json()["row_version"] == "2"
    assert client.get(root + "/episodes/" + episode["id"]).json() == episode
    assert client.get(root + "/episodes/" + episode["id"] + "/script-revisions").json() == {
        "items": []
    }
    assert client.get(detail_path + "/usage").json() == {
        "bound_asset_count": 0,
        "script_match_episode_count": 0,
    }
    for headers in [{"X-CSRF-Token": "wrong"}, {"Origin": "https://other.test"}]:
        assert (
            client.patch(detail_path, headers=headers, json={"row_version": "2"}).status_code == 403
        )
    with factory.begin() as session:
        session.get(ProjectWorkspace, project.active_workspace_id).archived_at = utcnow()
    assert (
        client.get(detail_path).status_code == client.get(detail_path + "/usage").status_code == 200
    )
    rejected = client.patch(detail_path, json={"row_version": "2", "archived": True})
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "workspace_archived"
    wrong_workspace = detail_path.replace(str(project.active_workspace_id), "9007199254740993")
    assert client.get(wrong_workspace).status_code == 404
    assert client.get(wrong_workspace + "/usage").status_code == 404
    client.cookies.clear()
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("rename_mode", ["keep_text", "replace_script_mentions"])
def test_retired_subject_rename_modes_are_rejected_without_writes(documents_http, rename_mode):
    client, project, _factory = documents_http
    root = workspace_path(project)
    created = client.post(
        root + "/episodes",
        headers={"Idempotency-Key": "rename-episode"},
        json={"episodes_version": "1", "script": "林晚到来，林晚回头。", "outline": "林晚的大纲"},
    )
    assert created.status_code == 201, created.text
    episode = created.json()["episode"]
    subject = client.post(
        root + "/subjects",
        headers={"Idempotency-Key": "rename-subject"},
        json={"kind": "character", "name": "林晚"},
    ).json()
    detail_path = root + "/subjects/" + subject["id"]
    rejected = client.patch(
        detail_path,
        json={"row_version": "1", "name": "林晓", "rename_mode": rename_mode},
    )
    assert rejected.status_code == 422, rejected.text
    assert client.get(detail_path).json() == subject
    assert client.get(root + "/episodes/" + episode["id"]).json() == episode
    revisions = client.get(root + "/episodes/" + episode["id"] + "/script-revisions").json()[
        "items"
    ]
    assert revisions == []
