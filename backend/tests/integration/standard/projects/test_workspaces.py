from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from short_drama.domain import Project, ProjectScript, ShotScript
from short_drama.service.projects.management.project import ProjectService
from tests.support.workbench_fixtures import new_workbench

pytestmark = pytest.mark.integration


def test_standard_project_creates_current_workspace_atomically(db_session):
    project = new_workbench(db_session)
    assert project.model_dump().get("active_workspace_id") is not None
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings
    from short_drama.service.creation.workspaces.access import require_workspace

    with db_session.begin():
        workspace = require_workspace(db_session, project.id, project.active_workspace_id)
        assert workspace.sequence == workspace.episodes_version == 1
        assert workspace.archived_at is None and workspace.deleted_at is None
        assert db_session.get(WorkspaceSettings, workspace.id) is not None
        assert db_session.get(StoryDocument, workspace.id) is not None
        for model in (ProjectScript, ShotScript):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0
        assert db_session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 1


def test_mysql_rejects_cross_project_current_workspace(db_session):
    first, second = new_workbench(db_session), new_workbench(db_session)
    with db_session.get_bind().connect() as connection:
        with pytest.raises(IntegrityError):
            with connection.begin():
                connection.execute(
                    Project.__table__.update()
                    .where(Project.id == first.id)
                    .values(active_workspace_id=second.active_workspace_id)
                )
    assert ProjectService(db_session).get(first.id).active_workspace_id == first.active_workspace_id


def test_initialization_failure_has_no_partial_database_records(db_session, monkeypatch):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    def fail_document(*args, **kwargs):
        raise RuntimeError("document initialization failed")

    monkeypatch.setattr(WorkspaceDAO, "create_story_document", fail_document)
    with pytest.raises(RuntimeError, match="document initialization failed"):
        new_workbench(db_session)
    with db_session.begin():
        for model in (Project, ProjectWorkspace, WorkspaceSettings, StoryDocument):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0


def test_canvas_project_has_no_workspace_and_replays_original_creation(db_session):
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    service = ProjectService(db_session)
    payload = {"name": "画布", "workspace_mode": "infinite_canvas"}
    first = service.create_project(payload, idempotency_key="mysql-canvas-without-workbench")
    replay = service.create_project(payload, idempotency_key="mysql-canvas-without-workbench")
    assert first.id == replay.id and first.primary_canvas_id == replay.primary_canvas_id
    assert first.active_workspace_id is None
    with db_session.begin():
        for model in (ProjectWorkspace, WorkspaceSettings, StoryDocument):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0


