"""Director review through production Agent and generation workflows on disposable MySQL."""

import base64
import json
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import func, select

from scripts.agent_system_migration import backfill_skill_packages
from short_drama.agent.resources.resolver import ResourceResolver
from short_drama.agent.runtime.executor import AgentRuntime
from short_drama.agent.tools.registry import get_spec
from short_drama.ai import GenerationResult
from short_drama.ai.adapters.submission import build_submission
from short_drama.core.config import Settings
from short_drama.core.exceptions import Conflict, WorkflowError
from short_drama.domain import (
    AgentDirectorPlan,
    AIGenerationRecord,
    AIModelConfig,
    AsyncTask,
    CanvasTaskBinding,
    Episode,
    MediaFile,
    Project,
    ShotScript,
    ShotVideo,
)
from short_drama.domain.assistant.execution.models import AgentRun
from short_drama.domain.assistant.tasks.task import AgentOperation
from short_drama.domain.canvas.document.canvas import CanvasNode
from short_drama.schemas.assistant.tasks.director import (
    DirectorAdoption,
    DirectorApproval,
    DirectorModeChange,
    DirectorPlanRead,
    DirectorProposalDecision,
    DirectorSceneEdit,
    DirectorSelection,
    DirectorShotEdit,
    DirectorShotValues,
)
from short_drama.service.assistant.tasks.director_targets import dispatch_director_one
from short_drama.service.assistant.tasks.task import AssistantTaskService
from short_drama.service.base import utcnow
from short_drama.service.canvas.document.canvas import CanvasService
from short_drama.service.generations.admission.task_policy import can_retry
from short_drama.service.generations.runtime.lifecycle import finish
from short_drama.service.media.files.storage import StorageService
from short_drama.service.projects.management.project import ProjectService
from short_drama.service.skills.catalog.builtin_skill import publish_builtin_skills
from short_drama.service.skills.catalog.skill import AgentSkillService
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assets.test_asset_image_generation import MemoryStorage
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    canvas_patch_workspace,
    drain_assistant_media,
    image_group_workspace,
    media_worker,
    task_actor,
    task_service,
)
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    task_workspace as task_workspace,
)
from tests.integration.standard.shot_video.test_shot_video_workflow import VideoProvider
from tests.support.assistant_runtime import RuntimeTransport, calls
from tests.support.model_config import ModelConfigFixture as AIModelConfigService
from tests.support.workbench_fixtures import new_episode
from tests.support.workbench_live import authenticated_client, request

pytestmark = pytest.mark.integration
story = "把‘女主在车站长椅下发现钥匙，回头看向候车厅’拍成六镜。"


