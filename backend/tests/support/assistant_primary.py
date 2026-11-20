"""Real uploaded subjects and native primary facts for assistant runtime fixtures."""

from copy import deepcopy
from io import BytesIO

from fastapi import UploadFile
from PIL import Image
from sqlalchemy import func, select

from short_drama.agent.task.state import pending_task_locked
from short_drama.core.config import Settings
from short_drama.domain import Asset, AssetVersion, ShotScript
from short_drama.domain.assistant.operations.invocation import BusinessToolInvocation
from short_drama.domain.assistant.tasks.task import AgentOperation, AgentTask
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.media.image_tools.adoption import image_adoption_state
from short_drama.service.projects.management.project import ProjectService
from tests.integration.standard.assets.test_asset_image_generation import MemoryStorage
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench


def prepare_primary_subjects(
    workspace,
    *,
    project_id=None,
    kind="asset",
    names=("角色",),
    image_count=1,
    settings=None,
    storage=None,
):
    factory, _, _ = workspace
    settings, storage = settings or Settings(_env_file=None), storage or MemoryStorage()
    targets = []
    with factory() as session:
        session.info["actor"] = actor()
        project = (
            ProjectService(session).get(int(project_id)) if project_id else new_workbench(session)
        )
        episode = new_episode(session, project) if kind == "shot" else None
        for name in names:
            target = (
                new_asset(session, project, kind="character", name=name)
                if kind == "asset"
                else new_shot(session, project, episode, title=name, script="雨夜见面")
            )
            files = []
            for index in range(image_count):
                stream = BytesIO()
                Image.new("RGB", (4, 4), (index * 70, 80, 140)).save(stream, "PNG")
                stream.seek(0)
                files.append(UploadFile(stream, filename=f"{name}-{index}.png"))
            uploads = ImageUploadService(session, settings, storage)
            if kind == "asset":
                uploads.upload_asset(project.id, project.active_workspace_id, target.id, files)
            else:
                uploads.upload_shot(
                    project.id, project.active_workspace_id, episode.id, target.id, files
                )
            targets.append(target)
    return str(project.id), targets


def primary_references(project_id, targets, *, kind="asset"):
    return [
        {
            "project_id": str(project_id),
            "workspace_id": str(target.workspace_id),
            **({"episode_id": str(target.episode_id)} if kind == "shot" else {}),
            "source_kind": "project",
            "source_id": str(project_id),
            "kind": kind,
            "id": str(target.id),
            "revision": str(target.row_version),
        }
        for target in targets
    ]


def selected_primary_catalog(factory, accepted, target):
    with factory() as session:
        task = pending_task_locked(session, session.get(AgentTask, accepted.task.id))
        subject = next(
            item for item in task.context_snapshot["subjects"] if item["id"] == str(target.id)
        )
        return {"project_id": subject["project_id"], **deepcopy(subject["image_catalog"])}


def primary_operation(catalog, *, item_index=0, call_id="adopt"):
    group = catalog["groups"][0]
    item = group["items"][item_index]
    return (
        call_id,
        "workbench__set_image_group_primary",
        {
            "project_id": catalog["project_id"],
            "target_kind": catalog["target_kind"],
            "target_id": catalog["target_id"],
            "group_id": group["id"],
            "item_id": item["id"],
            "expected_primary_version": group["primary_version"],
            "expected_item_version": item["item_version"],
            "expected_target_version": catalog["target_version"],
        },
    )


def image_group_operation(catalog, *, call_id="group"):
    return (
        call_id,
        "workbench__read_image_group",
        {
            "project_id": catalog["project_id"],
            "target_kind": catalog["target_kind"],
            "target_id": catalog["target_id"],
            "group_id": catalog["groups"][0]["id"],
            "view": "detail",
            "character_limit": 6000,
        },
    )


def primary_state(factory, catalog):
    model = Asset if catalog["target_kind"] == "asset" else ShotScript
    with factory() as session:
        target = session.get(model, int(catalog["target_id"]))
        state = image_adoption_state(session, target, catalog["target_kind"])
        state["target_count"] = session.scalar(
            select(func.count()).select_from(model).where(model.project_id == target.project_id)
        )
        if model is Asset:
            state["history_count"] = session.scalar(
                select(func.count())
                .select_from(AssetVersion)
                .where(AssetVersion.asset_id == target.id)
            )
            state["history_snapshot"] = session.get(
                AssetVersion, target.current_version_id
            ).snapshot_json
        return state


def assert_primary_adoptions(factory, accepted, catalog, before, *, indices=(0,)):
    state = primary_state(factory, catalog)
    assert state["target_count"] == before["target_count"]
    assert state["workspace_id"] == before["workspace_id"]
    assert int(state["row_version"]) == int(before["row_version"]) + len(indices)
    group = catalog["groups"][0]
    saved_group = state["image_groups"][group["id"]]
    assert saved_group["is_current"]
    assert saved_group["primary_index"] == group["items"][indices[-1]]["output_index"]
    assert int(saved_group["primary_version"]) == int(group["primary_version"]) + len(indices)
    assert saved_group["items"] == [
        {key: item[key] for key in ("id", "item_version", "media_id")} for item in group["items"]
    ]
    media_id = group["items"][indices[-1]]["media_id"]
    if catalog["target_kind"] == "asset":
        assert state["media_id"] == state["history_snapshot"]["asset"]["media_id"] == media_id
        assert state["history_count"] == before["history_count"] + len(indices)
        assert state["current_version_id"] != before["current_version_id"]
    else:
        assert state["episode_id"] == before["episode_id"]
        assert state["shot_id"] == before["shot_id"]
        assert state["image"]["media_id"] == media_id
    with factory() as session:
        operations = session.scalars(
            select(AgentOperation)
            .where(
                AgentOperation.task_id == accepted.task.id,
                AgentOperation.tool_name == "workbench__set_image_group_primary",
                AgentOperation.status == "succeeded",
            )
            .order_by(AgentOperation.id)
        ).all()
        operations = [row for row in operations if row.arguments["group_id"] == group["id"]]
        assert len(operations) == len(indices)
        for offset, (operation, index) in enumerate(zip(operations, indices, strict=True)):
            assert operation.result["adopted"] and operation.changes
            assert operation.result_refs[0]["image_slot_id"] == group["items"][index]["id"]
            receipt = session.get(BusinessToolInvocation, operation.business_invocation_id)
            assert receipt.status == "succeeded" and receipt.source == "assistant"
            assert (
                receipt.changes == operation.changes
                and receipt.result_refs == operation.result_refs
            )
            if catalog["target_kind"] == "shot":
                transition = operation.result["assistant_shot_transition"]
                assert transition["shot_id"] == catalog["target_id"]
                assert transition["episode_id"] == before["episode_id"]
                assert transition["workspace_id"] == before["workspace_id"]
                assert int(transition["before_row_version"]) == int(before["row_version"]) + offset
                assert (
                    int(transition["after_row_version"]) == int(before["row_version"]) + offset + 1
                )
    return state
