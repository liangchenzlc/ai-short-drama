from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    text,
)
from sqlalchemy.dialects.mysql import (
    BIGINT,
    DATETIME,
    VARCHAR,
)
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=False,
        nullable=False,
        comment="应用雪花算法生成；稳定且不可变的记录标识",
    )
    owner_user_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    row_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    archived_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_workspace_id: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    name: Mapped[str] = mapped_column(VARCHAR(120), nullable=False, comment="项目名称，允许重名")
    editing_script_id: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    content_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    storyboard_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    workspace_mode: Mapped[str] = mapped_column(
        VARCHAR(16), nullable=False, server_default=text("'standard'")
    )
    last_opened_at: Mapped[datetime | None] = mapped_column(
        DATETIME(fsp=6), nullable=True, server_default=text("NULL"), comment="最近打开时间"
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DATETIME(fsp=6),
        nullable=True,
        server_default=text("CURRENT_TIMESTAMP(6)"),
        comment="创建时间；正常写入非空，历史未知可显式NULL",
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DATETIME(fsp=6),
        nullable=True,
        server_default=text("CURRENT_TIMESTAMP(6)"),
        comment="最近修改时间；正常写入非空，历史未知可显式NULL",
    )
    created_by: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        nullable=True,
        server_default=text("NULL"),
        comment="创建人；预留用户ID，暂不设外键",
    )
    updated_by: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        nullable=True,
        server_default=text("NULL"),
        comment="最近修改人；预留用户ID，暂不设外键",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["active_workspace_id", "id"],
            ["project_workspaces.id", "project_workspaces.project_id"],
            name="fk_projects_active_workspace",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
            use_alter=True,
        ),
        Index("idx_projects_last_opened", "last_opened_at", "id"),
        CheckConstraint(
            "`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`",
            name="ck_projects_audit_time",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(`name`)) > 0", name="ck_projects_name"),
        CheckConstraint("content_version > 0", name="ck_projects_content_version"),
        CheckConstraint("storyboard_version > 0", name="ck_projects_storyboard_version"),
        CheckConstraint(
            "workspace_mode IN ('standard','infinite_canvas')", name="ck_projects_workspace_mode"
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "项目",
        },
    )