def workspace_for(workspace, mode, storage, settings):
    factory, _, _ = workspace
    if mode == "standard":
        ref, groups = image_group_workspace(workspace)
        mid = int(groups[0]["items"][0]["media_id"])
        with factory() as session:
            task_service(session, settings)
            project = ProjectService(session).get(ref["project_id"])
            episode = new_episode(session, project)
        target = {
            "mode": mode,
            "project_id": ref["project_id"],
            "workspace_id": ref["workspace_id"],
            "episode_id": str(episode.id),
        }
    else:
        project, canvas, saved = canvas_patch_workspace(workspace)
        mid = next_id()
        png = BytesIO()
        Image.new("RGB", (16, 9)).save(png, "PNG")
        with factory.begin() as session:
            session.add(
                MediaFile(
                    id=mid,
                    project_id=project,
                    created_by=1,
                    updated_by=1,
                    published_at=utcnow(),
                    format_code="image/png",
                    width=16,
                    height=9,
                    storage_locator=f"minio://{settings.minio_image_bucket}/{mid}",
                    byte_size=len(png.getvalue()),
                    checksum_sha256=sha256(png.getvalue()).hexdigest(),
                    original_name="女主参考.png",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        document = saved["source_document"]
        document["nodes"][0].update(
            title="女主参考图",
            type="image",
            metadata={
                "content": f"resource:{mid}",
                "storageKey": f"resource:{mid}",
                "status": "completed",
            },
        )
        with factory() as session:
            task_service(session, settings)
            CanvasService(session).commit(
                project,
                canvas,
                {
                    "source_document": document,
                    "expected_row_version": saved["row_version"],
                },
                "director-reference",
            )
            with session.begin():
                node = session.scalar(
                    select(CanvasNode).where(
                        CanvasNode.project_id == project,
                        CanvasNode.node_key == "original-a",
                    )
                )
                ref = {
                    "source_kind": "canvas",
                    "source_id": document["id"],
                    "project_id": str(project),
                    "kind": "node",
                    "id": node.node_key,
                    "revision": str(node.row_version),
                }
        target = {"mode": mode, "project_id": str(project), "canvas_id": document["id"]}
    frame = BytesIO()
    Image.new("RGB", (16, 9)).save(frame, "PNG")
    data = frame.getvalue()
    with factory.begin() as session:
        image = session.get(MediaFile, mid)
        image.checksum_sha256 = sha256(data).hexdigest()
        image.byte_size = len(data)
        locator = image.storage_locator
    bucket, key = locator.removeprefix("minio://").split("/", 1)
    storage.objects[bucket, key] = (data, "image/png")
    return target, ref, str(mid)


def tool(tool_name, *, call_id=None, **arguments):
    return calls((call_id or tool_name, f"runtime__{tool_name}", arguments))


def run_director(flow, accepted, *replies):
    transport = RuntimeTransport(list(replies), title_reply={"text": "女主发现钥匙"})
    with flow.factory() as session:
        version = session.get(AgentRun, accepted.run.id).message_version
    AgentRuntime(
        flow.factory,
        flow.settings,
        transport=transport,
        resolver_factory=lambda: ResourceResolver(
            StorageService(flow.storage, flow.settings),
            flow.settings,
        ),
    ).execute(accepted.run.id, version)
    with flow.factory() as session:
        run = session.get(AgentRun, accepted.run.id)
        errors = list(
            session.execute(
                select(AgentOperation.tool_name, AgentOperation.error).where(
                    AgentOperation.run_id == run.id,
                    AgentOperation.status == "failed",
                )
            )
        )
        assert run.status == "succeeded", (run.error, errors)
    return transport, errors


def service(flow, session):
    session.info["actor"] = task_actor()
    return AssistantTaskService(session, flow.settings, flow.storage, tool_lookup=get_spec)


def change(flow, name, payload, key=None):
    with flow.factory() as session:
        return service(flow, session).director_change(flow.task, name, payload, key)


def read(flow):
    with flow.factory() as session:
        return service(flow, session).director_plan(flow.task)


class DirectorStorage(MemoryStorage):
    @contextmanager
    def open(self, bucket, key):
        with super().open(bucket, key) as response:
            response.read = BytesIO(self.objects[bucket, key][0]).read
            yield response


def open_director(task_workspace, mode, *, reveal=False, personal=False, storage=None):
    factory, _, text_model = task_workspace
    settings = Settings(
        _env_file=None,
        auth_enabled=True,
        agent_enabled=True,
        public_origin="https://testserver",
        encryption_key=base64.b64encode(b"d" * 32).decode(),
    )
    if storage is None:
        storage = DirectorStorage()
        with factory.kw["bind"].begin() as connection:
            backfill_skill_packages(connection)
        publish_builtin_skills(factory, settings, storage, tool_lookup=get_spec)
    target, reference, mid = workspace_for(task_workspace, mode, storage, settings)
    flow = SimpleNamespace(
        factory=factory,
        settings=settings,
        storage=storage,
        reference=reference,
        target=target,
        mid=mid,
        text_model=text_model,
    )
    skill = "director_reveal.v1" if reveal else "director_reaction.v1"
    skill_version = "1"
    with factory() as session:
        assistant = service(flow, session)
        if personal:
            library = AgentSkillService(session, settings, storage, tool_lookup=get_spec)
            copied = library.copy(
                skill, {"name": "我的找线索导演", "content_version": "1"}, "personal-director"
            )
            edited = library.patch(
                copied.id,
                {
                    "row_version": str(copied.row_version),
                    "instructions": copied.instructions + "\n\n先让画外广播交代时间。",
                },
            )
            skill, skill_version = edited.id, str(edited.content_version)
        model = AIModelConfigService(session).create(
            {
                "service_type": "video",
                "name": "Fixture video model",
                **(
                    {
                        "provider": "modelhub",
                        "model_key": "seedance-2.0-mini",
                        "base_url": "https://api.modelhub.cc",
                    }
                    if mode == "standard"
                    else {
                        "provider": "ark",
                        "model_key": "doubao-seedance-1-0-pro-250528",
                        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                    }
                ),
            }
        )
        conversation = assistant.create_global_conversation(
            {"project_id": target["project_id"]}, f"director-{target['project_id']}"
        )
        accepted = assistant.send_task_message(
            conversation.id,
            {
                "content": story,
                "model_config_id": text_model,
                "director": True,
                "new_task": True,
                "skills": [{"id": skill, "content_version": skill_version}],
                "execution_target": target,
                "subject_selection": {"expected_input_revision": "0", "subjects": [reference]},
            },
            "director-initial",
        )
    flow.conversation, flow.task, flow.model = conversation.id, accepted.task.id, model.id
    flow.skill, flow.skill_version = skill, skill_version
    reaction = ("女主停顿", "先让观众读到人物意识到线索")
    clue = ("钥匙特写", "钥匙先入画，随后才揭示由谁发现")
    turns = [
        ("建立站台", "建立方位"),
        *([clue, reaction] if reveal else [reaction, clue]),
        ("回望候车厅", "沿人物视线切换"),
        ("空椅见证", "回收位置"),
        ("握紧钥匙", "留出悬念"),
    ]

    def propose(_request):
        return tool(
            "propose_director_plan",
            shots=[
                {
                    "title": title,
                    "action": f"女主：{title}",
                    "duration_seconds": 5,
                    "shot_size": "close_up",
                    "camera": "缓慢推进",
                    "image_prompt": f"站台 · {title}",
                    "video_prompt": f"镜头{index} · {title}",
                    "reference_ids": [mid],
                    "first_frame_id": mid if mode == "infinite_canvas" else None,
                    "reason": reason,
                }
                for index, (title, reason) in enumerate(turns, 1)
            ],
        )

    assert read(flow) is None
    transport, errors = run_director(
        flow,
        accepted,
        tool("load_skill", name=skill, content_version=skill_version, purpose="拆镜"),
        propose,
        {"text": turns[1][1]},
    )
    assert not errors, errors
    request = transport.main_requests[1]
    wire = json.dumps(request, ensure_ascii=False)
    assert ("线索" if reveal else "人物反应") in wire
    assert mid in wire
    if personal:
        assert "先让画外广播交代时间" in wire
    assert "workbench__submit_generation_batch" not in {
        item["function"]["name"] for item in request["tools"]
    }
    return flow


def selector(shot):
    return {"shot_id": shot.id, "revision": shot.revision}


def step(shot, model, *, kind="video", revision="1", redo=None, after=None):
    return {
        **selector(shot),
        "model_id": model,
        "model_revision": revision,
        "kind": kind,
        "redo_generation_id": redo,
        "after_image_shot_id": after,
    }


def approve(flow, plan, indices, key, *, mode="manual", redo=None):
    return change(
        flow,
        "approve",
        DirectorApproval(
            scene_revision=plan.scene.revision,
            steps=[step(plan.shots[index], flow.model, redo=redo) for index in indices],
            mode=mode,
        ),
        key,
    )


def native_count(flow):
    with flow.factory() as session:
        return session.scalar(select(func.count()).select_from(AsyncTask))


def edit_with_director(
    flow, plan, indices, *, prompts_only, key, extra_edits=None, apply=True, explicit=True
):
    selected = [selector(plan.shots[index]) for index in indices]
    with flow.factory() as session:
        accepted = service(flow, session).send_task_message(
            flow.conversation,
            {
                "content": (
                    "只改第 3 镜"
                    if not explicit
                    else "只改所选提示词"
                    if prompts_only
                    else "只改选中镜头"
                ),
                "task_id": flow.task,
                **(
                    {"director_edit": {"shots": selected, "prompts_only": prompts_only}}
                    if explicit
                    else {}
                ),
            },
            key,
        )
    edits = []
    for index in indices:
        shot = plan.shots[index]
        plain = shot.model_dump(mode="json", include=set(DirectorShotValues.model_fields))
        if prompts_only:
            plain["video_prompt"] += "；反射控制更克制"
        else:
            plain["camera"] = "固定"
        edits.append({**selector(shot), "values": plain})
    replies = [
        tool(
            "load_skill",
            name=flow.skill,
            content_version=flow.skill_version,
            purpose="修改导演计划",
        )
    ]
    if extra_edits:
        replies.append(
            tool("propose_director_plan", call_id="rejected-edit", edits=extra_edits(edits))
        )
    replies.extend((tool("propose_director_plan", edits=edits), {"text": "选中镜头已修改"}))
    _, errors = run_director(flow, accepted, *replies)
    draft = read(flow)
    if not any(plan.shots[index].built for index in indices):
        assert not draft.proposal and draft.draft_undo
        return draft, errors
    assert draft.proposal and draft.shots == plan.shots
    assert all(
        draft.proposal.before[item.id].camera == item.camera
        for item in plan.shots
        if item.id in draft.proposal.before
    )
    if apply:
        decision = DirectorProposalDecision(proposal_id=draft.proposal.id, decision="apply")
        applied = change(flow, "proposal", decision)
        assert (
            not applied.proposal and change(flow, "proposal", decision).revision == applied.revision
        )
        return applied, errors
    return draft, errors


class TakeProvider(VideoProvider):
    def submit(self, snapshot, request, *args, **kwargs):
        if request["input"]["prompt"].startswith("镜头4") and not any(
            item["input"]["prompt"].startswith("镜头4") for item in self.calls
        ):
            self.calls.append(deepcopy(request))
            return GenerationResult(
                status="failed",
                adapter=kwargs["adapter"],
                error={"code": "fixture_failure", "message": "fixture failure"},
            )
        if loader := kwargs.get("canvas_reference_loader"):
            kwargs["reference_loader"] = lambda *parameters: loader("image", *parameters)
        result = super().submit(snapshot, request, *args, **kwargs)
        clip = Path(__file__).resolve().parents[5] / "frontend/e2e/media/fixtures/asset-preview.mp4"
        result.outputs[0]["base64"] = base64.b64encode(clip.read_bytes()).decode()
        return result


def director_image_model(flow, mode):
    with flow.factory() as session:
        service(flow, session)
        return AIModelConfigService(session, settings=flow.settings).create(
            {
                "service_type": "image",
                "name": "Fixture image model",
                **(
                    {
                        "provider": "ark",
                        "model_key": "doubao-seedream-4-0-250828",
                        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                    }
                    if mode == "standard"
                    else {
                        "provider": "openai",
                        "model_key": "gpt-image-1",
                        "base_url": "https://api.openai.com/v1",
                    }
                ),
            }
        )


@pytest.mark.parametrize("mode", ["standard", "infinite_canvas"])
def test_director_six_shots_review_and_deliver_only_selected_takes(task_workspace, mode):
    flow = open_director(task_workspace, mode)
    original = read(flow)
    with flow.factory() as session:
        snapshot = task_service(session, flow.settings).task_runtime_state(flow.conversation)
        task = next(task for task in snapshot.tasks if task.id == flow.task)
        assert task.director is True
        assert task.interruptions["stop"] is True
    assert original.mode == "manual" and original.skill.id == "director_reaction.v1"
    assert original.shots[1].title == "女主停顿" and original.shots[2].title == "钥匙特写"
    assert len(original.shots) == 6 and all(
        shot.reference_ids == [int(flow.mid)] for shot in original.shots
    )
    assert native_count(flow) == 0 and not dispatch_director_one(flow.factory, flow.settings)
    plan, errors = edit_with_director(
        flow, original, [2], prompts_only=False, key="rewrite-3", explicit=False
    )
    assert not errors and plan.shots[2].camera == "固定"
    assert [i for i in range(6) if original.shots[i] != plan.shots[i]] == [2]
    undone = change(
        flow, "proposal", DirectorProposalDecision(proposal_id=plan.draft_undo.id, decision="undo")
    )
    assert undone.shots[2].camera == original.shots[2].camera and not undone.draft_undo
    assert [i for i in range(6) if undone.shots[i] != plan.shots[i]] == [2]
    plan, errors = edit_with_director(
        flow, undone, [2], prompts_only=False, key="rewrite-3-again", explicit=False
    )
    assert not errors and plan.shots[2].camera == "固定"
    edited, errors = edit_with_director(
        flow,
        plan,
        [1, 3],
        prompts_only=True,
        key="polish-2-and-4",
        extra_edits=lambda edits: [
            {**edits[0], "values": {**edits[0]["values"], "camera": "横摇"}}
        ],
    )
    assert len(errors) == 1 and "提示词" in errors[0].error["message"]
    assert [i for i in range(6) if plan.shots[i] != edited.shots[i]] == [1, 3]
    assert all(edited.shots[i].camera == plan.shots[i].camera for i in (1, 3))

    with pytest.raises(Conflict, match="先创建"):
        approve(flow, edited, [1, 3], "requires-build")
    selection = DirectorSelection(shots=[selector(edited.shots[i]) for i in [1, 3]])
    initial_build = change(flow, "build", selection)
    built = change(flow, "build", selection)
    assert [shot.target_id for shot in initial_build.shots] == [
        shot.target_id for shot in built.shots
    ]
    assert [i for i, shot in enumerate(built.shots) if shot.built] == [1, 3]
    draft, errors = edit_with_director(
        flow, built, [1, 3], prompts_only=False, key="native-conflict", apply=False
    )
    assert not errors
    with flow.factory.begin() as session:
        if mode == "standard":
            session.get(ShotScript, int(built.shots[3].target_id)).row_version += 1
        else:
            session.scalar(
                select(CanvasNode).where(CanvasNode.node_key == built.shots[3].target_id)
            ).row_version += 1
    with pytest.raises(Conflict, match="已在工作台中修改"):
        change(
            flow,
            "proposal",
            DirectorProposalDecision(proposal_id=draft.proposal.id, decision="apply"),
        )
    assert read(flow).shots == built.shots
    change(
        flow,
        "proposal",
        DirectorProposalDecision(proposal_id=draft.proposal.id, decision="dismiss"),
    )
    built, errors = edit_with_director(flow, built, [1, 3], prompts_only=False, key="native-apply")
    assert not errors and [i for i, shot in enumerate(built.shots) if shot.camera == "固定"] == [
        1,
        2,
        3,
    ]
    with flow.factory() as session:
        if mode == "standard":
            row = session.get(ShotScript, int(built.shots[1].target_id))
            assert row.details["camera_movement"] == "固定"
        else:
            row = session.scalar(
                select(CanvasNode).where(CanvasNode.node_key == built.shots[1].target_id)
            )
            assert "固定" in row.content_json["metadata"]["content"]
    built = change(
        flow,
        "scene",
        DirectorSceneEdit(
            revision=built.scene.revision, reference_ids=[flow.mid], direction="保持冷色"
        ),
    )
    assert native_count(flow) == 0
    path = f"/api/v1/assistant/tasks/{flow.task}/director"
    with authenticated_client(flow.factory.kw["bind"], flow.settings, flow.storage) as (http, _):
        assert request(http, "GET", path) == built.model_dump(mode="json")
        approval = DirectorApproval(
            scene_revision=built.scene.revision,
            steps=[step(built.shots[i], flow.model) for i in (1, 3)],
            mode="manual",
        ).model_dump(mode="json")
        request(http, "POST", f"{path}/approve", status=422, json=approval)
        first = DirectorPlanRead.model_validate(
            request(
                http,
                "POST",
                f"{path}/approve",
                json=approval,
                headers={"Idempotency-Key": "confirmed-video-2-and-4"},
            )
        )
    assert first == approve(flow, built, [1, 3], "confirmed-video-2-and-4")
    assert first.pending and native_count(flow) == 0
    assert dispatch_director_one(flow.factory, flow.settings)
    assert dispatch_director_one(flow.factory, flow.settings)
    assert not dispatch_director_one(flow.factory, flow.settings)
    submitted = read(flow)
    assert native_count(flow) == 2, [shot.error for shot in submitted.shots]
    takes = [submitted.shots[index].results[0] for index in (1, 3)]
    assert [i for i, shot in enumerate(submitted.shots) if shot.results] == [1, 3]
    assert [take.status for take in takes] == ["generating", "generating"]
    with flow.factory() as session:
        records = session.scalars(select(AIGenerationRecord)).all()
        assert len(records) == 2 and all(
            row.config_snapshot["service_type"] == "video" for row in records
        )
        assert all("保持冷色" in row.request_data["input"]["prompt"] for row in records)
        if mode == "standard":
            assert all(
                list(map(str, row.request_data["input"]["reference_media_ids"])) == [flow.mid]
                for row in records
            )
        else:
            assert all(
                str(row.request_data["input"]["first_frame_media_id"]) == flow.mid
                for row in records
            )

    provider, worker = media_worker(flow, TakeProvider(), storage=flow.storage)
    drain_assistant_media(flow, worker, generation_ids=[take.generation_id for take in takes])
    finished = read(flow)
    a, failed = (finished.shots[i].results[0] for i in (1, 3))
    if a.status != "succeeded":
        with flow.factory() as session:
            pytest.fail(f"Take did not settle: {session.get(AsyncTask, a.generation_id).error}")
    assert (a.status, a.adopted, bool(a.preview_url), failed.status) == (
        "succeeded",
        False,
        True,
        "failed",
    )
    assert len(provider.calls) == 2
    with flow.factory() as session:
        native_failed = session.get(AsyncTask, failed.generation_id)
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == native_failed.id)
        )
        assert not can_retry(native_failed, record)
    change(
        flow, "adopt", DirectorAdoption(shot_id=finished.shots[1].id, generation_id=a.generation_id)
    )
    assert read(flow).shots[1].results[0].adopted
    assert read(flow).shots[1].adopted_video.media_id == a.media_id

    approve(flow, finished, [3], "retry-4", redo=failed.generation_id)
    assert dispatch_director_one(flow.factory, flow.settings)
    retry = read(flow).shots[3].results[-1]
    drain_assistant_media(flow, worker, generation_ids=[retry.generation_id])
    assert read(flow).shots[3].results[-1].status == "succeeded"
    assert (
        read(flow).shots[1].results[0].generation_id == a.generation_id and native_count(flow) == 3
    )

    approve(flow, finished, [1], "redo-2", redo=a.generation_id)
    assert dispatch_director_one(flow.factory, flow.settings)
    b = read(flow).shots[1].results[-1]
    drain_assistant_media(flow, worker, generation_ids=[b.generation_id])
    reloaded = read(flow)
    a, b = reloaded.shots[1].results
    assert (a.adopted, b.status, b.adopted, b.version, bool(b.preview_url)) == (
        True,
        "succeeded",
        False,
        2,
        True,
    )
    with flow.factory() as session:
        if mode == "standard":
            target = int(reloaded.shots[1].target_id)
            history = session.scalars(select(ShotVideo).where(ShotVideo.shot_id == target)).all()
            assert {(row.media_id, row.active_slot) for row in history} == {
                (a.media_id, 1),
                (b.media_id, None),
            }
            assert session.scalar(select(func.count()).select_from(ShotScript)) == 2
        else:
            service(flow, session)
            project = ProjectService(session).get(flow.target["project_id"])
            document = CanvasService(session).read(
                project.id, project.primary_canvas_id, private=True
            )["source_document"]
            nodes = {item["id"]: item for item in document["nodes"]}
            links = {(item["fromNodeId"], item["toNodeId"]) for item in document["connections"]}
            for take in [a, b, retry]:
                binding = session.scalar(
                    select(CanvasTaskBinding).where(
                        CanvasTaskBinding.async_task_id == int(take.generation_id)
                    )
                )
                assert binding.node_key == take.destination_id
                assert nodes[take.destination_id]["type"] == "video"
                assert ("original-a", take.destination_id) in links
    chosen = change(
        flow, "adopt", DirectorAdoption(shot_id=reloaded.shots[1].id, generation_id=b.generation_id)
    )
    assert reloaded.shots[1].adopted_video.media_id == a.media_id
    assert [result.adopted for result in chosen.shots[1].results] == [False, True]
    assert chosen.shots[1].adopted_video.media_id == b.media_id

    image_model = director_image_model(flow, mode)
    change(
        flow,
        "approve",
        DirectorApproval(
            scene_revision=chosen.scene.revision,
            steps=[
                step(
                    chosen.shots[1], image_model.id, kind="image", revision=image_model.row_version
                )
            ],
            mode="manual",
        ),
        "image-2",
    )
    assert dispatch_director_one(flow.factory, flow.settings)
    plan_with_image = read(flow)
    assert native_count(flow) == 5 and len(plan_with_image.shots[1].results) == 3, (
        plan_with_image.shots[1].error
    )
    image = plan_with_image.shots[1].results[-1]
    _, image_worker = media_worker(flow, storage=flow.storage)
    drain_assistant_media(flow, image_worker, generation_ids=[image.generation_id])
    image_shot = read(flow).shots[1]
    image = image_shot.results[-1]
    assert (image.kind, image.status, image.adopted, bool(image.preview_url)) == (
        "image",
        "succeeded",
        False,
        True,
    )
    used_image = change(
        flow, "adopt", DirectorAdoption(shot_id=image_shot.id, generation_id=image.generation_id)
    ).shots[1]
    assert used_image.results[-1].adopted and used_image.results[1].adopted

    prior = read(flow)
    target = prior.shots[0]
    target_values = target.model_dump(mode="json", include=set(DirectorShotValues.model_fields))
    prepared = change(
        flow,
        "edit",
        DirectorShotEdit(
            **selector(target),
            values={
                **target_values,
                "reference_ids": [],
                "inherit_scene_references": False,
                "first_frame_id": None,
            },
        ),
    )
    dependent, source = prepared.shots[0], prepared.shots[4]
    mixed = DirectorApproval(
        scene_revision=prepared.scene.revision,
        mode="automatic",
        steps=[
            step(dependent, flow.model, after=source.id),
            step(source, image_model.id, kind="image"),
            step(source, flow.model),
        ],
    )
    count = native_count(flow)
    accepted = change(flow, "approve", mixed, "image-to-video")
    assert change(flow, "approve", mixed, "image-to-video") == accepted
    assert accepted.shots[0].steps[0].status == "waiting" and native_count(flow) == count
    assert dispatch_director_one(flow.factory, flow.settings)
    assert dispatch_director_one(flow.factory, flow.settings)
    assert not dispatch_director_one(flow.factory, flow.settings)
    waiting = read(flow)
    assert not waiting.shots[0].results and native_count(flow) == count + 2
    image_result = next(item for item in waiting.shots[4].results if item.kind == "image")
    assert len({item.generation_id for item in waiting.shots[4].results}) == 2
    drain_assistant_media(flow, image_worker, generation_ids=[image_result.generation_id])
    first_frame = next(item for item in read(flow).shots[4].results if item.kind == "image")
    assert first_frame.status == "succeeded" and not first_frame.adopted
    with flow.factory.begin() as session:
        session.get(AgentDirectorPlan, int(flow.task)).queued_at = utcnow()
    assert dispatch_director_one(flow.factory, flow.settings)
    assert not dispatch_director_one(flow.factory, flow.settings)
    dependent = read(flow).shots[0].results[0]
    with flow.factory() as session:
        record = session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == dependent.generation_id)
        )
        assert str(record.request_data["input"]["first_frame_media_id"]) == str(
            first_frame.media_id
        )
        assert not record.request_data["input"].get("reference_media_ids")
    assert native_count(flow) == count + 3

    # Current workbench media is authoritative even when absent from the plan's history.
    with flow.factory.begin() as session:
        row = session.get(AgentDirectorPlan, int(flow.task))
        document = deepcopy(row.document)
        document["shots"][1]["results"] = []
        row.document = document
    current = read(flow).shots[1]
    assert not current.results and current.adopted_video.media_id == b.media_id
    assert current.adopted_video.duration_ms == 2000


