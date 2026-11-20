from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, MEDIUMTEXT, TEXT
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class StoryDocument(Base):
    __tablename__ = "story_documents"

    workspace_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "project_workspaces.id",
            name="fk_story_document_workspace",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        primary_key=True,
        autoincrement=False,
    )
    logline: Mapped[str] = mapped_column(TEXT(), nullable=False, default="")
    synopsis: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    world_background: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    global_outline: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    row_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    created_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)

    __table_args__ = (
        CheckConstraint("row_version > 0", name="ck_story_documents_version"),
        CheckConstraint("updated_at >= created_at", name="ck_story_documents_audit_time"),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "工作台故事文档；梗概、世界背景与全局大纲独立于来源原文",
        },
    )
