from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.projects.management.project import ProjectService


def saved_image_request(service, payload):
    """Native request fixtures perform the same settings save as the creation UI."""
    from contextlib import nullcontext

    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    source = payload.get("source") or {}
    if source.get("scene") not in {"asset_image", "shot_image"} or source.get("draft_id"):
        return payload
    if not all(source.get(key) for key in ("project_id", "workspace_id", "row_version")):
        return payload
    request = deepcopy(payload)
    purpose = "asset_image" if source["scene"] == "asset_image" else "storyboard_image"
    identifier = source["asset_id"] if purpose == "asset_image" else source["shot_id"]
    session = service.session
    with nullcontext() if session.in_transaction() else session.begin():
        drafts = UserCreationDraftService(session)
        current = drafts.get_for_scope_locked(
            source["project_id"], source["workspace_id"], purpose, identifier
        )
        model = service._config("image", payload.get("config_id"))
        saved = drafts.save_for_scope_locked(
            source["project_id"],
            source["workspace_id"],
            purpose,
            identifier,
            {
                "row_version": current.row_version if current else None,
                "model_config_id": model.id,
                "input_text": (payload.get("input") or {}).get("prompt", ""),
                "reference_media_ids": (payload.get("input") or {}).get("reference_media_ids", []),
                "image_settings": {
                    **payload.get("parameters", {}),
                    "layout": source.get("layout", "single"),
                },
            },
        )
    request["source"].update(draft_id=str(saved.id), draft_version=str(saved.draft_version))
    return request


def assistant_image_request(session, project_id, item):
    """Save the complete fixture settings, then use only their returned version."""
    from contextlib import nullcontext

    from short_drama.domain import Asset, ShotScript
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService

    kind = item["target_kind"]
    with nullcontext() if session.in_transaction() else session.begin():
        target = session.get(Asset if kind == "asset" else ShotScript, int(item["target_id"]))
        drafts = UserCreationDraftService(session)
        purpose = "asset_image" if kind == "asset" else "storyboard_image"
        current = drafts.get_for_scope_locked(project_id, target.workspace_id, purpose, target.id)
        saved = drafts.save_for_scope_locked(
            project_id,
            target.workspace_id,
            purpose,
            target.id,
            {
                "row_version": current.row_version if current else None,
                "model_config_id": item["model_config_id"],
                "input_text": item["prompt"],
                "reference_media_ids": item.get("reference_media_ids", []),
                "image_settings": {
                    key: item[key]
                    for key in ("count", "aspect", "resolution", "layout")
                    if key in item
                },
            },
        )
    return {
        "target_kind": kind,
        "target_id": str(target.id),
        "expected_settings_version": str(saved.draft_version),
    }


def new_workbench(session):
    return ProjectService(session).create_project({"name": "手工作品"})


def new_episode(session, project, **values):
    service = EpisodeService(session)
    page = service.list(project.id, project.active_workspace_id, limit=1)
    result, _created = service.create(
        project.id,
        project.active_workspace_id,
        {"episodes_version": page.episodes_version} | values,
        idempotency_key=f"episode-{uuid4().hex}",
    )
    return result.episode


def new_subject(session, project, **values):
    result, _created = SubjectService(session).create(
        project.id,
        project.active_workspace_id,
        values,
        idempotency_key=f"subject-{uuid4().hex}",
    )
    return result


def new_asset(session, project, **values):
    from short_drama.service.creation.assets.management.library import AssetLibraryService

    result, _created = AssetLibraryService(session).create(
        project.id,
        project.active_workspace_id,
        values,
        idempotency_key=f"asset-{uuid4().hex}",
    )
    return result


def new_shot(session, project, episode, **values):
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )

    current = EpisodeService(session).get(project.id, project.active_workspace_id, episode.id)
    result, _created = ProjectStoryboardService(session).create(
        project.id,
        project.active_workspace_id,
        episode.id,
        {"shots_version": current.shots_version} | values,
        idempotency_key=f"shot-{uuid4().hex}",
    )
    return result.shot


def new_workbench_graph(session):
    """Build saved creative facts through their real public services, without AI setup."""
    from short_drama.service.creation.storyboard.references.asset import ShotAssetService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from short_drama.service.creation.writing.story.document import StoryDocumentService

    project = new_workbench(session)
    settings_service = WorkspaceSettingsService(session)
    initial = settings_service.get(project.id, project.active_workspace_id)
    values = initial.model_dump(
        exclude={"workspace_id", "created_at", "updated_at", "created_by", "updated_by"}
    )
    settings_service.save(
        project.id,
        project.active_workspace_id,
        values
        | {
            "origin": "novel",
            "source_text": "雨夜的原始小说",
            "format": "series",
            "planned_episode_count": 10,
            "target_episode_duration_seconds": 90,
            "audience_gender": None,
            "audience_age": None,
        },
    )
    StoryDocumentService(session).patch(
        project.id,
        project.active_workspace_id,
        {
            "row_version": 1,
            "logline": "雨夜来信",
            "synopsis": "林晚寻找来信人",
            "world_background": "山城",
            "global_outline": "重逢与告别",
        },
    )
    first = new_episode(session, project, title="来信", outline="林晚收到信", script="林晚打开信")
    second = new_episode(
        session, project, title="重逢", outline="旧站重逢", script="两人在旧站相见"
    )
    first = EpisodeService(session).patch(
        project.id,
        project.active_workspace_id,
        first.id,
        {
            "row_version": first.row_version,
            "script": "林晚在雨中打开信",
            "change_source": "import",
        },
    )
    subject = new_subject(
        session,
        project,
        kind="character",
        name="林晚",
        description="山城旅人",
        profile={"gender": "女", "identity": "记者"},
    )
    bound = new_asset(session, project, kind="character", name="雨衣造型", subject_id=subject.id)
    independent = new_asset(session, project, kind="scene", name="旧车站")
    shot = new_shot(
        session, project, first, title="雨中拆信", script="林晚展开信纸", duration_ms=5000
    )
    shot = ShotAssetService(session).replace(
        project.id,
        project.active_workspace_id,
        first.id,
        shot.id,
        {
            "row_version": shot.row_version,
            "asset_ids": [bound.id, independent.id],
        },
    )
    return SimpleNamespace(
        project=project,
        episodes=[first, second],
        subject=subject,
        assets=[bound, independent],
        shot=shot,
    )
