import threading

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import Episode, ShotAsset, ShotScript
from short_drama.service.creation.assets.management.library import AssetLibraryService
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.utils.snowflake import next_id
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench
from tests.unit.standard.storyboard.test_workspace_shots import (
    exercise_asset_deletion,
    exercise_episode_deletion,
)

pytestmark = pytest.mark.integration


def test_asset_delete_unlinks_both_real_episodes_and_preserves_media_on_mysql(db_session):
    exercise_asset_deletion(db_session)


def test_episode_delete_hides_shots_cover_and_preview_on_mysql(db_session):
    exercise_episode_deletion(db_session)


def test_mysql_schema_uses_stable_scope_foreign_keys_and_episode_order(mysql_engine):
    schema = inspect(mysql_engine)
    columns = {column["name"] for column in schema.get_columns("shot_scripts")}
    assert "episode_number" not in columns and {"workspace_id", "episode_id"} <= columns
    indexes = {index["name"]: index for index in schema.get_indexes("shot_scripts")}
    assert indexes["uk_shots_creation_active_position"]["column_names"] == [
        "episode_id",
        "active_position",
    ]
    assert indexes["idx_shots_episode_deleted_position"]["column_names"] == [
        "episode_id",
        "deleted_at",
        "position",
        "id",
    ]
    shot_fks = {
        tuple(foreign["constrained_columns"]): (
            foreign["referred_table"],
            tuple(foreign["referred_columns"]),
        )
        for foreign in schema.get_foreign_keys("shot_scripts")
    }
    assert shot_fks[("episode_id", "workspace_id")] == ("episodes", ("id", "workspace_id"))
    assert shot_fks[("workspace_id", "project_id")] == ("project_workspaces", ("id", "project_id"))
    link_fks = {
        tuple(foreign["constrained_columns"]): (
            foreign["referred_table"],
            tuple(foreign["referred_columns"]),
        )
        for foreign in schema.get_foreign_keys("shot_assets")
    }
    assert link_fks[("shot_id", "workspace_id")] == ("shot_scripts", ("id", "workspace_id"))
    assert link_fks[("asset_id", "workspace_id")] == ("assets", ("id", "workspace_id"))
    assert link_fks[("shot_id", "project_id")] == ("shot_scripts", ("id", "project_id"))


def test_mysql_rejects_cross_episode_scope_and_both_cross_workspace_link_sides(
    db_session, mysql_engine
):
    p, other = new_workbench(db_session), new_workbench(db_session)
    episode, other_episode = new_episode(db_session, p), new_episode(db_session, other)
    shot, other_shot = new_shot(db_session, p, episode), new_shot(db_session, other, other_episode)
    asset, other_asset = (
        new_asset(db_session, p, kind="prop", name="a"),
        new_asset(db_session, other, kind="prop", name="b"),
    )
    with pytest.raises(IntegrityError) as bad_episode, mysql_engine.begin() as connection:
        connection.execute(
            ShotScript.__table__.insert().values(
                id=next_id(),
                project_id=p.id,
                workspace_id=p.active_workspace_id,
                episode_id=other_episode.id,
                position=2,
            )
        )
    assert bad_episode.value.orig.args[0] == 1452
    with pytest.raises(IntegrityError) as duplicate_order, mysql_engine.begin() as connection:
        connection.execute(
            ShotScript.__table__.insert().values(
                id=next_id(),
                project_id=p.id,
                workspace_id=p.active_workspace_id,
                episode_id=episode.id,
                position=1,
            )
        )
    assert duplicate_order.value.orig.args[0] == 1062
    for wrong_shot, wrong_asset in ((shot, other_asset), (other_shot, asset)):
        with pytest.raises(IntegrityError) as bad_link, mysql_engine.begin() as connection:
            connection.execute(
                ShotAsset.__table__.insert().values(
                    id=next_id(),
                    project_id=p.id,
                    workspace_id=p.active_workspace_id,
                    shot_id=wrong_shot.id,
                    asset_id=wrong_asset.id,
                )
            )
        assert bad_link.value.orig.args[0] == 1452


def test_concurrent_old_collection_writes_conflict_without_touching_other_episode(
    db_session, mysql_engine
):
    p = new_workbench(db_session)
    target, other = new_episode(db_session, p), new_episode(db_session, p)
    kept = new_shot(db_session, p, other)
    barrier = threading.Barrier(2)
    results, errors = [], []

    def writer(index):
        with Session(mysql_engine, expire_on_commit=False, autoflush=False) as session:
            session.info.update(actor=actor(), request_project=p.id)
            try:
                barrier.wait(timeout=10)
                result, _created = ProjectStoryboardService(session).create(
                    p.id,
                    p.active_workspace_id,
                    target.id,
                    {"shots_version": 1, "title": str(index)},
                    idempotency_key=f"racing-shot-{index}",
                )
                results.append(result)
            except WorkflowError as error:
                errors.append(error.code)

    threads = [threading.Thread(target=writer, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert len(results) == 1 and errors == ["collection_version_conflict"]
    board = ProjectStoryboardService(db_session)
    assert board.list(p.id, p.active_workspace_id, target.id).total == 1
    assert board.list(p.id, p.active_workspace_id, other.id).items == [kept]
    with db_session.begin():
        assert db_session.scalar(select(Episode.shots_version).where(Episode.id == target.id)) == 2


def test_asset_delete_failure_rolls_back_links_shot_versions_and_asset_on_mysql(
    db_session, monkeypatch
):
    p = new_workbench(db_session)
    episode = new_episode(db_session, p)
    asset = new_asset(db_session, p, kind="prop", name="umbrella")
    shot = new_shot(db_session, p, episode, asset_ids=[asset.id])
    service = AssetLibraryService(db_session)

    def fail_asset_update(_entity, _values):
        raise RuntimeError("injected after unlink")

    monkeypatch.setattr(service, "_apply_update", fail_asset_update)
    with pytest.raises(RuntimeError, match="injected after unlink"):
        service.delete(p.id, p.active_workspace_id, asset.id, 1)
    assert (
        ProjectStoryboardService(db_session).get(p.id, p.active_workspace_id, episode.id, shot.id)
        == shot
    )
    assert (
        AssetLibraryService(db_session).get(p.id, p.active_workspace_id, asset.id).row_version == 1
    )
