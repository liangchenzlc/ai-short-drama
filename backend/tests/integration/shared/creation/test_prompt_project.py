"""Admission and replay through the production router and disposable MySQL."""

import base64
import os
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select

from short_drama.agent.context.business_scope import assistant_invocation_locked
from short_drama.agent.resources.resolver import attachment_ref
from short_drama.agent.task.state import apply_inputs_locked
from short_drama.core.config import Settings
from short_drama.core.exceptions import WorkflowError
from short_drama.dao.assistant.tasks.task import AgentTaskDAO
from short_drama.db.session import session_factory
from short_drama.domain import (
    AIGenerationRecord,
    AIModelConfig,
    AsyncTask,
    Episode,
    MediaAsset,
    MediaFile,
    Project,
    ProjectCanvas,
    ProjectPromptUpload,
)
from short_drama.domain.assistant.context.context import AgentAttachment
from short_drama.domain.assistant.conversations.models import AgentConversation, AgentMessage
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask, AgentTaskInput
from short_drama.domain.creation.writing.settings.settings import WorkspaceSettings
from short_drama.main import create_app
from short_drama.schemas.assistant.operations.workspace import ReadStandardWorkspace
from short_drama.service.assistant.execution.scope import root_scope_locked
from short_drama.service.assistant.operations.invocation import BusinessInvocationService
from short_drama.service.assistant.operations.workspace import read_standard_workspace_locked
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.storage.minio import MinioStorage
from tests.integration.standard.assistant.test_business_invocations import scope_operation
from tests.integration.standard.identity.test_identity_collaboration import account
from tests.support.integration.identity import actor
from tests.support.model_config import ModelConfigFixture

pytestmark = pytest.mark.integration
URL = "/api/v1/projects/from-prompt"
KEY = {"Idempotency-Key": "home-test"}


@pytest.fixture
def prompt_identity(mysql_engine, db_session):
    settings = Settings(
        _env_file=None,
        auth_enabled=True,
        agent_enabled=True,
        auth_cookie_secure=False,
        public_origin="http://testserver",
        encryption_key=base64.b64encode(b"x" * 32).decode(),
    )
    factory = session_factory(mysql_engine)
    app = create_app(settings)
    app.state.session_factory, app.state.storage = factory, None
    return app, factory, settings


@pytest.fixture
def prompt_client(prompt_identity, db_session):
    client, user = account(prompt_identity, "home_owner")
    db_session.info["actor"] = actor(int(user["id"]))
    return client


def create_model(session, *, model_key="fixture", make_default=True):
    service = ModelConfigFixture(session)
    model = service.create(
        {
            "service_type": "text",
            "name": "Test assistant",
            "model_key": model_key,
            "provider": "compatible",
            "base_url": "https://model.invalid/v1",
        }
    )
    return service.set_default(model.id, model.row_version) if make_default else model


def submit(client, payload, headers=KEY):
    return client.post(URL, json=payload, headers=headers)


def stage(client, name, body):
    response = client.post(f"{URL}/uploads", files={"file": (name, body)})
    assert response.status_code == 201, response.text
    return response.json()["upload_id"]


def agent_payload(model, prompt):
    return {
        "prompt": prompt,
        "workspace_mode": "infinite_canvas",
        "canvas_kind": "agent",
        "model_config_id": str(model.id),
    }


def drama_settings(origin="idea", style="", count=1, aspect="9:16"):
    return {
        "origin": origin,
        "visual_style": style,
        "aspect_ratio": aspect,
        "format": "single" if count == 1 else "series",
        "planned_episode_count": count,
    }


@pytest.mark.parametrize("count", [None, 1, 2, 24, 100])
def test_creates_target_and_one_message_and_replays(prompt_client, db_session, count):
    model = create_model(db_session)
    text = "  🌕！ “一二三四五六七八九十甲乙丙丁戊己庚”\n第二段  "
    payload = (
        agent_payload(model, text)
        if count is None
        else {
            "prompt": text,
            "workspace_mode": "standard",
            "model_config_id": str(model.id),
            "settings": drama_settings(
                origin=None if count == 1 else "idea",
                count=count,
                aspect="9:16" if count == 1 else "16:9",
            ),
        }
    )
    assert prompt_client.get(URL, headers=KEY).status_code == 404
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["destination"] == ("canvas_agent" if count is None else "short_drama")
    assert prompt_client.get(URL, headers=KEY).json() == receipt
    assert submit(prompt_client, payload).json() == receipt
    assert submit(prompt_client, {**payload, "prompt": text + "结尾"}).status_code == 409

    with db_session.begin():
        for table in (Project, AgentConversation, AgentMessage, AgentTask, AgentRun):
            assert db_session.scalar(select(func.count()).select_from(table)) == 1
        project = db_session.get(Project, int(receipt["project_id"]))
        conversation = db_session.get(AgentConversation, int(receipt["conversation_id"]))
        if count is None:
            assert project.name == conversation.title == "🌕 一二三四五六七八九十甲乙丙丁"
        else:
            assert project.name == "未命名项目"
            assert conversation.title == "新对话"
        message = db_session.get(AgentMessage, int(receipt["message_id"]))
        assert message.seq == 1 and message.role == "user" and message.content == text
        task = db_session.get(AgentTask, message.task_id)
        assert task.execution_target["project_id"] == receipt["project_id"]
        assert db_session.scalar(select(AgentRun.model_config_id)) == model.id
        if count is None:
            canvas = db_session.scalar(
                select(ProjectCanvas).where(ProjectCanvas.project_id == project.id)
            )
            assert canvas.title == project.name
            assert (
                task.execution_target["canvas_id"]
                == receipt["canvas_source_key"]
                == canvas.source_key
            )
        else:
            workspace = int(receipt["workspace_id"])
            settings = db_session.get(WorkspaceSettings, workspace)
            assert {key: getattr(settings, key) for key in payload["settings"]} == payload[
                "settings"
            ]
            assert project.active_workspace_id == workspace
            episodes = db_session.scalars(select(Episode).order_by(Episode.position)).all()
            assert [item.position for item in episodes] == [1]
            assert {item.workspace_id for item in episodes} == {workspace}
            assert task.execution_target.get("episode_id") is None

    if count is None:
        document = prompt_client.get(canvas_document_url(prompt_client, receipt) + "/my-document")
        assert document.status_code == 200, document.text
        assert document.json()["source_document"]["nodes"] == []


