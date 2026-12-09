import type { MediaAsset } from '@host/types/generations/api';

export function mediaInfo(asset: MediaAsset) {
  if (asset.media_type === 'document') return asset.name.match(/\.([a-z0-9]+)$/i)?.[1].toUpperCase() || '文档';
  if (asset.media_type === 'image') return asset.width && asset.height ? `${asset.width} × ${asset.height}` : '—';
  if (asset.duration_ms == null) return '—';
  const seconds = Math.floor(asset.duration_ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}
