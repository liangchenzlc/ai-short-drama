import { useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { mediaLibrary } from '@host/api/media/library';
import { CommandPalette } from '@host/shared/ui/commandPalette';
import type { PaletteCommand } from '@host/shared/ui/commandSearch';

export function HostCommands() {
  const navigate = useNavigate();
  const load = useCallback(async (signal: AbortSignal, append: (items: PaletteCommand[]) => void) => {
    let offset = 0;
    do {
      const page = await mediaLibrary.list({offset, limit: 100}, signal);
      append(page.items.map(asset => ({group: '资产', id: asset.asset_id, label: asset.name, run: () => navigate('/media-library/all?asset=' + encodeURIComponent(asset.asset_id))})));
      offset += page.items.length;
      if (!page.items.length || offset >= page.total) return;
    } while (!signal.aborted);
  }, [navigate]);
  return <CommandPalette navigate={navigate} loadAssets={load} />;
}
