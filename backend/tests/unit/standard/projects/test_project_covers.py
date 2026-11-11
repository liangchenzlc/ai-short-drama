from io import BytesIO

import pytest
from fastapi import UploadFile
from sqlalchemy import event

from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound
from short_drama.domain import MediaFile, ShotImage
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from short_drama.service.media.image_groups.uploads import ImageUploadService
from short_drama.service.projects.management.project import ProjectService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench
from tests.unit.standard.assets.test_image_groups import pixels
from tests.unit.standard.assets.test_manual_images import VersionedStorage, selection
from tests.unit.standard.projects.test_workspaces import switch_payload


class DisplayStorage:
    def __init__(self):
        self.calls = []

    def download_url(self, locator):
        self.calls.append(locator)
        return f"https://display.example.test/{locator}"


def adopt_image(session, project, episode, shot, storage):
    images = ImageUploadService(session, Settings(_env_file=None), storage)
    group = images.upload_shot(
        project.id,
        project.active_workspace_id,
        episode.id,
        shot.id,
        [UploadFile(filename="cover.png", file=BytesIO(pixels()))],
    )
    images.primary_for_scope(
        "shot",
        project.id,
        project.active_workspace_id,
        shot.id,
        selection(group.model_dump(mode="json")),
        episode_id=episode.id,
    )
    with session.begin():
        media = session.get(MediaFile, group.items[0].media_id)
        return media.id, f"https://display.example.test/{media.storage_locator}"


def test_cover_follows_current_workspace_adoption_switch_and_restore():
    with generation_session() as session:
        p, display, objects = new_workbench(session), DisplayStorage(), VersionedStorage()
        projects = ProjectService(session, display)
        assert projects.get(p.id).cover_url is None
        assert projects.list_projects().items[0].cover_url is None
        episode = new_episode(session, p)
        first, second = new_shot(session, p, episode), new_shot(session, p, episode)
        _media, second_url = adopt_image(session, p, episode, second, objects)
        assert projects.get(p.id).cover_url == second_url
        _media, first_url = adopt_image(session, p, episode, first, objects)
        assert projects.list_projects().items[0].cover_url == first_url
        workspaces = WorkspaceService(session)
        b, _ = workspaces.create_workspace(p.id, switch_payload(p), idempotency_key="cover-b")
        assert projects.get(p.id).cover_url is None
        b_episode = new_episode(session, b.project)
        b_shot = new_shot(session, b.project, b_episode)
        _media, b_url = adopt_image(session, b.project, b_episode, b_shot, objects)
        assert projects.list_projects().items[0].cover_url == b_url
        workspaces.restore(
            p.id,
            p.active_workspace_id,
            {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
        )
        assert projects.get(p.id).cover_url == first_url
        shots = ProjectStoryboardService(session)
        current = shots.get(p.id, p.active_workspace_id, episode.id, first.id)
        shots.delete(
            p.id,
            p.active_workspace_id,
            episode.id,
            first.id,
            row_version=current.row_version,
            shots_version=3,
        )
        assert projects.get(p.id).cover_url == second_url
        with pytest.raises(NotFound):
            projects.get(123)


def test_project_page_batches_covers_and_rejects_cross_project_files():
    with generation_session() as session:
        display, objects, works = DisplayStorage(), VersionedStorage(), []
        for _index in range(3):
            p = new_workbench(session)
            episode = new_episode(session, p)
            shot = new_shot(session, p, episode)
            media_id, url = adopt_image(session, p, episode, shot, objects)
            works.append((p, shot, media_id, url))
        # Deliberately corrupt a projection through a test connection to exercise the read filter.
        with session.get_bind().begin() as connection:
            connection.execute(
                ShotImage.__table__.update()
                .where(ShotImage.shot_id == works[2][1].id)
                .values(media_id=works[0][2])
            )
        queries = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if "JOIN shot_images" in statement:
                queries.append(statement)

        event.listen(session.get_bind(), "before_cursor_execute", capture)
        try:
            page = ProjectService(session, display).list_projects()
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", capture)
        assert page.total == 3
        assert {item.id: item.cover_url for item in page.items} == {
            works[0][0].id: works[0][3],
            works[1][0].id: works[1][3],
            works[2][0].id: None,
        }
        assert len(queries) == 1 and len(display.calls) == 2
