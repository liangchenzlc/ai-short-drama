from types import SimpleNamespace

import pytest
from sqlalchemy import select

from short_drama.core.config import Settings
from short_drama.core.exceptions import NotFound
from short_drama.domain import ProjectSoundMode
from short_drama.service.creation.assembly.document.assembly import ProjectAssemblyService
from short_drama.service.creation.sound.tracks.sound import ProjectSoundService
from short_drama.service.creation.sound.voices.voices import NativeVoiceService
from short_drama.service.creation.workspaces.lifecycle import WorkspaceService
from tests.support.generation_fixtures import generation_session
from tests.support.workbench_fixtures import new_asset, new_workbench


def switch_workspace(session, project, key):
    switched, _ = WorkspaceService(session).create_workspace(
        project.id,
        {
            "project_row_version": project.row_version,
            "active_workspace_id": project.active_workspace_id,
            "settings_row_version": 1,
            "archive_current": True,
        },
        idempotency_key=key,
    )
    return switched.project


def saved_sound(session, project, text, **line_values):
    settings = Settings(_env_file=None, audio_production_enabled=True)
    workspace_id = project.active_workspace_id
    assembly = ProjectAssemblyService(session, settings).initialize(project.id, workspace_id)
    service = ProjectSoundService(session, settings)
    state = service.get(project.id, workspace_id)
    service.save(
        project.id,
        workspace_id,
        {
            "row_version": 0,
            "timeline_hash": state["timeline_hash"],
            "request_id": f"sound-{workspace_id}",
            "document": {"dialogue": [{"id": "same", "text": text, **line_values}]},
        },
    )
    return int(assembly["assembly"]["id"])


@pytest.mark.parametrize("native,audio", [(True, True), (False, True), (True, False)])
def test_each_workspace_uses_feature_gated_sound_defaults_without_copying(
    native, audio, monkeypatch
):
    monkeypatch.setenv("NATIVE_VIDEO_ENABLED", str(native))
    monkeypatch.setenv("AUDIO_PRODUCTION_ENABLED", str(audio))
    with generation_session() as session:
        project = new_workbench(session)
        initial = list(session.scalars(select(ProjectSoundMode)))
        assert len(initial) == int(native and audio)
        if initial:
            initial[0].mode = "legacy"
        session.commit()
        switched, _ = WorkspaceService(session).create_workspace(
            project.id,
            {
                "project_row_version": project.row_version,
                "active_workspace_id": project.active_workspace_id,
                "settings_row_version": 1,
                "archive_current": True,
            },
            idempotency_key="sound-defaults-b",
        )
        rows = list(session.scalars(select(ProjectSoundMode)))
        assert len(rows) == (2 if native and audio else 0)
        if rows:
            assert {row.workspace_id: row.mode for row in rows} == {
                project.active_workspace_id: "legacy",
                switched.workspace.id: "native",
            }


def test_voice_design_rejects_another_workspaces_character_before_admission():
    with generation_session() as session:
        project = new_workbench(session)
        character = new_asset(session, project, kind="character", name="A角色")
        switched, _ = WorkspaceService(session).create_workspace(
            project.id,
            {
                "project_row_version": project.row_version,
                "active_workspace_id": project.active_workspace_id,
                "settings_row_version": 1,
                "archive_current": True,
            },
            idempotency_key="voice-design-b",
        )
        voice = NativeVoiceService(
            session,
            Settings(_env_file=None, native_video_enabled=True, audio_production_enabled=True),
        )
        with session.begin(), pytest.raises(NotFound):
            voice.prepare_design(
                {
                    "source": {
                        "scene": "character_voice_design",
                        "project_id": str(project.id),
                        "workspace_id": str(switched.workspace.id),
                        "asset_id": str(character.id),
                        "row_version": str(character.row_version),
                        "voice_prompt": "沉稳的青年声音",
                        "preview_text": "清晨的风吹过窗前，今天又是新的开始。",
                    }
                }
            )


