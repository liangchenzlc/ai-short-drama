from uuid import uuid4

from short_drama.service.creation.subjects.subject import SubjectService
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.projects.management.project import ProjectService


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
