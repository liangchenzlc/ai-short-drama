import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { Navigator } from 'react-router-dom';
// An uncertain save can have committed even when the current draft equals our stale
// acknowledged snapshot. Errors therefore remain a discard risk until reconciled.
export function hasUnsettledWriting(state: { loaded: boolean; dirty?: boolean; busy?: boolean; recoverable?: boolean; recoveryBlocked?: boolean; status: string }) {
  return (
    state.loaded &&
    (state.dirty ||
      state.busy ||
      state.recoverable ||
      state.recoveryBlocked ||
      state.status === 'conflict' ||
      state.status === 'error')
  );
}

/** Queues are retained outside routes. Only a genuine document exit can lose memory-only input. */
export function installWritingNavigationGuard(
  _navigator: Navigator,
  session: { getSnapshot(): Parameters<typeof hasUnsettledWriting>[0]; hasMemoryOnlyChanges?(): boolean },
  browser: Window = window,
  extraBarrier?: () => NavigationBarrier | null,
  _confirmLeave?: (message: string) => Promise<boolean>,
) {
  const onUnload = (event: BeforeUnloadEvent) => {
    const barrier = extraBarrier?.();
    const memoryOnly = session.hasMemoryOnlyChanges?.() ?? hasUnsettledWriting(session.getSnapshot());
    if (memoryOnly || barrier?.hasMemoryOnlyChanges?.()) {
      event.preventDefault();
      event.returnValue = '';
    }
  };
  browser.addEventListener('beforeunload', onUnload);
  return () => browser.removeEventListener('beforeunload', onUnload);
}