def test_archived_sound_line_cannot_become_an_active_retained_audio_target():
    from short_drama.service.assistant.operations.dialogue import (
        dialogue_target_matches,
        sound_line_state,
    )

    settings = Settings(_env_file=None, audio_production_enabled=True)
    with generation_session() as session:
        project = new_workbench(session)
        workspace_id = project.active_workspace_id
        assembly = ProjectAssemblyService(session, settings).initialize(project.id, workspace_id)
        sound = ProjectSoundService(session, settings)
        state = sound.get(project.id, workspace_id)
        sound.save(
            project.id,
            workspace_id,
            {
                "row_version": 0,
                "timeline_hash": state["timeline_hash"],
                "request_id": "sound-a",
                "document": {"dialogue": [{"id": "same", "text": "A台词"}]},
            },
        )
        _, binding = sound_line_state(session, project.id, assembly["assembly"]["id"], "same")
        session.commit()
        WorkspaceService(session).create_workspace(
            project.id,
            {
                "project_row_version": project.row_version,
                "active_workspace_id": workspace_id,
                "settings_row_version": 1,
                "archive_current": True,
            },
            idempotency_key="archive-sound-a",
        )
        target = {
            "project_id": str(project.id),
            "workspace_id": str(workspace_id),
            "id": "same",
            "sound_binding": binding,
        }
        assert not dialogue_target_matches(session, 1, target, binding, settings=settings)


def test_frozen_sound_history_reads_its_original_assembly_when_b_reuses_the_line_id():
    from short_drama.agent.context.subjects import subject_key
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.schemas.assistant.tasks.task import TaskSubjectMetadata, TaskSubjectReference
    from short_drama.service.assistant.context.subject import (
        _current,
        read_selected_snapshot,
        selection_metadata,
    )
    from short_drama.service.assistant.operations.dialogue import sound_line_state
    from short_drama.utils.json_digest import digest

    with generation_session() as session:
        project = new_workbench(session)
        assembly_id = saved_sound(session, project, "A台词")
        fields, binding = sound_line_state(session, project.id, assembly_id, "same")
        session.commit()
        key = subject_key(
            project.id,
            "project",
            project.id,
            "sound_line",
            "same",
            workspace_id=project.active_workspace_id,
        )
        reference = TaskSubjectReference(
            project_id=project.id,
            workspace_id=project.active_workspace_id,
            source_kind="project",
            source_id=str(project.id),
            kind="sound_line",
            id="same",
            revision=binding["row_version"],
        )
        _, _, frozen, _ = _current(
            AssistantContextDAO(session), 1, reference, sound_binding=binding
        )
        session.commit()
        snapshot = {
            "schema_version": 2,
            "subjects": [
                {
                    "project_id": str(project.id),
                    "workspace_id": str(project.active_workspace_id),
                    "source_kind": "project",
                    "source_id": str(project.id),
                    "kind": "sound_line",
                    "id": "same",
                    **frozen,
                    "subject_key": key,
                    "snapshot_id": digest(frozen),
                    "project_name": project.name,
                    "allowed_fields": sorted(fields),
                    "checksum": digest({"fields": fields, "sound_binding": binding}),
                }
            ],
        }
        current = switch_workspace(session, project, "same-line-b")
        b_assembly_id = saved_sound(session, current, "B台词")
        assert b_assembly_id != assembly_id
        metadata = selection_metadata(session, 1, snapshot)
        assert metadata[0]["availability"] == "current"
        assert metadata[0]["source_location"]["workspace_id"] == str(project.active_workspace_id)
        assert metadata[0]["source_location"]["assembly_id"] == str(assembly_id)
        payload = TaskSubjectMetadata(
            task_id=2**60,
            input_revision=0,
            applied_input_revision=0,
            pending=False,
            items=metadata,
        ).model_dump(mode="json")
        assert payload["task_id"] == str(2**60)
        assert payload["items"][0]["source_location"] == {
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "episode_id": None,
            "purpose": None,
            "assembly_id": str(assembly_id),
            "kind": "sound_line",
            "id": "same",
            "canvas_id": None,
            "image_group_id": None,
            "image_slot_id": None,
        }
        result = read_selected_snapshot(
            session,
            1,
            snapshot,
            SimpleNamespace(ids=[key], character_limit=4096, character_offset=0),
        )
        assert "A台词" in result["subjects"][0]["content"]
        assert "B台词" not in result["subjects"][0]["content"]
        del snapshot["subjects"][0]["sound_binding"]
        assert selection_metadata(session, 1, snapshot)[0]["availability"] == "unavailable"


