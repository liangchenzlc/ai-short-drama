from datetime import UTC, datetime

from pydantic import field_serializer

from short_drama.schemas.base import Identifier, ReadModel


class EpisodeRevisionRead(ReadModel):
    id: Identifier
    episode_id: Identifier
    before_version: Identifier
    after_version: Identifier
    source: str
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def utc_time(self, value: datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return aware.isoformat().replace("+00:00", "Z")


class EpisodeRevisionDetail(EpisodeRevisionRead):
    before_content: str
    after_content: str
