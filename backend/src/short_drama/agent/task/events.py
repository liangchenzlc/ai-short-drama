"""Task event envelopes independent of lifecycle and tool catalog assembly."""

from short_drama.agent.core.events import append_event


def task_event(session, conversation, task, event_type, *, run=None, **payload):
    return append_event(
        session,
        conversation,
        event_type,
        {
            "task_id": str(task.id),
            "state_version": str(task.row_version),
            "plan_revision": str(task.plan_revision),
            **payload,
        },
        run_id=run.id if run else None,
    )