def test_new_project_only_sound_selection_is_unavailable_without_disabling_native_sound():
    from short_drama.dao.assistant.context.context import AssistantContextDAO
    from short_drama.dao.assistant.operations.invocation import BusinessInvocationDAO
    from short_drama.schemas.assistant.tasks.task import TaskSubjectReference
    from short_drama.service.assistant.context.subject import freeze_subject, subject_directory

    with generation_session() as session:
        project = new_workbench(session)
        saved_sound(session, project, "保留原有声音能力")
        reference = TaskSubjectReference(
            project_id=project.id,
            workspace_id=project.active_workspace_id,
            source_kind="project",
            source_id=str(project.id),
            kind="sound_line",
            id="same",
            revision=1,
        )
        with pytest.raises(NotFound):
            freeze_subject(AssistantContextDAO(session), 1, reference)
        assert (
            subject_directory(
                session,
                1,
                project.id,
                "sound_line",
                "",
                0,
                20,
                workspace_id=project.active_workspace_id,
            )["items"]
            == []
        )
        assert BusinessInvocationDAO(session).subjects(project.id)["sound_line"] == frozenset()
        session.commit()
        sound = ProjectSoundService(
            session, Settings(_env_file=None, audio_production_enabled=True)
        )
        assert (
            sound.get(project.id, project.active_workspace_id)["document"]["dialogue"][0]["text"]
            == "保留原有声音能力"
        )


def test_sound_defaults_documents_and_live_shot_sources_are_independent_per_workspace():
    from short_drama.schemas.creation.sound.tracks.sound import VoiceDefaultsEdit
    from short_drama.service.creation.writing.episodes.episode import EpisodeService
    from tests.support.workbench_fixtures import new_episode, new_shot

    with generation_session() as session:
        project = new_workbench(session)
        a_episode = new_episode(session, project)
        a_shot = new_shot(session, project, a_episode)
        a_assembly = saved_sound(session, project, "A声音")
        sound = ProjectSoundService(
            session, Settings(_env_file=None, audio_production_enabled=True)
        )
        sound.voices(
            project.id,
            project.active_workspace_id,
            VoiceDefaultsEdit(
                row_version=0,
                voices={"角色": "A声线"},
            ),
        )
        current = switch_workspace(session, project, "independent-sound-b")
        assembly = sound.assembly
        assert assembly.get(project.id, current.active_workspace_id)["assembly"] is None
        b_episode = new_episode(session, current)
        b_shot = new_shot(session, current, b_episode)
        removed_episode = new_episode(session, current)
        new_shot(session, current, removed_episode)
        episodes = EpisodeService(session)
        episodes.delete(
            project.id,
            current.active_workspace_id,
            removed_episode.id,
            row_version=removed_episode.row_version,
            episodes_version=episodes.list(
                project.id, current.active_workspace_id
            ).episodes_version,
        )
        b_assembly = saved_sound(session, current, "B声音")
        assert b_assembly != a_assembly
        b_state = sound.get(project.id, current.active_workspace_id)
        assert b_state["voice_defaults"] == {"row_version": "0", "voices": {}}
        sound.voices(
            project.id,
            current.active_workspace_id,
            VoiceDefaultsEdit(
                row_version=0,
                voices={"角色": "B声线"},
            ),
        )
        assert {
            clip["shot_id"]
            for clip in assembly.get(project.id, current.active_workspace_id)["clips"]
        } == {str(b_shot.id)}
        assert {
            clip["shot_id"]
            for clip in assembly.get(project.id, project.active_workspace_id)["clips"]
        } == {str(a_shot.id)}
        for owner, text, voice in ((project, "A声音", "A声线"), (current, "B声音", "B声线")):
            state = sound.get(project.id, owner.active_workspace_id)
            assert state["document"]["dialogue"][0]["text"] == text
            assert state["voice_defaults"]["voices"] == {"角色": voice}


