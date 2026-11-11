from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER, MEDIUMTEXT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class WorkspaceSettings(Base):
    __tablename__ = "workspace_settings"

    workspace_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "project_workspaces.id",
            name="fk_settings_workspace",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        primary_key=True,
        autoincrement=False,
    )
    origin: Mapped[str | None] = mapped_column(VARCHAR(16, collation="utf8mb4_bin"), nullable=True)
    source_text: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    format: Mapped[str] = mapped_column(
        VARCHAR(16, collation="utf8mb4_bin"), nullable=False, server_default=text("'single'")
    )
    planned_episode_count: Mapped[int | None] = mapped_column(INTEGER(unsigned=True), nullable=True)
    target_episode_duration_seconds: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True), nullable=True
    )
    aspect_ratio: Mapped[str | None] = mapped_column(
        VARCHAR(5, collation="utf8mb4_bin"), nullable=True
    )
    genre: Mapped[str] = mapped_column(VARCHAR(120), nullable=False, server_default=text("''"))
    visual_style: Mapped[str] = mapped_column(
        VARCHAR(120), nullable=False, server_default=text("'写实电影'")
    )
    audience_gender: Mapped[str | None] = mapped_column(
        VARCHAR(16, collation="utf8mb4_bin").evaluates_none(),
        nullable=True,
        server_default=text("'all'"),
    )
    audience_age: Mapped[str | None] = mapped_column(
        VARCHAR(16, collation="utf8mb4_bin").evaluates_none(),
        nullable=True,
        server_default=text("'young'"),
    )
    row_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    created_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)

    __table_args__ = (
        CheckConstraint("origin IN ('idea','novel','outline','script')", name="ck_settings_origin"),
        CheckConstraint("format IN ('single','series')", name="ck_settings_format"),
        CheckConstraint(
            "planned_episode_count BETWEEN 1 AND 200", name="ck_settings_episode_count"
        ),
        CheckConstraint(
            "target_episode_duration_seconds BETWEEN 1 AND 3600", name="ck_settings_duration"
        ),
        CheckConstraint("aspect_ratio IN ('9:16','16:9')", name="ck_settings_aspect_ratio"),
        CheckConstraint(
            "audience_gender IN ('all','female','male')", name="ck_settings_audience_gender"
        ),
        CheckConstraint(
            "audience_age IN ('all','young','middle','senior')", name="ck_settings_audience_age"
        ),
        CheckConstraint("row_version > 0", name="ck_settings_version"),
        CheckConstraint("updated_at >= created_at", name="ck_settings_audit_time"),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "工作台作品设置与独立载入原文",
        },
    )
