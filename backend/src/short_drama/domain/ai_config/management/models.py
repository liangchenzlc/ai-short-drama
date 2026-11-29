from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import (
    BIGINT,
    DATETIME,
    JSON,
    MEDIUMTEXT,
    TEXT,
    TINYINT,
    VARCHAR,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from short_drama.domain.base import Base

TEST_CONNECTION_PRESET = "_model_test"


class AIProviderConnection(Base):
    __tablename__ = "ai_provider_connections"
    __table_args__ = (UniqueConstraint("owner_user_id", "id", name="uk_ai_connection_owner"),)

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    owner_user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    preset_key: Mapped[str] = mapped_column(VARCHAR(120, collation="utf8mb4_0900_bin"))
    display_name: Mapped[str] = mapped_column(VARCHAR(120))
    base_url: Mapped[str] = mapped_column(VARCHAR(2048))
    api_key_cipher: Mapped[str | None] = mapped_column(TEXT())
    extra_credentials_cipher: Mapped[str | None] = mapped_column(MEDIUMTEXT())
    credential_fields: Mapped[dict | None] = mapped_column(JSON())
    row_version: Mapped[int] = mapped_column(BIGINT(unsigned=True), server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), server_default=text("CURRENT_TIMESTAMP(6)")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), server_default=text("CURRENT_TIMESTAMP(6)")
    )

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key_cipher)


class AIConfigReceipt(Base):
    __tablename__ = "ai_model_config_receipts"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "operation", "request_key", name="uk_ai_config_receipt"),
    )

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    owner_user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    operation: Mapped[str] = mapped_column(VARCHAR(16, collation="utf8mb4_0900_bin"))
    request_key: Mapped[str] = mapped_column(VARCHAR(64, collation="utf8mb4_0900_bin"))
    request_hash: Mapped[str] = mapped_column(VARCHAR(64, collation="utf8mb4_0900_bin"))
    result: Mapped[dict] = mapped_column(JSON())


class AIModelConfig(Base):
    __tablename__ = "ai_model_configs"

    owner_user_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    capability_cache: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
    runtime_profile: Mapped[dict | None] = mapped_column(JSON(), nullable=True)
    connection_id: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    connection: Mapped[AIProviderConnection] = relationship(lazy="selectin")

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=False,
        nullable=False,
        comment="应用雪花算法生成；稳定且不可变的记录标识",
    )
    service_type: Mapped[str] = mapped_column(
        VARCHAR(16, collation="utf8mb4_0900_bin"), nullable=False, comment="文本 / 生图 / 生视频"
    )
    name: Mapped[str] = mapped_column(VARCHAR(120), nullable=False, comment="配置显示名")
    model_key: Mapped[str] = mapped_column(
        VARCHAR(255, collation="utf8mb4_0900_bin"),
        nullable=False,
        comment="供应商模型编码，保留大小写；每条配置仅保存一个模型编码",
    )
    enabled: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        nullable=False,
        server_default=text("1"),
        comment="是否允许用于新操作",
    )
    is_deleted: Mapped[int] = mapped_column(
        TINYINT(unsigned=True), nullable=False, server_default=text("0"), comment="是否逻辑删除"
    )
    is_default: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        nullable=False,
        server_default=text("0"),
        comment="是否本类型默认配置",
    )
    row_version: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        nullable=False,
        server_default=text("1"),
        comment="配置修改、删除与默认切换的乐观并发版本",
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
    default_service_type: Mapped[str | None] = mapped_column(
        VARCHAR(16, collation="utf8mb4_0900_bin"),
        Computed(
            "CASE WHEN `is_default` = 1 AND `is_deleted` = 0 THEN `service_type` ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
        comment="技术生成列：用于每类最多一个未删除默认配置；应用不写入",
    )

    @property
    def provider(self) -> str:
        return self.connection.preset_key

    @property
    def base_url(self) -> str:
        from short_drama.ai.adapters.model_protocols import provider_model_url

        return provider_model_url(self.provider, self.connection.base_url, self.service_type)

    @property
    def apikey(self) -> str | None:
        return self.connection.api_key_cipher

    @property
    def runtime_credentials_cipher(self) -> str | None:
        return self.connection.extra_credentials_cipher

    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_user_id", "connection_id"],
            ["ai_provider_connections.owner_user_id", "ai_provider_connections.id"],
            name="fk_ai_model_connection",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        Index("idx_ai_model_connection", "owner_user_id", "connection_id"),
        Index("idx_ai_model_owner_type", "owner_user_id", "service_type", "is_deleted", "id"),
        UniqueConstraint("owner_user_id", "default_service_type", name="uk_ai_default_service"),
        Index("idx_ai_type_available", "service_type", "is_deleted", "enabled"),
        CheckConstraint(
            "`created_at` IS NULL OR `updated_at` IS NULL OR `updated_at` >= `created_at`",
            name="ck_ai_model_configs_audit_time",
        ),
        CheckConstraint(
            "`service_type` IN ('text', 'image', 'video', 'audio')", name="ck_ai_service_type"
        ),
        CheckConstraint(
            "CHAR_LENGTH(TRIM(`name`)) > 0 AND CHAR_LENGTH(TRIM(`model_key`)) > 0",
            name="ck_ai_required_text",
        ),
        CheckConstraint(
            "`enabled` IN (0, 1) AND `is_deleted` IN (0, 1) AND `is_default` IN (0, 1)",
            name="ck_ai_flags",
        ),
        CheckConstraint(
            "`is_default` = 0 OR (`enabled` = 1 AND `is_deleted` = 0)",
            name="ck_ai_default_available",
        ),
        CheckConstraint("`row_version` > 0", name="ck_ai_version"),
        {
            "mysql_engine": "InnoDB",
            "mysql_row_format": "DYNAMIC",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_0900_ai_ci",
            "comment": "AI模型配置",
        },
    )