def test_sound_json_references_require_local_clips_and_dialogue_before_media_lookup():
    from copy import deepcopy

    from short_drama.core.exceptions import WorkflowError
    from tests.support.workbench_fixtures import new_episode, new_shot

    with generation_session() as session:
        project = new_workbench(session)
        a_episode = new_episode(session, project)
        new_shot(session, project, a_episode)
        saved_sound(session, project, "A台词")
        sound = ProjectSoundService(
            session, Settings(_env_file=None, audio_production_enabled=True)
        )
        a_clip = sound.assembly.get(project.id, project.active_workspace_id)["clips"][0]["id"]
        current = switch_workspace(session, project, "json-references-b")
        b_episode = new_episode(session, current)
        new_shot(session, current, b_episode)
        saved_sound(session, current, "B台词")
        b_workspace = current.active_workspace_id
        state = sound.get(project.id, b_workspace)
        b_clip = sound.assembly.get(project.id, b_workspace)["clips"][0]["id"]
        for field in ("subtitles", "native_ducking", "audio_clips", "dialogue_id"):
            document = deepcopy(state["document"])
            if field in {"subtitles", "native_ducking"}:
                document[field] = [
                    {"anchor_clip_id": a_clip, "start_ms": 0, "end_ms": 100, "text": "越界"}
                ]
            else:
                document["audio_clips"] = [
                    {
                        "id": "audio",
                        "media_id": "999999",
                        "trim_out_ms": 100,
                        "duration_ms": 100,
                        "anchor_clip_id": a_clip if field == "audio_clips" else b_clip,
                        "dialogue_id": "absent" if field == "dialogue_id" else "same",
                    }
                ]
            with pytest.raises(WorkflowError) as error:
                sound.save(
                    project.id,
                    b_workspace,
                    {
                        "row_version": state["row_version"],
                        "timeline_hash": state["timeline_hash"],
                        "request_id": f"foreign-{field}",
                        "document": document,
                    },
                )
            assert error.value.code == "sound_reference_scope"
            assert sound.get(project.id, b_workspace)["document"] == state["document"]
        document = deepcopy(state["document"])
        document["subtitles"] = [
            {"anchor_clip_id": b_clip, "start_ms": 0, "end_ms": 100, "text": "本版"}
        ]
        saved = sound.save(
            project.id,
            b_workspace,
            {
                "row_version": state["row_version"],
                "timeline_hash": state["timeline_hash"],
                "request_id": "local-clip",
                "document": document,
            },
        )
        assert saved["document"]["subtitles"][0]["anchor_clip_id"] == b_clip
        assert sound.get(project.id, project.active_workspace_id)["document"]["subtitles"] == []


def produced_audio(session, project, kind):
    from short_drama.domain import AIGenerationRecord, AsyncTask, MediaAsset, MediaFile
    from short_drama.service.base import utcnow
    from short_drama.service.generations.admission.generation import AIGenerationService
    from short_drama.utils.snowflake import next_id
    from tests.support.generation_fixtures import config

    session.autoflush = False  # Match the production AppSession factory.
    settings = Settings(_env_file=None, audio_production_enabled=True, native_video_enabled=True)
    model = config(session, "audio")
    if kind == "dialogue":
        settings.native_video_enabled = False
        model.model_key = "speech"
        model.base_url = "https://api.openai.com/v1"
        session.commit()
        saved_sound(session, project, "冻结的台词", voice="voice-a", config_id=str(model.id))
        source = {
            "scene": "dialogue_audio",
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "line_id": "same",
            "row_version": "1",
        }
        character = None
    else:
        model.base_url = "https://dashscope.aliyuncs.com/api/v1"
        model.model_key = "cosyvoice-v3.5-flash"
        session.commit()
        character = new_asset(session, project, kind="character", name="原角色")
        source = {
            "scene": "character_voice_design",
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "asset_id": str(character.id),
            "row_version": str(character.row_version),
            "voice_prompt": "沉稳的青年声音",
            "preview_text": "清晨的风吹过窗前，今天又是新的开始。",
        }
    task, _ = AIGenerationService(session, settings).create(
        "audio", {"source": source, "config_id": str(model.id)}, f"{kind}-frozen-a"
    )
    native = session.get(AsyncTask, int(task["generation_id"]))
    record = session.scalar(
        select(AIGenerationRecord).where(AIGenerationRecord.task_id == native.id)
    )
    native.status, native.finished_at = "succeeded", utcnow()
    record.status = "succeeded"
    if kind == "voice":
        record.response_data = {"voice": {"voice_id": "voice-sample-a"}}
    media = MediaFile(
        id=next_id(),
        project_id=project.id,
        format_code="audio/wav",
        storage_locator=f"minio://test/{kind}-frozen-a.wav",
        original_name="sample",
        duration_ms=4000,
        byte_size=100,
        checksum_sha256="a" * 64,
    )
    session.add(media)
    session.flush()
    output = MediaAsset(
        id=next_id(),
        record_id=record.id,
        output_index=1,
        media_id=media.id,
        media_type="audio",
        name="原始声音候选",
        row_version=1,
    )
    session.add(output)
    session.commit()
    return settings, native, record, output, character


