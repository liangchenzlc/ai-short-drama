"""Read current, scoped works while the caller owns the project transaction."""

from sqlalchemy import String, cast, func, select

from short_drama.domain import (
    Asset,
    MediaFile,
    Project,
    ProjectCanvas,
    ShotScript,
)
from short_drama.domain.canvas.document.canvas import CanvasNode


class AssistantContextDAO:
    def __init__(self, session):
        self.session = session

    def project(self, identifier):
        return self.session.scalar(select(Project).where(Project.id == identifier))

    def native_subject(self, workspace_id, kind, identifier, owner, purpose):
        from short_drama.dao.creation.drafts.drafts import UserCreationDraftDAO
        from short_drama.domain import Episode, StoryDocument, Subject, WorkspaceSettings

        if kind == "generation_settings":
            dao = UserCreationDraftDAO(self.session)
            row = dao.scoped(owner, workspace_id, identifier, purpose, for_update=True)
            return row
        model = {
            "workspace": WorkspaceSettings,
            "story": StoryDocument,
            "episode": Episode,
            "subject": Subject,
        }[kind]
        statement = select(model).where(model.workspace_id == workspace_id)
        if kind in {"episode", "subject"}:
            statement = statement.where(model.id == identifier)
        if kind == "episode":
            statement = statement.where(model.deleted_at.is_(None))
        return self.session.scalar(
            statement.with_for_update().execution_options(populate_existing=True)
        )

    def canvas_node(self, canvas_id, node_key):
        return self.session.scalar(
            select(CanvasNode)
            .where(
                CanvasNode.canvas_id == canvas_id,
                CanvasNode.node_key == node_key,
                CanvasNode.archived_at.is_(None),
            )
            .with_for_update()
        )

    def asset(self, project_id, identifier):
        return self.session.scalar(
            select(Asset)
            .where(
                Asset.id == identifier,
                Asset.deleted_at.is_(None),
                Asset.project_id == project_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def shot(self, project_id, identifier):
        return self.session.scalar(
            select(ShotScript)
            .where(
                ShotScript.id == identifier,
                ShotScript.project_id == project_id,
                ShotScript.deleted_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def canvas(self, project_id, source_key):
        return self.session.scalar(
            select(ProjectCanvas)
            .where(
                ProjectCanvas.project_id == project_id,
                ProjectCanvas.source_key == source_key,
                ProjectCanvas.archived_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def media(self, identifier):
        # The actor-scoped Session also excludes other users' unpublished outputs.
        return self.session.scalar(
            select(MediaFile)
            .where(MediaFile.id == identifier)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def image_group(self, project_id, identifier):
        from short_drama.domain import ImageGroup

        return self.session.scalar(
            select(ImageGroup)
            .where(ImageGroup.id == identifier, ImageGroup.project_id == project_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def image_slot(self, identifier):
        from short_drama.domain import ImageGroupItem

        return self.session.scalar(
            select(ImageGroupItem)
            .where(ImageGroupItem.id == identifier)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def sound_scope(self, project_id, assembly_id, *, lock=False):
        from short_drama.domain.creation.assembly.document.assembly import ProjectAssembly
        from short_drama.domain.creation.sound.tracks.sound import ProjectSound

        statement = (
            select(ProjectAssembly, ProjectSound)
            .join(ProjectSound, ProjectSound.assembly_id == ProjectAssembly.id)
            .where(ProjectAssembly.project_id == project_id, ProjectAssembly.id == assembly_id)
        )
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self.session.execute(statement).one_or_none()

    def subject_directory(
        self, project_id, kind, query, offset, limit, *, workspace_id=None, episode_id=None
    ):
        from short_drama.domain import ImageGroup, ImageGroupItem
        from short_drama.domain.canvas.document.canvas import CanvasNode

        if kind == "sound_line":
            # Project-only selection cannot identify a Workspace-owned line unambiguously.
            return [], 0
        if kind in {"asset", "shot"}:
            model = Asset if kind == "asset" else ShotScript
            name = model.name if kind == "asset" else model.title
            statement = select(
                model.id,
                model.row_version.label("revision"),
                name.label("name"),
                model.workspace_id,
                *([model.episode_id] if kind == "shot" else []),
            ).where(
                model.project_id == project_id,
                model.workspace_id == workspace_id,
                model.deleted_at.is_(None),
            )
            if kind == "shot" and episode_id is not None:
                statement = statement.where(model.episode_id == episode_id)
        elif kind == "node":
            name = CanvasNode.content_json["title"].as_string()
            statement = (
                select(
                    CanvasNode.node_key.label("id"),
                    CanvasNode.row_version.label("revision"),
                    CanvasNode.content_version.label("content_revision"),
                    name.label("name"),
                    ProjectCanvas.source_key.label("source_id"),
                    ProjectCanvas.title.label("source_name"),
                )
                .join(ProjectCanvas, ProjectCanvas.id == CanvasNode.canvas_id)
                .where(
                    CanvasNode.project_id == project_id,
                    CanvasNode.archived_at.is_(None),
                    ProjectCanvas.archived_at.is_(None),
                )
            )
        else:
            available_target = (
                select(Asset.id)
                .where(
                    Asset.id == ImageGroup.asset_id,
                    Asset.workspace_id == workspace_id,
                    Asset.deleted_at.is_(None),
                )
                .exists()
                | select(ShotScript.id)
                .where(
                    ShotScript.id == ImageGroup.shot_id,
                    ShotScript.workspace_id == workspace_id,
                    *([ShotScript.episode_id == episode_id] if episode_id else []),
                    ShotScript.deleted_at.is_(None),
                )
                .exists()
            )
            if kind == "image_group":
                name = cast(ImageGroup.id, String)
                statement = select(
                    ImageGroup.id, ImageGroup.primary_version.label("revision")
                ).where(ImageGroup.project_id == project_id, available_target)
            else:
                name = cast(ImageGroupItem.id, String)
                statement = (
                    select(
                        ImageGroupItem.id,
                        ImageGroupItem.item_version.label("revision"),
                        ImageGroupItem.output_index,
                        ImageGroupItem.group_id,
                    )
                    .join(ImageGroup, ImageGroup.id == ImageGroupItem.group_id)
                    .where(ImageGroup.project_id == project_id, available_target)
                )
        if query:
            statement = statement.where(name.contains(query, autoescape=True))
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = (
            self.session.execute(statement.order_by("id").offset(offset).limit(limit))
            .mappings()
            .all()
        )
        if kind in {"image_group", "image_slot"}:
            located = []
            for row in rows:
                group_id = row["id"] if kind == "image_group" else row["group_id"]
                group = self.image_group(project_id, group_id)
                parent = (
                    self.asset(project_id, group.asset_id)
                    if group.asset_id
                    else self.shot(project_id, group.shot_id)
                )
                located.append(
                    {
                        **row,
                        "workspace_id": workspace_id,
                        **({"episode_id": parent.episode_id} if group.shot_id else {}),
                    }
                )
            rows = located
        return rows, total