@pytest.mark.parametrize("episode_count", [0, 1, 2])
def test_director_without_skill_binds_episode_in_the_send_transaction(
    task_workspace, episode_count
):
    factory, _, model = task_workspace
    settings = Settings(
        _env_file=None, auth_enabled=True, agent_enabled=True, public_origin="https://testserver"
    )
    with factory() as session:
        assistant = task_service(session, settings)
        project = ProjectService(session).create_project({"name": "新导演项目"})
        ids = [new_episode(session, project).id for _ in range(episode_count)]
        conversation = assistant.create_global_conversation(
            {"project_id": project.id}, "director-new"
        )
        target = {
            "mode": "standard",
            "project_id": project.id,
            "workspace_id": project.active_workspace_id,
        }
        payload = {
            "content": story,
            "model_config_id": model,
            "new_task": True,
            "director": True,
            "execution_target": target,
        }
        if episode_count == 0:
            with pytest.raises(WorkflowError, match="模型"):
                assistant.send_task_message(
                    conversation.id, {**payload, "model_config_id": 1}, "rejected-model"
                )
            with session.begin():
                assert (
                    session.scalar(
                        select(func.count())
                        .select_from(Episode)
                        .where(Episode.workspace_id == project.active_workspace_id)
                    )
                    == 0
                )
        if episode_count > 1:
            with pytest.raises(WorkflowError, match="请选择要执导的分集"):
                assistant.send_task_message(conversation.id, payload, "multiple-episodes")
            target["episode_id"] = ids[-1]
        accepted = assistant.send_task_message(conversation.id, payload, "start")
        replayed = assistant.send_task_message(conversation.id, payload, "start")
        assert accepted.task.id == replayed.task.id and accepted.message.id == replayed.message.id
        assert accepted.task.director and not accepted.task.skills
        bound = accepted.task.execution_target.episode_id
        with session.begin():
            current = session.scalars(
                select(Episode.id).where(Episode.workspace_id == project.active_workspace_id)
            ).all()
            assert len(current) == max(episode_count, 1)
            assert bound == (ids[-1] if ids else current[0])
    flow = SimpleNamespace(
        factory=factory,
        settings=settings,
        storage=MemoryStorage(),
        task=accepted.task.id,
        conversation=conversation.id,
    )
    transport, errors = run_director(
        flow,
        accepted,
        tool(
            "propose_director_plan",
            shots=[
                {
                    "title": "钥匙特写",
                    "action": "女主捡起钥匙",
                    "duration_seconds": 3,
                    "image_prompt": "手里的钥匙",
                    "video_prompt": "抬手，钥匙在窗光下反光",
                }
            ],
        ),
        {"text": "已保存拍摄计划"},
    )
    assert not errors and read(flow).skill.name == "默认拍法"
    assert "没有剧本时请用户补充" in json.dumps(transport.main_requests[0], ensure_ascii=False)
    assert native_count(flow) == 0


