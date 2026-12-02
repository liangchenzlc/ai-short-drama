import pytest
from sqlalchemy import func, select, update

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import AIModelConfig, Episode, Project, ShotScript, WorkspaceSettings
from short_drama.service.projects.management.project import ProjectService
from tests.support.generation_fixtures import generation_session
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_workbench


def switch_payload(project, settings_version=1, *, archive=True):
    return {
        "project_row_version": project.row_version,
        "active_workspace_id": project.active_workspace_id,
        "settings_row_version": settings_version,
        "archive_current": archive,
    }


def test_new_workspace_copies_saved_settings_only_and_restore_preserves_versions():
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from short_drama.service.creation.writing.story.document import StoryDocumentService
    from tests.support.workbench_fixtures import new_episode

    with generation_session() as session:
        p = new_workbench(session)
        settings = WorkspaceSettingsService(session)
        a = settings.get(p.id, p.active_workspace_id)
        with session.begin():
            row = session.get(WorkspaceSettings, p.active_workspace_id)
            row.target_episode_duration_seconds, row.genre = 90, "悬疑"
            row.audience_gender = row.audience_age = None
        values = a.model_dump(
            exclude={"workspace_id", "created_at", "updated_at", "created_by", "updated_by"}
        )
        saved = settings.save(
            p.id,
            p.active_workspace_id,
            {
                "row_version": a.row_version,
                "origin": "novel",
                "source_text": "已保存原文",
                "format": "series",
                "planned_episode_count": 12,
                "aspect_ratio": "9:16",
                "visual_style": "",
            },
        )
        story = StoryDocumentService(session).patch(
            p.id,
            p.active_workspace_id,
            {
                "row_version": 1,
                "logline": "A故事",
                "synopsis": "A梗概",
                "world_background": "A背景",
                "global_outline": "A大纲",
            },
        )
        episode = new_episode(session, p, title="第一集", script="A正文")
        service = WorkspaceService(session)
        switched, created = service.create_workspace(
            p.id, switch_payload(p, saved.row_version), idempotency_key="archive-a"
        )
        b = switched.workspace
        assert created and b.id != p.active_workspace_id and b.sequence == 2
        inherited = settings.get(p.id, b.id)
        assert inherited.model_dump(include=set(values) - {"row_version"}) == saved.model_dump(
            include=set(values) - {"row_version"}
        )
        assert inherited.row_version == b.episodes_version == 1
        assert StoryDocumentService(session).get(p.id, b.id).model_dump(
            include={"logline", "synopsis", "world_background", "global_outline"}
        ) == {"logline": "", "synopsis": "", "world_background": "", "global_outline": ""}
        assert EpisodeService(session).list(p.id, b.id).total == 0
        assert (
            EpisodeService(session).get(p.id, p.active_workspace_id, episode.id).script == "A正文"
        )
        with pytest.raises(WorkflowError) as archived:
            EpisodeService(session).patch(
                p.id, p.active_workspace_id, episode.id, {"row_version": 1, "title": "禁止"}
            )
        assert archived.value.code == "workspace_archived"
        StoryDocumentService(session).patch(p.id, b.id, {"row_version": 1, "logline": "B故事"})
        restored = service.restore(
            p.id,
            p.active_workspace_id,
            {
                "project_row_version": switched.project.row_version,
                "active_workspace_id": b.id,
            },
        )
        assert restored.workspace.id == p.active_workspace_id
        assert restored.workspace.sequence == 1 and restored.workspace.episodes_version == 2
        assert restored.workspace.archived_at is restored.workspace.deleted_at is None
        assert StoryDocumentService(session).get(p.id, p.active_workspace_id) == story
        assert settings.get(p.id, p.active_workspace_id) == saved
        assert EpisodeService(session).get(p.id, p.active_workspace_id, episode.id) == episode
        replay, created = service.create_workspace(
            p.id, switch_payload(p, saved.row_version), idempotency_key="archive-a"
        )
        assert not created and replay.workspace.id == b.id
        assert replay.project.active_workspace_id == p.active_workspace_id
        assert replay.project.row_version == restored.project.row_version == 3
        assert service.list_archives(p.id).items[0].id == b.id


