from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, MEDIUMTEXT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from short_drama.domain.base import Base
from short_drama.domain.options import OPTIONS


class EpisodeScriptRevision(Base):
    __tablename__ = "episode_script_revisions"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=False)
    episode_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("episodes.id", name="fk_episode_revisions_episode", ondelete="RESTRICT"),
    )
    before_version: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    after_version: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    source: Mapped[str] = mapped_column(VARCHAR(24))
    before_content: Mapped[str] = mapped_column(MEDIUMTEXT())
    after_content: Mapped[str] = mapped_column(MEDIUMTEXT())
    created_by: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6))

    __table_args__ = (
        UniqueConstraint("episode_id", "after_version", name="uk_episode_revisions_version"),
        CheckConstraint("after_version > before_version", name="ck_episode_revisions_version"),
        OPTIONS,
    )
