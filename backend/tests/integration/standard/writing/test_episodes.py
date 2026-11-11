import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import Episode, EpisodeScriptRevision, ProjectWorkspace
from short_drama.service.base import utcnow
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.utils.snowflake import next_id
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_episode, new_workbench

pytestmark = pytest.mark.integration


def test_mysql_active_position_key_allows_swaps_and_deleted_positions(db_session):
    p = new_workbench(db_session)
    a, b = new_episode(db_session, p, script="甲原文"), new_episode(db_session, p, script="乙原文")
    with db_session.begin():
        row = db_session.get(Episode, a.id)
        duplicate = {
            column.name: getattr(row, column.name)
            for column in Episode.__table__.columns
            if column.computed is None
        }
    duplicate.update(id=next_id(), creation_key=None, creation_hash=None)
    with pytest.raises(IntegrityError), db_session.get_bind().begin() as connection:
        connection.execute(Episode.__table__.insert().values(**duplicate))
    service = EpisodeService(db_session)
    reordered = service.reorder(
        p.id, p.active_workspace_id, {"episodes_version": 3, "episode_ids": [b.id, a.id]}
    )
    assert reordered.episodes_version == 4
    assert [(item.id, item.position, item.row_version) for item in reordered.items] == [
        (b.id, 1, 1),
        (a.id, 2, 1),
    ]
    service.delete(p.id, p.active_workspace_id, b.id, row_version=1, episodes_version=4)
    c = new_episode(db_session, p, script="丙原文")
    assert c.position == 2
    with db_session.get_bind().connect() as connection:
        deleted = (
            connection.execute(select(Episode.__table__).where(Episode.id == b.id)).mappings().one()
        )
    assert deleted["deleted_at"] is not None and deleted["active_position"] is None
    assert deleted["script"] == "乙原文"
    assert service.get(p.id, p.active_workspace_id, a.id).script == "甲原文"


def test_mysql_stale_collection_precedes_entity_conflict_and_delete_advances_once(db_session):
    p = new_workbench(db_session)
    a, b, c = new_episode(db_session, p), new_episode(db_session, p), new_episode(db_session, p)
    service = EpisodeService(db_session)
    with pytest.raises(WorkflowError) as collection:
        service.delete(p.id, p.active_workspace_id, b.id, row_version=99, episodes_version=3)
    assert collection.value.code == "collection_version_conflict"
    with pytest.raises(WorkflowError) as entity:
        service.delete(p.id, p.active_workspace_id, b.id, row_version=99, episodes_version=4)
    assert entity.value.code == "entity_version_conflict"
    service.delete(p.id, p.active_workspace_id, b.id, row_version=1, episodes_version=4)
    page = service.list(p.id, p.active_workspace_id)
    assert page.episodes_version == 5
    assert [(r.id, r.position, r.row_version) for r in page.items] == [(a.id, 1, 1), (c.id, 2, 1)]


def test_mysql_same_project_wrong_workspace_and_revision_parent_are_hidden(db_session):
    p, other = new_workbench(db_session), new_workbench(db_session)
    a = new_episode(db_session, p, script="前文")
    service = EpisodeService(db_session)
    service.patch(
        p.id,
        p.active_workspace_id,
        a.id,
        {"row_version": 1, "script": "后文", "change_source": "import"},
    )
    revision = service.revisions(p.id, p.active_workspace_id, a.id)["items"][0]
    with db_session.begin():
        second = ProjectWorkspace(
            id=next_id(),
            project_id=p.id,
            sequence=2,
            episodes_version=1,
            created_at=utcnow(),
            updated_at=utcnow(),
            created_by=1,
            updated_by=1,
        )
        db_session.add(second)
    for project_id, workspace_id in [(p.id, second.id), (other.id, other.active_workspace_id)]:
        with pytest.raises(NotFound):
            service.get(project_id, workspace_id, a.id)
        with pytest.raises(NotFound):
            service.revisions(project_id, workspace_id, a.id, revision_id=revision.id)
    assert (
        service.revisions(p.id, p.active_workspace_id, a.id, revision_id=revision.id).after_content
        == "后文"
    )