def test_personal_director_reuses_edited_skill_version(task_workspace):
    flow = open_director(task_workspace, "standard", reveal=True, personal=True)
    skill = read(flow).skill
    assert (skill.id, skill.name, skill.content_version) == (flow.skill, "我的找线索导演", 2)
    assert native_count(flow) == 0


def test_automatic_scope_invalidates_only_the_changed_shot_and_stops_the_remainder(task_workspace):
    flow = open_director(task_workspace, "standard", reveal=True)
    initial = read(flow)
    assert initial.skill.id == "director_reveal.v1"
    assert [shot.title for shot in initial.shots[1:3]] == ["钥匙特写", "女主停顿"]
    staged = change(
        flow, "scene", DirectorSceneEdit(revision=initial.scene.revision, direction="固定冷色")
    )
    with pytest.raises(Conflict, match="本场参考已变化"):
        approve(flow, initial, [1, 3, 4], "stale-scene", mode="automatic")
    approved = approve(flow, staged, [1, 3, 4], "auto", mode="automatic")
    shot = approved.shots[3]
    edit = DirectorShotEdit(
        shot_id=shot.id,
        revision=shot.revision,
        values={
            **shot.model_dump(
                mode="json",
                include=set(DirectorShotValues.model_fields),
            ),
            "video_prompt": "重新审阅这一镜",
        },
    )
    updated = change(flow, "edit", edit)
    assert [i for i, item in enumerate(updated.shots) if item.pending] == [1, 4]
    assert updated.shots[3].error and native_count(flow) == 0
    assert dispatch_director_one(flow.factory, flow.settings)
    stopped = change(flow, "manual", DirectorModeChange(mode="manual"))
    assert stopped.mode == "manual" and not stopped.pending and native_count(flow) == 1
    assert not dispatch_director_one(flow.factory, flow.settings)
    assert stopped.shots[1].results[0].status == "generating" and not stopped.shots[4].results
    # An unknown receipt still owns the shot, even with a fresh approval key.
    receipt = stopped.shots[1].results[0]
    with flow.factory.begin() as session:
        session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == receipt.generation_id)
        ).status = "unknown"
    assert read(flow).shots[1].results[0].status == "unknown"
    with pytest.raises(Conflict, match="原任务未结算"):
        approve(flow, stopped, [1], "new-approval", mode="automatic", redo=receipt.generation_id)
    assert native_count(flow) == 1

    approve(flow, stopped, [0], "before-model-change", mode="automatic")
    with flow.factory.begin() as session:
        session.get(AIModelConfig, flow.model).row_version += 1
    assert dispatch_director_one(flow.factory, flow.settings)
    changed = read(flow)
    assert "模型已变化" in changed.shots[0].error and native_count(flow) == 1
    change(
        flow,
        "approve",
        DirectorApproval(
            scene_revision=changed.scene.revision,
            steps=[step(changed.shots[0], flow.model, revision="2")],
            mode="automatic",
        ),
        "before-archive",
    )
    with flow.factory.begin() as session:
        session.get(Project, int(flow.target["project_id"])).archived_at = utcnow()
    assert dispatch_director_one(flow.factory, flow.settings)
    assert not dispatch_director_one(flow.factory, flow.settings) and native_count(flow) == 1