def test_first_run_uses_selected_model_without_changing_default(prompt_client, db_session):
    default_model = create_model(db_session)
    selected = create_model(db_session, model_key="selected", make_default=False)
    payload = {
        "prompt": "列车穿过晨雾",
        "workspace_mode": "infinite_canvas",
        "model_config_id": str(selected.id),
        "canvas_kind": "agent",
    }
    unavailable = submit(prompt_client, {**payload, "model_config_id": "1"})
    assert unavailable.status_code == 422
    assert unavailable.json()["error"]["code"] == "agent_model_unavailable"
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    assert submit(prompt_client, payload).json() == response.json()
    conflict = submit(prompt_client, {**payload, "model_config_id": str(default_model.id)})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(Project)) == 1
        run = db_session.scalar(select(AgentRun))
        assert run.trigger_message_id == int(response.json()["message_id"])
        assert run.model_config_id == selected.id
        assert (
            db_session.scalar(select(AIModelConfig.id).where(AIModelConfig.is_default == 1))
            == default_model.id
        )


def test_rejected_inputs_do_not_create_a_partial_project(prompt_client, db_session):
    payload = {
        "prompt": "按这段故事创作",
        "workspace_mode": "standard",
        "model_config_id": "1",
        "settings": drama_settings(count=2),
    }
    for invalid in (1, 101):
        payload["settings"]["planned_episode_count"] = invalid
        assert submit(prompt_client, payload).status_code == 422
    payload["settings"]["planned_episode_count"] = 2
    response = submit(prompt_client, payload)
    assert response.json()["error"]["code"] == "agent_model_unavailable"
    payload["model_config_id"] = str(create_model(db_session).id)
    assert (
        submit(prompt_client, {**payload, "upload_ids": [str(i) for i in range(1, 14)]}).status_code
        == 422
    )
    assert submit(prompt_client, {**payload, "upload_ids": ["123"]}).status_code == 422
    requirements_only = {**payload, "settings": drama_settings("novel"), "prompt": "保留原结局"}
    refused = submit(prompt_client, requirements_only)
    assert refused.status_code == 422
    assert "请上传或粘贴创作原文" in refused.text
    assert prompt_client.get(URL, headers=KEY).status_code == 404
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(Project)) == 0


def test_concurrent_replay_is_private_and_archived_receipt_stays_consumed(
    prompt_identity,
    prompt_client,
    db_session,
):
    payload = agent_payload(create_model(db_session), "列车穿过晨雾")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit, prompt_client, payload) for _ in range(2)]
        first, second = (future.result(timeout=30) for future in futures)
    assert first.status_code == second.status_code == 201, (first.text, second.text)
    assert first.json() == second.json()
    other, _ = account(prompt_identity, "home_other")
    assert other.get(URL, headers=KEY).status_code == 404
    project = f"/api/v1/projects/{first.json()['project_id']}"
    assert prompt_client.delete(project, params={"row_version": "1"}).status_code == 204
    assert prompt_client.get(URL, headers=KEY).status_code == 410
    assert submit(prompt_client, payload).status_code == 410


def test_replaced_drama_workspace_makes_receipt_unavailable(prompt_client, db_session):
    payload = {
        "prompt": "列车穿过晨雾",
        "workspace_mode": "standard",
        "model_config_id": str(create_model(db_session).id),
        "settings": drama_settings(),
    }
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    project_path = f"/api/v1/projects/{receipt['project_id']}"
    workspace_id = receipt["workspace_id"]
    settings = prompt_client.get(f"{project_path}/workspaces/{workspace_id}/settings").json()
    replaced = prompt_client.post(
        f"{project_path}/workspaces",
        headers={"Idempotency-Key": "replace-home-workspace"},
        json={
            "project_row_version": prompt_client.get(project_path).json()["row_version"],
            "active_workspace_id": workspace_id,
            "settings_row_version": settings["row_version"],
            "archive_current": True,
        },
    )
    assert replaced.status_code == 201, replaced.text
    assert replaced.json()["project"]["active_workspace_id"] != workspace_id
    for unavailable in (prompt_client.get(URL, headers=KEY), submit(prompt_client, payload)):
        assert unavailable.status_code == 410, unavailable.text
        assert unavailable.json()["error"]["code"] == "prompt_destination_unavailable"
    with db_session.begin():
        for table in (Project, AgentMessage, AgentTask):
            assert db_session.scalar(select(func.count()).select_from(table)) == 1


