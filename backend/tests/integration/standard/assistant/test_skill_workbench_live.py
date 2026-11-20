"""Opt-in real text adaptation; native writes and MinIO, with media generation disabled."""

import os
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import func, select

from short_drama.agent.tools.registry import get_spec
from short_drama.domain import (
    AIModelConfig,
    Asset,
    AsyncTask,
    Episode,
    ShotAsset,
    ShotScript,
    Subject,
)
from short_drama.domain.creation.drafts.drafts import UserCreationDraft
from short_drama.service.ai_config.management.assistant_models import AgentModelService
from short_drama.service.skills.catalog.skill import AgentSkillService
from tests.integration.standard.assistant.test_agent_runtime_live import assert_success
from tests.integration.standard.assistant.test_global_assistant_tasks import (
    harness_workspace,
    task_actor,
)
from tests.support.agent_runtime_live import live_case as live_case

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RUN_AGENT_RUNTIME_LIVE") != "1",
        reason="Requires authorized real text model and isolated infrastructure",
    ),
]
task_workspace = harness_workspace

METHOD = """---
name: narrative-lab
description: Create a short episode as editable native workbench content.
allowed-tools: Read
vendor-note: preserve this unknown frontmatter value
---
# Narrative laboratory
Read the latest saved episode and both parts/sequence.jsonl and wardrobe/looks.csv.
Use the host workbench tools to save the story, production resources and shots.
Source labels are temporary labels, never database identifiers. Convert seconds
to the host duration unit. The CSV is a two-look character board: make one
character subject with two separately editable assets, not two different people.
This is a text-only method with no scripts. Save image prompts in the native
generation settings, but never generate media without explicit authorization.
"""
RESOURCES = {
    "parts/sequence.jsonl": (
        '{"label":"opening-A","seconds":3,"person":"person-X",'
        '"look":"wet","script":"Mira returns the lost brass key at the station."}\n'
    ),
    "wardrobe/looks.csv": (
        "person,label,name,appearance\n"
        "person-X,dry,Mira dry,cream coat and dry hair\n"
        "person-X,wet,Mira wet,rain-soaked cream coat and wet hair\n"
    ),
}


