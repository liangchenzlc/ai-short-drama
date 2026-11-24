import { generations } from '@host/api/generations/tasks/requests';
import { http, errorMessage } from '@host/api/http';
import { batchSubmissionChanged } from '@host/features/generations/batches/batchSubmission';
import type { GenerationSummary } from '@host/types/generations/api';
import type { WorkbenchChange } from '@host/types/creation/workspaces/changes';
import { createContext, useContext, useEffect, useMemo, useSyncExternalStore } from 'react';
import { WorkbenchSync } from './workbenchSync';

type Target = { targetKind: 'asset' | 'shot'; targetId: string };
const active = (task: GenerationSummary) => task.status === 'queued' || task.status === 'running';
export const WorkbenchGenerationsContext = createContext<WorkbenchGenerations | null>(null);

/** One media task observer per mounted workspace; content stays in native resources. */
export class WorkbenchGenerations {
  private tasks = new Map<string, GenerationSummary>();
  private admissions = new Map<string, Target>();
  private listeners = new Set<() => void>();
  private snapshot = { tasks: [] as GenerationSummary[], error: '' };
  private controller: AbortController | null = null;
  private timer?: ReturnType<typeof setTimeout>;
  private operation: Promise<void> | null = null;
  private dirty = false;
  constructor(readonly sync: WorkbenchSync) {}
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  getSnapshot = () => this.snapshot;
  private publish(error = '') {
    this.snapshot = { tasks: [...this.tasks.values()], error };
    this.listeners.forEach(listener => listener());
  }
  connect() { this.controller = new AbortController(); void this.refresh(); }
  disconnect() { this.controller?.abort(); clearTimeout(this.timer); }
  admit = (generationId: string, target: Target) => {
    if (!this.tasks.has(generationId)) this.admissions.set(generationId, target);
    void this.refresh();
  };
  receive = (change: WorkbenchChange) => {
    for (const item of change.generations) this.admit(item.generationId, item);
  };
  private scoped(task: GenerationSummary) {
    const source = task.source;
    return (source?.scene === 'asset_image' || source?.scene === 'shot_image' || source?.scene === 'shot_video')
      && source.project_id === this.sync.projectId && source.workspace_id === this.sync.workspaceId;
  }
  observe = (items: GenerationSummary[]) => {
    let changed = false;
    for (const task of items) if (this.scoped(task)) {
      const previous = this.tasks.get(task.generation_id);
      if (!active(task) && ((previous && active(previous)) || this.admissions.has(task.generation_id))) {
        const source = task.source;
        const target = source?.scene === 'asset_image' ? { kind: 'asset' as const, id: source.asset_id }
          : source?.scene === 'shot_image' || source?.scene === 'shot_video' ? { kind: 'shot' as const, id: source.shot_id, episode_id: source.episode_id } : null;
        if (target) this.sync.receive({ account_id: this.sync.accountId, project_id: this.sync.projectId, workspace_id: this.sync.workspaceId,
          source: { kind: 'generation', id: task.generation_id }, resources: [{ ...target, action: 'updated' }], collections: [] });
      }
      if (!previous || previous.updated_at !== task.updated_at || previous.status !== task.status || previous.image_group_id !== task.image_group_id) {
        this.tasks.set(task.generation_id, task); changed = true;
      }
      this.admissions.delete(task.generation_id);
    }
    if (changed) this.publish();
    if (items.some(task => this.scoped(task) && active(task))) this.schedule();
  };
  private schedule() {
    clearTimeout(this.timer);
    if (!document.hidden && this.controller && !this.controller.signal.aborted && ([...this.tasks.values()].some(active) || this.admissions.size))
      this.timer = setTimeout(() => void this.refresh(), 4000);
  }
  refresh = (): Promise<void> => {
    if (!this.controller || this.controller.signal.aborted || document.hidden) return Promise.resolve();
    this.dirty = true;
    if (this.operation) return this.operation;
    clearTimeout(this.timer);
    const signal = this.controller.signal;
    this.operation = (async () => {
      do {
        this.dirty = false;
        const pages = await Promise.all((['asset_image', 'shot_image', 'shot_video'] as const).flatMap(source_scene => (['queued', 'running'] as const).map(async status => {
          const items: GenerationSummary[] = [];
          let offset = 0, total = 1;
          while (offset < total) {
            const page = await generations.list({ project_id: this.sync.projectId, workspace_id: this.sync.workspaceId, service_type: source_scene === 'shot_video' ? 'video' : 'image', source_scene, status, offset, limit: 100 }, signal);
            items.push(...page.items); total = page.total; offset += page.items.length;
            if (!page.items.length) break;
          }
          return items;
        })));
        if (signal.aborted) return;
        const incoming = pages.flat(), found = new Set(incoming.map(task => task.generation_id));
        const missing = [...new Set([...this.admissions.keys(), ...[...this.tasks.values()].filter(active).map(task => task.generation_id)])].filter(id => !found.has(id));
        const resolved = await Promise.allSettled(missing.map(id => generations.detail(id, signal)));
        if (signal.aborted) return;
        for (const result of resolved) if (result.status === 'fulfilled') incoming.push(result.value);
        this.observe(incoming);
        this.publish(resolved.some(result => result.status === 'rejected') ? '部分生成任务暂时无法核对，已保留上次状态。' : '');
      } while (this.dirty && !signal.aborted && !document.hidden);
    })().catch(cause => { if (!signal.aborted) this.publish(errorMessage(cause)); }).finally(() => { this.operation = null; if (!signal.aborted) this.schedule(); });
    return this.operation;
  };
}

const empty = { tasks: [] as GenerationSummary[], error: '' };
const noSubscribe = () => () => {};
export function useWorkbenchGenerations() {
  const observer = useContext(WorkbenchGenerationsContext);
  const snapshot = useSyncExternalStore(observer?.subscribe ?? noSubscribe, observer?.getSnapshot ?? (() => empty));
  return { observer, ...snapshot };
}

export function useWorkbenchGenerationObserver(sync: WorkbenchSync, enabled: boolean) {
  const observer = useMemo(() => new WorkbenchGenerations(sync), [sync]);
  useEffect(() => {
    if (!enabled) return;
    observer.connect();
    const unsubscribe = sync.subscribeChanges(observer.receive);
    const refresh = () => { if (!document.hidden) void observer.refresh(); };
    window.addEventListener('focus', refresh); window.addEventListener(batchSubmissionChanged, refresh); document.addEventListener('visibilitychange', refresh);
    const pending = new WeakMap<object, Target>();
    const request = http.interceptors.request.use(config => {
      if (config.method === 'post' && (config.url === '/ai/generations/image' || config.url === '/ai/generations/video')) {
        const source = config.data?.source;
        if (source?.project_id === sync.projectId && source?.workspace_id === sync.workspaceId) {
          if (source.scene === 'asset_image') pending.set(config, { targetKind: 'asset', targetId: source.asset_id });
          if (source.scene === 'shot_image' || source.scene === 'shot_video') pending.set(config, { targetKind: 'shot', targetId: source.shot_id });
        }
      }
      return config;
    });
    const response = http.interceptors.response.use(result => {
      const target = pending.get(result.config);
      if (target && sync.active) observer.admit(result.data.generation_id, target);
      return result;
    });
    return () => {
      unsubscribe(); observer.disconnect(); http.interceptors.request.eject(request); http.interceptors.response.eject(response);
      window.removeEventListener('focus', refresh); window.removeEventListener(batchSubmissionChanged, refresh); document.removeEventListener('visibilitychange', refresh);
    };
  }, [observer, sync, enabled]);
  return observer;
}