def test_mysql_revisions_are_unique_atomic_and_retained_after_logical_delete(db_session):
    p = new_workbench(db_session)
    a = new_episode(db_session, p, script="前文")
    service = EpisodeService(db_session)
    service.patch(
        p.id,
        p.active_workspace_id,
        a.id,
        {"row_version": 1, "script": "后文", "change_source": "import"},
    )
    revision = service.revisions(p.id, p.active_workspace_id, a.id)["items"][0]
    duplicate = dict(
        id=next_id(),
        episode_id=a.id,
        before_version=1,
        after_version=2,
        source="import",
        before_content="其他前文",
        after_content="其他后文",
        created_at=utcnow(),
        created_by=1,
    )
    with pytest.raises(IntegrityError), db_session.get_bind().begin() as connection:
        connection.execute(EpisodeScriptRevision.__table__.insert().values(**duplicate))
    assert service.get(p.id, p.active_workspace_id, a.id).script == "后文"
    service.delete(p.id, p.active_workspace_id, a.id, row_version=2, episodes_version=2)
    with pytest.raises(NotFound):
        service.revisions(p.id, p.active_workspace_id, a.id, revision_id=revision.id)
    with db_session.get_bind().connect() as connection:
        stored = (
            connection.execute(
                select(EpisodeScriptRevision.__table__).where(
                    EpisodeScriptRevision.id == revision.id
                )
            )
            .mappings()
            .one()
        )
    assert stored["before_content"] == "前文" and stored["after_content"] == "后文"


@pytest.mark.parametrize("operation", ["create", "patch"])
def test_mysql_project_lock_allows_only_one_stale_writer(db_session, operation):
    p = new_workbench(db_session)
    a = new_episode(db_session, p)
    factory = session_factory(db_session.get_bind())
    barrier = Barrier(2)

    def write(label):
        with factory() as session:
            barrier.wait(timeout=10)
            try:
                service = EpisodeService(session)
                if operation == "create":
                    read, created = service.create(
                        p.id,
                        p.active_workspace_id,
                        {"episodes_version": 2, "title": label},
                        idempotency_key=label,
                    )
                    assert created
                    return "saved", read.episode.title
                read = service.patch(
                    p.id,
                    p.active_workspace_id,
                    a.id,
                    {"row_version": 1, "title": label, "script": label, "change_source": "import"},
                )
                return "saved", read.title
            except WorkflowError as error:
                return "conflict", error.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(write, ["甲", "乙"]))
    winner = [row for row in results if row[0] == "saved"]
    assert len(winner) == 1
    assert [row for row in results if row[0] == "conflict"] == [
        (
            "conflict",
            "collection_version_conflict" if operation == "create" else "entity_version_conflict",
        )
    ]
    service = EpisodeService(db_session)
    if operation == "create":
        assert service.list(p.id, p.active_workspace_id).total == 2
    else:
        read = service.get(p.id, p.active_workspace_id, a.id)
        assert read.script == read.title == winner[0][1]
        assert len(service.revisions(p.id, p.active_workspace_id, a.id)["items"]) == 1


def test_mysql_200_episode_page_is_bounded_and_uses_a_single_summary_projection(db_session):
    p = new_workbench(db_session)
    for index in range(200):
        new_episode(
            db_session, p, title=f"第{index + 1}集", outline="大纲🙂" * 100, script="正文🙂" * 1000
        )
    started = perf_counter()
    page = EpisodeService(db_session).list(p.id, p.active_workspace_id, limit=100)
    elapsed = perf_counter() - started
    body = page.model_dump(mode="json")
    size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
    assert page.total == 200 and len(page.items) == 100 and page.episodes_version == 201
    assert all(
        "outline" not in row and "script" not in row and len(row["outline_excerpt"]) <= 120
        for row in body["items"]
    )
    assert size <= 256 * 1024
    with db_session.get_bind().connect() as connection:
        plan = (
            connection.execute(
                text(
                    "EXPLAIN SELECT id, position, title, SUBSTRING(outline, 1, 120), "
                    "CHAR_LENGTH(outline)>0, CHAR_LENGTH(script)>0, row_version, shots_version "
                    "FROM episodes WHERE workspace_id=:workspace AND deleted_at IS NULL "
                    "ORDER BY position,id LIMIT 100"
                ),
                {"workspace": p.active_workspace_id},
            )
            .mappings()
            .all()
        )
    print(
        json.dumps(
            {
                "episodes": 200,
                "limit": 100,
                "utf8_json_bytes": size,
                "seconds": elapsed,
                "explain": [dict(row) for row in plan],
            },
            ensure_ascii=True,
            default=str,
        )
    )
