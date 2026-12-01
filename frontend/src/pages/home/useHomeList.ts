import { useEffect, useState } from 'react';

type HomeListState<T> = { items: T[]; status: 'ready' | 'loading' | 'error' };
export type HomeList<T> = HomeListState<T> & { retry: () => void };

export function useHomeList<T>(load: (signal: AbortSignal) => Promise<T[]>): HomeList<T> {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ load: typeof load; revision: number; state: HomeListState<T> }>();
  useEffect(() => {
    const controller = new AbortController();
    const settle = (state: HomeListState<T>) => {
      if (!controller.signal.aborted) setResult({ load, revision, state });
    };
    void load(controller.signal).then(
      (items) => settle({ items, status: 'ready' }),
      () => settle({ items: [], status: 'error' }),
    );
    return () => controller.abort();
  }, [load, revision]);
  const state = result?.load === load && result.revision === revision ? result.state : { items: [], status: 'loading' as const };
  return { ...state, retry: () => setRevision((value) => value + 1) };
}
