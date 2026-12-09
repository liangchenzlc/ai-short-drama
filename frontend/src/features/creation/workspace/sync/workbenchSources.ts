import { assistantApi } from '@host/api/assistant/conversations/requests';
import { http, errorMessage } from '@host/api/http';
import { subscribeConversationEvents } from '@host/features/assistant/runtime/conversationEventTransport';
import type { AssistantControlAccepted, AssistantTaskAccepted } from '@host/types/assistant/api';
import { useEffect, useMemo, useRef, useState } from 'react';
import { WorkbenchSync } from './workbenchSync';

type Source = { conversation_id: string; task_ids: string[]; cursor: number };
type SourceOwner = { sync: WorkbenchSync; register: (source: Source) => void };
const owners = new Set<SourceOwner>();

export function registerWorkbenchTask(accountId: string, accepted: AssistantTaskAccepted | AssistantControlAccepted) {
  const target = accepted.task.execution_target;
  if (target?.mode !== 'standard') return;
  for (const owner of owners) if (owner.sync.accountId === accountId && owner.sync.projectId === target.project_id && owner.sync.workspaceId === target.workspace_id)
    owner.register({ conversation_id: accepted.task.conversation_id, task_ids: [accepted.task.id], cursor: accepted.cursor });
}

export function useWorkbenchSync(accountId: string, projectId: string, workspaceId: string) {
  const sync = useMemo(() => new WorkbenchSync(accountId, projectId, workspaceId), [accountId, projectId, workspaceId]);
  const [subscribed, setSubscribed] = useState(false);
  const [sourceError, setSourceError] = useState('');
  const retry = useRef<() => void>(() => {});
  useEffect(() => {
    sync.connect();
    setSubscribed(false);
    const controller = new AbortController();
    const sources = new Map<string, { subscription: ReturnType<typeof subscribeConversationEvents>; taskIds: Set<string> }>();
    let discovery: Promise<void> | null = null;
    let receipts: Promise<void> | null = null;
    let receiptsDirty = false;
    let receiptError = false;
    const reconcile = () => { void discover(); void reconcileReceipts(); };
    function register(source: Source) {
      const existing = sources.get(source.conversation_id);
      if (existing) { source.task_ids.forEach(id => existing.taskIds.add(id)); existing.subscription.resume(); return; }
      const taskIds = new Set(source.task_ids);
      const subscription = subscribeConversationEvents(accountId, source.conversation_id, source.cursor, {
        event(event) {
          if (controller.signal.aborted) return;
          sync.receive(event.payload.workbench_change);
          const task = event.payload.task as { id?: string; status?: string } | undefined;
          const terminal = event.event_type === 'task.state' && ['succeeded', 'stopped', 'paused_error', 'paused_budget'].includes(task?.status ?? String(event.payload.status));
          if (terminal && task?.id) taskIds.delete(task.id);
          if (terminal || ['run.finished', 'run.recovery'].includes(event.event_type)) void reconcileReceipts().then(discover);
        },
        reconcile,
        state(state, message) { if (!controller.signal.aborted && state === 'reconnecting') setSourceError(message || '工作台连接正在恢复，已保留当前内容。'); },
        resync: () => { void (async () => { const cursor = await reconcileConversation(source.conversation_id); await sync.reconcile(); if (!controller.signal.aborted && sources.has(source.conversation_id)) subscription.seek(cursor); await discover(); })().catch(cause => { if (!controller.signal.aborted) setSourceError(errorMessage(cause)); }); },
        accessEnded: () => { subscription.release(); sources.delete(source.conversation_id); if (!controller.signal.aborted) setSourceError('部分工作台任务的访问已结束，请重新读取来源。'); },
      });
      sources.set(source.conversation_id, { subscription, taskIds });
    }
    async function sourcePage(offset: number) {
      return (await http.get<{ items: Source[]; total: number }>('/assistant/workbench-sources', { params: { project_id: projectId, workspace_id: workspaceId, offset, limit: 100 }, signal: controller.signal })).data;
    }
    async function discover() {
      if (discovery) return discovery;
      discovery = (async () => {
        let offset = 0, total = 1;
        const active = new Set<string>();
        while (offset < total) {
          const page = await sourcePage(offset);
          if (controller.signal.aborted) return;
          page.items.forEach(source => { active.add(source.conversation_id); register(source); });
          total = page.total; offset += page.items.length;
          if (!page.items.length) break;
        }
        if (!receiptError) setSourceError('');
        setSubscribed(true);
        for (const [id, source] of sources) if (!active.has(id)) {
          await reconcileConversation(id); await sync.drain();
          if (controller.signal.aborted) return;
          source.subscription.release(); sources.delete(id);
        }
      })().catch(cause => { if (!controller.signal.aborted) { setSourceError(errorMessage(cause)); } }).finally(() => { discovery = null; });
      return discovery;
    }
    async function reconcileConversation(id: string) {
      const snapshot = await assistantApi.taskState(id, controller.signal);
      if (controller.signal.aborted) return snapshot.snapshot_cursor;
      const receive = (item: { workbench_change?: unknown; undo_receipts?: { workbench_change?: unknown }[] }) => {
        sync.receive(item.workbench_change);
        item.undo_receipts?.forEach(receipt => sync.receive(receipt.workbench_change));
      };
      snapshot.trace_blocks.forEach(receive);
      snapshot.operations.forEach(receive);
      const tasks = new Set([...snapshot.tasks.map(task => task.id), ...(sources.get(id)?.taskIds ?? [])]);
      await Promise.all([...tasks].filter(taskId => snapshot.has_more_operations || !snapshot.tasks.some(task => task.id === taskId)).map(async taskId => {
        let afterId: string | undefined;
        do {
          const page = await assistantApi.operations(taskId, afterId, controller.signal);
          if (controller.signal.aborted) return;
          page.items.forEach(receive);
          afterId = page.has_more ? page.next_after_id ?? undefined : undefined;
        } while (afterId);
      }));
      return snapshot.snapshot_cursor;
    }

    function reconcileReceipts(): Promise<void> {
      receiptsDirty = true;
      if (receipts) return receipts;
      receipts = (async () => {
        do {
          receiptsDirty = false;
          await Promise.all([...sources.keys()].map(reconcileConversation));
          if (!controller.signal.aborted) await sync.reconcile();
        } while (receiptsDirty && !controller.signal.aborted);
        if (!controller.signal.aborted) { receiptError = false; setSourceError(''); }
      })().catch(cause => { if (!controller.signal.aborted) { receiptError = true; setSourceError(errorMessage(cause)); } }).finally(() => { receipts = null; });
      return receipts;
    }
    retry.current = reconcile;
    const owner = { sync, register }; owners.add(owner);
    const focus = () => { if (!document.hidden) reconcile(); };
    window.addEventListener('focus', focus); window.addEventListener('online', reconcile); document.addEventListener('visibilitychange', focus);
    void discover();
    return () => { controller.abort(); owners.delete(owner); sources.forEach(source => source.subscription.release()); sync.disconnect(); window.removeEventListener('focus', focus); window.removeEventListener('online', reconcile); document.removeEventListener('visibilitychange', focus); };
  }, [sync, accountId, projectId, workspaceId]);
  return { sync, subscribed, sourceError, retrySources: () => retry.current() };
}
