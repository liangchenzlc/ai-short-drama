import threading

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from short_drama.core.exceptions import BusinessError, NotFound, WorkflowError
from short_drama.domain import ShotScript
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench

pytestmark = pytest.mark.integration


def seed(session):
    project = new_workbench(session)
    episode = new_episode(session, project)
    return project, episode, new_shot(session, project, episode, script="original")


def test_canonical_schema_contains_storyboard_and_asset_migration_contract(mysql_engine):
    inspector = inspect(mysql_engine)
    project_columns = {column["name"] for column in inspector.get_columns("projects")}
    episode_columns = {column["name"] for column in inspector.get_columns("episodes")}
    shot_columns = {column["name"] for column in inspector.get_columns("shot_scripts")}
    image_columns = {column["name"] for column in inspector.get_columns("shot_images")}
    asset_columns = {column["name"] for column in inspector.get_columns("assets")}
    assert "active_workspace_id" in project_columns and "storyboard_version" not in project_columns
    assert "shots_version" in episode_columns
    assert {
        "workspace_id",
        "episode_id",
        "row_version",
        "details",
        "deleted_at",
        "active_position",
        "creation_key",
        "creation_hash",
    } <= shot_columns
    assert "image_settings" not in shot_columns
    assert "context_hash" in image_columns
    assert {
        "workspace_id",
        "subject_id",
        "row_version",
        "creation_key",
        "creation_hash",
    } <= asset_columns
    assert not {"state", "tags", "scene_time"} & asset_columns
    assert inspector.has_table("image_groups") and not inspector.has_table("asset_image_candidates")
    indexes = {index["name"]: index for index in inspector.get_indexes("shot_scripts")}
    assert indexes["uk_shots_creation_active_position"]["unique"] is True
    assert indexes["uk_shots_creation_active_position"]["column_names"] == [
        "episode_id",
        "active_position",
    ]
    assert "uk_shots_project_position" not in indexes


