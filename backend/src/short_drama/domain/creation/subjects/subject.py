from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT, CHAR, DATETIME, JSON, MEDIUMTEXT, TEXT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    workspace_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("project_workspaces.id", name="fk_subjects_workspace", ondelete="RESTRICT"),
    )
    kind: Mapped[str] = mapped_column(VARCHAR(16, collation="utf8mb4_bin"))
    name: Mapped[str] = mapped_column(VARCHAR(255))
    name_key: Mapped[str] = mapped_column(VARCHAR(255, collation="utf8mb4_0900_bin"))
    summary: Mapped[str] = mapped_column(TEXT(), nullable=False, default="")
    description: Mapped[str] = mapped_column(MEDIUMTEXT(), nullable=False, default="")
    profile: Mapped[dict] = mapped_column(JSON(), server_default=text("(JSON_OBJECT())"))
    archived_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), server_default=text("1"))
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
        UniqueConstraint("id", "workspace_id", "kind", name="uk_subjects_id_workspace_kind"),
        UniqueConstraint(
            "workspace_id", "kind", "name_key", name="uk_subjects_workspace_kind_name"
        ),
        Index(
            "idx_subjects_workspace_kind_archived_id", "workspace_id", "kind", "archived_at", "id"
        ),
        Index("uk_subjects_creation_key", "creation_key", unique=True),
        CheckConstraint("kind IN ('character','scene','prop')", name="ck_subjects_kind"),
        CheckConstraint("CHAR_LENGTH(TRIM(name)) > 0", name="ck_subjects_name"),
        CheckConstraint("CHAR_LENGTH(name_key) > 0", name="ck_subjects_name_key"),
        CheckConstraint("JSON_TYPE(profile) = 'OBJECT'", name="ck_subjects_profile"),
        CheckConstraint("row_version > 0", name="ck_subjects_version"),
        CheckConstraint("updated_at >= created_at", name="ck_subjects_audit_time"),
        CheckConstraint(
            "(creation_key IS NULL AND creation_hash IS NULL) OR "
            "(creation_key IS NOT NULL AND CHAR_LENGTH(TRIM(creation_key)) > 0 "
            "AND creation_hash IS NOT NULL AND CHAR_LENGTH(creation_hash) = 64)",
            name="ck_subjects_creation_pair",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
        },
    )