def test_discard_hides_graph_keeps_older_archive_and_never_reuses_sequence():
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import new_episode

    with generation_session() as session:
        p = new_workbench(session)
        service = WorkspaceService(session)
        first, _ = service.create_workspace(p.id, switch_payload(p), idempotency_key="keep-a")
        episode = new_episode(session, first.project, script="B正文")
        payload = switch_payload(first.project, archive=False)
        second, created = service.create_workspace(p.id, payload, idempotency_key="discard-b")
        assert created and second.workspace.sequence == 3
        assert second.workspace.id != first.workspace.id
        assert [w.id for w in service.list_archives(p.id).items] == [p.active_workspace_id]
        for action in (
            lambda: EpisodeService(session).get(p.id, first.workspace.id, episode.id),
            lambda: EpisodeService(session).patch(
                p.id, first.workspace.id, episode.id, {"row_version": 1, "title": "禁止"}
            ),
            lambda: service.restore(
                p.id,
                first.workspace.id,
                {"project_row_version": 3, "active_workspace_id": second.workspace.id},
            ),
            lambda: service.create_workspace(p.id, switch_payload(p), idempotency_key="keep-a"),
        ):
            with pytest.raises(NotFound):
                action()
        replay, created = service.create_workspace(p.id, payload, idempotency_key="discard-b")
        assert not created and replay.workspace.id == second.workspace.id
        with pytest.raises(WorkflowError) as different:
            service.create_workspace(
                p.id, payload | {"archive_current": True}, idempotency_key="discard-b"
            )
        assert different.value.code == "idempotency_conflict"
        session.info.pop("actor")
        with session.begin():
            rows = session.scalars(
                select(ProjectWorkspace).where(ProjectWorkspace.project_id == p.id)
            ).all()
            assert sorted(w.sequence for w in rows) == [1, 2, 3]
            assert all(
                (w.archived_at is None and w.deleted_at is None)
                if w.id == second.workspace.id
                else bool(w.archived_at) != bool(w.deleted_at)
                for w in rows
            )


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("project_row_version", 2, "project_version_conflict"),
        ("active_workspace_id", 9999, "workspace_version_conflict"),
        ("settings_row_version", 2, "entity_version_conflict"),
    ],
)
def test_new_workspace_rejects_each_stale_token_without_mutation(field, value, code):
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

    with generation_session() as session:
        p = new_workbench(session)
        with pytest.raises(WorkflowError) as stale:
            WorkspaceService(session).create_workspace(
                p.id, switch_payload(p) | {field: value}, idempotency_key="stale"
            )
        assert stale.value.code == code
        assert ProjectService(session).get(p.id) == p
        with session.begin():
            assert session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 1


def test_restore_current_and_stale_switch_tokens_are_conflicts():
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

    with generation_session() as session:
        p = new_workbench(session)
        service = WorkspaceService(session)
        with pytest.raises(WorkflowError) as current:
            service.restore(
                p.id,
                p.active_workspace_id,
                {
                    "project_row_version": p.row_version,
                    "active_workspace_id": p.active_workspace_id,
                },
            )
        assert current.value.code == "workspace_already_current"
        switched, _ = service.create_workspace(
            p.id, switch_payload(p), idempotency_key="restore-stale"
        )
        for changes, code in (
            ({"project_row_version": 1}, "project_version_conflict"),
            ({"active_workspace_id": p.active_workspace_id}, "workspace_version_conflict"),
        ):
            with pytest.raises(WorkflowError) as stale:
                service.restore(
                    p.id,
                    p.active_workspace_id,
                    {
                        "project_row_version": switched.project.row_version,
                        "active_workspace_id": switched.workspace.id,
                    }
                    | changes,
                )
            assert stale.value.code == code


