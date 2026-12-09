import { errorMessage } from '@host/api/http';
import { projectsApi } from '@host/api/projects/management';
import { attachmentAccept, attachmentFileIssue } from '@host/features/assistant/attachments/agent-input-context';
import type { PromptMediaReference, PromptUploadKind } from '@host/types/projects/management';
import { useEffect, useRef, useState } from 'react';

export type HomeMaterial = { id: string; name: string; kind: PromptUploadKind; url?: string | null };
export type HomeReference = PromptMediaReference & { kind: PromptUploadKind };
export type HomeFile = {
  key: string;
  attempt: symbol;
  name: string;
  kind?: PromptUploadKind;
  preview?: string;
  source: boolean;
  status: 'pending' | 'ready' | 'failed';
  id?: string;
  error?: string;
  characters?: number;
};

export const homeMaterialLimit = 12;
export const homeMaterialLimitMessage = `素材和引用合计最多 ${homeMaterialLimit} 项`;
const fileAccept = { ...attachmentAccept, text: `${attachmentAccept.text},.markdown` };
export const homeSourceAccept = fileAccept.text;
export const homeMaterialAccept = Object.values(fileAccept).join(',');

export function useHomeUploads() {
  const [files, setFiles] = useState<HomeFile[]>([]);
  const queue = useRef<{ file: File; entry: HomeFile }[]>([]);
  const active = useRef(0);
  const previews = useRef(new Map<string, string>());
  useEffect(() => () => { queue.current = []; previews.current.forEach((url) => URL.revokeObjectURL(url)); }, []);

  function add(incoming: File[], source: boolean, used: number, nameFor: (key: string, name: string) => string) {
    const known = new Set(files.map((file) => file.key));
    const pending: { file: File; entry: HomeFile }[] = [];
    let full = false;
    for (const file of incoming) {
      const key = JSON.stringify([file.name, file.lastModified, file.size]);
      if (known.has(key)) {
        if (source) setFiles((current) => current.map((item) => item.key === key && item.kind === 'text' ? { ...item, source } : item));
        continue;
      }
      if (used + pending.length >= homeMaterialLimit) { full = true; break; }
      known.add(key);
      const kind = (Object.keys(fileAccept) as PromptUploadKind[]).find((entry) => fileAccept[entry].split(',').some((extension) => file.name.toLowerCase().endsWith(extension)));
      const error = !kind || (source && kind !== 'text') ? '只支持所示文件格式' : attachmentFileIssue(file, kind);
      const preview = !error && kind === 'image' ? URL.createObjectURL(file) : undefined;
      if (preview) previews.current.set(key, preview);
      pending.push({ file, entry: { key, attempt: Symbol(), name: nameFor(`local:${key}`, file.name), kind, source, preview,
        status: error ? 'failed' : 'pending', error } });
    }
    setFiles((current) => [...current, ...pending.map(({ entry }) => entry)]);
    queue.current.push(...pending.filter(({ entry }) => !entry.error));
    pump();
    return full;
  }

  function pump() {
    while (active.current < 3 && queue.current.length) {
      const { file, entry } = queue.current.shift()!;
      active.current++;
      void projectsApi.preparePromptUpload(file).then(
        ({ upload_id, kind, text_characters }) => settle(entry, { status: 'ready', id: upload_id, kind, characters: text_characters }),
        (error) => settle(entry, { status: 'failed', error: errorMessage(error) }),
      ).finally(() => { active.current--; pump(); });
    }
  }
  function settle(entry: HomeFile, patch: Partial<HomeFile>) {
    setFiles((current) => current.map((file) => file.attempt === entry.attempt && file.status === 'pending' ? { ...file, ...patch } : file));
  }
  function remove(key: string) {
    queue.current = queue.current.filter(({ entry }) => entry.key !== key);
    const preview = previews.current.get(key);
    if (preview) URL.revokeObjectURL(preview);
    previews.current.delete(key);
    setFiles((current) => current.filter((file) => file.key !== key));
  }
  return { files, add, remove };
}
