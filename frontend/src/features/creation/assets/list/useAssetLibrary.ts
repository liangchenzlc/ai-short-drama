import { projectAssetsApi } from '@host/api/creation/assets/management';
import { errorMessage } from '@host/api/http';
import type { AssetKind, AssetScope, LibraryAssetRead } from '@host/types/creation/assets/management';
import { useCallback, useEffect, useRef, useState } from 'react';
export function useAssetLibrary(scope: AssetScope, kind: AssetKind | 'all', query: string, offset = 0) {
  const [items, setItems] = useState<LibraryAssetRead[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    setLoading(true); setError('');
    try {
      const page = await projectAssetsApi.list(scope, { kind: kind === 'all' ? undefined : kind, q: query.trim() || undefined, offset, limit: 20 }, controller.signal);
      if (!controller.signal.aborted) { setItems(page.items); setTotal(page.total); }
    } catch (cause) { if (!controller.signal.aborted) setError(errorMessage(cause)); }
    finally { if (!controller.signal.aborted) setLoading(false); }
  }, [scope.kind, scope.projectId, scope.workspaceId, kind, query, offset]);
  useEffect(() => { void refresh(); return () => request.current?.abort(); }, [refresh]);
  return { items, total, loading, error, refresh };
}