def test_concurrent_same_row_version_has_one_winner(mysql_engine, db_session):
    project, episode, shot = seed(db_session)
    barrier = threading.Barrier(2)
    outcomes = []

    def update(value):
        with Session(mysql_engine, expire_on_commit=False) as session:
            session.info.update(actor=actor(), request_project=project.id)
            barrier.wait(timeout=10)
            try:
                result = ProjectStoryboardService(session).update(
                    project.id,
                    project.active_workspace_id,
                    episode.id,
                    shot.id,
                    {"row_version": "1", "script": value},
                )
                outcomes.append(("saved", result.row_version))
            except WorkflowError as error:
                outcomes.append((error.code, error.details["current_version"]))

    threads = [threading.Thread(target=update, args=(value,)) for value in ("first", "second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    assert sorted(name for name, _version in outcomes) == ["saved", "shot_version_conflict"]
    assert {str(version) for _name, version in outcomes} == {"2"}
    board = ProjectStoryboardService(db_session)
    assert board.get(project.id, project.active_workspace_id, episode.id, shot.id).row_version == 2
    assert board.list(project.id, project.active_workspace_id, episode.id).shots_version == 2


def test_concurrent_delete_and_edit_have_one_winner(mysql_engine, db_session):
    project, episode, shot = seed(db_session)
    barrier = threading.Barrier(2)
    outcomes = []

    def change(operation):
        with Session(mysql_engine, expire_on_commit=False) as session:
            session.info.update(actor=actor(), request_project=project.id)
            barrier.wait(timeout=10)
            service = ProjectStoryboardService(session)
            try:
                if operation == "delete":
                    service.delete(
                        project.id,
                        project.active_workspace_id,
                        episode.id,
                        shot.id,
                        row_version=1,
                        shots_version=2,
                    )
                else:
                    service.update(
                        project.id,
                        project.active_workspace_id,
                        episode.id,
                        shot.id,
                        {"row_version": "1", "script": "edited"},
                    )
                outcomes.append(operation)
            except BusinessError as error:
                outcomes.append(error.code)

    threads = [
        threading.Thread(target=change, args=(operation,)) for operation in ("edit", "delete")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    assert len(outcomes) == 2
    assert sum(outcome in {"edit", "delete"} for outcome in outcomes) == 1
    assert set(outcomes) <= {"edit", "delete", "not_found", "shot_version_conflict"}
    with mysql_engine.connect() as connection:
        current = (
            connection.execute(select(ShotScript.__table__).where(ShotScript.id == shot.id))
            .mappings()
            .one()
        )
        assert current["row_version"] == 2
        assert (current["deleted_at"] is not None) == ("delete" in outcomes)
    board = ProjectStoryboardService(db_session)
    page = board.list(project.id, project.active_workspace_id, episode.id)
    assert page.shots_version == (3 if "delete" in outcomes else 2)
    if "delete" in outcomes:
        with pytest.raises(NotFound):
            board.get(project.id, project.active_workspace_id, episode.id, shot.id)
    else:
        assert page.items[0].script == "edited"


@pytest.mark.parametrize("deleted_index", [0, 1, 3], ids=["first", "middle", "last"])
def test_delete_keeps_continuous_navigation_and_existing_image(db_session, deleted_index):
    from short_drama.domain import MediaFile
    from short_drama.service.creation.storyboard.images.image import ShotImageService

    project, episode, first = seed(db_session)
    service = ProjectStoryboardService(db_session)
    created = [first]
    created.extend(
        new_shot(db_session, project, episode, script=f"shot-{index}") for index in range(1, 4)
    )
    before = service.list(project.id, project.active_workspace_id, episode.id)
    service.reorder(
        project.id,
        project.active_workspace_id,
        episode.id,
        {
            "shots_version": before.shots_version,
            "shot_ids": [shot.id for shot in reversed(created)],
        },
    )
    before = service.list(project.id, project.active_workspace_id, episode.id)
    adopted = before.items[(deleted_index + 1) % 4]
    with db_session.begin():
        db_session.add(
            MediaFile(
                id=9001,
                project_id=project.id,
                format_code="image/png",
                storage_locator="minio://images/keep.png",
                original_name="keep.png",
            )
        )
    ShotImageService(db_session).create(
        {
            "project_id": project.id,
            "shot_id": adopted.id,
            "media_id": "9001",
            "aspect": "16:9",
        }
    )
    before = service.list(project.id, project.active_workspace_id, episode.id)
    deleted = before.items[deleted_index]
    assert (
        service.delete(
            project.id,
            project.active_workspace_id,
            episode.id,
            deleted.id,
            row_version=deleted.row_version,
            shots_version=before.shots_version,
        )
        is None
    )
    after = service.list(project.id, project.active_workspace_id, episode.id)
    assert after.shots_version == before.shots_version + 1
    assert [shot.position for shot in after.items] == [1, 2, 3] and after.total == 3
    old = {shot.id: shot for shot in before.items}
    for shot in after.items:
        previous = old[shot.id]
        assert shot.context_hash == previous.context_hash
        assert shot.video_context_hash == previous.video_context_hash
        assert shot.row_version == previous.row_version
        if shot.position < after.total:
            assert any(item.position == shot.position + 1 for item in after.items)
        if shot.position > 1:
            assert any(item.position == shot.position - 1 for item in after.items)
    kept = next(shot for shot in after.items if shot.id == adopted.id)
    assert kept.image.media_id == 9001 and kept.image.is_stale is False
    appended = new_shot(db_session, project, episode)
    assert appended.position == 4


def test_delete_rolls_back_after_temporary_positions_are_flushed(db_session):
    from sqlalchemy import event

    project, episode, first = seed(db_session)
    new_shot(db_session, project, episode, script="next")
    service = ProjectStoryboardService(db_session)
    before = service.list(project.id, project.active_workspace_id, episode.id)

    def fail_temporary_flush(session, _context):
        if any(
            isinstance(row, ShotScript) and row.position > 2
            for row in session.identity_map.values()
        ):
            raise RuntimeError("injected temporary-position flush failure")

    event.listen(db_session, "after_flush", fail_temporary_flush)
    try:
        with pytest.raises(RuntimeError, match="injected temporary-position"):
            service.delete(
                project.id,
                project.active_workspace_id,
                episode.id,
                first.id,
                row_version=1,
                shots_version=before.shots_version,
            )
    finally:
        event.remove(db_session, "after_flush", fail_temporary_flush)
    after = service.list(project.id, project.active_workspace_id, episode.id)
    assert after.shots_version == before.shots_version
    assert [(row.id, row.position, row.row_version) for row in after.items] == [
        (row.id, row.position, row.row_version) for row in before.items
    ]
    with db_session.begin():
        assert all(row.deleted_at is None for row in db_session.scalars(select(ShotScript)))
