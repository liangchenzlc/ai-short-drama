import { accountStorage, workflowStorage } from '@host/features/identity/storage/account-storage';
import { createWritingDemo } from './writingDemoModel';
import type { WritingDemo } from '@host/types/creation/writing/writingDemo';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { useCallback, useEffect, useRef, useState } from 'react';

type SaveState = 'saved' | 'dirty' | 'failed';
const unsavedDemos = new Map<string, WritingDemo>();

export function readWritingDemo(projectId: string, accountId?: string): WritingDemo {
  const pending = unsavedDemos.get(JSON.stringify([accountId ?? 'anonymous', projectId]));
  if (pending) return pending;
  try {
    const store = accountId ? accountStorage(accountId) : workflowStorage();
    const value = store.getItem(`writing-demo:v1:${projectId}`);
    return value ? JSON.parse(value) as WritingDemo : createWritingDemo();
  } catch {
    return createWritingDemo();
  }
}

export function useWritingDemo(projectId: string, accountId?: string, registerBarrier?: (barrier: NavigationBarrier | null) => void) {
  const key = `writing-demo:v1:${projectId}`;
  const memoryKey = JSON.stringify([accountId ?? 'anonymous', projectId]);
  const store = accountId ? accountStorage(accountId) : workflowStorage();
  const [demo, setDemo] = useState<WritingDemo>(() => readWritingDemo(projectId, accountId));
  const [status, setStatus] = useState<SaveState>(() => unsavedDemos.has(memoryKey) ? 'failed' : 'saved');
  const current = useRef(demo);
  const dirty = useRef(unsavedDemos.has(memoryKey));
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const flush = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    if (!dirty.current) return true;
    try {
      store.setItem(key, JSON.stringify(current.current));
      unsavedDemos.delete(memoryKey);
      dirty.current = false;
      setStatus('saved');
      return true;
    } catch {
      unsavedDemos.set(memoryKey, current.current);
      setStatus('failed');
      return false;
    }
  }, [accountId, key, memoryKey]);

  const change = useCallback((next: WritingDemo | ((previous: WritingDemo) => WritingDemo)) => {
    const value = typeof next === 'function' ? next(current.current) : next;
    if (value === current.current) return;
    current.current = value;
    dirty.current = true;
    setDemo(value);
    setStatus('dirty');
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(flush, 800);
  }, [flush]);

  useEffect(() => {
    registerBarrier?.({ hasUnsettled: () => dirty.current, flush: async () => flush() });
    const pagehide = () => { flush(); };
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (dirty.current && !flush()) event.preventDefault();
    };
    window.addEventListener('pagehide', pagehide);
    window.addEventListener('beforeunload', beforeUnload);
    return () => {
      registerBarrier?.(null);
      window.removeEventListener('pagehide', pagehide);
      window.removeEventListener('beforeunload', beforeUnload);
      flush();
    };
  }, [flush, registerBarrier]);

  return { demo, change, flush, status };
}
