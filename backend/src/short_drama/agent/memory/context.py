"""Conversation history projection for initial context and history lookup."""

from short_drama.agent.memory.sources import message_sources, selected_keys


def _subject_keys_permitted(
    subject_keys: list[str], allowed_keys: set[str], project_id: int | None
) -> bool:
    prefix = f"{project_id}:" if project_id is not None else None
    return all(
        key in allowed_keys or (prefix is not None and key.startswith(prefix))
        for key in subject_keys
    )


def history_projection_locked(
    session,
    conversation,
    task,
    from_seq,
    to_seq,
    *,
    limit=200,
    allowed_subject_keys=None,
    message_ids=None,
):
    keys = selected_keys(task) if allowed_subject_keys is None else allowed_subject_keys
    page = message_sources(
        session, conversation.id, from_seq, to_seq, limit=limit + 1, message_ids=message_ids
    )
    rows = page[:limit]
    items = []
    for row in rows:
        if (
            row["interrupted"]
            or not row["input_applied"]
            or row["task_id"] != str(task.id)
            and row["task_status"] in {"queued", "running", "waiting_media", "waiting_input"}
        ):
            continue
        permitted = _subject_keys_permitted(row["subject_keys"], keys, conversation.project_id)
        items.append(
            {
                "id": row["id"],
                "seq": row["seq"],
                "role": row["role"],
                "content": row["content"]
                if permitted
                else "历史回复引用了未选入主体；本次未自动读取正文。",
                "source_restricted": not permitted,
                "operation_ids": row["completed_operation_ids"],
                "subject_keys": row["subject_keys"] if permitted else [],
            }
        )
    return {"items": items, "next_seq": rows[-1]["seq"] + 1 if rows and len(page) > limit else None}
