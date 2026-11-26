from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tests.support.generation_fixtures import config, generation_session, settings
from tests.support.workbench_fixtures import (
    new_asset,
    new_episode,
    new_shot,
    new_subject,
    new_workbench,
    saved_image_request,
)


def request(**overrides):
    body = {
        "input": {"prompt": ""},
        "source": {
            "scene": "asset_image",
            "project_id": "1",
            "workspace_id": "2",
            "asset_id": "101",
            "row_version": "7",
        },
    }
    body.update(overrides)
    return body


def test_asset_image_accepts_empty_supplement_and_defaults_to_one():
    from short_drama.schemas.generations.admission.generation import ImageGenerationCreate

    body = request()
    body["source"].update(draft_id="8", draft_version="1")
    parsed = ImageGenerationCreate.model_validate(body)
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
    shot = normalize_shot_context(
        shot_id=1, workspace_id=2, episode_id=3, script="", duration_ms=3000, assets=[original]
    )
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
        )
        summary, created = AIGenerationService(session, settings).create(
            "image",
            saved_image_request(
                AIGenerationService(session, settings),
                request(
                    input={"prompt": "umbrella studio photo"},
                    source={
                        "scene": "asset_image",
                        "asset_id": str(asset.id),
                        "row_version": str(asset.row_version),
                        "project_id": str(project.id),
                        "workspace_id": str(project.active_workspace_id),
                    },
                ),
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
            assert (current.media_id, current.row_version, current.current_version_id) == (
                asset.media_id,
                asset.row_version,
                asset.current_version_id,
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
                "workspace_id": str(project.active_workspace_id),
            },
        )
        service = AIGenerationService(session, settings)
        service.create("image", saved_image_request(service, body), "asset-profile-image-1")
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
        service.create("image", saved_image_request(service, body), "asset-profile-image-2")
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
            assert (
                current.name,
                current.row_version,
                current.media_id,
                current.current_version_id,
            ) == (
                asset.name,
                asset.row_version,
                asset.media_id,
                asset.current_version_id,
            )
            assert version.snapshot_json == snapshot and version.content_hash == frozen_hash


def test_asset_image_accepts_reference_inputs():
    from short_drama.schemas.generations.admission.generation import ImageGenerationCreate

    body = request(input={"prompt": "", "reference_media_ids": ["9"]})
    body["source"].update(draft_id="8", draft_version="1")
    parsed = ImageGenerationCreate.model_validate(body)
    assert parsed.input.reference_media_ids == [9]


@pytest.mark.parametrize("with_current_media", [True, False])
def test_shot_image_uses_current_asset_media_and_nested_subject_profile(with_current_media):
    from short_drama.domain import MediaAsset, MediaFile
    from short_drama.service.base import utcnow
    from short_drama.service.creation.assets.management.assets import AssetService
    from short_drama.service.creation.storyboard.management.storyboard import (
        ProjectStoryboardService,
    )
    from short_drama.service.creation.subjects.subject import SubjectService
    from short_drama.service.generations.admission.generation import AIGenerationService

    with generation_session() as session:
        config(session)
        project = new_workbench(session)
        subject = new_subject(
            session,
            project,
            kind="character",
            name="Lin",
            profile={"identity": "investigator", "role": "主角"},
        )
        bound = new_asset(
            session, project, kind="character", name="Raincoat", subject_id=subject.id
        )
        loose = new_asset(session, project, kind="prop", name="Umbrella")
        without_media = new_asset(session, project, kind="prop", name="Notebook")
        if with_current_media:
            now = utcnow()
            with session.begin():
                session.add_all(
                    MediaFile(
                        id=identifier,
                        project_id=project.id,
                        format_code="image/png",
                        storage_locator=f"minio://images/{identifier}.png",
                        original_name=str(identifier),
                        created_at=now,
                        updated_at=now,
                    )
                    for identifier in (701, 702, 703)
                )
            for asset, media_id in ((bound, 701), (loose, 702)):
                AssetService(session).update(
                    asset.id, {"row_version": asset.row_version, "media_id": media_id}
                )
        storyboard = ProjectStoryboardService(session)
        episode = new_episode(session, project)
        shot = new_shot(
            session,
            project,
            episode,
            script="Lin opens the umbrella.",
            asset_ids=[without_media.id, loose.id, bound.id],
        ).model_dump(mode="json")
        if with_current_media:
            with session.begin():
                session.add(
                    MediaAsset(
                        id=704,
                        media_id=703,
                        output_index=1,
                        media_type="image",
                        name="extra reference",
                    )
                )
        body = {
            "source": {
                "scene": "shot_image",
                **{key: shot[key] for key in ("project_id", "workspace_id", "episode_id")},
                "shot_id": shot["id"],
                "layout": "single",
                "context_mode": "saved",
                "row_version": shot["row_version"],
                "context_hash": shot["context_hash"],
            },
            "input": {
                "prompt": "soft daylight",
                "reference_media_ids": ["703", "701"] if with_current_media else [],
            },
            "parameters": {"resolution": "2K"},
        }
        original_body = deepcopy(body)
        generations = AIGenerationService(session, settings)
        saved_body = saved_image_request(generations, body)
        task, created = generations.create("image", saved_body, "shot-subject-image")
        detail = generations.detail(task["generation_id"])
        assert created and body == original_body
        assert detail["input"]["reference_media_ids"] == (
            ["703", "701"] if with_current_media else []
        )
        snapshot = detail["source_snapshot"]
        assets = {asset["id"]: asset for asset in snapshot["assets"]}
        assert snapshot["context_hash"] == shot["context_hash"]
        assert assets[str(bound.id)]["subject"]["profile"] == subject.profile
        assert assets[str(loose.id)]["subject"] is None
        assert assets[str(without_media.id)]["media_id"] is None
        prompt = detail["effective_prompt"]
        assert "investigator" in prompt and "主角" in prompt
        assert "soft daylight" in prompt and shot["script"] not in prompt
        assert ("@图片2：Lin-Raincoat" in prompt) == with_current_media
        SubjectService(session).patch(
            project.id,
            project.active_workspace_id,
            subject.id,
            {"row_version": subject.row_version, "profile": {"identity": "reporter"}},
        )
        current = storyboard.get(
            project.id, project.active_workspace_id, episode.id, shot["id"]
        ).model_dump(mode="json")
        assert current["row_version"] == shot["row_version"]
        assert current["context_hash"] != snapshot["context_hash"]
        replay, created = generations.create("image", saved_body, "shot-subject-image")
        assert not created and replay["generation_id"] == task["generation_id"]
        frozen = generations.detail(task["generation_id"])
        assert frozen["source_snapshot"] == snapshot
        assert frozen["effective_prompt"] == prompt
