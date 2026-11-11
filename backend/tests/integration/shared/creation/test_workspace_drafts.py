from copy import deepcopy
from io import BytesIO

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from short_drama.core.exceptions import NotFound, WorkflowError
from short_drama.domain import Asset, AssetVersion, MediaFile, ProjectWorkspace, UserCreationDraft
from short_drama.domain.identity.accounts.user import User
from short_drama.service.base import utcnow
from short_drama.service.creation.drafts.drafts import UserCreationDraftService
from short_drama.service.generations.references.task_references import TaskReferenceService
from short_drama.utils.snowflake import next_id
from tests.support.integration.identity import actor
from tests.support.workbench_fixtures import new_asset, new_episode, new_shot, new_workbench
from tests.unit.shared.creation.test_user_creation_drafts import next_workspace
from tests.unit.shared.generation.test_task_reference_upload import Storage, png

pytestmark = pytest.mark.integration


def test_mysql_draft_key_is_owner_workspace_object_purpose_and_requires_real_workspace(db_session):
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="prop", name="umbrella")
    service = UserCreationDraftService(db_session)
    draft = service.save_for_scope(
        project.id, project.active_workspace_id, "asset_image", asset.id, {}
    )
    with db_session.begin():
        row = db_session.get(UserCreationDraft, draft.id)
        values = {
            column.name: deepcopy(getattr(row, column.name))
            for column in UserCreationDraft.__table__.columns
        }
    with db_session.get_bind().connect() as connection:
        for changes in (
            {"id": next_id()},
            {"id": next_id(), "workspace_id": None},
            {"id": next_id(), "workspace_id": next_id()},
        ):
            with pytest.raises(IntegrityError):
                with connection.begin():
                    connection.execute(
                        UserCreationDraft.__table__.insert().values(values | changes)
                    )
    second = next_workspace(db_session, project)
    # Object IDs are polymorphic; the DB key independently permits this scope.
    # Ordinary service writes reject this cross-workspace object below.
    with db_session.get_bind().begin() as connection:
        connection.execute(
            UserCreationDraft.__table__.insert().values(
                values | {"id": next_id(), "workspace_id": second.active_workspace_id}
            )
        )
    with pytest.raises(NotFound):
        service.save_for_scope(project.id, second.active_workspace_id, "asset_image", asset.id, {})


def test_mysql_owner_isolation_persists_across_sessions_and_actor_guards(db_session):
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="prop", name="umbrella")
    first = UserCreationDraftService(db_session).save_for_scope(
        project.id,
        project.active_workspace_id,
        "asset_image",
        asset.id,
        {"model_config_id": None, "input_text": "private"},
    )
    with Session(
        db_session.get_bind(), expire_on_commit=False, info={"actor": actor()}
    ) as reopened:
        loaded = UserCreationDraftService(reopened).get_for_scope(
            project.id, project.active_workspace_id, "asset_image", asset.id
        )
        assert (
            loaded.id == first.id
            and loaded.input_text == "private"
            and loaded.model_config_id is None
        )
    with db_session.begin():
        db_session.add(
            User(
                id=2,
                username="other",
                display_name="Other",
                email="other@example.test",
                password_hash="test",
                status="active",
                created_at=utcnow(),
            )
        )
    db_session.info["actor"] = actor(2)
    service = UserCreationDraftService(db_session)
    with pytest.raises(NotFound):
        service.get_for_scope(project.id, project.active_workspace_id, "asset_image", asset.id)
    with pytest.raises(NotFound):
        service.save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {"input_text": "overwrite"},
        )
    with db_session.begin():
        assert (
            db_session.scalar(select(UserCreationDraft).where(UserCreationDraft.id == first.id))
            is None
        )
    db_session.info["actor"] = actor()
    assert (
        service.get_for_scope(
            project.id, project.active_workspace_id, "asset_image", asset.id
        ).input_text
        == "private"
    )