def test_canvas_generation_distinguishes_text_reference_and_first_frame(task_workspace):
    flow = open_director(task_workspace, "infinite_canvas")
    initial = read(flow)
    plan = change(
        flow,
        "scene",
        DirectorSceneEdit(
            revision=initial.scene.revision, reference_ids=[flow.mid], direction="Keep cold light"
        ),
    )
    for index in (0, 1, 3):
        shot = plan.shots[index]
        plan = change(
            flow,
            "edit",
            DirectorShotEdit(
                **selector(shot),
                values={
                    **shot.model_dump(mode="json", include=set(DirectorShotValues.model_fields)),
                    "reference_ids": [],
                    "inherit_scene_references": index != 0,
                    "first_frame_id": None,
                },
            ),
        )
    with pytest.raises(Conflict, match="不支持普通参考"):
        approve(flow, plan, [1, 3], "unsupported-reference", mode="automatic")
    assert native_count(flow) == 0
    with flow.factory() as session:
        service(flow, session)
        modern = AIModelConfigService(session).create(
            {
                "service_type": "video",
                "name": "Fixture reference video model",
                "provider": "ark",
                "model_key": "doubao-seedance-2-0-mini-260615",
                "base_url": "https://ark.cn-beijing.volces.com/api/v3",
            }
        )
    change(
        flow,
        "approve",
        DirectorApproval(
            mode="automatic",
            scene_revision=plan.scene.revision,
            steps=[step(shot, modern.id, revision=modern.row_version) for shot in plan.shots[:4]],
        ),
        "explicit-input-roles",
    )
    for _ in range(4):
        assert dispatch_director_one(flow.factory, flow.settings)
    admitted = read(flow)
    assert native_count(flow) == 4, [shot.error for shot in admitted.shots]
    assert not dispatch_director_one(flow.factory, flow.settings)
    with flow.factory() as session:
        for shot, operation, roles in zip(
            admitted.shots[:4],
            ["text_to_video", "reference_to_video", "image_to_video", "reference_to_video"],
            [[], ["reference_image"], ["first_frame"], ["reference_image"]],
            strict=True,
        ):
            record = session.scalar(
                select(AIGenerationRecord).where(
                    AIGenerationRecord.task_id == shot.results[0].generation_id
                )
            )
            request = record.request_data
            assert request["canvas_request"]["operation"] == operation
            _, _, body = build_submission(record.config_snapshot, request, "ark_video.v1")
            assert "Keep cold light" in body["content"][0]["text"]
            assert [item["role"] for item in body["content"][1:]] == roles
            assert [item["image_url"]["url"] for item in body["content"][1:]] == [
                f"resource:{flow.mid}" for _ in roles
            ]