def test_explicit_null_audiences_survive_settings_insert(db_session):
    from short_drama.domain import WorkspaceSettings
    from short_drama.service.base import utcnow

    project = new_workbench(db_session)
    with db_session.begin():
        db_session.delete(db_session.get(WorkspaceSettings, project.active_workspace_id))
        db_session.flush()
        settings = WorkspaceSettings(
            workspace_id=project.active_workspace_id,
            audience_gender=None,
            audience_age=None,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db_session.add(settings)
        db_session.flush()
        db_session.expire(settings)
        assert settings.audience_gender is None and settings.audience_age is None


def lifecycle_snapshot(session, project_id):
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    # Unfiltered persistence evidence uses a separate read-only connection, not an actor bypass.
    with session.get_bind().connect() as connection:
        rows = {
            "project": connection.execute(
                select(Project.__table__).where(Project.id == project_id)
            ).all()
        }
        workspaces = ProjectWorkspace.__table__
        rows["workspaces"] = connection.execute(
            select(workspaces)
            .where(workspaces.c.project_id == project_id)
            .order_by(workspaces.c.id)
        ).all()
        for model in (WorkspaceSettings, StoryDocument):
            rows[model.__tablename__] = connection.execute(
                select(model.__table__)
                .join(workspaces, workspaces.c.id == model.workspace_id)
                .where(workspaces.c.project_id == project_id)
                .order_by(model.workspace_id)
            ).all()
        return rows


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize("failure", ["story", "pointer"])
def test_mysql_new_workspace_failure_rolls_back_every_lifecycle_record(
    db_session, monkeypatch, archive, failure
):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.unit.standard.projects.test_workspaces import switch_payload

    project = new_workbench(db_session)
    before = lifecycle_snapshot(db_session, project.id)
    if failure == "story":

        def fail_story(*_args, **_kwargs):
            raise RuntimeError("new story failed")

        monkeypatch.setattr(WorkspaceDAO, "create_story_document", fail_story)
    else:
        switch = WorkspaceService._switch_project

        def fail_pointer(self, *args):
            switch(self, *args)
            raise RuntimeError("pointer failed after flush")

        monkeypatch.setattr(WorkspaceService, "_switch_project", fail_pointer)
    with pytest.raises(RuntimeError, match="failed"):
        WorkspaceService(db_session).create_workspace(
            project.id,
            switch_payload(project, archive=archive),
            idempotency_key=f"rollback-{archive}-{failure}",
        )
    assert lifecycle_snapshot(db_session, project.id) == before
    assert (
        ProjectService(db_session).get(project.id).active_workspace_id
        == project.active_workspace_id
    )


def test_mysql_restore_pointer_failure_rolls_back_both_workspace_states(db_session, monkeypatch):
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.unit.standard.projects.test_workspaces import switch_payload

    p = new_workbench(db_session)
    service = WorkspaceService(db_session)
    b, _ = service.create_workspace(p.id, switch_payload(p), idempotency_key="restore-failure")
    before = lifecycle_snapshot(db_session, p.id)
    switch = WorkspaceService._switch_project

    def fail_pointer(self, *args):
        switch(self, *args)
        raise RuntimeError("restore pointer failed")

    monkeypatch.setattr(WorkspaceService, "_switch_project", fail_pointer)
    with pytest.raises(RuntimeError, match="restore pointer failed"):
        service.restore(
            p.id,
            p.active_workspace_id,
            {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
        )
    assert lifecycle_snapshot(db_session, p.id) == before


@pytest.mark.parametrize("request_context", [False, True])
@pytest.mark.parametrize("command", ["create", "restore"])
def test_mysql_competing_lifecycle_commands_accept_one_project_version(
    db_session, request_context, command
):
    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.support.integration.identity import session_factory
    from tests.unit.standard.projects.test_workspaces import switch_payload

    p = new_workbench(db_session)
    initial = p
    if command == "restore":
        initial, _ = WorkspaceService(db_session).create_workspace(
            p.id, switch_payload(p), idempotency_key="competition-initial"
        )
        initial = initial.project
    factory, barrier = session_factory(db_session.get_bind()), Barrier(2)

    def run(index):
        with factory() as session:
            if request_context:
                session.info["request_project"] = p.id
            service = WorkspaceService(session)
            barrier.wait(timeout=10)
            try:
                if command == "create":
                    result, _ = service.create_workspace(
                        p.id,
                        switch_payload(initial, archive=bool(index)),
                        idempotency_key=f"compete-{index}",
                    )
                else:
                    result = service.restore(
                        p.id,
                        p.active_workspace_id,
                        {
                            "project_row_version": initial.row_version,
                            "active_workspace_id": initial.active_workspace_id,
                        },
                    )
                return "success", result.project.row_version
            except WorkflowError as error:
                return error.code, error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, range(2)))
    assert sorted(outcome[0] for outcome in outcomes) == ["project_version_conflict", "success"]
    latest = ProjectService(db_session).get(p.id)
    assert latest.row_version == initial.row_version + 1
    with factory() as session, session.begin():
        rows = (
            session.execute(
                select(ProjectWorkspace.__table__).where(ProjectWorkspace.project_id == p.id)
            )
            .mappings()
            .all()
        )
        assert len(rows) == 2
        assert all(
            (w["archived_at"] is None and w["deleted_at"] is None)
            if w["id"] == latest.active_workspace_id
            else bool(w["archived_at"]) != bool(w["deleted_at"])
            for w in rows
        )


