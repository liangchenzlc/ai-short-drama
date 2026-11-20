import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import (
    MediaFile,
    ProjectAssembly,
    ProjectAssemblyClip,
    ProjectRenderJob,
    ProjectWorkspace,
)
from short_drama.service.base import utcnow
from short_drama.service.creation.assembly.document.assembly import ProjectAssemblyService
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from short_drama.utils.snowflake import next_id
from tests.integration.standard.assets.test_asset_image_generation import flow as flow
from tests.integration.standard.sound.test_project_sound import setup as setup_sound
from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench


def test_sound_defaults_and_clip_dual_owner_constraints_are_physical(mysql_engine):
    inspector = inspect(mysql_engine)
    assert inspector.get_pk_constraint("project_sound_modes")["constrained_columns"] == [
        "workspace_id"
    ]
    assert inspector.get_pk_constraint("project_voice_defaults")["constrained_columns"] == [
        "workspace_id"
    ]
    clip_fks = inspector.get_foreign_keys("project_assembly_clips")
    assert any(fk["constrained_columns"] == ["assembly_id", "workspace_id"] for fk in clip_fks)
    assert any(fk["constrained_columns"] == ["shot_id", "workspace_id"] for fk in clip_fks)


def test_mysql_rejects_either_clip_owner_mismatch_but_allows_shared_project_media(
    db_session, mysql_engine
):
    project = new_workbench(db_session)
    a_workspace = project.active_workspace_id
    a_episode = new_episode(db_session, project)
    a_shot = new_shot(db_session, project, a_episode)
    service = ProjectAssemblyService(db_session)
    a_assembly = int(service.initialize(project.id, a_workspace)["assembly"]["id"])
    switched, _ = WorkspaceService(db_session).create_workspace(
        project.id,
        {
            "project_row_version": project.row_version,
            "active_workspace_id": a_workspace,
            "settings_row_version": 1,
            "archive_current": True,
        },
        idempotency_key="physical-clip-b",
    )
    current = switched.project
    b_workspace = current.active_workspace_id
    b_episode = new_episode(db_session, current)
    b_shot = new_shot(db_session, current, b_episode)
    b_assembly = int(service.initialize(project.id, b_workspace)["assembly"]["id"])
    media_id = next_id()
    db_session.add(
        MediaFile(
            id=media_id,
            project_id=project.id,
            format_code="video/mp4",
            storage_locator="minio://test/shared-a-b.mp4",
            original_name="shared",
        )
    )
    db_session.commit()
    clips = ProjectAssemblyClip.__table__
    for assembly_id, shot_id, constraint in (
        (a_assembly, b_shot.id, "fk_assembly_clips_assembly_workspace"),
        (b_assembly, a_shot.id, "fk_assembly_clips_shot_workspace"),
    ):
        with mysql_engine.begin() as connection, pytest.raises(IntegrityError) as error:
            connection.execute(
                clips.insert().values(
                    id=next_id(),
                    assembly_id=assembly_id,
                    workspace_id=b_workspace,
                    shot_id=shot_id,
                    media_id=media_id,
                    position=99,
                )
            )
        assert constraint in str(error.value.orig)
    with mysql_engine.begin() as connection:
        connection.execute(
            clips.insert().values(
                id=next_id(),
                assembly_id=b_assembly,
                workspace_id=b_workspace,
                shot_id=None,
                source_type="video",
                media_id=media_id,
                position=99,
            )
        )
    with mysql_engine.begin() as connection, pytest.raises(IntegrityError) as error:
        connection.execute(
            ProjectAssembly.__table__.insert().values(
                id=next_id(),
                project_id=project.id,
                workspace_id=b_workspace,
                aspect="auto",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
    assert "uk_assemblies_workspace" in str(error.value.orig)


@pytest.mark.parametrize("archive_current", [True, False])
@pytest.mark.parametrize("switch_at", ["upload", "queued"])
def test_real_late_render_keeps_its_frozen_assembly_without_reviving_or_retargeting(
    flow, mysql_engine, tmp_path, monkeypatch, archive_current, switch_at
):
    from short_drama.tasks.rendering.render import RenderExecutor

    assembly, _, _, _ = setup_sound(flow, tmp_path)
    project, a_workspace = flow.project, flow.project.active_workspace_id
    state = assembly.get(project.id, a_workspace)
    job = assembly.export(
        project.id,
        a_workspace,
        {
            "row_version": state["assembly"]["row_version"],
            "source_hash": state["source_hash"],
        },
        f"late-render-{archive_current}",
    )
    a_assembly = int(state["assembly"]["id"])
    original_put = flow.storage.put
    switched = []

    def switch_workspace():
        result, _ = WorkspaceService(flow.session).create_workspace(
            project.id,
            {
                "project_row_version": project.row_version,
                "active_workspace_id": a_workspace,
                "settings_row_version": 1,
                "archive_current": archive_current,
            },
            idempotency_key=f"late-render-switch-{archive_current}",
        )
        switched.append(result)
        assembly.initialize(project.id, result.workspace.id)

    def switch_during_result_upload(*args, **kwargs):
        stored = original_put(*args, **kwargs)
        if not switched:
            switch_workspace()
        return stored

    monkeypatch.setattr(flow.storage, "put", switch_during_result_upload)
    if switch_at == "queued":
        switch_workspace()
    RenderExecutor(flow.factory, flow.settings, flow.storage).execute(job["id"], 1)
    assert len(switched) == 1
    b_workspace = switched[0].workspace.id
    with mysql_engine.connect() as connection:
        finished = (
            connection.execute(
                select(ProjectRenderJob.__table__).where(
                    ProjectRenderJob.id == int(job["id"]),
                )
            )
            .mappings()
            .one()
        )
        assert finished["status"] == "succeeded", finished["error"]
        assert finished["output_media_id"] is not None
        assert finished["assembly_id"] == a_assembly
        assert finished["snapshot"]["project_id"] == str(project.id)
        assert finished["snapshot"]["workspace_id"] == str(a_workspace)
        assert finished["snapshot"]["assembly_id"] == str(a_assembly)
        old = (
            connection.execute(
                select(ProjectWorkspace.__table__).where(
                    ProjectWorkspace.id == a_workspace,
                )
            )
            .mappings()
            .one()
        )
        assert (old["archived_at"] is not None) is archive_current
        assert (old["deleted_at"] is not None) is not archive_current
        assert (
            connection.scalar(
                select(ProjectAssembly.current_media_id).where(
                    ProjectAssembly.id == a_assembly,
                )
            )
            is None
        )
        assert (
            connection.scalar(
                select(MediaFile.id).where(
                    MediaFile.id == finished["output_media_id"],
                )
            )
            == finished["output_media_id"]
        )
    current = assembly.get(project.id, b_workspace)
    assert current["clips"] == [] and current["assembly"]["current_media_id"] is None
    assert current["assembly"]["row_version"] == "1"
    assert assembly.jobs(project.id, b_workspace)["items"] == []
    with pytest.raises(NotFound):
        assembly.job_action(project.id, b_workspace, job["id"], "get")
    with pytest.raises(WorkflowError if archive_current else NotFound) as error:
        assembly.job_action(
            project.id,
            a_workspace,
            job["id"],
            "apply",
            {
                "row_version": state["assembly"]["row_version"],
                "context_hash": job["context_hash"],
            },
        )
    if archive_current:
        assert error.value.code == "workspace_archived"
        assert (
            assembly.job_action(project.id, a_workspace, job["id"], "get")["status"] == "succeeded"
        )
    else:
        for read in (assembly.get, assembly.jobs):
            with pytest.raises(NotFound):
                read(project.id, a_workspace)
        with pytest.raises(NotFound):
            WorkspaceService(flow.session).restore(
                project.id,
                a_workspace,
                {
                    "project_row_version": switched[0].project.row_version,
                    "active_workspace_id": b_workspace,
                },
            )
    assert flow.provider.calls == []


@pytest.mark.parametrize("archive_current", [None, True, False])
def test_late_probe_updates_media_without_rewriting_the_original_sound_document(
    flow, mysql_engine, tmp_path, monkeypatch, archive_current
):
    from short_drama.domain.creation.sound.tracks.sound import ProjectSound
    from short_drama.tasks.rendering.render import RenderExecutor

    assembly, sound, _, _ = setup_sound(flow, tmp_path)
    project, workspace_id = flow.project, flow.project.active_workspace_id
    state = assembly.get(project.id, workspace_id)
    probe = next(job for job in state["jobs"] if job["kind"] == "probe")
    media = flow.session.get(MediaFile, 301)
    media.video_metadata = {**media.video_metadata, "duration_ms": 1000, "has_audio": True}
    media.duration_ms = 1000
    flow.session.commit()
    initial = sound.get(project.id, workspace_id)
    saved = sound.save(
        project.id,
        workspace_id,
        {
            "row_version": initial["row_version"],
            "timeline_hash": initial["timeline_hash"],
            "request_id": "probe-frozen-sound",
            "document": {
                "schema_version": 2,
                "audio_clips": [
                    {
                        "id": "original",
                        "kind": "original",
                        "media_id": "301",
                        "anchor_clip_id": state["clips"][0]["id"],
                        "trim_out_ms": 1000,
                        "duration_ms": 1000,
                    }
                ],
            },
        },
    )
    version = assembly.get(project.id, workspace_id)["assembly"]["row_version"]
    original_put = flow.storage.put
    switched = []

    def switch_during_probe_upload(*args, **kwargs):
        stored = original_put(*args, **kwargs)
        if archive_current is not None and not switched:
            result, _ = WorkspaceService(flow.session).create_workspace(
                project.id,
                {
                    "project_row_version": project.row_version,
                    "active_workspace_id": workspace_id,
                    "settings_row_version": 1,
                    "archive_current": archive_current,
                },
                idempotency_key=f"late-probe-{archive_current}",
            )
            switched.append(result)
            assembly.initialize(project.id, result.workspace.id)
        return stored

    monkeypatch.setattr(flow.storage, "put", switch_during_probe_upload)
    RenderExecutor(flow.factory, flow.settings, flow.storage).execute(probe["id"], 1)
    assert len(switched) == int(archive_current is not None)
    with mysql_engine.connect() as connection:
        completed = (
            connection.execute(
                select(ProjectRenderJob.__table__).where(
                    ProjectRenderJob.id == int(probe["id"]),
                )
            )
            .mappings()
            .one()
        )
        assert completed["status"] == "succeeded", completed["error"]
        metadata = connection.scalar(select(MediaFile.video_metadata).where(MediaFile.id == 301))
        assert metadata["duration_ms"] == 2000 and metadata["has_audio"] is False
        frozen = (
            connection.execute(
                select(ProjectSound.__table__).where(
                    ProjectSound.assembly_id == int(state["assembly"]["id"]),
                )
            )
            .mappings()
            .one()
        )
        latest_version = connection.scalar(
            select(ProjectAssembly.row_version).where(
                ProjectAssembly.id == int(state["assembly"]["id"]),
            )
        )
        if archive_current is None:
            assert str(frozen["row_version"]) != saved["row_version"]
            assert frozen["document"]["audio_clips"] == []
            assert int(latest_version) == int(version) + 1
        else:
            assert str(frozen["row_version"]) == saved["row_version"]
            assert frozen["document"] == saved["document"]
            assert str(latest_version) == version
    if switched:
        assert sound.get(project.id, switched[0].workspace.id)["document"]["audio_clips"] == []
