"""A domain-owned proof flush cannot change an image group's frozen source."""

from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import inspect

_KEY = "_image_adoption_proof"
_TOKEN = object()
_PROOF_FIELDS = {
    "assistant_adoption_before",
    "assistant_adoption_snapshot",
    "assistant_shot_transition",
    "manual_adoption",
}


@dataclass(frozen=True)
class _ProofPermit:
    token: object
    group_id: int


@contextmanager
def _proof_context(session, group_id):
    previous = session.info.get(_KEY)
    session.info[_KEY] = _ProofPermit(_TOKEN, group_id)
    try:
        yield
    finally:
        if previous is None:
            session.info.pop(_KEY, None)
        else:
            session.info[_KEY] = previous


def permits_proof_update(session, group):
    permit = session.info.get(_KEY)
    history = inspect(group).attrs.source_context.history
    return (
        isinstance(permit, _ProofPermit)
        and permit.token is _TOKEN
        and permit.group_id == group.id
        and bool(history.deleted)
        and {key: value for key, value in history.deleted[0].items() if key not in _PROOF_FIELDS}
        == {key: value for key, value in group.source_context.items() if key not in _PROOF_FIELDS}
    )
