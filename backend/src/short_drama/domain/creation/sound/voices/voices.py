"""Workspace sound defaults; character assets own their voice bindings."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint
from sqlalchemy.dialects.mysql import BIGINT, JSON, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base
from short_drama.domain.creation.assembly.document.assembly import TABLE_OPTIONS


class ProjectSoundMode(Base):
    __tablename__ = "project_sound_modes"
    workspace_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=False
    )
    project_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    mode: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["project_workspaces.id", "project_workspaces.project_id"],
            name="fk_projectsoundmode_workspace_project",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("mode IN ('legacy','native')", name="ck_project_sound_mode"),
        CheckConstraint("row_version > 0", name="ck_project_sound_mode_version"),
        TABLE_OPTIONS,
    )


class CharacterVoice(Base):
    __tablename__ = "character_voices"
    project_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True)
    asset_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True)
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    record_id: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    media_id: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_charactervoice_project_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
            name="fk_charactervoice_asset_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["record_id"],
            ["ai_generation_records.id"],
            name="fk_charactervoice_record_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["media_id"],
            ["media_files.id"],
            name="fk_charactervoice_media_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("row_version > 0", name="ck_character_voice_version"),
        CheckConstraint(
            "(record_id IS NULL AND media_id IS NULL) OR "
            "(record_id IS NOT NULL AND media_id IS NOT NULL)",
            name="ck_character_voice_binding_pair",
        ),
        TABLE_OPTIONS,
    )


class ShotDialogue(Base):
    __tablename__ = "shot_dialogues"
    shot_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True)
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    document: Mapped[dict] = mapped_column(JSON, nullable=False)
    receipt: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["shot_id"],
            ["shot_scripts.id"],
            name="fk_shotdialogue_shot_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("row_version > 0", name="ck_shot_dialogue_version"),
        CheckConstraint("JSON_TYPE(document) = 'OBJECT'", name="ck_shot_dialogue_document"),
        TABLE_OPTIONS,
    )
