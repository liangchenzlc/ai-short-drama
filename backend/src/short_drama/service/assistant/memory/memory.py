"""Owner-only single-table memory CRUD service."""

from sqlalchemy import func, select

from short_drama.core.exceptions import Conflict, NotFound
from short_drama.core.identity import require_actor
from short_drama.dao.assistant.memory.memory import AgentMemoryDAO
from short_drama.domain.assistant.memory.memory import AgentMemoryItem
from short_drama.schemas.assistant.memory.memory import (
    MemoryCreate,
    MemoryPatch,
    MemoryVersion,
    normalize_memory_key,
)
from short_drama.schemas.base import parse_identifier
from short_drama.service.assistant.context.attachment import attachment_key
from short_drama.service.assistant.memory.memory_store import (
    checked_scope,
    create_memory_locked,
    forget_memory_locked,
    memory_read,
    search_text,
)
from short_drama.service.base import BaseService, Page, utcnow
from short_drama.utils.json_digest import digest


class AgentMemoryService(BaseService):
    model = AgentMemoryItem

    def _owner(self) -> int:
        return require_actor(self.session).user_id

    def list_items(
        self,
        *,
        query=None,
        offset=0,
        limit=30,
        include_forgotten=False,
    ):
        self.dao.validate_pagination(offset, limit)
        with self._transaction(read_only=True):
            scope = checked_scope(self.session, self._owner())
            dao = AgentMemoryDAO(self.session)
            statement = dao.rows(scope, active=not include_forgotten)
            if query:
                statement = statement.where(
                    AgentMemoryItem.search_text.contains(query.strip(), autoescape=True)
                )
            rows = self.session.scalars(
                statement.order_by(AgentMemoryItem.updated_at.desc(), AgentMemoryItem.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return Page(
                items=[memory_read(row) for row in rows],
                total=self.session.scalar(select(func.count()).select_from(statement.subquery())),
                offset=offset,
                limit=limit,
            )

    def get_item(self, identifier):
        with self._transaction(read_only=True):
            row = AgentMemoryDAO(self.session).item(parse_identifier(identifier), self._owner())
            if row is None:
                raise NotFound("记忆不存在")
            return memory_read(row)

    def create_item(self, payload, idempotency_key):
        values = MemoryCreate.model_validate(self._payload(MemoryCreate, payload))
        key = attachment_key(idempotency_key)
        request_hash = digest(values.model_dump(mode="json"))
        with self._transaction():
            owner = self._owner()
            prior = self.session.scalar(
                select(AgentMemoryItem)
                .where(AgentMemoryItem.owner_user_id == owner, AgentMemoryItem.create_key == key)
                .with_for_update()
            )
            if prior:
                if prior.create_hash != request_hash:
                    raise Conflict("此请求身份已用于其他记忆")
                return memory_read(prior)
            row = create_memory_locked(
                self.session, owner, values, key=key, request_hash=request_hash
            )
            self.session.flush()
            return memory_read(row)

    def _versioned(self, identifier, version):
        row = AgentMemoryDAO(self.session).item(
            parse_identifier(identifier), self._owner(), lock=True
        )
        if row is None:
            raise NotFound("记忆不存在")
        if row.content_version != version:
            raise Conflict("记忆已变化，草稿已保留，请核对新版本")
        return row

    def patch_item(self, identifier, payload):
        values = self._payload(MemoryPatch, payload)
        with self._transaction():
            row = self._versioned(identifier, values.pop("content_version"))
            if row.state != "active":
                raise Conflict("已遗忘的记忆不可直接编辑")
            for key, value in values.items():
                setattr(
                    row,
                    key,
                    list(dict.fromkeys(normalize_memory_key(label) for label in value))
                    if key in {"aliases", "tags"}
                    else int(value)
                    if key == "pinned"
                    else value.strip(),
                )
            row.content_version += 1
            row.updated_at = row.last_user_edit_at = utcnow()
            row.origin = "explicit"
            row.search_text = search_text(row)
            self.session.flush()
            return memory_read(row)

    def forget_item(self, identifier, payload):
        values = self._payload(MemoryVersion, payload)
        with self._transaction():
            row = self._versioned(identifier, values["content_version"])
            forget_memory_locked(self.session, row)
            self.session.flush()
            return memory_read(row)