def add_graph_media(session, graph, settings, storage):
    """Keep real upload/adoption services; tests replace only probe and object storage."""
    from io import BytesIO

    from fastapi import UploadFile

    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.storyboard.videos.uploads import ShotVideoUploadService
    from short_drama.service.media.image_groups.uploads import ImageUploadService
    from tests.unit.standard.assets.test_image_groups import pixels
    from tests.unit.standard.assets.test_manual_images import selection
    from tests.unit.standard.shot_video.test_manual_videos import video_file

    p, e, shot = graph.project, graph.episodes[0], graph.shot
    images = ImageUploadService(session, settings, storage)
    for kind, identifier in (("asset", graph.assets[0].id), ("shot", shot.id)):
        for index in range(2):
            upload = UploadFile(
                filename=f"{kind}-{index}.png", file=BytesIO(pixels((12 + index, 8)))
            )
            args = (
                (p.id, p.active_workspace_id, identifier, [upload])
                if kind == "asset"
                else (p.id, p.active_workspace_id, e.id, identifier, [upload])
            )
            group = (images.upload_asset if kind == "asset" else images.upload_shot)(*args)
            images.primary_for_scope(
                kind,
                p.id,
                p.active_workspace_id,
                identifier,
                selection(group.model_dump(mode="json")),
                **({"episode_id": e.id} if kind == "shot" else {}),
            )
    videos = ShotVideoUploadService(session, settings, storage)
    for _index in range(2):
        result = videos.upload(p.id, p.active_workspace_id, e.id, shot.id, video_file())
        current = ProjectStoryboardService(session).get(p.id, p.active_workspace_id, e.id, shot.id)
        videos.select_current(
            p.id,
            p.active_workspace_id,
            e.id,
            shot.id,
            {"row_version": current.row_version, "video_id": result.id},
        )
    drafts = UserCreationDraftService(session, settings, storage)
    for purpose, identifier in (
        ("asset_image", graph.assets[0].id),
        ("storyboard_image", shot.id),
        ("storyboard_video", shot.id),
    ):
        saved = drafts.save_for_scope(
            p.id,
            p.active_workspace_id,
            purpose,
            identifier,
            {"input_text": f"A的{purpose}输入", "model_config_id": None},
        )
        drafts.save_for_scope(
            p.id,
            p.active_workspace_id,
            purpose,
            identifier,
            {"row_version": saved.row_version, "input_text": f"A的{purpose}第二次输入"},
        )


def read_graph(session, graph, settings, storage):
    from short_drama.domain import AssetVersion, MediaFile
    from short_drama.service.creation.assets.management.library import AssetLibraryService
    from short_drama.service.creation.drafts.drafts import UserCreationDraftService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.storyboard.videos.video import ShotVideoService
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from short_drama.service.creation.writing.story.document import StoryDocumentService
    from short_drama.service.media.image_groups.groups import ImageGroupService

    p, e, s = graph.project, graph.episodes[0], graph.shot
    args = p.id, p.active_workspace_id
    images, drafts = (
        ImageGroupService(session, settings, storage),
        UserCreationDraftService(session, settings, storage),
    )
    result = {
        "settings": WorkspaceSettingsService(session).get(*args),
        "story": StoryDocumentService(session).get(*args),
        "episodes": [EpisodeService(session).get(*args, episode.id) for episode in graph.episodes],
        "subject": SubjectService(session).get(*args, graph.subject.id),
        "assets": [
            AssetLibraryService(session, settings, storage).get(*args, asset.id)
            for asset in graph.assets
        ],
        "shot": ProjectStoryboardService(session, settings, storage).get(*args, e.id, s.id),
        "drafts": [
            drafts.get_for_scope(*args, purpose, identifier)
            for purpose, identifier in (
                ("asset_image", graph.assets[0].id),
                ("storyboard_image", s.id),
                ("storyboard_video", s.id),
            )
        ],
        "asset_images": images.history_for_scope("asset", *args, graph.assets[0].id),
        "shot_images": images.history_for_scope("shot", *args, s.id, episode_id=e.id),
        "videos": ShotVideoService(session, settings, storage).list(*args, e.id, s.id),
        "revisions": EpisodeService(session).revisions(*args, e.id),
    }
    with session.begin():
        result["versions"] = session.execute(
            select(AssetVersion.__table__)
            .where(AssetVersion.asset_id == graph.assets[0].id)
            .order_by(AssetVersion.id)
        ).all()
        result["media"] = session.execute(
            select(MediaFile.__table__).where(MediaFile.project_id == p.id).order_by(MediaFile.id)
        ).all()
    return result


