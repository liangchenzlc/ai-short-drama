export function toggleAsset(ids: string[], selected: Set<string>, id: string, anchor: string | null, range: boolean) {
  const next = new Set(selected);
  const start = anchor === null ? -1 : ids.indexOf(anchor), end = ids.indexOf(id);
  if (range && start >= 0 && end >= 0) {
    for (const item of ids.slice(Math.min(start, end), Math.max(start, end) + 1)) next.add(item);
  } else if (next.has(id)) next.delete(id); else next.add(id);
  return next;
}

export async function runAssetBatch(ids: string[], perform: (id: string) => Promise<void>, progress: (done: number) => void) {
  const failed = new Set<string>(); let index = 0, done = 0;
  async function worker() {
    while (index < ids.length) {
      const id = ids[index++];
      try { await perform(id); } catch { failed.add(id); }
      progress(++done);
    }
  }
  await Promise.all(Array.from({length: Math.min(ids.length, 4)}, worker));
  return { succeeded: ids.length - failed.size, failed };
}
