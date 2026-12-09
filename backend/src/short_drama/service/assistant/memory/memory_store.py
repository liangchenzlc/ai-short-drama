"""Single-table owner-scoped memory primitives."""

import json

from sqlalchemy import func, or_, select

from short_drama.core.exceptions import Conflict, NotFound, WorkflowError
from short_drama.dao.assistant.memory.memory import AgentMemoryDAO, MemoryScopeContext
from short_drama.domain.assistant.memory.memory import AgentMemoryItem
from short_drama.domain.assistant.operations.preference import AgentPreference
from short_drama.schemas.assistant.memory.memory import MemoryRead, normalize_memory_key
from short_drama.service.base import utcnow
from short_drama.utils.snowflake import next_id


def checked_scope(session, owner):
    return MemoryScopeContext(owner)


def memory_capture_generation(session, owner: int, *, lock=False) -> int | None:
    query = select(
        AgentPreference.long_term_memory_enabled, AgentPreference.memory_generation
    ).where(AgentPreference.owner_user_id == owner)
    state = session.execute(query.with_for_update() if lock else query).one_or_none()
    return (state.memory_generation if state.long_term_memory_enabled else None) if state else 0


def require_memory_enabled(session, owner: int) -> int:
    generation = memory_capture_generation(session, owner)
    if generation is None:
        raise WorkflowError("assistant_memory_disabled", "长期记忆已关闭", 403)
    return generation


def memory_read(row: AgentMemoryItem) -> MemoryRead:
    return MemoryRead(
        id=row.id,
        kind=row.kind,
        memory_key=row.memory_key,
        title=row.title,
        content=row.content,
        aliases=row.aliases,
        tags=row.tags,
        pinned=bool(row.pinned),
        state=row.state,
        origin=row.origin,
        content_version=row.content_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def search_text(row: AgentMemoryItem) -> str:
    return "\n".join([row.memory_key, row.title, *row.aliases, *row.tags, row.content])


def create_memory_locked(
    session,
    owner: int,
    values,
    *,
    key=None,
    request_hash=None,
    origin: str = "explicit",
):
    existing = session.scalar(
        select(AgentMemoryItem)
        .where(
            AgentMemoryItem.owner_user_id == owner,
            AgentMemoryItem.kind == values.kind,
            AgentMemoryItem.memory_key == values.memory_key,
        )
        .with_for_update()
    )
    now = utcnow()
    if existing is not None:
        if origin == "extracted":
            # 自动提取不覆盖用户已有条目或已遗忘条目。
            return None
        if existing.state == "active":
            raise Conflict("已有同一记忆，请编辑原条目")
        existing.title = values.title
        existing.content = values.content
        existing.aliases = values.aliases
        existing.tags = values.tags
        existing.pinned = int(values.pinned)
        existing.state = "active"
        existing.origin = origin
        existing.content_version += 1
        existing.last_user_edit_at = now
        existing.updated_at = now
        existing.create_key = key
        existing.create_hash = request_hash
        existing.search_text = search_text(existing)
        session.flush()
        return existing

    row = AgentMemoryItem(
        id=next_id(),
        owner_user_id=owner,
        kind=values.kind,
        memory_key=values.memory_key,
        title=values.title,
        content=values.content,
        aliases=values.aliases,
        tags=values.tags,
        content_version=1,
        state="active",
        origin=origin,
        pinned=int(values.pinned),
        last_user_edit_at=now if origin == "explicit" else None,
        hit_count=0,
        create_key=key,
        create_hash=request_hash,
        search_text="",
        created_at=now,
        updated_at=now,
    )
    row.search_text = search_text(row)
    session.add(row)
    session.flush()
    return row


def forget_memory_locked(session, row: AgentMemoryItem) -> None:
    if row.state == "forgotten":
        return
    row.state = "forgotten"
    row.content_version += 1
    row.updated_at = utcnow()


def apply_memory_command_locked(
    session, row: AgentMemoryItem, action: str, content: str | None
) -> None:
    if action == "forget":
        if row.state != "active":
            raise Conflict("此记忆当前不可遗忘，请先核对状态")
        forget_memory_locked(session, row)
        return
    if action == "update":
        if row.state != "active":
            raise Conflict("此记忆已遗忘，请重新新增")
        row.content = content
        row.content_version += 1
        row.updated_at = row.last_user_edit_at = utcnow()
        row.origin = "explicit"
        row.search_text = search_text(row)
        session.flush()
        return
    raise WorkflowError("invalid_memory_action", "此记忆操作不受支持", 422)


def core_memory_projection_locked(
    session, scope: MemoryScopeContext, *, token_budget: int = 1500, item_char_limit: int = 400
):
    dao = AgentMemoryDAO(session)
    rows = dao.core_rows(scope, limit=40)
    if not rows:
        return None
    total = session.scalar(select(func.count(AgentMemoryItem.id)).where(dao.permitted(scope))) or 0
    items, catalog, used = [], [], 0
    for row in rows:
        body = row.content[:item_char_limit]
        entry = {
            "id": str(row.id),
            "kind": row.kind,
            "memory_key": row.memory_key,
            "title": row.title,
            "content": body,
            "truncated": len(row.content) > item_char_limit,
            "pinned": bool(row.pinned),
            "content_version": str(row.content_version),
        }
        cost = len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) // 3 + 1
        if used + cost <= token_budget:
            items.append(entry)
            used += cost
        elif len(catalog) < 20:
            catalog.append(
                {
                    "id": str(row.id),
                    "kind": row.kind,
                    "title": row.title,
                    "content_version": str(row.content_version),
                }
            )
    return {
        "items": items,
        "more_catalog": catalog,
        "total": total,
        "token_estimate": used,
    }