def test_complete_workspace_roundtrip_retains_ids_inputs_and_media_history(monkeypatch):
    from short_drama.core.config import Settings
    from short_drama.domain import AIGenerationRecord, AsyncTask
    from short_drama.service.creation.assembly.rendering.renderer import VideoRenderer
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
    from tests.support.workbench_fixtures import new_episode, new_workbench_graph
    from tests.unit.standard.assets.test_manual_images import VersionedStorage
    from tests.unit.standard.shot_video.test_manual_videos import fake_probe

    monkeypatch.setattr(VideoRenderer, "probe", fake_probe)
    with generation_session() as session:
        graph = new_workbench_graph(session)
        p, settings, storage = graph.project, Settings(_env_file=None), VersionedStorage()
        add_graph_media(session, graph, settings, storage)
        before = read_graph(session, graph, settings, storage)
        assert len(before["media"]) == 6 and len(before["versions"]) == 3
        assert (
            before["asset_images"]["total"]
            == before["shot_images"]["total"]
            == before["videos"].total
            == 2
        )
        assert before["shot"].has_image and before["shot"].has_video
        service = WorkspaceService(session)
        b, _ = service.create_workspace(p.id, switch_payload(p, 2), idempotency_key="full-a")
        assert read_graph(session, graph, settings, storage) == before
        assert EpisodeService(session).list(p.id, b.workspace.id).total == 0
        assert SubjectService(session).list(p.id, b.workspace.id).total == 0
        new_episode(session, b.project, title="B的新集", script="B正文")
        inherited = WorkspaceSettingsService(session).get(p.id, b.workspace.id)
        WorkspaceSettingsService(session).save(
            p.id,
            b.workspace.id,
            {"row_version": inherited.row_version, "source_text": "B原文"},
        )
        restored = service.restore(
            p.id,
            p.active_workspace_id,
            {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
        )
        assert restored.workspace.id == p.active_workspace_id
        assert read_graph(session, graph, settings, storage) == before
        archived = service.list_archives(p.id).items[0]
        assert archived.id == b.workspace.id and archived.episode_count == 1
        with session.begin():
            for model in (AIModelConfig, AsyncTask, AIGenerationRecord):
                assert session.scalar(select(func.count()).select_from(model)) == 0
        assert len(storage.objects) == 6 and not storage.deleted


def test_archive_page_batches_only_page_ids_and_counts_in_use_content(monkeypatch):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.service.creation.assets.management.library import AssetLibraryService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import (
        new_asset,
        new_episode,
        new_shot,
        new_subject,
        new_workbench_graph,
    )

    with generation_session() as session:
        graph = new_workbench_graph(session)
        p, service = graph.project, WorkspaceService(session)
        subject = new_subject(session, p, kind="prop", name="已归档的信纸")
        SubjectService(session).patch(
            p.id, p.active_workspace_id, subject.id, {"row_version": 1, "archived": True}
        )
        asset = new_asset(session, p, kind="prop", name="已删除的信纸")
        AssetLibraryService(session).delete(p.id, p.active_workspace_id, asset.id, 1)
        shot = new_shot(session, p, graph.episodes[1], title="已删除的镜头")
        ProjectStoryboardService(session).delete(
            p.id,
            p.active_workspace_id,
            graph.episodes[1].id,
            shot.id,
            row_version=1,
            shots_version=2,
        )
        deleted = new_episode(session, p, title="已删除的分集")
        new_shot(session, p, deleted, title="随集删除")
        current = EpisodeService(session).get(p.id, p.active_workspace_id, deleted.id)
        episodes_version = (
            EpisodeService(session).list(p.id, p.active_workspace_id).episodes_version
        )
        EpisodeService(session).delete(
            p.id,
            p.active_workspace_id,
            deleted.id,
            row_version=current.row_version,
            episodes_version=episodes_version,
        )
        b, _ = service.create_workspace(p.id, switch_payload(p, 2), idempotency_key="count-a")
        new_episode(session, b.project, title="B分集")
        c, _ = service.create_workspace(p.id, switch_payload(b.project), idempotency_key="count-b")
        calls, queries = [], []
        counts = WorkspaceDAO.content_counts

        def record_counts(self, identifiers):
            calls.append(identifiers)
            return counts(self, identifiers)

        from sqlalchemy import event

        def record_query(_connection, _cursor, statement, parameters, _context, _many):
            if "GROUP BY" in statement:
                queries.append((statement, parameters))

        monkeypatch.setattr(WorkspaceDAO, "content_counts", record_counts)
        event.listen(session.get_bind(), "before_cursor_execute", record_query)
        try:
            page = service.list_archives(p.id, offset=1, limit=1)
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", record_query)
        assert (page.total, page.offset, page.limit) == (2, 1, 1)
        archived = page.items[0]
        assert archived.id == p.active_workspace_id
        assert (
            archived.episode_count,
            archived.subject_count,
            archived.asset_count,
            archived.shot_count,
        ) == (2, 1, 2, 1)
        assert calls == [[p.active_workspace_id]]
        assert len(queries) == 4
        assert all(
            p.active_workspace_id in parameters
            and b.workspace.id not in parameters
            and c.workspace.id not in parameters
            for _statement, parameters in queries
        )
        assert service.list_archives(p.id, offset=2).items == []
        assert service.list_archives(p.id, limit=1).items[0].episode_count == 1


def test_archive_order_uses_creation_sequence_after_restoring_and_rearchiving():
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

    with generation_session() as session:
        p = new_workbench(session)
        service = WorkspaceService(session)
        b, _ = service.create_workspace(p.id, switch_payload(p), idempotency_key="order-b")
        restored = service.restore(
            p.id,
            p.active_workspace_id,
            {"project_row_version": b.project.row_version, "active_workspace_id": b.workspace.id},
        )
        c, _ = service.create_workspace(
            p.id, switch_payload(restored.project), idempotency_key="order-c"
        )
        page = service.list_archives(p.id)
        assert [w.id for w in page.items] == [b.workspace.id, p.active_workspace_id]
        assert [w.sequence for w in page.items] == [2, 1]
        assert page.items[0].archived_at < page.items[1].archived_at
        assert c.workspace.sequence == 3


def test_lifecycle_hides_canvas_deleted_and_other_owner_projects():
    from short_drama.service.creation.workspaces.lifecycle import WorkspaceService

    with generation_session() as session:
        p = new_workbench(session)
        canvas = ProjectService(session).create_project(
            {"name": "画布", "workspace_mode": "infinite_canvas"},
            idempotency_key="lifecycle-canvas",
        )
        service = WorkspaceService(session)

        def assert_hidden(project_id):
            for operation in (
                lambda: service.list_archives(project_id),
                lambda: service.create_workspace(
                    project_id, switch_payload(p), idempotency_key="hidden"
                ),
                lambda: service.restore(
                    project_id,
                    p.active_workspace_id,
                    {
                        "project_row_version": p.row_version,
                        "active_workspace_id": p.active_workspace_id,
                    },
                ),
            ):
                with pytest.raises(NotFound):
                    operation()

        assert_hidden(canvas.id)
        session.info["actor"] = actor(2)
        assert_hidden(p.id)
        session.info["actor"] = actor()
        ProjectService(session).delete_project(p.id, p.row_version)
        assert_hidden(p.id)


def test_standard_project_has_current_workspace_and_empty_documents():
    with generation_session() as session:
        project = new_workbench(session)
        assert project.model_dump().get("active_workspace_id") is not None
        from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings
        from short_drama.service.creation.workspaces.access import require_workspace

        with session.begin():
            workspace = require_workspace(session, project.id, project.active_workspace_id)
            assert workspace.sequence == workspace.episodes_version == 1
            assert workspace.archived_at is None and workspace.deleted_at is None
            settings = session.get(WorkspaceSettings, workspace.id)
            story = session.get(StoryDocument, workspace.id)
            assert settings.row_version == story.row_version == 1
            assert (settings.origin, settings.source_text, settings.format) == (None, "", "single")
            assert (settings.planned_episode_count, settings.aspect_ratio) == (1, "9:16")
            assert (settings.visual_style, settings.audience_gender, settings.audience_age) == (
                "",
                "all",
                "young",
            )
            assert (
                story.logline,
                story.synopsis,
                story.world_background,
                story.global_outline,
            ) == ("", "", "", "")
            assert settings.created_by == settings.updated_by == 1
            assert story.created_by == story.updated_by == workspace.created_by == 1
            for model in (AIModelConfig, Episode, ShotScript):
                assert session.scalar(select(func.count()).select_from(model)) == 0
            assert session.scalar(select(func.count()).select_from(ProjectWorkspace)) == 1
        assert project.model_dump(mode="json")["active_workspace_id"] == str(workspace.id)


def test_canvas_creation_keeps_idempotency_and_has_no_workbench():
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    with generation_session() as session:
        service = ProjectService(session)
        payload = {"name": "画布", "workspace_mode": "infinite_canvas"}
        first = service.create_project(payload, idempotency_key="canvas-without-workbench")
        replay = service.create_project(payload, idempotency_key="canvas-without-workbench")
        assert first.id == replay.id and first.primary_canvas_id == replay.primary_canvas_id
        assert first.active_workspace_id is None
        with session.begin():
            for model in (ProjectWorkspace, WorkspaceSettings, StoryDocument):
                assert session.scalar(select(func.count()).select_from(model)) == 0


def test_initial_document_failure_rolls_back_project_and_workspace(monkeypatch):
    from short_drama.dao.creation.workspaces.lifecycle import WorkspaceDAO
    from short_drama.domain import ProjectWorkspace, StoryDocument, WorkspaceSettings

    def fail_document(*args, **kwargs):
        raise RuntimeError("document initialization failed")

    monkeypatch.setattr(WorkspaceDAO, "create_story_document", fail_document)
    with generation_session() as session:
        with pytest.raises(RuntimeError, match="document initialization failed"):
            new_workbench(session)
        with session.begin():
            for model in (Project, ProjectWorkspace, WorkspaceSettings, StoryDocument):
                assert session.scalar(select(func.count()).select_from(model)) == 0


def test_workspace_access_checks_owner_nesting_deletion_then_writability():
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        first, second = new_workbench(session), new_workbench(session)
        with session.begin():
            stale_story = session.get(StoryDocument, first.active_workspace_id)
        trusted_actor = session.info.pop("actor")
        with session.begin():
            workspace = session.get(ProjectWorkspace, first.active_workspace_id)
            workspace.archived_at = utcnow()
        session.info["actor"] = trusted_actor
        with session.begin():
            assert require_workspace(session, first.id, first.active_workspace_id).archived_at
            assert (
                session.scalar(
                    select(StoryDocument).where(
                        StoryDocument.workspace_id == first.active_workspace_id
                    )
                )
                is not None
            )
            with pytest.raises(NotFound):
                require_workspace(session, second.id, first.active_workspace_id, writable=True)
            with pytest.raises(WorkflowError) as archived:
                require_workspace(session, first.id, first.active_workspace_id, writable=True)
            assert archived.value.code == "workspace_archived" and archived.value.status_code == 409
        with pytest.raises(WorkflowError) as archived:
            with session.begin():
                stale_story.synopsis = "identity-map write"
                session.flush()
        assert archived.value.code == "workspace_archived"
        with pytest.raises(WorkflowError) as bulk:
            with session.begin():
                session.execute(update(StoryDocument).values(synopsis="bulk write"))
        assert bulk.value.code == "guarded_workspace_bulk_write"
        session.info["actor"] = actor(2)
        with session.begin(), pytest.raises(NotFound):
            require_workspace(session, first.id, first.active_workspace_id, writable=True)
        session.info.pop("actor")
        with session.begin():
            workspace = session.get(ProjectWorkspace, first.active_workspace_id)
            workspace.archived_at, workspace.deleted_at = None, utcnow()
        session.info["actor"] = trusted_actor
        with session.begin():
            assert (
                session.scalar(
                    select(StoryDocument).where(
                        StoryDocument.workspace_id == first.active_workspace_id
                    )
                )
                is None
            )
            assert (
                session.scalar(
                    select(ProjectWorkspace).where(ProjectWorkspace.id == first.active_workspace_id)
                )
                is None
            )
            for writable in (False, True):
                with pytest.raises(NotFound):
                    require_workspace(
                        session, first.id, first.active_workspace_id, writable=writable
                    )


@pytest.mark.parametrize("with_actor", [False, True])
def test_orphan_workspace_cannot_be_accessed_by_internal_or_actor_calls(with_actor):
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        saved_actor = session.info.pop("actor")
        with session.begin():
            session.add(
                ProjectWorkspace(
                    id=9001,
                    project_id=9000,
                    sequence=1,
                    episodes_version=1,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.add(
                StoryDocument(
                    workspace_id=9001,
                    logline="",
                    synopsis="",
                    world_background="",
                    global_outline="",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        if with_actor:
            session.info["actor"] = saved_actor
        with session.begin():
            with pytest.raises(NotFound):
                require_workspace(session, 9000, 9001)
            if with_actor:
                assert session.scalar(select(StoryDocument)) is None


def test_deleted_project_hides_workspace_and_keeps_pointer():
    from short_drama.domain import ProjectWorkspace, StoryDocument
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        project = new_workbench(session)
        ProjectService(session).delete_project(project.id, project.row_version)
        with session.begin():
            with pytest.raises(NotFound):
                require_workspace(session, project.id, project.active_workspace_id)
            assert session.scalar(select(ProjectWorkspace)) is None
            assert session.scalar(select(StoryDocument)) is None
        session.info.pop("actor")
        with session.begin():
            assert (
                session.get(Project, project.id).active_workspace_id == project.active_workspace_id
            )


def test_writability_uses_current_pointer_even_without_archive_timestamps():
    from short_drama.domain import ProjectWorkspace
    from short_drama.service.base import utcnow
    from short_drama.service.creation.workspaces.access import require_workspace

    with generation_session() as session:
        project = new_workbench(session)
        with session.begin():
            session.add(
                ProjectWorkspace(
                    id=9002,
                    project_id=project.id,
                    sequence=2,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
        with session.begin():
            assert require_workspace(
                session, project.id, project.active_workspace_id, writable=True
            )
            other = require_workspace(session, project.id, 9002)
            assert other.archived_at is None and other.deleted_at is None
            with pytest.raises(WorkflowError) as stale:
                require_workspace(session, project.id, other.id, writable=True)
            assert stale.value.code == "workspace_archived"
