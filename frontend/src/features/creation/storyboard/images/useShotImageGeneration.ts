import { useWorkbenchGenerations } from '@host/features/creation/workspace/sync/workbenchGenerations';
import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { mediaLibrary } from '@host/api/media/library';
import {
  createShotImageHistory,
  emptyShotImageHistory,
} from '@host/features/creation/storyboard/images/shot-image-history';
import { useCallback, useEffect, useRef, useState } from 'react';
export function useShotImageGeneration({
  shotId,
  enabled,
  kind = 'image',
}: {
  shotId: string;
  enabled: boolean;
  kind?: 'image' | 'video';
}) {
  const observed = useWorkbenchGenerations();
  const [snapshot, setSnapshot] = useState(() => ({
    shotId,
    ...emptyShotImageHistory(),
  }));
  const history = useRef<ReturnType<typeof createShotImageHistory> | null>(null);
  const current = useRef({ shotId, enabled });
  current.current = { shotId, enabled };

  useEffect(() => {
    let alive = true;
    const session = createShotImageHistory({
      shotId,
      kind,
      ...(kind === 'image' ? { observeTasks: (tasks) => observed.observer?.observe(tasks) } : {}),
      api: {
        listTasks: generations.list,
        listCandidates: mediaLibrary.list,
        detail: generations.detail,
      },
      describeError: errorMessage,
      onChange: (state) => {
        if (alive && current.current.shotId === shotId) setSnapshot({ shotId, ...state });
      },
    });
    history.current = session;
    setSnapshot({ shotId, ...emptyShotImageHistory() });
    return () => {
      alive = false;
      session.stop();
      if (history.current === session) history.current = null;
    };
  }, [shotId, kind, observed.observer]);

  useEffect(() => {
    const session = history.current;
    if (!session || !enabled) return;
    const resume = () => {
      if (document.visibilityState === 'hidden') session.stop();
      else void session.start();
    };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('focus', resume);
    resume();
    return () => {
      document.removeEventListener('visibilitychange', resume);
      window.removeEventListener('focus', resume);
      session.stop();
    };
  }, [shotId, enabled, kind]);

  const terminal = useRef('');
  useEffect(() => {
    if (kind !== 'image' || !enabled) return;
    const incoming = observed.tasks.filter(task => task.source?.scene === 'shot_image' && task.source.shot_id === shotId);
    history.current?.observe(incoming);
    const finished = incoming.filter(task => !['queued', 'running'].includes(task.status)).map(task => `${task.generation_id}:${task.status}`).sort().join(',');
    if (finished && finished !== terminal.current) void history.current?.refresh();
    terminal.current = finished;
  }, [kind, enabled, shotId, observed.tasks]);

  const invoke = useCallback((operation: 'refresh' | 'loadMoreTasks' | 'loadMoreCandidates') => {
    if (!current.current.enabled || document.visibilityState === 'hidden') return Promise.resolve();
    return history.current?.[operation]() ?? Promise.resolve();
  }, []);
  const refresh = useCallback(() => invoke('refresh'), [invoke]);
  const loadMoreTasks = useCallback(() => invoke('loadMoreTasks'), [invoke]);
  const loadMoreCandidates = useCallback(() => invoke('loadMoreCandidates'), [invoke]);
  const state = snapshot.shotId === shotId ? snapshot : emptyShotImageHistory();

  return {
    tasks: state.tasks,
    candidates: state.candidates,
    loading: state.loading,
    error: state.error || (kind === 'image' ? observed.error : ''),
    hasMoreTasks: state.hasMoreTasks,
    hasMoreCandidates: state.hasMoreCandidates,
    refresh,
    loadMoreTasks,
    loadMoreCandidates,
  };
}
