from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.pool import StaticPool

from short_drama.core.config import Settings
from short_drama.core.identity import token_hash
from short_drama.core.time import utcnow
from short_drama.db.session import session_factory
from short_drama.domain import (
    AIModelConfig,
    Episode,
    ProjectWorkspace,
    ShotScript,
    StoryDocument,
    WorkspaceSettings,
)
from short_drama.domain.identity.accounts.user import UserSession
from short_drama.main import create_app
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_workbench


@pytest.fixture
def documents_http():
    with generation_session(
        connect_args={"check_same_thread": False}, poolclass=StaticPool
    ) as session:
        project = new_workbench(session)
        factory = session_factory(session.get_bind())
        with factory.begin() as auth_session:
            auth_session.add(
                UserSession(
                    id=9,
                    user_id=1,
                    token_hash=token_hash("documents-cookie"),
                    csrf_hash=token_hash("documents-csrf"),
                    expires_at=utcnow() + timedelta(days=1),
                    created_at=utcnow(),
                )
            )
        app = create_app(
            Settings(
                _env_file=None,
                auth_enabled=True,
                agent_enabled=False,
                public_origin="https://testserver",
            )
        )
        app.state.session_factory = factory
        app.state.storage = None
        client = TestClient(app, base_url="https://testserver")
        try:
            client.cookies.set("sd_session", "documents-cookie")
            client.headers.update(
                {"Origin": "https://testserver", "X-CSRF-Token": "documents-csrf"}
            )
            yield client, project, factory
        finally:
            client.close()
            session.get_bind().dispose()


def workspace_path(project):
    return f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}"


def settings_body(read, **changes):
    return {"row_version": read["row_version"]} | changes