def test_skills_count_explicit_selections_by_account_and_mode_before_pagination(
    prompt_identity,
    prompt_client,
    db_session,
):
    model = create_model(db_session)

    def create_skill(name, client=prompt_client):
        result = client.post(
            "/api/v1/agent/skills",
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "name": name,
                "slug": f"method-{name[-1]}",
                "description": "整理用户的创作材料。",
                "instructions": "先核对明确约束。",
                "modes": ["standard", "infinite_canvas"],
            },
        )
        assert result.status_code == 201, result.text
        return result.json()

    selected, default_first, default_second = [create_skill(f"方法 {i}") for i in range(3)]
    page = "/api/v1/agent/skills?mode=infinite_canvas&enabled=true&compatible_only=true&limit=1"
    assert prompt_client.get(page).json()["items"][0]["id"] == default_second["id"]
    payload = {
        "prompt": "整理车站构思",
        "workspace_mode": "infinite_canvas",
        "canvas_kind": "agent",
        "model_config_id": str(model.id),
        "skill": {
            "id": selected["id"],
            "content_version": selected["content_version"],
        },
    }
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    assert submit(prompt_client, payload).json() == response.json()
    with db_session.begin():
        skills = db_session.scalar(select(AgentTaskInput.payload))["selected_skills"]
        assert [item["id"] for item in skills] == [selected["id"]]
        assert str(skills[0]["content_version"]) == selected["content_version"]
        assert AgentTaskDAO(db_session).skill_usage(
            db_session.info["actor"].user_id, "infinite_canvas"
        ) == {selected["id"]: 1}
    assert (
        prompt_client.get(page + "&order_by_usage=true").json()["items"][0]["id"] == selected["id"]
    )
    assert (
        prompt_client.get(page + "&order_by_usage=true&offset=1").json()["items"][0]["id"]
        == default_second["id"]
    )
    assert (
        prompt_client.get(
            page.replace("infinite_canvas", "standard") + "&order_by_usage=true"
        ).json()["items"][0]["id"]
        == default_second["id"]
    )
    other, _ = account(prompt_identity, "home_other")
    assert other.get(page + "&order_by_usage=true").json()["items"] == []
    stale = {**payload, "skill": {**payload["skill"], "content_version": "2"}}
    assert (
        submit(prompt_client, stale, headers={"Idempotency-Key": "stale-skill"}).status_code == 409
    )
    assert default_first["id"] != default_second["id"]


@pytest.fixture
def prompt_minio(prompt_identity):
    key = os.environ.get("PROMPT_TEST_MINIO_ACCESS_KEY")
    if not key:
        pytest.skip("Configure the disposable local MinIO acceptance fixture")
    app, _, settings = prompt_identity
    prefix = "home-test-" + uuid4().hex
    buckets = {f"minio_{kind}_bucket": f"{prefix}-{kind}" for kind in ("image", "video", "audio")}
    local = Settings.model_validate(
        {
            **settings.model_dump(),
            **buckets,
            "minio_endpoint": os.environ.get("PROMPT_TEST_MINIO_ENDPOINT", "127.0.0.1:9000"),
            "minio_access_key": key,
            "minio_secret_key": os.environ["PROMPT_TEST_MINIO_SECRET_KEY"],
        }
    )
    storage = app.state.storage = MinioStorage(local)
    app.state.settings = local
    owned = []
    try:
        for bucket in buckets.values():
            storage.client.make_bucket(bucket)
            owned.append(bucket)
        yield storage, owned
    finally:
        for bucket in owned:
            for item in storage.client.list_objects(bucket, recursive=True):
                storage.client.remove_object(bucket, item.object_name)
            storage.client.remove_bucket(bucket)
        storage.close()


def sample_files(tmp_path):
    image, background, audio = BytesIO(), BytesIO(), BytesIO()
    Image.new("RGB", (96, 96), (25, 55, 110)).save(image, "PNG")
    Image.new("RGB", (96, 96), (110, 55, 25)).save(background, "PNG")
    with wave.open(audio, "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(8000))
    video = tmp_path / "platform.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=96x96:r=12:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=16000:cl=mono",
            "-shortest",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    return {
        "站台.png": image.getvalue(),
        "背景.png": background.getvalue(),
        "环境.wav": audio.getvalue(),
        "片段.mp4": video.read_bytes(),
        "线索.markdown": "# 线索\n编号 301".encode(),
        "对白.txt": b"Evening train",
    }


def test_originals_and_cross_project_references_use_the_same_owned_media(
    prompt_minio,
    prompt_identity,
    prompt_client,
    db_session,
    tmp_path,
):
    model = create_model(db_session)
    data = sample_files(tmp_path)
    ids = [stage(prompt_client, name, body) for name, body in data.items()]
    canvas = {**agent_payload(model, "雨夜的站台"), "upload_ids": ids}
    result = submit(prompt_client, canvas)
    assert result.status_code == 201, result.text
    origin = result.json()
    assert submit(prompt_client, canvas).json() == origin
    assert submit(prompt_client, {**canvas, "upload_ids": ids[:-1]}).status_code == 409
    root = "/api/v1/media-library/items"
    query = {"project_id": origin["project_id"], "uploads_only": "true"}
    assets = prompt_client.get(root, params=query).json()["items"]
    assert {item["media_type"] for item in assets} == {"image", "video", "audio", "document"}
    assert prompt_client.get(root, params={"project_id": origin["project_id"]}).json()["total"] == 4
    by_name = {item["name"]: item for item in assets}
    photo, background = by_name["站台.png"], by_name["背景.png"]
    for item in assets:
        original = prompt_client.get(f"{root}/{item['asset_id']}/download", follow_redirects=False)
        assert original.status_code == 307
        download = httpx.get(original.headers["location"], trust_env=False, timeout=10)
        assert download.content == data[item["name"]]
        assert download.headers["content-disposition"].startswith("attachment;")

    # Generated media can have a library name but no original filename.
    with db_session.begin():
        for item in (photo, background):
            db_session.get(MediaFile, int(item["media_id"])).original_name = ""
    character_token, background_token = "@女主", "@" + "夜" * 255 + " (2)"
    drama = {
        "prompt": f"参考 {character_token} 的角色和 {background_token} 的背景创作",
        "workspace_mode": "standard",
        "model_config_id": str(model.id),
        "settings": drama_settings(),
        "media_attachment_ids": [photo["media_id"]],
        "media_references": [
            {"media_id": photo["media_id"], "token": character_token},
            {"media_id": background["media_id"], "token": background_token},
        ],
    }
    key = {"Idempotency-Key": "reference-project"}
    only_mentions = {**drama, "prompt": f"{character_token} {background_token}"}
    assert submit(prompt_client, only_mentions, headers=key).status_code == 422
    referenced = submit(prompt_client, drama, headers=key)
    assert referenced.status_code == 201, referenced.text
    other, user = account(prompt_identity, "home_other")
    with prompt_identity[1]() as session:
        session.info["actor"] = actor(int(user["id"]))
        other_model = create_model(session)
    denied = submit(other, {**drama, "model_config_id": str(other_model.id)}, headers=key)
    assert (
        denied.status_code == 422
        and denied.json()["error"]["code"] == "prompt_reference_unavailable"
    )
    assert other.get(root, params=query).json()["total"] == 0
    assert (
        other.get(f"{root}/{photo['asset_id']}/download", follow_redirects=False).status_code == 404
    )
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(MediaAsset)) == len(data)
        uploads = db_session.scalars(
            select(AgentAttachment).where(
                AgentAttachment.conversation_id == int(origin["conversation_id"])
            )
        ).all()
        assert {item.name: item.checksum_sha256 for item in uploads} == {
            name: sha256(body).hexdigest() for name, body in data.items()
        }
        assert all(
            item.attached_message_id == int(origin["message_id"]) and item.media_id
            for item in uploads
        )
        assert {item.text_content for item in uploads if item.kind == "text"} == {
            "# 线索\n编号 301",
            "Evening train",
        }
        message = db_session.get(AgentMessage, int(referenced.json()["message_id"]))
        assert message.content == drama["prompt"]
        expected = {item["media_id"]: item["token"] for item in drama["media_references"]}
        assert {item["media_id"]: item["name"] for item in message.references} == expected
        frozen = db_session.scalar(
            select(AgentTaskInput.payload).where(AgentTaskInput.message_id == message.id)
        )["attachments"]
        assert len(frozen) == len(expected)
        for item in frozen:
            attachment = db_session.get(AgentAttachment, int(item["id"]))
            original = db_session.get(MediaFile, attachment.media_id)
            assert attachment.attached_message_id == message.id
            assert (
                original.project_id == int(origin["project_id"]) and original.scope_user_id is None
            )
            resource = attachment_ref(item)
            assert resource.uri == original.storage_locator
            assert resource.metadata["name"] == expected[str(original.id)]


