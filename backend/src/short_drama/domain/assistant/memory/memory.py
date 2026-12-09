"""Account-scoped persistent memory items."""

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.mysql import MEDIUMTEXT, TINYINT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.assistant.columns import _fk, _hash, _id, _json, _number, _time
from short_drama.domain.base import Base
from short_drama.domain.options import OPTIONS


class AgentMemoryItem(Base):
    __tablename__ = "agent_memory_items"

    id: Mapped[int] = _id()
    owner_user_id: Mapped[int] = _number()
    kind: Mapped[str] = mapped_column(VARCHAR(16))
    memory_key: Mapped[str] = mapped_column(VARCHAR(160, collation="utf8mb4_0900_bin"))
    title: Mapped[str] = mapped_column(VARCHAR(200))
    aliases: Mapped[list] = _json(array=True)
    tags: Mapped[list] = _json(array=True)
    content: Mapped[str] = mapped_column(MEDIUMTEXT())
    search_text: Mapped[str] = mapped_column(MEDIUMTEXT())
    content_version: Mapped[int] = _number(1)
    state: Mapped[str] = mapped_column(VARCHAR(16), server_default=text("'active'"))
    origin: Mapped[str] = mapped_column(VARCHAR(16), server_default=text("'explicit'"))
    pinned: Mapped[int] = mapped_column(TINYINT(unsigned=True), server_default=text("0"))
    last_user_edit_at: Mapped[datetime | None] = _time(nullable=True)
    hit_count: Mapped[int] = _number(0)
    last_used_at: Mapped[datetime | None] = _time(nullable=True)
    create_key: Mapped[str | None] = _hash(nullable=True)
    create_hash: Mapped[str | None] = _hash(nullable=True)
    created_at: Mapped[datetime] = _time()
    updated_at: Mapped[datetime] = _time()

    __table_args__ = (
        _fk(["owner_user_id"], "users", name="fk_agent_memory_items_owner"),
        UniqueConstraint(
            "owner_user_id",
            "kind",
            "memory_key",
            name="uk_agent_memory_identity",
        ),
        UniqueConstraint("owner_user_id", "create_key", name="uk_agent_memory_create"),
        UniqueConstraint("id", "owner_user_id", name="uk_agent_memory_owner"),
        Index(
            "idx_agent_memory_catalog",
            "owner_user_id",
            "state",
            "updated_at",
            "id",
        ),
        Index(
            "idx_agent_memory_fulltext",
            "search_text",
            mysql_prefix="FULLTEXT",
            mysql_with_parser="ngram",
        ),
        CheckConstraint(
            "kind IN ('preference','correction','setting','decision','reference')",
            name="ck_agent_memory_kind",
        ),
        CheckConstraint(
            "state IN ('active','forgotten','superseded') AND origin IN ('explicit','extracted')",
            name="ck_agent_memory_state",
        ),
        CheckConstraint(
            "content_version > 0 AND pinned IN (0,1) AND CHAR_LENGTH(TRIM(content)) > 0 "
            "AND CHAR_LENGTH(TRIM(title)) > 0",
            name="ck_agent_memory_values",
        ),
        CheckConstraint(
            "JSON_TYPE(aliases) = 'ARRAY' AND JSON_TYPE(tags) = 'ARRAY'",
            name="ck_agent_memory_arrays",
        ),
        CheckConstraint(
            "(create_key IS NULL) = (create_hash IS NULL)", name="ck_agent_memory_create_pair"
        ),
        OPTIONS,
    )