@pytest.mark.parametrize("request_context", [False, True])
def test_mysql_switch_waits_for_project_before_reading_inherited_settings(
    db_session, request_context
):
    from sqlalchemy import event

    from short_drama.core.exceptions import WorkflowError
    from short_drama.domain import WorkspaceSettings
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.support.integration.identity import session_factory
    from tests.unit.standard.projects.test_workspaces import switch_payload

    p = new_workbench(db_session)
    factory, waiting = session_factory(db_session.get_bind()), Event()
    engine = db_session.get_bind()

    def lock_statement(_connection, _cursor, statement, _parameters, _context, _many):
        if "FROM projects" in statement and "FOR UPDATE" in statement:
            waiting.set()

    def create():
        with factory() as session:
            if request_context:
                session.info["request_project"] = p.id
            try:
                WorkspaceService(session).create_workspace(
                    p.id, switch_payload(p), idempotency_key="waiting-settings"
                )
                return "success"
            except WorkflowError as error:
                return error.code

    with factory() as writer, ThreadPoolExecutor(max_workers=1) as pool:
        with writer.begin():
            writer.get(Project, p.id, with_for_update=True)
            saved = writer.get(WorkspaceSettings, p.active_workspace_id)
            saved.source_text, saved.row_version = "并发保存后的原文", 2
            writer.flush()
            event.listen(engine, "before_cursor_execute", lock_statement)
            future = pool.submit(create)
            assert waiting.wait(timeout=10), "contender did not try the Project lock"
        try:
            assert future.result(timeout=15) == "entity_version_conflict"
        finally:
            event.remove(engine, "before_cursor_execute", lock_statement)
    assert ProjectService(db_session).get(p.id).active_workspace_id == p.active_workspace_id