def test_failed_admission_preserves_ready_upload_and_does_not_claim_other_users_upload(
    prompt_minio,
    prompt_identity,
    prompt_client,
    db_session,
    monkeypatch,
):
    model = create_model(db_session)
    upload = stage(prompt_client, "note.txt", b"notes")
    bad = prompt_client.post(f"{URL}/uploads", files={"file": ("invalid.pdf", b"invalid")})
    assert bad.status_code == 422
    payload = {**agent_payload(model, "新建"), "upload_ids": [upload]}
    other, _ = account(prompt_identity, "home_other")
    denied = submit(other, payload)
    assert (
        denied.status_code == 422 and denied.json()["error"]["code"] == "prompt_upload_unavailable"
    )

    def fail(*args, **kwargs):
        raise WorkflowError("test_admission_failure", "拒绝新建", 422)

    with monkeypatch.context() as patch:
        patch.setattr(AssistantTaskService, "send_task_message_locked", fail)
        response = submit(prompt_client, payload)
        assert response.json()["error"]["code"] == "test_admission_failure", response.text
        assert prompt_client.get(URL, headers=KEY).status_code == 404
    storage, buckets = prompt_minio
    assert (
        sum(len(list(storage.client.list_objects(bucket, recursive=True))) for bucket in buckets)
        == 1
    )
    with db_session.begin():
        for table in (Project, AgentConversation, AgentAttachment, MediaAsset, MediaFile):
            assert db_session.scalar(select(func.count()).select_from(table)) == 0
        assert db_session.get(ProjectPromptUpload, int(upload)) is not None
    retry = submit(prompt_client, payload)
    assert retry.status_code == 201, retry.text
    with db_session.begin():
        assert db_session.get(ProjectPromptUpload, int(upload)) is None


@pytest.mark.parametrize(
    ("origin", "style", "pasted", "requirements", "with_file"),
    [
        ("novel", "国风水墨", "", "", True),
        ("script", "", "第一幕　内景\n雨声。", "保留原结局并缩短对白", True),
        ("novel", "", "第一章\n她忘了带车票。", "", False),
    ],
)
def test_document_source_is_readable_and_is_not_sent_as_first_message(
    prompt_minio,
    prompt_identity,
    prompt_client,
    db_session,
    origin,
    style,
    pasted,
    requirements,
    with_file,
):
    model = create_model(db_session)
    full = "# 开端\n" + "小城记忆\n" * 8000 + "结尾标记"
    source_ids = [stage(prompt_client, "原文.markdown", full.encode())] if with_file else []
    payload = {
        "prompt": requirements,
        "source_text": pasted,
        "workspace_mode": "standard",
        "settings": drama_settings(origin, style, count=7, aspect="16:9"),
        "model_config_id": str(model.id),
        "source_upload_ids": source_ids,
    }
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["destination"] == "short_drama"
    path = f"/api/v1/projects/{receipt['project_id']}/workspaces/{receipt['workspace_id']}/settings"
    settings = prompt_client.get(path).json()
    assert {key: settings[key] for key in payload["settings"]} == payload["settings"]
    expected = "\n\n".join(filter(None, [pasted, full if with_file else ""]))
    assert settings["source_text"] == expected
    with db_session.begin():
        message = db_session.get(AgentMessage, int(receipt["message_id"]))
        assert "完整创作原文" in message.content and "结尾标记" not in message.content
        if pasted:
            assert pasted not in message.content
        if requirements:
            assert message.content.endswith(requirements) and requirements not in expected
        elif with_file:
            assert "原文.markdown" in message.content
        task = db_session.get(AgentTask, message.task_id)
        assert task.effective_state["standard_workspace_scope"]
        assert task.execution_target["workspace_id"] == receipt["workspace_id"]

        if not pasted:
            conversation = db_session.get(AgentConversation, task.conversation_id)
            run = db_session.scalar(select(AgentRun).where(AgentRun.task_id == task.id))
            root = root_scope_locked(db_session, run)
            assert apply_inputs_locked(db_session, conversation, task, run)
    if pasted:
        return

    tool = "workbench__read_standard_workspace"
    operation_id = scope_operation(
        prompt_identity[1], SimpleNamespace(run=run, task=task), root.id, tool
    )
    with db_session.begin():
        authority = assistant_invocation_locked(
            db_session, conversation, task, run, db_session.get(AgentOperation, operation_id)
        )
        assert authority.scope.standard_workspace_scope
        for offset in (0, len(expected) - 8):
            result = BusinessInvocationService(db_session).execute_locked(
                authority,
                tool,
                ReadStandardWorkspace(
                    project_id=receipt["project_id"],
                    workspace_id=receipt["workspace_id"],
                    query={"kind": "workspace_context"},
                    character_offset=offset,
                    character_limit=128,
                ),
                read_standard_workspace_locked,
                mutating=False,
            )
            assert result["settings"]["source_text"] == expected[offset : offset + 128]
            assert result["text_pages"]["settings.source_text"] == {
                "offset": offset,
                "next_offset": 128 if offset == 0 else None,
                "total_characters": len(expected),
            }


