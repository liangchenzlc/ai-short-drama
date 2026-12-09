import { errorMessage } from '@host/api/http';
import { mediaLibrary } from '@host/api/media/library';
import { AssetPreview } from '@host/features/media/library/AssetPreview';
import { AssetPickerFilters, AssetPickerView, assetPickerKindLabels } from '@host/features/media/selection/assetPickerView';
import type { Kind } from '@host/types/assistant/references/AgentAssetPicker';
import type { MediaAsset, Page } from '@host/types/generations/api';
import { Button, Modal, Pagination } from 'antd';
import { Eye } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import './assetPicker.css';

type AssetQuery = { kind: Kind; keyword: string; page: number };
type AssetResult = { query: AssetQuery; retry: number; page?: Page<MediaAsset>; error?: string };

const pageSize = 20;
const kindOptions = (['image', 'video', 'audio'] as const).map((value) => ({ value, label: assetPickerKindLabels[value] }));
const title = '资产库';

export function AgentAssetPicker({ disabled, actionError, onSelect, onClose, layout }: {
  disabled: boolean;
  actionError?: string;
  layout?: 'standard';
  onSelect: (mediaId: string) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState<AssetQuery>({ kind: 'image', keyword: '', page: 1 });
  const [result, setResult] = useState<AssetResult>();
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState<MediaAsset>();
  const [preview, setPreview] = useState<string>();
  const search = useRef<HTMLInputElement>(null);
  const current = result?.query === query && result.retry === retry ? result : undefined;
  const assets = current?.page?.items ?? [];
  const total = current?.page?.total ?? 0;

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => void mediaLibrary.list({
      media_type: query.kind, name: query.keyword.trim() || undefined, offset: (query.page - 1) * pageSize, limit: pageSize,
    }, controller.signal).then(
      (page) => { if (!controller.signal.aborted) setResult({ query, retry, page }); },
      (cause) => { if (!controller.signal.aborted) setResult({ query, retry, error: errorMessage(cause) }); },
    ), query.keyword ? 180 : 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, retry]);

  return (
    <>
      <Modal open centered width={920} footer={null} title={<span className="sr-only">{title}</span>}
        className={`asset-library-picker-modal assistantAssetLibrary${layout === 'standard' ? ' hostAssetLibrary' : ''}`}
        closable={!disabled} keyboard={!disabled && !preview} onCancel={disabled ? undefined : onClose}
        afterOpenChange={(open) => { if (open) search.current?.focus(); }}>
        <AssetPickerView heading={<span>{title}</span>} searchRef={search} keyword={query.keyword}
          onSearch={(keyword) => setQuery({ ...query, keyword, page: 1 })}
          filters={<AssetPickerFilters label="媒体类型" active={query.kind} options={kindOptions}
            onChange={(kind) => setQuery({ ...query, kind: kind as Kind, page: 1 })} />}
          tiles={assets.map((asset) => ({
            id: asset.asset_id, title: asset.name, kindLabel: assetPickerKindLabels[asset.media_type === 'document' ? 'text' : asset.media_type],
            cover: asset.url && asset.media_type === 'image' ? <img src={asset.url} alt="" loading="lazy" />
              : asset.url && asset.media_type === 'video' ? <video src={asset.url} poster={asset.poster ?? undefined} muted playsInline preload="none" /> : undefined,
            hoverVideo: asset.media_type === 'video',
            action: <Button size="small" className="assistantAssetPreview" aria-label={`预览${asset.name}`} title="预览"
              disabled={disabled} icon={<Eye size={14} />} onClick={() => setPreview(asset.asset_id)} />,
          }))}
          selected={new Set(selected ? [selected.asset_id] : [])}
          onToggle={(id) => { if (!disabled) setSelected(selected?.asset_id === id ? undefined : assets.find((asset) => asset.asset_id === id)); }}
          loading={!current} error={current?.error} onRetry={() => setRetry((value) => value + 1)}
          emptyTitle={query.keyword ? '没有匹配的素材' : '这个分类还没有素材'}
          pagination={total > pageSize && <Pagination size="small" current={query.page} total={total} pageSize={pageSize}
            showSizeChanger={false} onChange={(page) => setQuery({ ...query, page })} />}
          working={disabled} actionError={actionError} confirmLabel="引用素材" onCancel={onClose}
          onConfirm={() => { if (selected) onSelect(selected.media_id); }} />
      </Modal>
      {preview && <AssetPreview id={preview} onClose={() => setPreview(undefined)} />}
    </>
  );
}
