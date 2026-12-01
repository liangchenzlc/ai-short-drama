from datetime import datetime

from sqlalchemy import ForeignKey, Index
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, JSON, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base
from short_drama.domain.options import OPTIONS


class ProjectPromptUpload(Base):
    """An inspected file awaiting one atomic project claim; not an account library asset."""

    __tablename__ = "project_prompt_uploads"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    owner_user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    expires_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))
    storage_locator: Mapped[str] = mapped_column(VARCHAR(700, collation="utf8mb4_0900_bin"))
    facts: Mapped[dict] = mapped_column(JSON)

    __table_args__ = (Index("idx_project_prompt_upload_expiry", "expires_at"), OPTIONS)