def create_media_model(session, kind, *, settings):
    name, protocol = {
        "image": ("gpt-image-1", "openai-image"),
        "video": ("doubao-seedance-1-0-pro-250528", "volcengine-ark-video"),
        "audio": ("gpt-4o-mini-tts", "openai-audio"),
    }[kind]
    return ModelConfigFixture(session, settings=settings).create(
        {
            "service_type": kind,
            "model_key": name,
            "name": f"原生{kind}模型",
            "provider": "ark" if kind == "video" else "openai",
            "apikey": "fixture-only-placeholder",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3"
            if kind == "video"
            else "https://api.openai.com/v1",
            "runtime_profile": {"version": 1, "api_format": "openai", "protocol": protocol},
        }
    )


def canvas_document_url(client, receipt):
    root = f"/api/v1/projects/{receipt['project_id']}"
    project = client.get(root)
    assert project.status_code == 200, project.text
    return f"{root}/canvases/{project.json()['primary_canvas_id']}"


@pytest.mark.parametrize("kind", ["image", "video", "audio"])
def test_native_node_and_selected_model_survive_replay_without_agent(
    prompt_client, db_session, kind, prompt_identity
):
    model = create_media_model(db_session, kind, settings=prompt_identity[2])
    directory = prompt_client.get("/api/v1/canvas-runtime/workspace/model-config")
    assert directory.status_code == 200, directory.text
    matching = next(item for item in directory.json()["models"] if item["id"] == str(model.id))
    assert matching["direct_generation"] and matching["service_type"] == kind
    payload = {**agent_payload(model, "雨后的车站\n第二行"), "canvas_kind": kind}
    rejected = submit(
        prompt_client, {**payload, "canvas_kind": "image" if kind != "image" else "video"}
    )
    assert (
        rejected.status_code == 422
        and rejected.json()["error"]["code"] == "prompt_model_unavailable"
    )
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["destination"] == "canvas_node"
    assert (
        prompt_client.get(URL, headers=KEY).json()
        == receipt
        == submit(prompt_client, payload).json()
    )
    document = prompt_client.get(canvas_document_url(prompt_client, receipt) + "/my-document")
    assert document.status_code == 200, document.text
    [node] = document.json()["source_document"]["nodes"]
    assert node["type"] == kind and node["id"] == receipt["node_id"]
    assert node["metadata"]["prompt"] == payload["prompt"]
    assert node["metadata"]["model"] == f"host-{model.id}::{model.model_key}"
    assert not node["metadata"].get("content")
    with db_session.begin():
        for table, count in (
            (Project, 1),
            (AgentConversation, 0),
            (AgentMessage, 0),
            (AgentRun, 0),
            (AsyncTask, 0),
        ):
            assert db_session.scalar(select(func.count()).select_from(table)) == count


def test_upload_reference_uses_prepared_owner_and_becomes_one_assistant_attachment(
    prompt_minio, prompt_identity, prompt_client, db_session
):
    upload_id = stage(prompt_client, "节奏.txt", "加速第二幕。".encode())
    model = create_model(db_session)
    payload = {
        **agent_payload(model, "参考 @节奏.txt 改写。"),
        "media_references": [{"upload_id": upload_id, "token": "@节奏.txt"}],
    }
    other, _ = account(prompt_identity, "home_upload_reference_other")
    invalid = submit(other, payload)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "prompt_upload_unavailable"
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    with db_session.begin():
        receipt = response.json()
        message = db_session.get(AgentMessage, int(receipt["message_id"]))
        assert message.content == payload["prompt"]
        [attachment] = db_session.scalars(select(AgentAttachment)).all()
        assert attachment.input_metadata["reference_token"] == "@节奏.txt"
        assert attachment.text_content == "加速第二幕。"
        assert db_session.scalar(select(func.count()).select_from(MediaFile)) == 1
        assert db_session.get(ProjectPromptUpload, int(upload_id)) is None