@pytest.mark.parametrize("proof", ["archived", "missing_workspace", "missing_binding"])
def test_retained_audio_result_never_retargets_and_keeps_its_raw_output(proof):
    from short_drama.domain import MediaAsset, MediaFile, ProjectAssembly, ProjectSound
    from short_drama.service.assistant.operations.dialogue import (
        settle_dialogue_audio_locked,
        sound_line_state,
    )

    with generation_session() as session:
        project = new_workbench(session)
        settings, native, record, output, _ = produced_audio(session, project, "dialogue")
        source = record.request_data["source"]
        snapshot = record.request_data["source_snapshot"]
        assert (
            source["workspace_id"] == snapshot["workspace_id"] == str(project.active_workspace_id)
        )
        assembly_id = int(snapshot["assembly_id"])
        _, binding = sound_line_state(session, project.id, assembly_id, "same")
        target = {
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "id": "same",
            "row_version": binding["row_version"],
            "sound_binding": binding,
        }
        session.commit()
        if proof == "archived":
            current = switch_workspace(session, project, "late-audio-b")
            b_assembly = saved_sound(session, current, "冻结的台词")
        elif proof == "missing_workspace":
            target.pop("workspace_id")
        else:
            target.pop("sound_binding")
        intent = SimpleNamespace(id=1, operation_id=999, frozen_target=target)
        result, status, error = settle_dialogue_audio_locked(
            session,
            1,
            intent,
            native,
            [output],
            settings,
        )
        assert status == "conflict" and error is not None
        assert result["adopted"] is False and result["target_available"] is False
        assert result["items"][0]["media_id"] == str(output.media_id)
        assert session.get(MediaFile, output.media_id) is not None
        assert session.get(MediaAsset, output.id) is not None
        assert session.get(ProjectSound, assembly_id).document["dialogue"][0]["media_id"] is None
        if proof == "archived":
            assert session.get(ProjectSound, b_assembly).document["dialogue"][0]["media_id"] is None
            assert (
                session.get(ProjectAssembly, b_assembly).workspace_id == current.active_workspace_id
            )


def test_retained_character_voice_undo_uses_real_owner_and_keeps_the_sample():
    from short_drama.domain import MediaFile, Project
    from short_drama.domain.creation.sound.voices.voices import CharacterVoice
    from short_drama.service.assistant.operations.voice import voice_binding_state
    from short_drama.service.assistant.undo.media_undo import (
        preview_media_change,
        restore_media_locked,
    )

    with generation_session() as session:
        project = new_workbench(session)
        settings, _, record, output, character = produced_audio(session, project, "voice")
        before = voice_binding_state(session, project.id, character.id, lock=True)
        session.commit()
        NativeVoiceService(session, settings).adopt(
            project.id,
            project.active_workspace_id,
            character.id,
            {"row_version": 0, "record_id": str(record.id)},
        )
        after = voice_binding_state(session, project.id, character.id, lock=True)
        service = SimpleNamespace(
            session=session, settings=settings, _actor=lambda: session.info["actor"]
        )
        operation = SimpleNamespace(id=999)
        change = {
            "kind": "character_voice",
            "id": str(character.id),
            "media_role": "character_voice",
            "target_version": str(character.row_version),
            "before": before,
            "after": after,
        }
        owner = session.get(Project, project.id)
        reason, _, _ = preview_media_change(service, owner, operation, change, [])
        assert reason is None
        incomplete = {**change, "after": {k: v for k, v in after.items() if k != "workspace_id"}}
        assert preview_media_change(service, owner, operation, incomplete, [])[0] is not None
        restore_media_locked(service, owner, {"voice": change}, {"voice"})
        assert session.get(CharacterVoice, (project.id, character.id)).media_id is None
        assert session.get(MediaFile, output.media_id) is not None


def test_business_runtime_refuses_sound_targets_without_original_binding_proof():
    from copy import deepcopy

    from short_drama.core.exceptions import Conflict
    from short_drama.service.assistant.operations.dialogue import sound_line_state
    from short_drama.service.generations.runtime.business_media import (
        _adopt_dialogue,
        business_media_may_submit,
    )

    with generation_session() as session:
        project = new_workbench(session)
        settings, native, record, _, _ = produced_audio(session, project, "dialogue")
        _, binding = sound_line_state(
            session, project.id, record.request_data["source_snapshot"]["assembly_id"], "same"
        )
        target = {
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "id": "same",
            "kind": "sound_line",
            "media_role": "dialogue_audio",
            "row_version": binding["row_version"],
            "sound_binding": binding,
            "reference_results": [],
        }
        receipt = SimpleNamespace(source="assistant", owner_user_id=1, changes=[])
        session.info["business_media_targets"] = {native.id: target}
        assert business_media_may_submit(session, native, receipt, settings)
        for missing in ("sound_binding", "workspace_id"):
            incomplete = deepcopy(target)
            if missing == "workspace_id":
                incomplete["sound_binding"].pop(missing)
            else:
                incomplete.pop(missing)
            session.info["business_media_targets"][native.id] = incomplete
            assert not business_media_may_submit(session, native, receipt, settings)
            with pytest.raises(Conflict):
                _adopt_dialogue(session, native, incomplete, receipt, settings)