def search_memory_locked(session, scope: MemoryScopeContext, query: str, *, limit: int = 12):
    query = normalize_memory_key(query)
    if not query or len(query) > 120:
        raise WorkflowError("invalid_memory_query", "记忆查询应包含 1–120 个字符", 422)
    dao = AgentMemoryDAO(session)
    exact = or_(
        AgentMemoryItem.memory_key == query,
        AgentMemoryItem.title == query,
        func.json_contains(AgentMemoryItem.aliases, json.dumps(query, ensure_ascii=False)) == 1,
        func.json_contains(AgentMemoryItem.tags, json.dumps(query, ensure_ascii=False)) == 1,
    )
    rows = session.scalars(
        dao.rows(scope)
        .where(exact)
        .order_by(AgentMemoryItem.pinned.desc(), AgentMemoryItem.id)
        .limit(limit)
    ).all()
    if len(rows) < limit:
        fulltext = AgentMemoryItem.search_text.match(query, mysql_boolean_mode=False)
        rows.extend(
            session.scalars(
                dao.rows(scope)
                .where(fulltext, AgentMemoryItem.id.not_in([row.id for row in rows]))
                .order_by(fulltext.desc(), AgentMemoryItem.id)
                .limit(limit - len(rows))
            ).all()
        )
    if len(rows) < limit:
        pool = (
            select(AgentMemoryItem.id)
            .where(dao.permitted(scope))
            .order_by(AgentMemoryItem.id.desc())
            .limit(500)
            .subquery()
        )
        rows.extend(
            session.scalars(
                dao.rows(scope)
                .where(
                    AgentMemoryItem.id.in_(select(pool.c.id)),
                    AgentMemoryItem.id.not_in([row.id for row in rows]),
                    AgentMemoryItem.search_text.contains(query, autoescape=True),
                )
                .order_by(AgentMemoryItem.id)
                .limit(limit - len(rows))
            ).all()
        )
    return {
        "items": [
            {
                "id": str(row.id),
                "title": row.title,
                "kind": row.kind,
                "content_version": str(row.content_version),
            }
            for row in rows
        ],
    }


def read_memories_locked(
    session,
    scope: MemoryScopeContext,
    identifiers: list[int],
    *,
    versions=None,
    offset: int = 0,
    character_limit: int = 4000,
):
    dao = AgentMemoryDAO(session)
    rows = session.scalars(dao.rows(scope).where(AgentMemoryItem.id.in_(identifiers))).all()
    by_id = {row.id: row for row in rows}
    if set(by_id) != set(identifiers):
        raise NotFound("记忆不在本任务允许范围内，或已遗忘")
    items = []
    remaining = character_limit
    for identifier in identifiers:
        row = by_id[identifier]
        if (
            versions
            and str(row.id) in versions
            and str(row.content_version) != str(versions[str(row.id)])
        ):
            raise Conflict("记忆内容已变化，请核对版本后读取")
        value = memory_read(row).model_dump(mode="json")
        value["content"] = row.content[offset : offset + remaining]
        value["range"] = {
            "offset": offset,
            "length": len(value["content"]),
            "total": len(row.content),
            "next_offset": offset + len(value["content"])
            if offset + len(value["content"]) < len(row.content)
            else None,
        }
        remaining -= len(value["content"])
        items.append(value)
    return {"items": items, "character_limit": character_limit}
