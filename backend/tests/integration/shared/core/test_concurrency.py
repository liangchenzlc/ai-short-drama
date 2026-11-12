from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy.orm import Session

from tests.support.integration.identity import actor as fixture_actor

pytestmark = pytest.mark.integration


def test_concurrent_episode_saves_keep_one_current_version(db_session, mysql_engine):
    from short_drama.core.exceptions import WorkflowError
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import new_episode, new_workbench

    project = new_workbench(db_session)
    episode = new_episode(db_session, project, script="Original")
    scope = (project.id, project.active_workspace_id, episode.id)
    barrier = Barrier(2)

    def save(content):
        with Session(
            mysql_engine, expire_on_commit=False, autoflush=False, info={"actor": fixture_actor()}
        ) as session:
            barrier.wait(timeout=10)
            try:
                EpisodeService(session).patch(*scope, {"script": content, "row_version": 1})
                return "saved"
            except WorkflowError as error:
                assert error.code == "entity_version_conflict"
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(save, ["A", "B"]))
    assert sorted(results) == ["conflict", "saved"]
    current = EpisodeService(db_session).get(*scope)
    assert current.row_version == 2 and current.script in {"A", "B"}
    assert EpisodeService(db_session).list(*scope[:2]).total == 1


def test_concurrent_first_media_create_keeps_one_slot(db_session, mysql_engine):
    from short_drama.core.exceptions import Conflict
    from short_drama.service.creation.storyboard.images.image import ShotImageService
    from short_drama.service.media.files.files import MediaFileService
    from short_drama.service.projects.management.project import ProjectService
    from tests.support.workbench_fixtures import new_episode, new_shot

    project = ProjectService(db_session).create_project({"name": "Concurrent media"})
    episode = new_episode(db_session, project)
    shot = new_shot(db_session, project, episode)
    media_service = MediaFileService(db_session)
    db_session.info["resource_scope"] = (None, project.id)
    media = [
        media_service.create({"format_code": "image/png", "storage_locator": f"race/{i}"})
        for i in range(2)
    ]
    db_session.info.pop("resource_scope")
    barrier = Barrier(2)

    def create(identifier):
        with Session(
            mysql_engine, expire_on_commit=False, autoflush=False, info={"actor": fixture_actor()}
        ) as session:
            barrier.wait(timeout=10)
            try:
                ShotImageService(session).create(
                    {
                        "project_id": project.id,
                        "shot_id": shot.id,
                        "media_id": identifier,
                        "aspect": "16:9",
                    }
                )
                return "created"
            except Conflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(create, [item.id for item in media]))
    assert sorted(outcomes) == ["conflict", "created"]
    assert ShotImageService(db_session).list().total == 1
