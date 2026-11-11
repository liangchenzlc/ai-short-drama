from datetime import datetime

from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT, CHAR, DATETIME, INTEGER, MEDIUMTEXT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class Episode(Base):
    __tablename__ = "episodes"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    workspace_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("project_workspaces.id", name="fk_episodes_workspace", ondelete="RESTRICT"),
    )
    position: Mapped[int] = mapped_column(INTEGER(unsigned=True))
    title: Mapped[str] = mapped_column(VARCHAR(255), nullable=False, server_default=text("''"))
    outline: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    script: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), server_default=text("1"))
    shots_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), server_default=text("1"))
    deleted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    active_position: Mapped[int | None] = mapped_column(
        INTEGER(unsigned=True),
        Computed("CASE WHEN `deleted_at` IS NULL THEN `position` ELSE NULL END", persisted=True),
        nullable=True,
    )
    creation_key: Mapped[str | None] = mapped_column(
        VARCHAR(128, charset="ascii", collation="ascii_bin"), nullable=True
    )
    creation_hash: Mapped[str | None] = mapped_column(
        CHAR(64, charset="ascii", collation="ascii_bin"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    created_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uk_episodes_id_workspace"),
        UniqueConstraint("workspace_id", "active_position", name="uk_episodes_active_position"),
        Index(
            "idx_episodes_workspace_deleted_position",
            "workspace_id",
            "deleted_at",
            "position",
            "id",
        ),
        Index("uk_episodes_creation_key", "creation_key", unique=True),
        CheckConstraint("position > 0", name="ck_episodes_position"),
        CheckConstraint("row_version > 0 AND shots_version > 0", name="ck_episodes_versions"),
        CheckConstraint("updated_at >= created_at", name="ck_episodes_audit_time"),
        CheckConstraint(
            "(creation_key IS NULL AND creation_hash IS NULL) OR "
            "(creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 "
            "AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)",
            name="ck_episodes_creation_pair",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
        },
    )