def test_mysql_complete_graph_archive_restore_and_discard_visibility(db_session, monkeypatch):
    from short_drama.core.config import Settings
    from short_drama.core.exceptions import NotFound, WorkflowError
    from short_drama.domain import (
        AIGenerationRecord,
        AIModelConfig,
        AsyncTask,
        MediaFile,
        ProjectWorkspace,
    )
    from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.storyboard.videos.video import ShotVideoService
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from short_drama.service.media.image_groups.groups import ImageGroupService
    from tests.support.workbench_fixtures import new_workbench_graph
    from tests.unit.standard.assets.test_manual_images import VersionedStorage
    from tests.unit.standard.projects.test_workspaces import (
        add_graph_media,
        read_graph,
        switch_payload,
    )
    from tests.unit.standard.shot_video.test_manual_videos import fake_probe

    monkeypatch.setattr(VideoRenderer, "probe", fake_probe)
    graph, settings, storage = (
        new_workbench_graph(db_session),
        Settings(_env_file=None),
        VersionedStorage(),
    )
    p, service = graph.project, WorkspaceService(db_session)
    add_graph_media(db_session, graph, settings, storage)
    before = read_graph(db_session, graph, settings, storage)
    b, _ = service.create_workspace(p.id, switch_payload(p, 2), idempotency_key="mysql-full-a")
    copied = WorkspaceSettingsService(db_session).get(p.id, b.workspace.id)
    assert (
        copied.source_text == "雨夜的原始小说"
        and copied.audience_gender is copied.audience_age is None
    )
    assert copied.row_version == 1
    assert read_graph(db_session, graph, settings, storage) == before
    restored = service.restore(
        p.id,
        p.active_workspace_id,
        {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
    )
    assert read_graph(db_session, graph, settings, storage) == before
    c, _ = service.create_workspace(
        p.id, switch_payload(restored.project, 2, archive=False), idempotency_key="mysql-discard-a"
    )
    assert c.workspace.sequence == 3
    assert [w.id for w in service.list_archives(p.id).items] == [b.workspace.id]
    images, videos = (
        ImageGroupService(db_session, settings, storage),
        ShotVideoService(db_session, settings, storage),
    )
    args = p.id, p.active_workspace_id
    for action in (
        lambda: EpisodeService(db_session).get(*args, graph.episodes[0].id),
        lambda: EpisodeService(db_session).revisions(*args, graph.episodes[0].id),
        lambda: UserCreationDraftService(db_session).get_for_scope(
            *args, "asset_image", graph.assets[0].id
        ),
        lambda: images.history_for_scope("asset", *args, graph.assets[0].id),
        lambda: images.detail(before["asset_images"]["items"][0]["id"]),
        lambda: videos.list(*args, graph.episodes[0].id, graph.shot.id),
        lambda: service.restore(
            p.id,
            p.active_workspace_id,
            {"project_row_version": c.project.row_version, "active_workspace_id": c.workspace.id},
        ),
    ):
        with pytest.raises(NotFound):
            action()
    with pytest.raises(WorkflowError) as readonly:
        EpisodeService(db_session).create(
            p.id, b.workspace.id, {"episodes_version": 1}, idempotency_key="archived-create"
        )
    assert readonly.value.code == "workspace_archived"
    saved_actor = db_session.info.pop("actor")
    with db_session.begin():
        rows = db_session.scalars(
            select(ProjectWorkspace).where(ProjectWorkspace.project_id == p.id)
        ).all()
        assert (
            len(rows) == 3 and db_session.scalar(select(func.count()).select_from(MediaFile)) == 6
        )
        for model in (AIModelConfig, AsyncTask, AIGenerationRecord):
            assert db_session.scalar(select(func.count()).select_from(model)) == 0
    db_session.info["actor"] = saved_actor
    assert len(storage.objects) == 6 and not storage.deleted


def test_mysql_replay_never_switches_back_or_recreates_discarded_identity(db_session):
    from short_drama.core.exceptions import NotFound, WorkflowError
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.unit.standard.projects.test_workspaces import switch_payload

    p, service = new_workbench(db_session), WorkspaceService(db_session)
    payload = switch_payload(p)
    b, _ = service.create_workspace(p.id, payload, idempotency_key="mysql-replay-b")
    restored = service.restore(
        p.id,
        p.active_workspace_id,
        {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
    )
    replay, created = service.create_workspace(p.id, payload, idempotency_key="mysql-replay-b")
    assert not created and replay.workspace.id == b.workspace.id
    assert replay.project.active_workspace_id == p.active_workspace_id
    assert replay.project.row_version == restored.project.row_version
    with pytest.raises(WorkflowError) as conflict:
        service.create_workspace(
            p.id, payload | {"archive_current": False}, idempotency_key="mysql-replay-b"
        )
    assert conflict.value.code == "idempotency_conflict"
    current_b = service.restore(
        p.id,
        b.workspace.id,
        {
            "project_row_version": restored.project.row_version,
            "active_workspace_id": p.active_workspace_id,
        },
    )
    c, _ = service.create_workspace(
        p.id, switch_payload(current_b.project, archive=False), idempotency_key="mysql-discard-b"
    )
    with pytest.raises(NotFound):
        service.create_workspace(p.id, payload, idempotency_key="mysql-replay-b")
    assert ProjectService(db_session).get(p.id).active_workspace_id == c.workspace.id
    with db_session.get_bind().connect() as connection:
        rows = (
            connection.execute(
                select(ProjectWorkspace.__table__).where(ProjectWorkspace.project_id == p.id)
            )
            .mappings()
            .all()
        )
        assert sorted(w["sequence"] for w in rows) == [1, 2, 3]
        discarded = next(w for w in rows if w["id"] == b.workspace.id)
        assert discarded["deleted_at"] is not None and discarded["creation_key"] is not None


def test_mysql_simultaneous_same_key_creates_one_workspace_and_replays(db_session):
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from tests.support.integration.identity import session_factory
    from tests.unit.standard.projects.test_workspaces import switch_payload

    p, barrier = new_workbench(db_session), Barrier(2)
    factory = session_factory(db_session.get_bind())

    def run(_index):
        with factory() as session:
            session.info["request_project"] = p.id
            barrier.wait(timeout=10)
            result, created = WorkspaceService(session).create_workspace(
                p.id, switch_payload(p), idempotency_key="mysql-concurrent-replay"
            )
            return result.workspace.id, result.project.row_version, created

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert len({result[0] for result in results}) == 1
    assert [result[1] for result in results] == [2, 2]
    assert sorted(result[2] for result in results) == [False, True]
    with db_session.begin():
        assert db_session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 2
