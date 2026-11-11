import { accountStorage, workflowStorage } from '@host/features/identity/storage/account-storage';
import type {
  ActDraft,
  BriefRecord,
  ProjectBrief,
  WritingDraft,
} from '@host/types/creation/writing/brief/ProjectBrief';

/**
 * UI 阶段的临时存储：立项单与创作内容先落本机，接口就绪后换成 ResourceEditingSession。
 * 只在这一处读写，替换时不影响页面。
 */
function store(accountId?: string) {
  return accountId ? accountStorage(accountId) : workflowStorage();
}

function read<T>(key: string, accountId?: string): T | null {
  try {
    const raw = store(accountId).getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown, accountId?: string): void {
  try {
    store(accountId).setItem(key, JSON.stringify(value));
  } catch {
    /* 存储不可用时保持当前会话状态。 */
  }
}

export function readBrief(projectId: string, accountId?: string): BriefRecord | null {
  const record = read<BriefRecord>(`brief:${projectId}`, accountId);
  return record?.brief?.origin ? record : null;
}

export function writeBrief(projectId: string, brief: ProjectBrief, accountId?: string): BriefRecord {
  const record: BriefRecord = { brief, appliedAt: new Date().toISOString() };
  write(`brief:${projectId}`, record, accountId);
  return record;
}

/** 三幕按 25 / 50 / 25 起手，只存每幕的结束集，幕的起点由上一幕推出。 */
export function emptyActs(episodes: number): ActDraft[] {
  const total = Math.max(1, episodes);
  const first = Math.min(total, Math.max(1, Math.round(total * 0.25)));
  const second = Math.min(total, Math.max(first, Math.round(total * 0.75)));
  return [
    { to: first, turn: '' },
    { to: second, turn: '' },
    { to: total, turn: '' },
  ];
}

export function emptyDraft(episodes: number): WritingDraft {
  return {
    logline: '',
    synopsis: '',
    world: '',
    leads: '',
    ending: '',
    acts: emptyActs(episodes),
    episodes: Array.from({ length: Math.max(1, episodes) }, () => ({
      title: '',
      summary: '',
      hook: '',
      beats: [],
    })),
    updatedAt: new Date().toISOString(),
  };
}

export function readDraft(projectId: string, episodes: number, accountId?: string): WritingDraft {
  const draft = read<WritingDraft>(`writing-draft:v3:${projectId}`, accountId);
  if (!draft) return emptyDraft(episodes);
  return { ...emptyDraft(episodes), ...draft, updatedAt: new Date().toISOString() };
}

export function writeDraft(projectId: string, draft: WritingDraft, accountId?: string): void {
  write(`writing-draft:v3:${projectId}`, { ...draft, updatedAt: new Date().toISOString() }, accountId);
}

/** 重新生成前留一份本机快照，便于回退。 */
export function snapshotDraft(projectId: string, draft: WritingDraft, accountId?: string): void {
  write(`brief-before-reapply:v3:${projectId}`, draft, accountId);
}

export function newId(): string {
  return Math.random().toString(36).slice(2, 10);
}