@pytest.mark.parametrize("from_library", [True, False])
def test_native_node_uses_private_inputs_and_a_dual_channel_media_is_saved_once(
    prompt_minio,
    prompt_identity,
    prompt_client,
    db_session,
    from_library,
):
    image = BytesIO()
    Image.new("RGB", (96, 96), (30, 60, 90)).save(image, "PNG")
    raw = image.getvalue()
    upload_id = stage(prompt_client, "夜景.png", raw)
    if from_library:
        original = submit(
            prompt_client,
            {**agent_payload(create_model(db_session), "保留原件"), "upload_ids": [upload_id]},
            headers={"Idempotency-Key": "seed"},
        )
        assert original.status_code == 201, original.text
        library = prompt_client.get(
            "/api/v1/media-library/items", params={"project_id": original.json()["project_id"]}
        ).json()
        [media] = library["items"]
        identity = {"media_id": media["media_id"]}
        attachments = {"media_attachment_ids": [media["media_id"]]}
    else:
        identity = {"upload_id": upload_id}
        attachments = {"upload_ids": [upload_id]}
    model = create_media_model(db_session, "image", settings=prompt_identity[2])
    payload = {
        **agent_payload(model, "请参考 @夜景 两次 @夜景"),
        **attachments,
        "canvas_kind": "image",
        "media_references": [{**identity, "token": "@夜景"}],
    }
    response = submit(prompt_client, payload)
    assert response.status_code == 201, response.text
    receipt = response.json()
    path = canvas_document_url(prompt_client, receipt)
    private = prompt_client.get(path + "/my-document").json()["source_document"]
    nodes = {item["id"]: item for item in private["nodes"]}
    target = nodes.pop(receipt["node_id"])
    [source] = nodes.values()
    assert target["metadata"]["homeInputs"] == {
        "attachments": [source["id"]],
        "references": {"@夜景": source["id"]},
    }
    [edge] = private["connections"]
    assert (edge["fromNodeId"], edge["toNodeId"]) == (source["id"], target["id"])
    file_url = source["metadata"]["content"]
    shared = prompt_client.get(path).json()["source_document"]
    assert file_url not in str(shared) and "@夜景" not in str(shared)
    read = prompt_client.get(file_url, follow_redirects=False)
    assert read.status_code in {200, 307}, read.text
    assert (
        read.content
        if read.status_code == 200
        else httpx.get(read.headers["location"], trust_env=False).content
    ) == raw
    other, _ = account(prompt_identity, "home_private_other")
    assert other.get(file_url, follow_redirects=False).status_code == 404
    assert other.get(path + "/my-document").status_code == 404
    with db_session.begin():
        [asset_media_id] = db_session.scalars(select(MediaAsset.media_id)).all()
        assert asset_media_id == (
            int(identity["media_id"]) if from_library else int(file_url.split("/")[-2])
        )
        assert db_session.scalar(select(func.count()).select_from(MediaFile)) == 1 + int(
            from_library
        )


def test_audio_upload_validation_and_reference_incompatibility(
    prompt_minio, prompt_client, db_session, prompt_identity
):
    model = create_media_model(db_session, "audio", settings=prompt_identity[2])
    invalid_image = prompt_client.post(
        f"{URL}/uploads", files={"file": ("误标.png", b"not an image")}
    )
    assert invalid_image.status_code == 422, invalid_image.text
    invalid_text = prompt_client.post(f"{URL}/uploads", files={"file": ("乱码.txt", b"\xff")})
    assert invalid_text.status_code == 422
    assert invalid_text.json()["error"]["message"] == "原文须使用 UTF-8 或 GB18030 编码"
    audio = BytesIO()
    with wave.open(audio, "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(2 * 8000 * 121))
    long_audio = prompt_client.post(
        f"{URL}/uploads", files={"file": ("过长.wav", audio.getvalue())}
    )
    assert long_audio.status_code == 422 and "120" in long_audio.json()["error"]["message"]
    audio = BytesIO()
    with wave.open(audio, "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(16000))
    upload_id = stage(prompt_client, "雨声.wav", audio.getvalue())
    seed = submit(
        prompt_client,
        {
            **agent_payload(create_model(db_session), "保留原声"),
            "upload_ids": [upload_id],
        },
        headers={"Idempotency-Key": "seed-audio"},
    )
    assert seed.status_code == 201, seed.text
    [clip] = prompt_client.get(
        "/api/v1/media-library/items", params={"media_type": "audio"}
    ).json()["items"]
    payload = {**agent_payload(model, "朗读文字，并参考 @雨声"), "canvas_kind": "audio"}
    failed = submit(
        prompt_client,
        {**payload, "media_references": [{"media_id": clip["media_id"], "token": "@雨声"}]},
    )
    assert (
        failed.status_code == 422 and failed.json()["error"]["code"] == "prompt_reference_modality"
    )
    assert prompt_client.get(URL, headers=KEY).status_code == 404
    assert submit(prompt_client, {**payload, "prompt": "朗读文字"}).status_code == 201
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(Project)) == 2
        assert db_session.scalar(select(func.count()).select_from(AsyncTask)) == 0


def test_native_generation_admission_uses_versioned_skill_not_editable_prompt(
    prompt_client, db_session, prompt_identity
):
    model = create_media_model(db_session, "image", settings=prompt_identity[2])
    instructions = "检查主光和轮廓。"
    skill = prompt_client.post(
        "/api/v1/agent/skills",
        headers={"Idempotency-Key": "home-light-skill"},
        json={
            "slug": "home-light-skill",
            "name": "主光",
            "description": "检查构图",
            "instructions": instructions,
            "modes": ["infinite_canvas"],
        },
    )
    assert skill.status_code == 201, skill.text
    chosen = {key: skill.json()[key] for key in ("id", "content_version")}
    text = "给窗边的植物画出轮廓。"
    payload = {**agent_payload(model, text), "canvas_kind": "image", "skill": chosen}
    stale = submit(prompt_client, {**payload, "skill": {**chosen, "content_version": "2"}})
    assert stale.status_code == 409, stale.text
    created = submit(prompt_client, payload)
    assert created.status_code == 201, created.text
    receipt = created.json()
    path = canvas_document_url(prompt_client, receipt)
    [node] = prompt_client.get(path + "/my-document").json()["source_document"]["nodes"]
    assert node["metadata"]["homeSkill"] == chosen and node["metadata"]["prompt"] == text
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(AsyncTask)) == 0
    result = prompt_client.post(
        "/api/v1/canvas-runtime/tasks",
        headers={
            "X-Canvas-Actor": str(db_session.info["actor"].user_id),
        },
        json={
            "projectId": receipt["canvas_source_key"],
            "type": "canvas_image",
            "operation": "image",
            "prompt": text,
            "model": model.model_key,
            "logicalModelId": str(model.id),
            "input": {
                "mode": "image",
                "prompt": text,
                "config": {"count": "1", "size": "1:1"},
                "metadata": {
                    "nodeId": node["id"],
                    "sourceNodeId": node["id"],
                    "clientOperationId": "home-skill-admission",
                },
            },
        },
    )
    assert result.status_code == 202, result.text
    with db_session.begin():
        frozen = db_session.scalar(select(AIGenerationRecord.request_data))
        assert (
            frozen["canvas_request"]["input"]["prompt"] == f"{text}\n\n【创作技能】\n{instructions}"
        )
    [saved] = prompt_client.get(path + "/my-document").json()["source_document"]["nodes"]
    assert saved["metadata"]["prompt"] == text


