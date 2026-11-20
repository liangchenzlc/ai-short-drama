import type { WorkbenchSync } from '@host/features/creation/workspace/sync/workbenchSync';
import { episodesApi } from '@host/api/creation/writing/episodes';
import { settingsApi } from '@host/api/creation/writing/settings';
import { storyApi } from '@host/api/creation/writing/story';
import { subjectsApi } from '@host/api/creation/subjects/subjects';
import { errorMessage } from '@host/api/http';
import { clearRecovery, creationScope, isStoredDraft, readRecovery, readRecoveryText, saveRecovery } from '@host/features/creation/shared/recovery/creation-recovery';
import { ResourceEditingSession } from '@host/features/creation/shared/sessions/resource-editing-session';
import { releaseStandardSession, retainStandardSession } from '@host/features/creation/shared/sessions/registry';
import type { ResourceRecovery } from '@host/types/creation/shared/sessions/resource-editing-session';
import type { EpisodeRead, EpisodeSummary, EpisodeValues } from '@host/types/creation/writing/episodes';
import type { WorkspaceSettingsRead, WorkspaceSettingsValues } from '@host/types/creation/writing/settings';
import type { StoryDocumentRead, StoryDocumentValues } from '@host/types/creation/writing/story';
import type { SubjectCreate, SubjectRead, SubjectValues } from '@host/types/creation/subjects/subjects';
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react';

const settingsFields = ['origin', 'source_text', 'format', 'planned_episode_count', 'target_episode_duration_seconds', 'aspect_ratio', 'genre', 'visual_style', 'audience_gender', 'audience_age'] as const;
const storyFields = ['logline', 'synopsis', 'world_background', 'global_outline'] as const;
const episodeFields = ['title', 'outline', 'script'] as const;
const subjectFields = ['name', 'summary', 'description', 'profile', 'archived'] as const;
const pick = <T, K extends keyof T>(value: T, fields: readonly K[]): Pick<T, K> => Object.fromEntries(fields.map((field) => [field, value[field]])) as Pick<T, K>;
const changed = <T extends object>(before: T, next: T): Partial<T> => Object.fromEntries(Object.keys(next).filter((key) => JSON.stringify(before[key as keyof T]) !== JSON.stringify(next[key as keyof T])).map((key) => [key, next[key as keyof T]])) as Partial<T>;

export type EpisodeEditingSession = ResourceEditingSession<EpisodeRead, EpisodeValues>;
export type WritingWorkspace = ReturnType<typeof useWritingWorkspace>;

