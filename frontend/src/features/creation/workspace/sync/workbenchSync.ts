import { http } from '@host/api/http';
import { createContext, useContext, useEffect, useRef } from 'react';
import type { WorkbenchChange, WorkbenchChangeWire } from '@host/types/creation/workspaces/changes';

type Registration = { matches: (change: WorkbenchChange) => boolean; refresh: () => Promise<unknown> | unknown; baseline: boolean; running: Promise<void> | null; dirty: boolean };
export const WorkbenchSyncContext = createContext<WorkbenchSync | null>(null);

/** Refresh orchestration only. Native hooks and editing sessions retain their data. */
export class WorkbenchSync {
  private registrations = new Map<string, Registration>();
  private changeListeners = new Set<(change: WorkbenchChange) => void>();
  private buffered: WorkbenchChange[] = [];
  private seen = new Set<string>();
  private ready = false;
  private reconcilePending = false;
  private detachNative: (() => void) | null = null;
  active = false;
  constructor(readonly accountId: string, readonly projectId: string, readonly workspaceId: string) {}
  connect() { this.active = true; this.detachNative = observeNativeResponses(this); }
  disconnect() { this.detachNative?.(); this.detachNative = null; this.active = false; this.ready = false; this.buffered = []; }
  subscribeChanges(listener: (change: WorkbenchChange) => void) { this.changeListeners.add(listener); return () => { this.changeListeners.delete(listener); }; }
  register(key: string, matches: Registration['matches'], refresh: Registration['refresh'], baseline = true) {
    const entry = { matches, refresh, baseline, running: null, dirty: false };
    this.registrations.set(key, entry);
    return () => { if (this.registrations.get(key) === entry) this.registrations.delete(key); };
  }
  baselineReady() { this.ready = true; this.buffered.splice(0).forEach(change => this.dispatch(change)); if (this.reconcilePending) { this.reconcilePending = false; void this.reconcile(); } }
  receive(value: unknown) {
    const change = fromWorkbenchWire(value);
    if (!change || !this.active || change.accountId !== this.accountId || change.projectId !== this.projectId || change.workspaceId !== this.workspaceId) return;
    const key = `${change.source.kind}:${change.source.id}:${change.source.version ?? ''}`;
    if (this.seen.has(key)) return;
    this.seen.add(key);
    if (!this.ready) this.buffered.push(change); else this.dispatch(change);
  }
  private dispatch(change: WorkbenchChange) {
    this.changeListeners.forEach(listener => listener(change));
    for (const registration of this.registrations.values()) if (registration.matches(change)) void this.run(registration);
  }
  reconcile = async () => { if (!this.ready) { this.reconcilePending = true; return; } await Promise.all([...this.registrations.values()].filter(entry => entry.baseline).map(entry => this.run(entry))); };
  drain = async () => { await Promise.all([...this.registrations.values()].map(entry => entry.running)); };
  private run(entry: Registration): Promise<void> {
    entry.dirty = true;
    if (entry.running) return entry.running;
    entry.running = (async () => {
      do { entry.dirty = false; await entry.refresh(); } while (entry.dirty && this.active);
    })().catch(() => { /* Each native resource keeps its existing error state. */ }).finally(() => { entry.running = null; });
    return entry.running;
  }
}

export function useWorkbenchRefresh(key: string, matches: Registration['matches'], refresh: Registration['refresh']) {
  const sync = useContext(WorkbenchSyncContext);
  const latest = useRef({ matches, refresh }); latest.current = { matches, refresh };
  useEffect(() => sync?.register(key, change => latest.current.matches(change), () => latest.current.refresh()), [sync, key]);
}