def test_idea_discussion_keeps_project_unnamed_when_conversation_title_fails(
    prompt_identity, prompt_client, db_session
):
    from short_drama.agent.gateway.contracts import AgentGatewayError
    from tests.integration.standard.assistant.test_agent_runtime import runtime_for
    from tests.support.assistant_runtime import RuntimeTransport

    _, factory, settings = prompt_identity
    idea = "药剂师收到明天的处方，只聊这个点子。"
    model = create_model(db_session)
    response = submit(
        prompt_client,
        {
            "prompt": idea,
            "workspace_mode": "standard",
            "settings": drama_settings(),
            "model_config_id": str(model.id),
        },
    )
    assert response.status_code == 201, response.text
    receipt = response.json()
    with factory() as session:
        run = session.scalar(select(AgentRun))

    def unavailable(_body):
        raise AgentGatewayError("agent_provider_unknown", requests=1, accepted_unknown=True)

    transport = RuntimeTransport(
        [{"text": '{"action":"read"}'}, {"text": "可以让处方成为倒计时。"}], title_reply=unavailable
    )
    runtime_for(factory, settings, transport).execute(run.id, run.message_version)
    with factory() as session:
        assert session.get(AgentRun, run.id).status == "succeeded"
        assert session.get(Project, int(receipt["project_id"])).name == "未命名项目"
        assert session.get(AgentConversation, int(receipt["conversation_id"])).title == "新对话"
        assert len(transport.requests) == len(transport.main_requests) + 1