/** Each resource keeps its own acknowledged version, pending request and recovery. */
export function useWritingWorkspace(projectId: string, workspaceId: string, accountId: string, sync: WorkbenchSync, subscribed: boolean) {
  const resources = useMemo(() => {
    let revision = 0;
    const listeners = new Set<() => void>();
    const entries = new Map<string, { session: ResourceEditingSession<unknown, unknown>; unsubscribe: () => void; unregister: () => void }>();
    let released = false;
    const publish = () => { revision += 1; listeners.forEach((listener) => listener()); };
    function retain<R extends { row_version: string }, D extends object>(
      name: string, label: string, read: () => Promise<R>, document: (value: R) => D,
      save: (base: R, next: D) => Promise<R>, valid: (value: unknown) => boolean,
    ): ResourceEditingSession<R, D> {
      const resourceKey = `writing:${projectId}:${workspaceId}:${name}`;
      const existing = entries.get(resourceKey);
      if (existing) return existing.session as ResourceEditingSession<R, D>;
      const scope = creationScope(resourceKey, accountId);
      const session = retainStandardSession(accountId, resourceKey, () => new ResourceEditingSession<R, D>({
        read,
        save: (base, next, assertActive) => { assertActive(); return save(base, next); },
        version: (value) => value.row_version,
        document,
        apply: (value, next) => ({ ...value, ...next }),
        recovery: {
          read: () => readRecovery(scope, (value): value is ResourceRecovery<D> => isStoredDraft(value) && valid(value.document) && (!('pending' in value) || !value.pending || (typeof (value.pending as ResourceRecovery<D>['pending'])?.base_version === 'string' && valid((value.pending as ResourceRecovery<D>['pending'])?.document)))),
          save: (value) => saveRecovery(scope, value), clear: () => clearRecovery(scope),
          export: () => readRecoveryText(scope), previous: () => readRecoveryText(`${scope}:previous`),
          backup: (raw) => saveRecovery(`${scope}:previous`, { raw }),
        },
      }), { projectId, workspaceId, label });
      const [kind, id] = name === 'settings' ? ['workspace_settings', workspaceId] : name === 'story' ? ['story', workspaceId] : name.split(':');
      const unregister = sync.register(resourceKey, change => change.resources.some(item => item.kind === kind && item.id === id), () => session.load(false, true));
      entries.set(resourceKey, { session: session as ResourceEditingSession<unknown, unknown>, unsubscribe: session.subscribe(publish), unregister });
      return session;
    }
    return {
      retain,
      getSnapshot: () => revision,
      subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
      async flush() {
        for (const { session } of entries.values()) if (session.hasUnsettled() && !(await session.flush())) return false;
        return true;
      },
      hasUnsettled: () => [...entries.values()].some(({ session }) => session.hasUnsettled()),
      hasMemoryOnlyChanges: () => [...entries.values()].some(({ session }) => session.hasMemoryOnlyChanges()),
      connect() {
        if (!released) return;
        for (const [key, entry] of entries) {
          retainStandardSession(accountId, key, () => entry.session);
          entry.unsubscribe = entry.session.subscribe(publish);
        }
        released = false;
      },
      release() { released = true; for (const [key, entry] of entries) { entry.unsubscribe(); releaseStandardSession(accountId, key); } },
      forget(name: string) {
        const key = `writing:${projectId}:${workspaceId}:${name}`, entry = entries.get(key);
        if (!entry) return;
        entry.unsubscribe(); entry.unregister(); releaseStandardSession(accountId, key); entries.delete(key);
      },
      entries: () => [...entries.values()].map(({ session }) => session),
      peek: <R, D>(name: string) => entries.get(`writing:${projectId}:${workspaceId}:${name}`)?.session as ResourceEditingSession<R, D> | undefined,
    };
  }, [accountId, projectId, workspaceId, sync]);
  useSyncExternalStore(resources.subscribe, resources.getSnapshot);
  const [episodes, setEpisodes] = useState<EpisodeSummary[]>([]);
  const [episodesVersion, setEpisodesVersion] = useState('');
  const [subjects, setSubjects] = useState<SubjectRead[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const settings = resources.retain<WorkspaceSettingsRead, WorkspaceSettingsValues>('settings', '作品设置', () => settingsApi.get(projectId, workspaceId), (value) => pick(value, settingsFields), (base, next) => settingsApi.save(projectId, workspaceId, { ...next, row_version: base.row_version }), isSettings);
  const story = resources.retain<StoryDocumentRead, StoryDocumentValues>('story', '故事文档', () => storyApi.get(projectId, workspaceId), (value) => pick(value, storyFields), (base, next) => storyApi.patch(projectId, workspaceId, { ...changed(pick(base, storyFields), next), row_version: base.row_version }), (value) => textDocument(value, storyFields));

  function episodeSession(id: string) {
    return resources.retain<EpisodeRead, EpisodeValues>(`episode:${id}`, '分集内容', () => episodesApi.get(projectId, workspaceId, id), (value) => pick(value, episodeFields), async (base, next) => {
      const saved = await episodesApi.patch(projectId, workspaceId, id, { ...changed(pick(base, episodeFields), next), row_version: base.row_version });
      return saved;
    }, (value) => textDocument(value, episodeFields));
  }
  function subjectSession(value: SubjectRead) {
    const session = resources.retain<SubjectRead, SubjectValues>(`subject:${value.id}`, '主体资料', () => subjectsApi.get(projectId, workspaceId, value.id), (item) => pick(item, subjectFields), (base, next) => subjectsApi.patch(projectId, workspaceId, value.id, { ...changed(pick(base, subjectFields), next), row_version: base.row_version }), isSubject);
    session.initialize(value);
    return session;
  }
  async function readEpisodes() {
    const first = await episodesApi.list(projectId, workspaceId, 0, 100);
    const items = [...first.items];
    while (items.length < first.total) {
      const page = await episodesApi.list(projectId, workspaceId, items.length, 100);
      if (page.episodes_version !== first.episodes_version) throw new Error('剧集列表已变化，请重新读取后操作。');
      items.push(...page.items);
    }
    return { ...first, items };
  }
  async function refreshEpisodes() {
    const page = await readEpisodes();
    setEpisodes(page.items); setEpisodesVersion(page.episodes_version);
    return page;
  }
  async function refreshSubjects() {
    const items: SubjectRead[] = [];
    for (const archived of [false, true]) {
      let total = 1, offset = 0;
      while (offset < total) {
        const page = await subjectsApi.list(projectId, workspaceId, { archived, offset, limit: 100 });
        items.push(...page.items); total = page.total; offset += page.items.length;
      }
    }
    items.forEach(item => resources.peek<SubjectRead, SubjectValues>(`subject:${item.id}`)?.initialize(item));
    setSubjects(items);
    return items;
  }
  useEffect(() => {
    if (!subscribed) return;
    resources.connect();
    let active = true;
    void Promise.all([settings.load(true), story.load(true), readEpisodes(), refreshSubjects()]).then(([, , page]) => {
      if (!active) return;
      setEpisodes(page.items); setEpisodesVersion(page.episodes_version); setLoaded(true); sync.baselineReady();
    }).catch((cause) => { if (active) setMessage(errorMessage(cause)); });
    return () => { active = false; resources.release(); };
  }, [resources, subscribed, sync]);
  useEffect(() => {
    const unregisterEpisodes = sync.register('writing:episodes', change => change.collections.some(item => item.kind === 'episodes') || change.resources.some(item => item.kind === 'episode'), refreshEpisodes);
    const unregisterSubjects = sync.register('writing:subjects', change => change.collections.some(item => item.kind === 'subjects') || change.resources.some(item => item.kind === 'subject'), refreshSubjects);
    return () => { unregisterEpisodes(); unregisterSubjects(); };
  }, [sync, resources]);

  async function mutate<T>(action: () => Promise<T>): Promise<T | null> {
    if (busy || !(await resources.flush())) return null;
    setBusy(true); setMessage('');
    try { return await action(); }
    catch (cause) { setMessage(errorMessage(cause)); return null; }
    finally { setBusy(false); }
  }
  async function createEpisode() {
    return mutate(async () => {
      const result = await episodesApi.create(projectId, workspaceId, { episodes_version: episodesVersion }, crypto.randomUUID());
      episodeSession(result.episode.id).initialize(result.episode);
      await refreshEpisodes();
      return result.episode;
    });
  }
  async function removeEpisode(id: string) {
    return mutate(async () => {
      const item = episodeSession(id).getSnapshot().value ?? await episodeSession(id).load(true);
      if (!item) return false;
      await episodesApi.remove(projectId, workspaceId, id, item.row_version, episodesVersion);
      resources.forget(`episode:${id}`);
      await refreshEpisodes(); return true;
    });
  }
  async function reorderEpisodes(ids: string[]) {
    return mutate(async () => {
      // The loaded, complete summary set and its token describe the same collection.
      const result = await episodesApi.reorder(projectId, workspaceId, { episodes_version: episodesVersion, episode_ids: ids });
      setEpisodes(result.items); setEpisodesVersion(result.episodes_version); return true;
    });
  }
  async function createSubject(body: SubjectCreate, key: string) {
    return mutate(async () => { const item = await subjectsApi.create(projectId, workspaceId, body, key); await refreshSubjects(); return item; });
  }
  async function saveSubject(item: SubjectRead, values: SubjectValues) {
    const session = subjectSession(item);
    session.edit(values);
    if (!(await session.flush())) return false;
    await refreshSubjects(); return true;
  }
  const states = resources.entries().map((session) => session.getSnapshot());
  const status = states.find((state) => state.status === 'conflict' || state.status === 'error')?.status
    ?? (states.some((state) => state.busy) ? 'saving' : states.some((state) => state.dirty) ? 'unsaved' : 'saved');
  const summaries = episodes.map((item) => {
    const value = resources.peek<EpisodeRead, EpisodeValues>(`episode:${item.id}`)?.getSnapshot().value;
    return value ? { ...item, title: value.title, outline_excerpt: Array.from(value.outline).slice(0, 120).join(''), has_outline: value.outline !== '', has_script: value.script !== '', row_version: value.row_version } : item;
  });
  const currentSettings = settings.getSnapshot().value;
  const needsSetup = !!currentSettings && currentSettings.row_version === '1' && currentSettings.origin === null
    && !currentSettings.source_text && currentSettings.format === 'single' && currentSettings.planned_episode_count === null
    && currentSettings.target_episode_duration_seconds === null && currentSettings.aspect_ratio === null && !currentSettings.genre
    && currentSettings.visual_style === '写实电影' && currentSettings.audience_gender === 'all' && currentSettings.audience_age === 'young';
  function editSettings(patch: Partial<WorkspaceSettingsValues>) { const value = settings.getSnapshot().value; if (value) settings.edit({ ...pick(value, settingsFields), ...patch }); }
  function editStory(patch: Partial<StoryDocumentValues>) { const value = story.getSnapshot().value; if (value) story.edit({ ...pick(value, storyFields), ...patch }); }
  function editEpisode(id: string, patch: Partial<EpisodeValues>) { const session = episodeSession(id), value = session.getSnapshot().value; if (value) session.edit({ ...pick(value, episodeFields), ...patch }); }
  return { projectId, workspaceId, accountId, settings, story, episodes: summaries, episodesVersion, subjects, loaded, busy, message, setMessage, status, needsSetup,
    editSettings, editStory, editEpisode,
    episodeSession, subjectSession, createEpisode, removeEpisode, reorderEpisodes, createSubject, saveSubject, refreshEpisodes, refreshSubjects,
    flush: resources.flush, hasUnsettled: resources.hasUnsettled, hasMemoryOnlyChanges: resources.hasMemoryOnlyChanges,
    sessions: resources.entries,
  };
}

function textDocument(value: unknown, fields: readonly string[]) {
  return !!value && typeof value === 'object' && fields.every((field) => typeof (value as Record<string, unknown>)[field] === 'string');
}
function isSettings(value: unknown) {
  if (!textDocument(value, ['source_text', 'genre', 'visual_style'])) return false;
  const item = value as WorkspaceSettingsValues;
  return [null, 'idea', 'novel', 'outline', 'script'].includes(item.origin) && ['single', 'series'].includes(item.format)
    && [null, '9:16', '16:9'].includes(item.aspect_ratio) && [null, 'all', 'female', 'male'].includes(item.audience_gender)
    && [null, 'all', 'young', 'middle', 'senior'].includes(item.audience_age)
    && [item.planned_episode_count, item.target_episode_duration_seconds].every((number) => number === null || Number.isInteger(number));
}
function isSubject(value: unknown) {
  if (!textDocument(value, ['name', 'summary', 'description'])) return false;
  const item = value as SubjectValues;
  return typeof item.archived === 'boolean' && !!item.profile && typeof item.profile === 'object' && Object.values(item.profile).every((text) => typeof text === 'string');
}