def test_unknown_keyframe_only_waits_its_branch_and_failure_does_not_submit_video(task_workspace):
    flow = open_director(task_workspace, "standard")
    other = open_director(task_workspace, "standard", storage=flow.storage)
    image_model = director_image_model(flow, "standard")
    planned = read(flow)
    dependent, source, independent = planned.shots[:3]
    planned = change(
        flow,
        "edit",
        DirectorShotEdit(
            **selector(dependent),
            values={
                **dependent.model_dump(mode="json", include=set(DirectorShotValues.model_fields)),
                "reference_ids": [],
            },
        ),
    )
    dependent = planned.shots[0]
    change(
        flow,
        "approve",
        DirectorApproval(
            mode="automatic",
            scene_revision=planned.scene.revision,
            steps=[
                step(source, image_model.id, kind="image"),
                step(independent, flow.model),
                step(dependent, flow.model, after=source.id),
            ],
        ),
        "mixed-with-unknown",
    )
    assert dispatch_director_one(flow.factory, flow.settings)
    image = read(flow).shots[1].results[0]
    with flow.factory.begin() as session:
        session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == image.generation_id)
        ).status = "unknown"
    assert dispatch_director_one(flow.factory, flow.settings)
    waiting = read(flow)
    assert waiting.shots[2].results[0].status == "generating"
    assert waiting.shots[1].results[0].status == "unknown"
    assert waiting.shots[0].pending and not waiting.shots[0].results

    approve(other, read(other), [3], "independent-batch", mode="automatic")
    with flow.factory.begin() as session:
        session.get(AgentDirectorPlan, int(flow.task)).queued_at = utcnow() - timedelta(seconds=1)
    assert not dispatch_director_one(flow.factory, flow.settings)
    assert dispatch_director_one(flow.factory, flow.settings)
    assert read(other).shots[3].results[0].status == "generating"
    assert read(flow).shots[0].pending

    with flow.factory.begin() as session:
        session.get(AgentDirectorPlan, int(flow.task)).queued_at = utcnow()
        session.info["actor"] = task_actor()
        finish(session.get(AsyncTask, image.generation_id), "failed")
        session.scalar(
            select(AIGenerationRecord).where(AIGenerationRecord.task_id == image.generation_id)
        ).status = "failed"
    assert dispatch_director_one(flow.factory, flow.settings)
    settled = read(flow)
    assert not settled.pending and not settled.shots[0].results
    assert "前置图片生成失败" in settled.shots[0].steps[0].message
    assert native_count(flow) == 3
