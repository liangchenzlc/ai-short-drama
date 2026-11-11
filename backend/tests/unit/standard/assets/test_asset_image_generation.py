from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import new_asset, new_subject, new_workbench


def request(**overrides):
    body = {
        "input": {"prompt": ""},
        "source": {"scene": "asset_image", "asset_id": "101", "row_version": "7"},
    }
    body.update(overrides)
    return body


def test_asset_image_accepts_empty_supplement_and_defaults_to_one():
    from short_drama.schemas.generations.admission.generation import ImageGenerationCreate

    parsed = ImageGenerationCreate.model_validate(request())
    assert parsed.source.scene == "asset_image"
    assert parsed.parameters.count == 1


@pytest.mark.parametrize(
    "change",
    [
        {"name": "other"},
        {"kind": "prop"},
        {"subject_id": 9},
    ],
)
def test_asset_content_hash_changes_for_generation_content(change):
    from short_drama.service.creation.assets.images.image_context import (
        asset_image_content,
        asset_image_content_hash,
    )

    values = dict(
        kind="scene",
        name="station",
        subject_id=None,
        subject=None,
    )
    original = SimpleNamespace(**values)
    changed = SimpleNamespace(**{**values, **change})
    assert asset_image_content_hash(asset_image_content(original)) != asset_image_content_hash(
        asset_image_content(changed)
    )


def test_asset_content_hash_ignores_production_input_media_and_row_version():
    from short_drama.service.creation.assets.images.image_context import (
        asset_image_content,
        asset_image_content_hash,
    )

    base = dict(
        kind="character",
        name="Lin",
        prompt="coat",
        subject_id=None,
        subject=None,
        reference_media_ids=[],
        row_version=1,
        media_id=None,
        model_id=None,
    )
    changed = {
        **base,
        "prompt": "raincoat",
        "reference_media_ids": ["8"],
        "row_version": 9,
        "media_id": 8,
        "model_id": 7,
    }
    assert asset_image_content_hash(asset_image_content(SimpleNamespace(**base))) == (
        asset_image_content_hash(asset_image_content(SimpleNamespace(**changed)))
    )


def test_subject_profile_is_in_generation_context_and_changes_the_hash():
    from short_drama.service.creation.assets.images.image_context import (
        asset_image_content,
        asset_image_content_hash,
    )
    from short_drama.service.creation.storyboard.management.context import normalize_shot_context

    subject = dict(
        id=7,
        kind="character",
        name="Lin",
        summary="reporter",
        description="",
        profile={"identity": "reporter"},
    )
    values = {
        "id": 101,
        "kind": "character",
        "name": "Lin",
        "subject_id": subject["id"],
        "subject": SimpleNamespace(**subject),
        "media_id": None,
    }
    original = SimpleNamespace(**values)
    changed = SimpleNamespace(
        **{
            **values,
            "subject": SimpleNamespace(**{**subject, "profile": {"identity": "detective"}}),
        }
    )
    content = asset_image_content(original)
    assert content["subject"]["profile"] == subject["profile"]
    assert asset_image_content_hash(content) != asset_image_content_hash(
        asset_image_content(changed)
    )
    shot = normalize_shot_context(shot_id=1, script="", duration_ms=3000, assets=[original])
    assert shot["assets"][0]["subject"]["profile"] == subject["profile"]


@pytest.mark.parametrize(
    "body",
    [
        request(input={"prompt": "x" * 4001}),
        {"input": {"prompt": ""}, "source": {"scene": "asset_image", "asset_id": "1"}},
        {"input": {"prompt": ""}},
    ],
)
def test_asset_image_rejects_invalid_client_context(body):
    from short_drama.schemas.generations.admission.generation import ImageGenerationCreate

    with pytest.raises(ValidationError):
        ImageGenerationCreate.model_validate(body)


def test_asset_image_create_freezes_saved_content_without_mutating_asset():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, Asset
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        subject = new_subject(session, project, kind="prop", name="umbrella", description="red")
        asset = new_asset(
            session,
            project,
            kind="prop",
            name="umbrella",
            subject_id=subject.id,
            prompt="studio photo",
        )
        summary, created = AIGenerationService(session, settings).create(
            "image",
            request(
                input={"prompt": "umbrella studio photo"},
                source={
                    "scene": "asset_image",
                    "asset_id": str(asset.id),
                    "row_version": str(asset.row_version),
                    "project_id": str(project.id),
                },
            ),
            "asset-image-1",
        )
        with session.begin():
            record = session.scalar(select(AIGenerationRecord))
            current = session.get(Asset, asset.id)
            assert created and summary["source"]["scene"] == "asset_image"
            assert record.request_data["source_snapshot"]["asset"]["name"] == "umbrella"
            assert record.request_data["source_snapshot"]["asset_content_hash"]
            assert "umbrella studio photo" in record.request_data["input"]["prompt"]
            assert "red" in record.request_data["input"]["prompt"]
            assert (current.media_id, current.model_id, current.row_version, current.prompt) == (
                None,
                None,
                asset.row_version,
                "studio photo",
            )


def test_asset_image_generation_freezes_subject_profile_while_new_sources_use_live_facts():
    from sqlalchemy import select

    from short_drama.domain import AIGenerationRecord, Asset, AssetVersion
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        subject = new_subject(
            session, project, kind="character", name="Lin", profile={"identity": "reporter"}
        )
        asset = new_asset(
            session, project, kind="character", name="Raincoat", subject_id=subject.id
        )
        body = request(
            input={"prompt": "dramatic lighting"},
            source={
                "scene": "asset_image",
                "asset_id": str(asset.id),
                "row_version": str(asset.row_version),
                "project_id": str(project.id),
            },
        )
        service = AIGenerationService(session, settings)
        service.create("image", body, "asset-profile-image-1")
        with session.begin():
            first = session.scalar(select(AIGenerationRecord))
            original = deepcopy(first.request_data)
            version = session.scalar(select(AssetVersion))
            snapshot = deepcopy(version.snapshot_json)
            frozen_hash = version.content_hash
            assert original["source_snapshot"]["asset"]["subject"]["profile"] == subject.profile
            assert "reporter" in original["input"]["prompt"]
            assert "dramatic lighting" in original["input"]["prompt"]
        updated = SubjectService(session).patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "profile": {"identity": "detective"}},
        )
        service.create("image", body, "asset-profile-image-2")
        with session.begin():
            records = list(
                session.scalars(select(AIGenerationRecord).order_by(AIGenerationRecord.id))
            )
            current = session.get(Asset, asset.id)
            version = session.scalar(select(AssetVersion))
            latest = records[1].request_data
            assert records[0].request_data == original
            assert latest["source_snapshot"]["asset"]["subject"]["profile"] == updated.profile
            assert (
                latest["source_snapshot"]["asset_content_hash"]
                != original["source_snapshot"]["asset_content_hash"]
            )
            assert "detective" in latest["input"]["prompt"]
            assert (current.name, current.row_version, current.media_id, current.prompt) == (
                asset.name,
                asset.row_version,
                asset.media_id,
                asset.prompt,
            )
            assert version.snapshot_json == snapshot and version.content_hash == frozen_hash


def test_asset_image_accepts_reference_inputs():
    from short_drama.schemas.generations.admission.generation import ImageGenerationCreate

    parsed = ImageGenerationCreate.model_validate(
        request(input={"prompt": "", "reference_media_ids": ["9"]})
    )
    assert parsed.input.reference_media_ids == [9]