def test_live_foreign_text_package_delivers_editable_native_episode(live_case):
    case = live_case
    with case.factory() as session:
        session.info["actor"] = task_actor()
        version = session.get(AIModelConfig, case.model_id).row_version
        session.rollback()
        AgentModelService(session, case.settings).patch_inputs(
            case.model_id,
            {
                "row_version": str(version),
                "image": False,
                "audio": False,
                "context_window_tokens": 131072,
                "max_output_tokens": 8192,
            },
        )
    source = BytesIO()
    with ZipFile(source, "w") as archive:
        archive.writestr("foreign/narrative-lab/SKILL.md", METHOD)
        for path, content in RESOURCES.items():
            archive.writestr("foreign/narrative-lab/" + path, content)
    with case.factory() as session:
        session.info["actor"] = task_actor()
        library = AgentSkillService(session, case.settings, case.objects, tool_lookup=get_spec)
        preview = library.preview_import(BytesIO(source.getvalue()), "foreign-method.zip")
        assert not preview.units[0].issues
        skill = library.create(preview.units[0].draft.model_dump(), uuid4().hex)
        assert skill.source_markdown == METHOD
        assert all(item.kind != "script" for item in skill.resources)
    _conversation, accepted, project_id = case.create(
        "Use the selected Narrative laboratory method to finish exactly one very short episode. "
        "Read both source resources. Create one character subject named Mira, two separately "
        "editable dry/wet look assets for that same subject, and exactly one opening shot based "
        "on the source. Save the episode script and link the wet look asset to the shot. "
        "Save usable image prompts for both assets and the shot in the workbench. "
        "Read back the saved episode, assets and shot before reporting their real IDs. "
        "This request authorizes text editing only: no image/video generation, no scripts, "
        "and no subtask delegation. Do the available work now without asking for clarification.",
        skills=[skill],
        media=False,
    )
    case.execute(accepted)
    assert_success(case, accepted)
    operations = case.operations(accepted)
    succeeded = [item for item in operations if item.status == "succeeded"]
    assert any(item.tool_name == "runtime__load_skill" for item in succeeded)
    reads = [item for item in succeeded if item.tool_name == "runtime__read_skill_resource"]
    assert {item.arguments["path"] for item in reads} == set(RESOURCES)
    assert all(
        RESOURCES[item.arguments["path"]].strip() in item.result["content"] for item in reads
    )
    patches = [item for item in succeeded if item.tool_name == "workbench__apply_standard_patch"]
    assert patches
    native_reads = [
        item for item in succeeded if item.tool_name == "workbench__read_standard_workspace"
    ]
    assert any(item.arguments["query"]["kind"] == "episode" for item in native_reads)
    assert any(item.arguments["query"]["kind"] in {"asset", "assets"} for item in native_reads)
    assert any(item.arguments["query"]["kind"] in {"shot", "shots"} for item in native_reads)
    assert not any(item.tool_name.endswith("submit_generation_batch") for item in operations)
    assert not any(item.tool_name == "execute" for item in operations)
    with case.factory() as session:
        episodes = session.scalars(select(Episode).where(Episode.deleted_at.is_(None))).all()
        subjects = session.scalars(select(Subject)).all()
        assets = session.scalars(select(Asset).where(Asset.deleted_at.is_(None))).all()
        shots = session.scalars(select(ShotScript).where(ShotScript.deleted_at.is_(None))).all()
        settings = session.scalars(select(UserCreationDraft)).all()
        links = session.scalars(select(ShotAsset.asset_id)).all()
        case.facts["native_readback"] = {
            "episode_ids": [str(item.id) for item in episodes],
            "subjects": [{"id": str(item.id), "name": item.name} for item in subjects],
            "assets": [
                {"id": str(item.id), "name": item.name, "subject_id": str(item.subject_id)}
                for item in assets
            ],
            "shots": [
                {"id": str(item.id), "duration_ms": item.duration_ms, "script": item.script}
                for item in shots
            ],
            "linked_asset_ids": [str(item) for item in links],
            "generation_settings": [
                {
                    "object_id": str(item.object_id),
                    "purpose": item.purpose,
                    "prompt": item.input_text,
                }
                for item in settings
            ],
        }
        assert len(episodes) == len(subjects) == len(shots) == 1
        assert len(assets) == 2 and {item.subject_id for item in assets} == {subjects[0].id}
        assert subjects[0].name == "Mira"
        assert episodes[0].script and shots[0].episode_id == episodes[0].id
        assert shots[0].duration_ms == 3000
        assert len(links) == 1
        wet = next(item for item in assets if item.id == links[0])
        wet_prompt = next(item.input_text for item in settings if item.object_id == wet.id)
        assert any(word in (wet.name + wet_prompt).lower() for word in ("wet", "rain-soaked", "湿"))
        expected = {(item.id, "asset_image") for item in assets} | {
            (shots[0].id, "storyboard_image")
        }
        assert {(item.object_id, item.purpose) for item in settings} == expected
        assert all(item.input_text.strip() and item.row_version > 0 for item in settings)
        assert session.scalar(select(func.count()).select_from(AsyncTask)) == 0
        assert all(item.media_id is None for item in assets)
        case.facts.update(
            project_id=str(project_id),
            episode_id=str(episodes[0].id),
            subject_id=str(subjects[0].id),
            asset_ids=[str(item.id) for item in assets],
            shot_id=str(shots[0].id),
            duration_ms=shots[0].duration_ms,
            linked_asset_id=str(wet.id),
            native_generation_settings=len(settings),
            real_model_adaptation=True,
            source_formats=["jsonl", "csv"],
            scripts_in_package=0,
            media_tasks=0,
            actual_image_splitting=False,
        )
    case.passed = True
