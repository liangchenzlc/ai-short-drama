import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select, update

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.dao.creation.writing.episodes.episode import EpisodeDAO
from short_drama.db.scope.resource_scope import scope_of
from short_drama.domain import Episode, EpisodeScriptRevision, ProjectWorkspace
from short_drama.service.base import utcnow
from short_drama.service.creation.workspaces.access import require_workspace
from short_drama.service.creation.writing.episodes.episode import EpisodeService
from short_drama.service.creation.writing.episodes.revisions import EpisodeRevisionService
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.utils.snowflake import next_id
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_episode, new_workbench
from tests.unit.standard.writing.test_workspace_settings import settings_payload


@contextmanager
def selected_columns(session):
    columns = set()

    def capture(_conn, _cursor, statement, _params, context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            for result_column in context.compiled._result_columns:
                for column in result_column.objects:
                    table = getattr(column, "table", None)
                    if table is not None:
                        columns.add((table.name, column.name))

    event.listen(session.get_bind(), "before_cursor_execute", capture)
    try:
        yield columns
    finally:
        event.remove(session.get_bind(), "before_cursor_execute", capture)


def test_actual_episodes_start_empty_and_can_exceed_the_plan_without_ai():
    with generation_session() as session:
        p = new_workbench(session)
        episodes = EpisodeService(session)
        assert episodes.list(p.id, p.active_workspace_id).total == 0
        settings = WorkspaceSettingsService(session)
        current = settings.get(p.id, p.active_workspace_id)
        settings.save(
            p.id, p.active_workspace_id, settings_payload(current, planned_episode_count=1)
        )
        a = new_episode(session, p, outline="只有大纲")
        b = new_episode(session, p, script="  \r\n\t")
        assert a.script == "" and a.outline == "只有大纲"
        assert b.script == "  \r\n\t" and b.outline == ""
        assert episodes.list(p.id, p.active_workspace_id).total == 2
        assert settings.get(p.id, p.active_workspace_id).planned_episode_count == 1


def test_reorder_and_delete_keep_identity_content_and_other_row_versions():
    with generation_session() as session:
        p = new_workbench(session)
        a = new_episode(session, p, title="甲", script="甲原文")
        b = new_episode(session, p, title="乙", script="乙原文")
        c = new_episode(session, p, title="丙", script="丙原文")
        episodes = EpisodeService(session)
        page = episodes.list(p.id, p.active_workspace_id)
        episodes.reorder(
            p.id,
            p.active_workspace_id,
            {
                "episodes_version": page.episodes_version,
                "episode_ids": [b.id, a.id, c.id],
            },
        )
        after = episodes.get(p.id, p.active_workspace_id, a.id)
        assert (after.id, after.position, after.script, after.row_version) == (
            a.id,
            2,
            "甲原文",
            a.row_version,
        )
        assert after.updated_at == a.updated_at
        episodes.delete(
            p.id, p.active_workspace_id, a.id, row_version=a.row_version, episodes_version=5
        )
        remaining = episodes.list(p.id, p.active_workspace_id)
        assert remaining.episodes_version == 6
        assert [(r.id, r.position, r.row_version) for r in remaining.items] == [
            (b.id, 1, 1),
            (c.id, 2, 1),
        ]
        assert episodes.get(p.id, p.active_workspace_id, c.id).script == "丙原文"
        with pytest.raises(NotFound):
            episodes.get(p.id, p.active_workspace_id, a.id)


def test_reorder_requires_complete_unique_ids_and_noop_keeps_token():
    with generation_session() as session:
        p = new_workbench(session)
        a, b = new_episode(session, p), new_episode(session, p)
        service = EpisodeService(session)
        for ids in ([a.id], [a.id, a.id], []):
            with pytest.raises(WorkflowError) as invalid:
                service.reorder(
                    p.id, p.active_workspace_id, {"episodes_version": 3, "episode_ids": ids}
                )
            assert invalid.value.status_code == 422 and invalid.value.code == "validation_error"
        with pytest.raises(NotFound):
            service.reorder(
                p.id, p.active_workspace_id, {"episodes_version": 3, "episode_ids": [a.id, 999]}
            )
        unchanged = service.reorder(
            p.id, p.active_workspace_id, {"episodes_version": 3, "episode_ids": [a.id, b.id]}
        )
        assert unchanged.episodes_version == 3
        with pytest.raises(WorkflowError) as conflict:
            service.reorder(
                p.id, p.active_workspace_id, {"episodes_version": 2, "episode_ids": [b.id, a.id]}
            )
        assert conflict.value.code == "collection_version_conflict"
        assert service.list(p.id, p.active_workspace_id).items == unchanged.items


def test_creation_replay_does_not_consume_a_collection_token_and_removed_identity_stays_removed():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        service = EpisodeService(session)
        payload = {"episodes_version": 1, "script": "原文"}
        created, fresh = service.create(p.id, p.active_workspace_id, payload, idempotency_key="one")
        replay, fresh_again = service.create(
            p.id, p.active_workspace_id, payload, idempotency_key="one"
        )
        assert fresh and not fresh_again and replay == created
        with pytest.raises(WorkflowError) as conflict:
            service.create(other.id, other.active_workspace_id, payload, idempotency_key="one")
        assert conflict.value.code == "idempotency_conflict"
        with pytest.raises(WorkflowError) as stale:
            service.create(p.id, p.active_workspace_id, payload, idempotency_key="two")
        assert stale.value.code == "collection_version_conflict"
        service.delete(
            p.id, p.active_workspace_id, created.episode.id, row_version=1, episodes_version=2
        )
        with pytest.raises(WorkflowError) as removed:
            service.create(p.id, p.active_workspace_id, payload, idempotency_key="one")
        assert removed.value.code == "episode_creation_removed"


def test_patch_and_destructive_revisions_share_the_callers_transaction():
    with generation_session() as session:
        p = new_workbench(session)
        a = new_episode(session, p, script="甲原文", outline="原大纲")
        service = EpisodeService(session)
        ordinary = service.patch(
            p.id, p.active_workspace_id, a.id, {"row_version": 1, "script": "甲新文"}
        )
        assert service.revisions(p.id, p.active_workspace_id, a.id) == {"items": []}
        assert (
            service.patch(p.id, p.active_workspace_id, a.id, {"row_version": 2, "script": "甲新文"})
            == ordinary
        )
        for source, text, version in [
            ("import", "导入", 2),
            ("assistant", "助手", 3),
            ("rename", "改名", 4),
        ]:
            with session.begin():
                require_workspace(session, p.id, p.active_workspace_id, writable=True)
                entity = EpisodeDAO(session).for_workspace(
                    p.active_workspace_id, a.id, for_update=True
                )
                changed = service.patch_locked(
                    entity, {"script": text}, row_version=version, change_source=source
                )
                assert changed.row_version == version + 1
        revisions = service.revisions(p.id, p.active_workspace_id, a.id)["items"]
        assert [(r.source, r.before_version, r.after_version) for r in revisions] == [
            ("rename", 4, 5),
            ("assistant", 3, 4),
            ("import", 2, 3),
        ]
        assert (
            service.revisions(
                p.id, p.active_workspace_id, a.id, revision_id=revisions[-1].id
            ).before_content
            == "甲新文"
        )
        with pytest.raises(RuntimeError), session.begin():
            require_workspace(session, p.id, p.active_workspace_id, writable=True)
            entity = EpisodeDAO(session).for_workspace(p.active_workspace_id, a.id, for_update=True)
            service.patch_locked(
                entity, {"script": "应回滚"}, row_version=5, change_source="rename"
            )
            raise RuntimeError("rollback")
        assert service.get(p.id, p.active_workspace_id, a.id).script == "改名"
        assert len(service.revisions(p.id, p.active_workspace_id, a.id)["items"]) == 3


def test_200_episode_page_projects_only_database_summaries():
    with generation_session() as session:
        p = new_workbench(session)
        for index in range(200):
            new_episode(
                session, p, title=f"第{index + 1}集", outline="大" * 130, script="正文" * 1000
            )
        with selected_columns(session) as columns:
            page = EpisodeService(session).list(p.id, p.active_workspace_id, limit=100)
        assert page.total == 200 and len(page.items) == 100 and page.episodes_version == 201
        body = page.model_dump(mode="json")
        assert all(item["outline_excerpt"] == "大" * 120 for item in body["items"])
        assert all("outline" not in item and "script" not in item for item in body["items"])
        assert len(json.dumps(body, ensure_ascii=False).encode("utf-8")) <= 256 * 1024
        assert not {("episodes", "script"), ("episodes", "outline")} & columns
        assert not any(isinstance(entity, Episode) for entity in session.identity_map.values())


def test_revision_list_does_not_load_episode_or_revision_full_text():
    with generation_session() as session:
        p = new_workbench(session)
        a = new_episode(session, p, script="前文")
        service = EpisodeService(session)
        service.patch(
            p.id,
            p.active_workspace_id,
            a.id,
            {"row_version": 1, "script": "后文", "change_source": "import"},
        )
        with selected_columns(session) as columns:
            summary = service.revisions(p.id, p.active_workspace_id, a.id)
        assert len(summary["items"]) == 1
        assert (
            not {
                ("episodes", "script"),
                ("episodes", "outline"),
                ("episode_script_revisions", "before_content"),
                ("episode_script_revisions", "after_content"),
            }
            & columns
        )


def test_revision_parent_chain_enforces_owner_workspace_and_internal_scope():
    with generation_session() as session:
        p, other = new_workbench(session), new_workbench(session)
        a = new_episode(session, p, script="前文")
        service = EpisodeService(session)
        service.patch(
            p.id,
            p.active_workspace_id,
            a.id,
            {"row_version": 1, "script": "后文", "change_source": "import"},
        )
        revision = service.revisions(p.id, p.active_workspace_id, a.id)["items"][0]
        with pytest.raises(NotFound):
            service.revisions(other.id, other.active_workspace_id, a.id, revision_id=revision.id)
        session.info["invocation_scope"] = SimpleNamespace(project_ids=frozenset({other.id}))
        with session.begin():
            assert session.scalar(select(EpisodeScriptRevision)) is None
        session.info.pop("invocation_scope")
        session.info["actor"] = actor(2)
        with session.begin():
            assert (
                session.scalar(
                    select(EpisodeScriptRevision).where(EpisodeScriptRevision.id == revision.id)
                )
                is None
            )
        session.info.pop("actor")
        with session.begin():
            entity = session.get(EpisodeScriptRevision, revision.id)
            assert scope_of(session, entity) == (None, p.id)
        session.info["actor"] = actor()
        with session.begin():
            session.get(ProjectWorkspace, p.active_workspace_id).archived_at = utcnow()
        with pytest.raises(WorkflowError) as archived, session.begin():
            entity = session.get(Episode, a.id)
            EpisodeRevisionService(session).append_locked(
                entity, before_content="前文", before_version=1, source="import"
            )
        assert archived.value.code == "workspace_archived"
        with session.begin():
            assert session.scalar(select(func.count()).select_from(EpisodeScriptRevision)) == 1


def test_workspace_and_deleted_episode_are_not_rebound_by_nested_ids():
    with generation_session() as session:
        p = new_workbench(session)
        a = new_episode(session, p)
        with session.begin():
            old = session.get(ProjectWorkspace, p.active_workspace_id)
            old.archived_at = utcnow()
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
            session.add(second)
            second_id = second.id
        service = EpisodeService(session)
        for operation in [
            lambda: service.get(p.id, second_id, a.id),
            lambda: service.revisions(p.id, second_id, a.id),
        ]:
            with pytest.raises(NotFound):
                operation()


def test_revision_bulk_write_cannot_bypass_the_workspace_guard():
    with generation_session() as session:
        p = new_workbench(session)
        a = new_episode(session, p, script="前文")
        EpisodeService(session).patch(
            p.id,
            p.active_workspace_id,
            a.id,
            {"row_version": 1, "script": "后文", "change_source": "import"},
        )
        with session.begin():
            session.get(ProjectWorkspace, p.active_workspace_id).archived_at = utcnow()
        with pytest.raises(WorkflowError) as denied, session.begin():
            session.execute(update(EpisodeScriptRevision).values(source="forged"))
        assert denied.value.code == "guarded_workspace_bulk_write"
