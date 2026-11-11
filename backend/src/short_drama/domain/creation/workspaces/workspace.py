from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT, CHAR, DATETIME, INTEGER, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class ProjectWorkspace(Base):
    __tablename__ = "project_workspaces"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    project_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "projects.id", name="fk_workspaces_project", ondelete="RESTRICT", onupdate="RESTRICT"
        ),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    episodes_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    archived_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    creation_key: Mapped[str | None] = mapped_column(
        VARCHAR(128, charset="ascii", collation="ascii_bin"), nullable=True
    )
    creation_hash: Mapped[str | None] = mapped_column(
        CHAR(64, charset="ascii", collation="ascii_bin"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    created_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("project_id", "sequence", name="uk_workspaces_project_sequence"),
        UniqueConstraint("id", "project_id", name="uk_workspaces_id_project"),
        Index("uk_workspaces_creation_key", "creation_key", unique=True),
        CheckConstraint("sequence > 0", name="ck_workspaces_sequence"),
        CheckConstraint("episodes_version > 0", name="ck_workspaces_episodes_version"),
        CheckConstraint("archived_at IS NULL OR deleted_at IS NULL", name="ck_workspaces_state"),
        CheckConstraint("updated_at >= created_at", name="ck_workspaces_audit_time"),
        CheckConstraint(
            "(creation_key IS NULL AND creation_hash IS NULL) OR "
            "(creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 "
            "AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)",
            name="ck_workspaces_creation_pair",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "一轮完整创作工作台；当前身份由项目指针决定",
        },
    )