def test_mysql_archived_readonly_discarded_hidden_and_nested_membership_first(db_session):
    first = new_workbench(db_session)
    asset = new_asset(db_session, first, kind="prop", name="umbrella")
    service = UserCreationDraftService(db_session)
    draft = service.save_for_scope(first.id, first.active_workspace_id, "asset_image", asset.id, {})
    second = next_workspace(db_session, first)
    assert (
        service.get_for_scope(first.id, first.active_workspace_id, "asset_image", asset.id).id
        == draft.id
    )
    with pytest.raises(WorkflowError) as archived:
        service.save_for_scope(
            first.id,
            first.active_workspace_id,
            "asset_image",
            asset.id,
            {"row_version": draft.row_version},
        )
    assert archived.value.code == "workspace_archived"
    with pytest.raises(NotFound):
        service.save_for_scope(first.id, first.active_workspace_id, "asset_image", next_id(), {})
    with db_session.begin():
        workspace = db_session.get(ProjectWorkspace, first.active_workspace_id)
        workspace.archived_at = None
        workspace.deleted_at = utcnow()
    with pytest.raises(NotFound):
        service.get_for_scope(first.id, first.active_workspace_id, "asset_image", asset.id)
    episode = new_episode(db_session, second)
    shot = new_shot(db_session, second, episode)
    with pytest.raises(NotFound):
        service.save_for_scope(
            second.id,
            second.active_workspace_id,
            "storyboard_video",
            shot.id,
            {"video_references": [{"type": "asset", "asset_id": asset.id}]},
        )


def test_mysql_personal_upload_and_draft_save_leave_work_and_snapshot_unchanged(db_session):
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="character", name="raincoat")
    with db_session.begin():
        original = deepcopy(db_session.get(AssetVersion, asset.current_version_id).snapshot_json)
    data = png()
    storage = Storage()
    media = TaskReferenceService(db_session, object(), storage).upload(
        BytesIO(data), len(data), "reference.png", "image/png"
    )
    draft = UserCreationDraftService(db_session).save_for_scope(
        project.id,
        project.active_workspace_id,
        "asset_image",
        asset.id,
        {
            "input_text": "rain detail",
            "model_config_id": None,
            "reference_media_ids": [media["media_id"]],
        },
    )
    assert draft.reference_media_ids == [int(media["media_id"])]
    with db_session.begin():
        current = db_session.get(Asset, asset.id)
        uploaded = db_session.get(MediaFile, int(media["media_id"]))
        assert (current.row_version, current.media_id, current.current_version_id) == (
            asset.row_version,
            None,
            asset.current_version_id,
        )
        assert uploaded.scope_user_id == 1 and uploaded.project_id is None
        assert db_session.get(AssetVersion, asset.current_version_id).snapshot_json == original
        assert db_session.scalar(select(func.count()).select_from(AssetVersion)) == 1


def test_mysql_draft_row_versions_fence_two_independent_editors(db_session):
    project = new_workbench(db_session)
    asset = new_asset(db_session, project, kind="prop", name="umbrella")
    service = UserCreationDraftService(db_session)
    saved = service.save_for_scope(
        project.id, project.active_workspace_id, "asset_image", asset.id, {"input_text": "first"}
    )
    with Session(db_session.get_bind(), expire_on_commit=False, info={"actor": actor()}) as other:
        stale = UserCreationDraftService(other).get_for_scope(
            project.id, project.active_workspace_id, "asset_image", asset.id
        )
        service.save_for_scope(
            project.id,
            project.active_workspace_id,
            "asset_image",
            asset.id,
            {"row_version": saved.row_version, "input_text": "current"},
        )
        with pytest.raises(WorkflowError) as conflict:
            UserCreationDraftService(other).save_for_scope(
                project.id,
                project.active_workspace_id,
                "asset_image",
                asset.id,
                {"row_version": stale.row_version, "input_text": "delayed"},
            )
        assert conflict.value.code == "draft_version_conflict"
    assert (
        service.get_for_scope(
            project.id, project.active_workspace_id, "asset_image", asset.id
        ).input_text
        == "current"
    )
