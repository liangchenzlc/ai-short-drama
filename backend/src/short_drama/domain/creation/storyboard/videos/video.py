from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import (
    BIGINT,
    DATETIME,
    TINYINT,
)
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base


class ShotVideo(Base):
    __tablename__ = "shot_videos"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=False,
        nullable=False,
        comment="应用雪花算法生成；稳定且不可变的记录标识",
    )
    project_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, comment="所属项目，与镜头一致"
    )
    shot_id: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False, comment="所属镜头")
    media_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), nullable=False, comment="视频历史文件，包含上传与生成结果"
    )
    active_slot: Mapped[int | None] = mapped_column(
        TINYINT(unsigned=True),
        nullable=True,
        server_default=text("NULL"),
        comment="1为当前视频，NULL为可重新选用的历史",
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
        UniqueConstraint("shot_id", "media_id", name="uk_shot_videos_media"),
        UniqueConstraint("shot_id", "active_slot", name="uk_shot_videos_active"),
        Index("idx_shot_videos_creation", "project_id", "shot_id"),
        Index("idx_shot_videos_media_id", "media_id"),
        Index("idx_shot_videos_shot_id_project_id", "shot_id", "project_id"),
        ForeignKeyConstraint(
            ["media_id"],
            ["media_files.id"],
            name="fk_shot_videos_media_id",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["shot_id", "project_id"],
            ["shot_scripts.id", "shot_scripts.project_id"],
            name="fk_shot_videos_shot_creation",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(
            "`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`",
            name="ck_shot_videos_audit_time",
        ),
        CheckConstraint("`active_slot` IS NULL OR `active_slot` = 1", name="ck_shot_videos_active"),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "分镜视频",
        },
    )