@pytest.mark.parametrize("explicit", [False, True])
def test_short_drama_launch_saves_idea_and_completes_the_same_conversation(
    prompt_identity, prompt_client, db_session, explicit, monkeypatch
):
    import json

    from short_drama.domain import AIGenerationRecord, ShotScript, StoryDocument
    from tests.integration.standard.assistant.test_agent_runtime import runtime_for
    from tests.support.assistant_runtime import RuntimeTransport, calls, tool_result

    _, factory, settings = prompt_identity
    model = create_model(db_session)
    idea = "药剂师收到明天的处方。"
    prompt = idea + "整理梗概、拆成 5 集，再写第一集。"
    admitted = submit(
        prompt_client,
        {
            "prompt": prompt,
            "workspace_mode": "standard",
            "model_config_id": str(model.id),
            "settings": drama_settings(origin=None, count=12 if explicit else 1),
            "format_explicit": explicit,
            "count_explicit": explicit,
        },
    )
    assert admitted.status_code == 201, admitted.text
    admission = admitted.json()
    pid, wid = admission["project_id"], admission["workspace_id"]
    target = {"project_id": pid, "workspace_id": wid}
    reader, writer = "workbench__read_standard_workspace", "workbench__apply_standard_patch"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Episode)) == 1
        first_id = str(session.scalar(select(Episode.id)))
        first = session.scalar(select(AgentRun))
        assert first.trigger_message_id == int(admission["message_id"])
        assert session.get(WorkspaceSettings, int(wid)).source_text == ""

    route = {
        "text": json.dumps(
            {
                "action": "write",
                "idea": idea,
                "split": True,
                "episode_count": 5,
                "writes": [{"field": "synopsis"}, {"field": "script", "episode": 1}],
            }
        )
    }

    def finish(run, *replies):
        controlled = RuntimeTransport(replies, title_reply={"text": "明天的处方"})
        runtime_for(factory, settings, controlled).execute(run.id, run.message_version)
        with factory() as session:
            current = session.get(AgentRun, run.id)
            assert current.status == "succeeded", current.error
        return controlled

    def followup(text, key, decision=None, *, stale=False):
        endpoint = f"/api/v1/assistant/global/conversations/{admission['conversation_id']}/messages"
        response = prompt_client.post(
            endpoint,
            headers={"Idempotency-Key": key},
            json={
                "content": text,
                **({"count_decision": decision} if decision else {}),
                "creative": True,
                "model_config_id": str(model.id),
                "new_task": True,
                "execution_target": {"mode": "standard", **target},
                "subject_selection": {"expected_input_revision": 0, "subjects": []},
            },
        )
        if stale:
            assert response.status_code == 409, response.text
            return
        assert response.status_code in {200, 201}, response.text
        with factory() as session:
            return session.get(AgentRun, int(response.json()["run"]["id"]))

    if explicit:
        assert len(finish(first, route).main_requests) == 1
        with factory() as session:
            assert (
                session.get(AgentConversation, int(admission["conversation_id"])).title
                == "明天的处方"
            )
            assert session.get(Project, int(pid)).name == "未命名项目"
        renamed = prompt_client.patch(
            f"/api/v1/projects/{pid}", json={"name": "我定的片名", "row_version": "1"}
        )
        assert renamed.status_code == 200, renamed.text
        with factory() as session:
            result = session.scalar(
                select(AgentMessage.content)
                .where(AgentMessage.role == "assistant")
                .order_by(AgentMessage.seq.desc())
            )
            assert "12 集" in result and "5 集" in result
        decision = {"choice": "keep", "request_id": str(first.trigger_message_id)}
        declined = followup("维持原规格", "keep-count", decision)
        assert followup("维持原规格", "keep-count", decision).id == declined.id
        with monkeypatch.context() as patch:
            patch.setattr(
                "short_drama.agent.runtime.executor.build_agent",
                lambda **_: pytest.fail("固定回复无需建图"),
            )
            assert not finish(declined).requests
        followup("维持原规格", "stale-count", decision, stale=True)
        with factory() as session:
            assert session.get(WorkspaceSettings, int(wid)).planned_episode_count == 12
            assert not session.get(StoryDocument, int(wid)).synopsis
            assert session.scalar(select(func.count()).select_from(Episode)) == 1
        repeated = followup(prompt, "ask-again")
        assert len(finish(repeated, route).main_requests) == 1
        first = followup(
            "按新规格继续",
            "accept-count",
            {"choice": "apply", "request_id": str(repeated.trigger_message_id)},
        )

    def save_story_and_outlines(body):
        observed = tool_result(body, "context")
        assert observed["settings"]["source_text"] == idea
        return calls(
            (
                "drafts",
                writer,
                {
                    **target,
                    "episodes_version": observed["collection_versions"]["episodes_version"],
                    "actions": [
                        {
                            "action": "save_workspace_settings",
                            "values": {
                                "row_version": observed["settings"]["row_version"],
                                "format": "series",
                                "planned_episode_count": 5,
                            },
                        },
                        {
                            "action": "update_story_document",
                            "suggested_project_name": "逆时药房",
                            "patch": {
                                "row_version": observed["story"]["row_version"],
                                "synopsis": "药剂师发现处方能预告死亡。",
                            },
                        },
                        {
                            "action": "update_episode",
                            "episode_id": first_id,
                            "patch": {"row_version": "1", "outline": "发现第一张处方。"},
                        },
                        *[
                            {
                                "action": "create_episode",
                                "key": f"ep{index}",
                                "values": {"outline": f"第 {index} 集事件。"},
                            }
                            for index in range(2, 6)
                        ],
                    ],
                },
            )
        )

    def save_first_script(body):
        episode = tool_result(body, "outline")["episode"]
        assert episode["outline"] == "发现第一张处方。" and not episode["script"]
        return calls(
            (
                "script",
                writer,
                {
                    **target,
                    "actions": [
                        {
                            "action": "update_episode",
                            "episode_id": first_id,
                            "patch": {
                                "row_version": episode["row_version"],
                                "script": "01-01 夜 内 药房\n她打开处方。",
                            },
                        }
                    ],
                },
            )
        )

    finish(
        first,
        *([] if explicit else [route]),
        calls(("context", reader, {**target, "query": {"kind": "workspace_context"}})),
        save_story_and_outlines,
        calls(
            ("outline", reader, {**target, "query": {"kind": "episode", "episode_id": first_id}})
        ),
        save_first_script,
        {"text": "已保存梗概、五集大纲和第一集正文。"},
    )
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Project)) == 1
        assert session.scalar(select(func.count()).select_from(AgentConversation)) == 1
        assert session.scalar(
            select(func.count()).select_from(AgentMessage).where(AgentMessage.role == "user")
        ) == (4 if explicit else 1)
        saved = session.get(WorkspaceSettings, int(wid))
        assert (
            saved.source_text == idea
            and saved.planned_episode_count == 5
            and saved.format == "series"
        )
        episodes = session.scalars(select(Episode).order_by(Episode.position)).all()
        assert [episode.position for episode in episodes] == [1, 2, 3, 4, 5]
        assert str(episodes[0].id) == first_id
        assert all(episode.outline for episode in episodes)
        assert [episode.position for episode in episodes if episode.script] == [1]
        assert session.get(StoryDocument, int(wid)).synopsis == "药剂师发现处方能预告死亡。"
        assert (
            session.get(AgentConversation, int(admission["conversation_id"])).title == "明天的处方"
        )
        assert session.get(Project, int(pid)).name == ("我定的片名" if explicit else "逆时药房")
        story_op = next(
            op
            for op in session.scalars(select(AgentOperation))
            if any(c["kind"] == "story" for c in op.changes)
        )
        assert any(
            r["kind"] == "project_name" for r in story_op.result["workbench_change"]["resources"]
        ) == (not explicit)

    if explicit:
        return
    undo = f"/api/v1/assistant/operations/{story_op.id}/undo"
    preview = prompt_client.get(f"{undo}-preview").json()
    name_key = next(
        item["key"]
        for item in preview["items"]
        if item["kind"] == "project_name" and item["allowed"]
    )
    restored = prompt_client.post(
        undo,
        headers={"Idempotency-Key": "undo-project-name"},
        json={
            "preview_hash": preview["preview_hash"],
            "selected_keys": [name_key],
        },
    )
    assert restored.status_code == 201, restored.text
    assert [r["kind"] for r in restored.json()["workbench_change"]["resources"]] == ["project_name"]
    with factory() as session:
        assert session.get(Project, int(pid)).name == "未命名项目"
        assert session.get(StoryDocument, int(wid)).synopsis == "药剂师发现处方能预告死亡。"

    director = followup("把第 1 集正文拆成分镜，开场用长镜头，不要旁白。", "direct-first")

    def propose(body):
        assert (
            tool_result(body, "read-script")["episode"]["script"]
            == "01-01 夜 内 药房\n她打开处方。"
        )
        return calls(
            (
                "plan",
                "runtime__propose_director_plan",
                {
                    "shots": [
                        {
                            "title": "深夜药房",
                            "action": "药剂师打开处方",
                            "duration_seconds": 12,
                            "camera": "长镜头",
                            "image_prompt": "药房的长桌和一张处方",
                            "video_prompt": "一路跟拍，无旁白",
                        }
                    ]
                },
            )
        )

    finish(
        director,
        {"text": json.dumps({"action": "director", "episode": 1})},
        calls(("enable", "runtime__enable_tools", {"names": [reader]})),
        calls(
            (
                "read-script",
                reader,
                {**target, "query": {"kind": "episode", "episode_id": first_id}},
            )
        ),
        propose,
        {"text": "第 1 集镜头方案已准备。"},
    )
    endpoint = f"/api/v1/assistant/tasks/{director.task_id}/director"
    planned = prompt_client.get(endpoint)
    assert planned.status_code == 200, planned.text
    shot = planned.json()["shots"][0]
    assert not shot["built"]
    built = prompt_client.post(
        f"{endpoint}/build",
        json={
            "shots": [
                {
                    "shot_id": shot["id"],
                    "revision": shot["revision"],
                }
            ]
        },
    )
    assert built.status_code == 200 and built.json()["shots"][0]["built"], built.text
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(AgentConversation)) == 1
        assert session.scalar(select(func.count()).select_from(AIGenerationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(ShotScript)) == 1