def test_retained_sound_scope_keeps_workspace_proof_and_real_audio_undo():
    from copy import deepcopy

    from short_drama.agent.context.business_scope import selected_scope_subjects
    from short_drama.domain import MediaFile, Project, ProjectSound
    from short_drama.service.assistant.operations.dialogue import sound_line_state
    from short_drama.service.assistant.undo.sound_undo import (
        preview_sound_change,
        restore_sound_locked,
    )
    from short_drama.service.generations.runtime.business_media import _adopt_dialogue

    with generation_session() as session:
        project = new_workbench(session)
        settings, native, record, output, _ = produced_audio(session, project, "dialogue")
        assembly_id = record.request_data["source_snapshot"]["assembly_id"]
        fields, binding = sound_line_state(session, project.id, assembly_id, "same")
        target = {
            "project_id": str(project.id),
            "workspace_id": str(project.active_workspace_id),
            "id": "same",
            "kind": "sound_line",
            "media_role": "dialogue_audio",
            "row_version": binding["row_version"],
            "sound_binding": binding,
        }
        change = _adopt_dialogue(session, native, target, SimpleNamespace(changes=[]), settings)
        subject = {
            "kind": "sound_line",
            "id": "same",
            "project_id": str(project.id),
            "revision": binding["row_version"],
            "fields": fields,
            "sound_binding": binding,
        }
        prior = SimpleNamespace(result={"project_id": str(project.id)}, changes=[change])
        allowed, _, snapshots = selected_scope_subjects([subject], str(project.id), [prior])
        assert allowed["sound_line"] == {"same"}
        assert snapshots["sound_line:same"]["sound_binding"] == {
            key: change["after"][key] for key in binding
        }
        service = SimpleNamespace(session=session, settings=settings)
        owner = session.get(Project, project.id)
        assert preview_sound_change(service, owner, change, [], operation_id=999)[0] is None
        old = deepcopy(change)
        old["after"].pop("workspace_id")
        assert preview_sound_change(service, owner, old, [], operation_id=999)[0] is not None
        restore_sound_locked(service, owner, {"sound_line:same": change}, {"sound_line:same"}, 999)
        assert (
            session.get(ProjectSound, int(assembly_id)).document["dialogue"][0]["media_id"] is None
        )
        assert session.get(MediaFile, output.media_id) is not None


def test_scoped_native_http_uses_decimal_versions_and_accepts_string_tokens():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool

    from short_drama.api.dependencies.session import get_session
    from short_drama.api.v1.creation.sound.voices.voices import router
    from tests.support.workbench_fixtures import new_episode, new_shot

    with generation_session(
        poolclass=StaticPool, connect_args={"check_same_thread": False}
    ) as session:
        project = new_workbench(session)
        character = new_asset(session, project, kind="character", name="角色")
        episode = new_episode(session, project)
        shot = new_shot(session, project, episode)
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.state.settings = Settings(
            _env_file=None,
            native_video_enabled=True,
            audio_production_enabled=True,
        )
        app.state.storage = None
        app.dependency_overrides[get_session] = lambda: session
        client = TestClient(app)
        root = f"/api/v1/projects/{project.id}/workspaces/{project.active_workspace_id}"
        mode = client.get(f"{root}/sound-mode")
        assert mode.status_code == 200 and mode.json()["row_version"] == "0"
        assert (
            client.put(
                f"{root}/sound-mode", json={"mode": "native", "row_version": "0"}
            ).status_code
            == 200
        )
        assert client.get(f"{root}/characters/{character.id}/voice").json()["row_version"] == "0"
        dialogue = client.put(
            f"{root}/shots/{shot.id}/dialogue",
            json={
                "row_version": "0",
                "request_id": "native-http-dialogue",
                "document": {"lines": [], "reviewed": False},
            },
        )
        assert dialogue.status_code == 200 and dialogue.json()["row_version"] == "1"
        assert client.get(f"/api/v1/projects/{project.id}/sound-mode").status_code == 404