def test_get_defaults_is_read_only_and_uses_decimal_ids_and_utc(documents_http):
    client, project, factory = documents_http
    accessible = client.get(f"/api/v1/projects/{project.id}")
    assert accessible.status_code == 200, accessible.text
    writes = []

    def record_write(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    event.listen(factory.kw["bind"], "before_cursor_execute", record_write)
    try:
        settings = client.get(workspace_path(project) + "/settings")
        assert settings.status_code == 200, settings.text
        read = settings.json()
        assert read["workspace_id"] == str(project.active_workspace_id)
        assert int(read["workspace_id"]) > 2**53
        assert read["row_version"] == "1"
        assert {
            key: read[key]
            for key in read
            if key not in {"workspace_id", "created_at", "updated_at", "created_by", "updated_by"}
        } == {
            "origin": None,
            "source_text": "",
            "format": "single",
            "planned_episode_count": 1,
            "target_episode_duration_seconds": None,
            "aspect_ratio": "9:16",
            "genre": "",
            "visual_style": "",
            "audience_gender": "all",
            "audience_age": "young",
            "row_version": "1",
        }
        story = client.get(workspace_path(project) + "/story")
        assert story.status_code == 200, story.text
        assert story.json()["workspace_id"] == read["workspace_id"]
        assert story.json()["row_version"] == "1"
        for field in ("logline", "synopsis", "world_background", "global_outline"):
            assert story.json()[field] == ""
        for document in (read, story.json()):
            assert document["created_at"].endswith("Z")
            assert document["updated_at"].endswith("Z")
            assert document["created_by"] == document["updated_by"] == "1"
        assert writes == []
    finally:
        event.remove(factory.kw["bind"], "before_cursor_execute", record_write)


def test_settings_save_is_independent_and_no_change_keeps_token(documents_http):
    client, project, factory = documents_http
    path = workspace_path(project)
    old = client.get(path + "/settings")
    assert old.status_code == 200, old.text
    source = "  这是载入材料\n\r\n保留原文🙂  "
    saved = client.patch(
        path + "/settings",
        json=settings_body(
            old.json(),
            source_text=source,
            format="series",
            planned_episode_count=24,
            origin="novel",
        ),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["source_text"] == source
    assert saved.json()["row_version"] == "2"
    assert client.patch(path + "/settings", json=settings_body(saved.json())).json() == saved.json()
    changed_origin = client.patch(
        path + "/settings",
        json=settings_body(saved.json(), origin="script", source_text=source, format="single"),
    )
    assert changed_origin.status_code == 200, changed_origin.text
    assert changed_origin.json()["source_text"] == source
    assert changed_origin.json()["planned_episode_count"] == 1
    story = client.get(path + "/story").json()
    assert story["row_version"] == "1" and story["global_outline"] == ""
    with factory() as session:
        for model in (AIModelConfig, Episode, ShotScript):
            assert session.scalar(select(func.count()).select_from(model)) == 0
        assert session.get(ProjectWorkspace, project.active_workspace_id).episodes_version == 1
    stale = client.patch(path + "/settings", json=settings_body(old.json(), source_text="不应写入"))
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "entity_version_conflict"
    unchanged_stale = client.patch(
        path + "/settings", json=settings_body(changed_origin.json(), row_version="1")
    )
    assert unchanged_stale.status_code == 409, unchanged_stale.text
    assert unchanged_stale.json()["error"]["code"] == "entity_version_conflict"
    assert client.get(path + "/settings").json() == changed_origin.json()


def test_story_patch_preserves_unmentioned_fields_and_rejects_stale_version(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project)
    synopsis = client.patch(path + "/story", json={"row_version": "1", "synopsis": "  梗概\n"})
    assert synopsis.status_code == 200, synopsis.text
    outline = client.patch(
        path + "/story",
        json={"row_version": synopsis.json()["row_version"], "global_outline": "大纲"},
    )
    assert outline.status_code == 200, outline.text
    assert outline.json()["synopsis"] == "  梗概\n"
    assert outline.json()["global_outline"] == "大纲"
    stale = client.patch(
        path + "/story", json={"row_version": "1", "synopsis": "覆盖", "world_background": "覆盖"}
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "entity_version_conflict"
    unchanged_stale = client.patch(
        path + "/story", json={"row_version": "1", "global_outline": "大纲"}
    )
    assert unchanged_stale.status_code == 409, unchanged_stale.text
    assert unchanged_stale.json()["error"]["code"] == "entity_version_conflict"
    assert client.get(path + "/story").json() == outline.json()
    assert client.patch(path + "/story", json={"row_version": "3"}).json() == outline.json()
    assert (
        client.patch(path + "/story", json={"row_version": "3", "global_outline": "大纲"}).json()
        == outline.json()
    )
    cleared = client.patch(path + "/story", json={"row_version": "3", "synopsis": ""})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["synopsis"] == "" and cleared.json()["global_outline"] == "大纲"
    assert client.get(path + "/settings").json()["row_version"] == "1"


def test_patch_preserves_legacy_fields_and_long_source(documents_http):
    client, project, factory = documents_http
    path = workspace_path(project) + "/settings"
    with factory.begin() as session:
        row = session.get(WorkspaceSettings, project.active_workspace_id)
        row.target_episode_duration_seconds, row.genre = 90, "悬疑"
        row.audience_age, row.audience_gender = "senior", "female"
        row.origin, row.source_text, row.visual_style = "outline", "大纲\n" * 10000, "旧画风"
        row.format, row.planned_episode_count = "series", 180
    before = client.get(path).json()
    assert client.patch(path, json={"row_version": "1", "origin": "novel"}).status_code == 422
    saved = client.patch(path, json={"row_version": "1", "aspect_ratio": "16:9"})
    assert saved.status_code == 200, saved.text[:500]
    assert all(
        saved.json()[key] == value
        for key, value in before.items()
        if key not in {"aspect_ratio", "updated_at", "row_version"}
    )
    assert saved.json()["aspect_ratio"] == "16:9"


def test_versions_above_javascript_safe_integer_and_logline_boundary(documents_http):
    client, project, factory = documents_http
    path = workspace_path(project)
    version = 9007199254740993
    with factory.begin() as session:
        session.get(WorkspaceSettings, project.active_workspace_id).row_version = version
        session.get(StoryDocument, project.active_workspace_id).row_version = version
    old = client.get(path + "/settings")
    assert old.status_code == 200, old.text
    assert old.json()["row_version"] == "9007199254740993"
    saved = client.patch(
        path + "/settings", json=settings_body(old.json(), visual_style="写实电影")
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["row_version"] == "9007199254740994"
    story = client.patch(
        path + "/story", json={"row_version": str(version), "logline": "🙂" * 2000}
    )
    assert story.status_code == 200, story.text[:500]
    assert story.json()["row_version"] == "9007199254740994"
    assert story.json()["logline"] == "🙂" * 2000


def test_settings_patch_requires_version_and_rejects_retired_fields(documents_http):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/settings"
    for body in ({"origin": "idea"}, {"row_version": "1", "genre": "悬疑"}):
        assert client.patch(path, json=body).status_code == 422
    assert client.put(path, json={"row_version": "1"}).status_code == 405
    assert client.get(path).json()["row_version"] == "1"


@pytest.mark.parametrize(
    ("suffix", "field"),
    [
        ("settings", "source_text"),
        ("story", "synopsis"),
        ("story", "world_background"),
        ("story", "global_outline"),
    ],
)
def test_long_text_uses_utf8_byte_limit_and_rejections_do_not_partially_write(
    documents_http, suffix, field
):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/" + suffix
    old = client.get(path)
    assert old.status_code == 200, old.text
    boundary = "🙂" * (1024**2 // 4)
    payload = (
        settings_body(old.json(), **{field: boundary})
        if suffix == "settings"
        else {"row_version": old.json()["row_version"], field: boundary}
    )
    write = client.patch
    saved = write(path, json=payload)
    assert saved.status_code == 200, saved.text[:500]
    assert saved.json()[field] == boundary
    rejected = write(path, json=payload | {field: boundary + "a", "row_version": "2"})
    assert rejected.status_code == 422, rejected.text[:500]
    assert boundary not in rejected.text
    assert client.get(path).json() == saved.json()


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "unknown"},
        {"origin": "outline"},
        {"planned_episode_count": 101},
        {"planned_episode_count": 2.5},
        {"format": "series", "planned_episode_count": 1},
        {"format": "single", "planned_episode_count": 2},
        {"format": "unknown"},
        {"planned_episode_count": 0},
        {"planned_episode_count": 201},
        {"planned_episode_count": True},
        {"target_episode_duration_seconds": 0},
        {"target_episode_duration_seconds": 3601},
        {"target_episode_duration_seconds": 90.5},
        {"target_episode_duration_seconds": "90"},
        {"aspect_ratio": "1:1"},
        {"audience_gender": "unknown"},
        {"audience_age": "unknown"},
        {"genre": "字" * 121},
        {"visual_style": "字" * 121},
        {"source_text": None},
        {"row_version": True},
        {"row_version": "0"},
        {"row_version": str(2**64)},
        {"ending": "forged"},
    ],
)
def test_invalid_settings_are_atomic(documents_http, change):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/settings"
    old = client.get(path)
    assert old.status_code == 200, old.text
    rejected = client.patch(
        path, json=settings_body(old.json(), source_text="不能部分写入") | change
    )
    assert rejected.status_code == 422, rejected.text[:500]
    assert client.get(path).json() == old.json()


@pytest.mark.parametrize(
    "change", [{"logline": "字" * 2001}, {"synopsis": None}, {"character_bios": "forged"}]
)
def test_invalid_story_patch_is_atomic(documents_http, change):
    client, project, _factory = documents_http
    path = workspace_path(project) + "/story"
    old = client.get(path)
    assert old.status_code == 200, old.text
    rejected = client.patch(
        path, json={"row_version": "1", "global_outline": "不能部分写入"} | change
    )
    assert rejected.status_code == 422, rejected.text[:500]
    assert client.get(path).json() == old.json()


def test_documents_keep_cookie_origin_csrf_and_nested_scope_rules(documents_http):
    client, project, factory = documents_http
    path = workspace_path(project)
    old = client.get(path + "/settings")
    assert old.status_code == 200, old.text
    for headers in ({"Origin": "https://other.test"}, {"X-CSRF-Token": "wrong"}):
        assert (
            client.patch(
                path + "/settings", json=settings_body(old.json()), headers=headers
            ).status_code
            == 403
        )
        assert (
            client.patch(path + "/story", json={"row_version": "1"}, headers=headers).status_code
            == 403
        )
    with factory.begin() as session:
        session.get(ProjectWorkspace, project.active_workspace_id).archived_at = utcnow()
    assert client.get(path + "/settings").status_code == 200
    assert client.patch(path + "/settings", json=settings_body(old.json())).status_code == 409
    assert (
        client.patch(path + "/story", json={"row_version": "1", "logline": "只读"}).status_code
        == 409
    )
    wrong = path.replace(str(project.active_workspace_id), "9007199254740993")
    assert client.get(wrong + "/settings").status_code == 404
    assert client.get(wrong + "/story").status_code == 404
    client.cookies.clear()
    assert client.get(path + "/settings").status_code == 401
    assert client.get(path + "/story").status_code == 401


def test_retired_writing_and_candidate_routes_are_closed(documents_http):
    client, project, _factory = documents_http
    assert client.get(f"/api/v1/projects/{project.id}/writing").status_code == 404
    assert (
        client.put(
            f"/api/v1/projects/{project.id}/script",
            json={"script_id": None, "content_version": "1", "content": "legacy"},
        ).status_code
        == 404
    )
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/assistant/operations/{operation_id}/apply-script" not in paths
    assert "/api/v1/assets/{asset_id}/image-candidates" not in paths
    assert "/api/v1/assets/{asset_id}/image-candidates/upload" not in paths
