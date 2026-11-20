import { readSkillDraft, rawSkillDraft, skillDraftIssue, validDraft, validItem } from '@host/features/skills/imports/skill-draft';
import type { SkillImportSession, Store } from '@host/types/skills/imports/skill-draft';

const record = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value);
const strings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((item) => typeof item === 'string');
const bytes = (value: string) => new TextEncoder().encode(value).length;
const storedSession = (value: unknown): unknown =>
  record(value) && value.ignored_paths === undefined ? { ...value, ignored_paths: [] } : value;

function validSession(value: unknown): value is SkillImportSession {
  if (!record(value) || value.schema_version !== 1 || typeof value.key !== 'string' ||
      typeof value.filename !== 'string' || typeof value.active_root !== 'string' ||
      !strings(value.ignored_paths) || value.ignored_paths.length > 512 ||
      !Array.isArray(value.units) || !value.units.length || value.units.length > 32) return false;
  let files = 0;
  let size = 0;
  const roots = new Set<string>();
  for (const unit of value.units) {
    if (!record(unit) || typeof unit.relative_root !== 'string' || roots.has(unit.relative_root) ||
        typeof unit.selected !== 'boolean' || typeof unit.error !== 'string' || !strings(unit.issues) ||
        !record(unit.mode_issues) || !Object.values(unit.mode_issues).every(strings) ||
        (unit.receipt !== null && (!record(unit.receipt) ||
          typeof unit.receipt.instructions !== 'string' || !validItem(unit.receipt))) ||
        (unit.draft !== null && (!validDraft(unit.draft) || !!skillDraftIssue(unit.draft.values)))) return false;
    roots.add(unit.relative_root);
    if (unit.draft) {
      files += 1 + unit.draft.values.resources.length;
      size += Math.max(bytes(unit.draft.values.instructions), bytes(unit.draft.values.source_markdown ?? ''));
      for (const resource of unit.draft.values.resources) {
        if (resource.content !== null) size += resource.kind === 'image' ? atob(resource.content).length : bytes(resource.content);
      }
    }
  }
  return roots.has(value.active_root) && files <= 512 && size <= 8 * 1048576;
}

async function importStore<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const database = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('agent-skill-imports', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('imports');
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('请关闭其他 Skill 导入页面后重试'));
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = database.transaction('imports', mode);
      const request = operation(transaction.objectStore('imports'));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    database.close();
  }
}

export async function readSkillImportSession(account: string, storage: Store): Promise<{ draft: SkillImportSession | null; error: string }> {
  try {
    const value = storedSession(await importStore('readonly', (store) => store.get(account)));
    if (value === null) return { draft: null, error: '' };
    if (value !== undefined) {
      if (!validSession(value)) throw new Error('invalid import record');
      return { draft: value, error: '' };
    }
    const legacy = readSkillDraft(account, storage);
    if (legacy.error || !legacy.draft) return legacy as { draft: null; error: string };
    const draft: SkillImportSession = {
      schema_version: 1,
      key: crypto.randomUUID(),
      filename: legacy.draft.base?.filename ?? 'SKILL.md',
      ignored_paths: [],
      active_root: '.',
      units: [{ relative_root: '.', selected: true, draft: legacy.draft, issues: [], mode_issues: {}, receipt: null, error: '' }],
    };
    if (!(await saveSkillImportSession(account, draft))) throw new Error('import migration failed');
    return { draft, error: '' };
  } catch {
    return { draft: null, error: 'Skill 导入记录无法读取，原记录已保留。请下载或明确清除后再导入。' };
  }
}

export async function saveSkillImportSession(account: string, draft: SkillImportSession, settled = false): Promise<boolean> {
  try {
    if (!validSession(draft)) return false;
    const prior = storedSession(await importStore('readonly', (store) => store.get(account)));
    if (prior !== undefined && prior !== null && !validSession(prior)) return false;
    if (!settled && prior && (prior as SkillImportSession).units.some((unit) => unit.draft?.pending &&
        JSON.stringify(unit.draft.pending) !== JSON.stringify(draft.units.find((item) => item.draft?.key === unit.draft!.key)?.draft?.pending))) return false;
    await importStore('readwrite', (store) => store.put(draft, account));
    return true;
  } catch {
    return false;
  }
}

export async function clearSkillImportSession(account: string): Promise<boolean> {
  try {
    await importStore('readwrite', (store) => store.put(null, account));
    return true;
  } catch {
    return false;
  }
}

export async function rawSkillImportSession(account: string, storage: Store): Promise<string> {
  const value: unknown = await importStore('readonly', (store) => store.get(account));
  return value === undefined ? rawSkillDraft(account, storage) : JSON.stringify(value, null, 2);
}