function fromWorkbenchWire(value: unknown): WorkbenchChange | null {
  if (!record(value) || !identifier(value.account_id) || !identifier(value.project_id) || !identifier(value.workspace_id)) return null;
  if (!optionalId(value.episode_id) || !record(value.source) || !['operation', 'request', 'generation'].includes(String(value.source.kind)) || typeof value.source.id !== 'string' || !value.source.id || !optionalId(value.source.version)) return null;
  if (!Array.isArray(value.resources) || !Array.isArray(value.collections) || value.generations != null && !Array.isArray(value.generations)) return null;
  for (const item of value.resources) {
    if (!record(item) || !['project_name', 'workspace_settings', 'story', 'episode', 'subject', 'asset', 'shot', 'generation_settings'].includes(String(item.kind)) || !identifier(item.id) || !['created', 'updated', 'deleted', 'reordered'].includes(String(item.action)) || !optionalId(item.row_version) || !optionalId(item.settings_version) || !optionalId(item.episode_id)) return null;
    if (item.kind === 'shot' && !identifier(item.episode_id ?? value.episode_id)) return null;
    if (item.kind === 'generation_settings') {
      if (!record(item.target) || !identifier(item.target.id) || !(item.target.kind === 'asset' && item.target.purpose === 'asset_image' || item.target.kind === 'shot' && (item.target.purpose === 'storyboard_image' || item.target.purpose === 'storyboard_video'))) return null;
    } else if (item.target != null) return null;
  }
  for (const item of value.collections) if (!record(item) || !['episodes', 'subjects', 'assets', 'shots'].includes(String(item.kind)) || !optionalId(item.episode_id) || !optionalId(item.version) || item.kind === 'shots' && !identifier(item.episode_id)) return null;
  for (const item of (value.generations ?? []) as unknown[]) if (!record(item) || !identifier(item.generation_id) || !identifier(item.target_id) || !['asset', 'shot'].includes(String(item.target_kind))) return null;
  const wire = value as WorkbenchChangeWire;
  return { accountId: wire.account_id, projectId: wire.project_id, workspaceId: wire.workspace_id, episodeId: wire.episode_id, source: wire.source,
    resources: wire.resources.map(item => ({ kind: item.kind, id: item.id, action: item.action, rowVersion: item.row_version, settingsVersion: item.settings_version, episodeId: item.episode_id ?? wire.episode_id, target: item.target })),
    collections: wire.collections.map(item => ({ kind: item.kind, episodeId: item.episode_id, version: item.version })),
    generations: (wire.generations ?? []).map(item => ({ generationId: item.generation_id, targetKind: item.target_kind, targetId: item.target_id })) };
}
function record(value: unknown): value is Record<string, unknown> { return !!value && typeof value === 'object' && !Array.isArray(value); }
function identifier(value: unknown): value is string { return typeof value === 'string' && /^[1-9]\d*$/.test(value); }
function optionalId(value: unknown) { return value == null || identifier(value); }

/** Native response acknowledgements use the same scoped invalidation as assistant receipts. */
function observeNativeResponses(sync: WorkbenchSync) {
  const pending = new WeakMap<object, { path: string; method: string; source: string; fields: string[] }>();
  const prefix = `/projects/${encodeURIComponent(sync.projectId)}/workspaces/${encodeURIComponent(sync.workspaceId)}/`;
  const request = http.interceptors.request.use(config => {
    if (sync.active && config.url?.startsWith(prefix) && ['post', 'put', 'patch', 'delete'].includes(config.method ?? ''))
      pending.set(config, { path: config.url.slice(prefix.length), method: config.method!, source: crypto.randomUUID(), fields: config.data && typeof config.data === 'object' ? Object.keys(config.data) : [] });
    return config;
  });
  const response = http.interceptors.response.use(result => {
    const write = pending.get(result.config);
    if (!write || !sync.active) return result;
    const parts = write.path.split('/');
    const data = result.data;
    const resources: WorkbenchChangeWire['resources'] = [];
    const collections: WorkbenchChangeWire['collections'] = [];
    const action = write.method === 'delete' && parts.length <= (parts[0] === 'episodes' && parts[2] === 'shots' ? 4 : 2) ? 'deleted' : write.method === 'post' && (!parts[1] || parts[0] === 'episodes' && parts[2] === 'shots' && !parts[3]) ? 'created' : parts.at(-1) === 'order' ? 'reordered' : 'updated';
    if (parts[0] === 'settings' || parts[0] === 'story') {
      resources.push({ kind: parts[0] === 'settings' ? 'workspace_settings' : 'story', id: sync.workspaceId, action, row_version: data?.row_version });
    } else if (parts[0] === 'creation-drafts') {
      const purpose = parts[1];
      if (purpose === 'asset_image' || purpose === 'storyboard_image' || purpose === 'storyboard_video') resources.push({ kind: 'generation_settings', id: parts[2], action: 'updated', row_version: data.row_version, settings_version: data.draft_version, target: { kind: purpose === 'asset_image' ? 'asset' : 'shot', id: parts[2], purpose } });
    } else if (['episodes', 'subjects', 'assets'].includes(parts[0])) {
      const shots = parts[0] === 'episodes' && parts[2] === 'shots';
      const kind = shots ? 'shot' : parts[0] === 'episodes' ? 'episode' : parts[0] === 'subjects' ? 'subject' : 'asset';
      const row = data?.shot ?? data?.episode ?? data;
      const id = shots ? parts[3] ?? row?.id : parts[1] ?? row?.id;
      const episodeId = shots ? parts[1] : kind === 'episode' ? id : undefined;
      if (id && id !== 'order') resources.push({ kind, id, action, row_version: row?.row_version, episode_id: episodeId });
      if (shots ? action !== 'updated' : parts[0] !== 'assets' || action === 'created' || action === 'deleted' || write.fields.includes('name')) collections.push({ kind: shots ? 'shots' : parts[0] as 'episodes' | 'subjects' | 'assets', episode_id: shots ? parts[1] : undefined, version: data?.shots_version ?? data?.episodes_version });
    }
    if (resources.length || collections.length) sync.receive({ account_id: sync.accountId, project_id: sync.projectId, workspace_id: sync.workspaceId, source: { kind: 'request', id: write.source }, resources, collections });
    return result;
  });
  return () => { http.interceptors.request.eject(request); http.interceptors.response.eject(response); };
}
