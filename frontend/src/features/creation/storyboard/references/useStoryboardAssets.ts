import { useWorkbenchRefresh } from '@host/features/creation/workspace/sync/workbenchSync';
import { projectAssetsApi } from '@host/api/creation/assets/management';
import { errorMessage } from '@host/api/http';
import type { LibraryAssetRead } from '@host/types/creation/assets/management';
import { useCallback, useEffect, useRef, useState } from 'react';
async function loadAllAssets(projectId: string, workspaceId: string, signal: AbortSignal) {
  const scope = { kind: 'project' as const, projectId, workspaceId };
  const items: LibraryAssetRead[] = [];
  let offset = 0;
  let total = 1;
  while (offset < total) {
    const page = await projectAssetsApi.list(scope, { offset, limit: 100 }, signal);
    items.push(...page.items);
    total = page.total;
    offset += page.items.length;
    if (!page.items.length) break;
  }
  return items;
}

export function useStoryboardAssets(projectId: string, workspaceId: string, refreshToken: number, enabled: boolean) {
  const [assets, setAssets] = useState<LibraryAssetRead[]>([]);
  const [assetsLoading, setAssetsLoading] = useState(true);
  const [assetsError, setAssetsError] = useState('');
  const [assetsRevision, setAssetsRevision] = useState(0);
  const request = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    setAssetsLoading(true); setAssetsError('');
    try { const library = await loadAllAssets(projectId, workspaceId, controller.signal); if (!controller.signal.aborted) setAssets(library); }
    catch (cause) { if (!controller.signal.aborted) setAssetsError(errorMessage(cause)); }
    finally { if (!controller.signal.aborted) setAssetsLoading(false); }
  }, [projectId, workspaceId]);
  useEffect(() => {
    if (!enabled) return;
    void refresh();
    return () => request.current?.abort();
  }, [enabled, refresh, assetsRevision, refreshToken]);
  useWorkbenchRefresh('storyboard:assets', change => enabled && (change.collections.some(item => item.kind === 'assets') || change.resources.some(item => item.kind === 'asset' || item.kind === 'subject')), refresh);
  return {
    assets,
    setAssets,
    assetsLoading,
    setAssetsLoading,
    assetsError,
    setAssetsError,
    setAssetsRevision,
  };
}
