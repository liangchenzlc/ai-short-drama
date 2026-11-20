import pytest

pytestmark = pytest.mark.integration


def test_media_library_workspace_search_and_counts_preserve_account_isolation(db_session):
    from short_drama.core.exceptions import NotFound
    from short_drama.service.media.library.assets import MediaAssetService
    from tests.support.generation_fixtures import settings
    from tests.support.media_library_fixtures import seed_media_library

    db_session.info["actor"] = seed_media_library(db_session)
    service = MediaAssetService(db_session, settings, None)
    all_assets = service.list(0, 24)
    assert all_assets["total"] == 7
    assert [item["asset_id"] for item in all_assets["items"]] == [
        "4007",
        "4006",
        "4005",
        "4004",
        "4003",
        "4002",
        "4001",
    ]
    first = service.list(0, 1, {"workspace_mode": "infinite_canvas", "name": "雨夜"})
    second = service.list(1, 1, {"workspace_mode": "infinite_canvas", "name": "雨夜"})
    assert first["total"] == second["total"] == 3
    assert first["items"][0]["asset_id"] == "4006"
    assert second["items"][0]["asset_id"] == "4004"
    audio = service.list(0, 24, {"workspace_mode": "standard", "media_type": "audio"})
    assert audio["total"] == 1 and audio["items"][0]["asset_id"] == "4003"
    with pytest.raises(NotFound):
        service.detail(4008)


def media_context(session):
    from short_drama.service.media.files.files import MediaFileService
    from tests.support.workbench_fixtures import new_episode, new_shot, new_workbench

    project = new_workbench(session)
    shot = new_shot(session, project, new_episode(session, project))
    session.info["resource_scope"] = (None, project.id)
    media = MediaFileService(session)
    first = media.create({"format_code": "image/png", "storage_locator": "test/image1.png"})
    second = media.create({"format_code": "image/png", "storage_locator": "test/image2.png"})
    video = media.create({"format_code": "video/mp4", "storage_locator": "test/video.mp4"})
    return project, shot, first, second, video


def test_wrong_media_type_rolls_back_current_result(db_session):
    from short_drama.core.exceptions import BusinessError
    from short_drama.service.creation.storyboard.images.image import ShotImageService

    project, shot, first, _, video = media_context(db_session)
    images = ShotImageService(db_session)
    value = images.create(
        {"project_id": project.id, "shot_id": shot.id, "media_id": first.id, "aspect": "16:9"}
    )
    with pytest.raises(BusinessError):
        images.update(value.id, {"media_id": video.id})
    assert images.get(value.id).media_id == first.id
    assert images.list().total == 1
