"""Expose only receipt-named deleted native rows inside an owned workspace."""

from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class NativeRestoreScope:
    workspace_id: int
    table: str
    identifiers: tuple[int, ...]


@contextmanager
def native_restore_scope(session, workspace_id, table, identifiers):
    previous = session.info.get("native_restore_scope")
    session.info["native_restore_scope"] = NativeRestoreScope(
        int(workspace_id), table, tuple(int(value) for value in identifiers)
    )
    try:
        yield
    finally:
        if previous is None:
            session.info.pop("native_restore_scope", None)
        else:
            session.info["native_restore_scope"] = previous
