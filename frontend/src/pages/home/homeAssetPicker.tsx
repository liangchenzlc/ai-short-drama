import { errorMessage } from '@host/api/http';
import { mediaLibrary } from '@host/api/media/library';
import { AssetPickerFilters, AssetPickerView, assetPickerKindLabels, togglePickerSelection } from '@host/features/media/selection/assetPickerView';
import type { AssetFilters, MediaAsset, Page } from '@host/types/generations/api';
import { Button, Modal, Pagination } from 'antd';
import { Play, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { homeMaterialLimitMessage } from './useHomeUploads';

export type HomeMediaKind = 'image' | 'video' | 'audio';
type Scope = NonNullable<AssetFilters['resource_scope']>;
type Kind = 'all' | HomeMediaKind;
const pageSize = 20;
const scopes: { value: Scope; label: string }[] = [
  { value: 'all', label: '全部素材' }, { value: 'personal', label: '个人素材' }, { value: 'project', label: '项目素材' },
];

export function HomeAssetPicker({ kinds, existingIds, remaining, accept, onUpload, onConfirm, onClose }: {
  kinds: readonly HomeMediaKind[];
  existingIds: ReadonlySet<string>;
  remaining: number;
  accept: string;
  onUpload: (files: FileList) => boolean;
  onConfirm: (assets: MediaAsset[]) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState({ scope: 'all' as Scope, kind: (kinds.length === 1 ? kinds[0] : 'all') as Kind, keyword: '', page: 1 });
  const [retry, setRetry] = useState(0);
  const [data, setData] = useState<{ query: typeof query; retry: number; page?: Page<MediaAsset>; error?: string }>();
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [audio, setAudio] = useState<string>();
  const [limitAttempted, setLimitAttempted] = useState(false);
  const itemsById = useRef(new Map<string, MediaAsset>());
  const search = useRef<HTMLInputElement>(null);
  const current = data?.query === query && data.retry === retry ? data : undefined;
  const assets = current?.page?.items ?? [];
  const total = current?.page?.total ?? 0;
  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => void mediaLibrary.list({
      resource_scope: query.scope, media_type: query.kind === 'all' ? undefined : query.kind,
      name: query.keyword.trim() || undefined, offset: (query.page - 1) * pageSize, limit: pageSize,
    }, controller.signal).then(
      (page) => { if (!controller.signal.aborted) setData({ query, retry, page }); },
      (cause) => { if (!controller.signal.aborted) setData({ query, retry, error: errorMessage(cause) }); },
    ), query.keyword ? 180 : 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, retry]);

  function update(patch: Partial<typeof query>) {
    setAudio(undefined);
    setQuery({ ...query, page: 1, ...patch });
  }
  const exceedsRemaining = (ids: ReadonlySet<string>) => [...ids].filter((id) => !existingIds.has(id)).length > remaining;
  const overLimit = exceedsRemaining(selected);

  function toggle(id: string) {
    const next = togglePickerSelection(selected, id);
    if (next.has(id) && exceedsRemaining(next)) {
      setLimitAttempted(true);
      return;
    }
    const asset = assets.find((item) => item.media_id === id);
    if (asset) itemsById.current.set(id, asset);
    setLimitAttempted(false);
    setSelected(next);
  }

  return (
    <Modal open centered width={920} footer={null} className="asset-library-picker-modal hostAssetLibrary homeAssetLibrary"
      title={<span className="sr-only">素材库</span>} onCancel={onClose} focusTriggerAfterClose={false}
      afterOpenChange={(open) => { if (open) search.current?.focus(); }}>
      <AssetPickerView heading={<span>素材库</span>} searchRef={search} keyword={query.keyword} onSearch={(keyword) => update({ keyword })}
        filters={<>
          {kinds.length > 1 && <AssetPickerFilters label="媒体类型" active={query.kind}
            options={[{ value: 'all', label: '全部类型' }, ...kinds.map((value) => ({ value, label: assetPickerKindLabels[value] }))]}
            onChange={(kind) => update({ kind: kind as Kind })} />}
          <AssetPickerFilters label="分类" active={query.scope} options={scopes} onChange={(scope) => update({ scope: scope as Scope })} />
        </>}
        tiles={Array.from(new Map(assets.map((asset) => [asset.media_id, asset])).values()).map((asset) => ({
          id: asset.media_id, title: asset.name, kindLabel: assetPickerKindLabels[asset.media_type === 'document' ? 'text' : asset.media_type],
          cover: asset.url && asset.media_type === 'image' ? <img src={asset.url} alt="" loading="lazy" />
            : asset.url && asset.media_type === 'video' ? <video src={asset.url} poster={asset.poster ?? undefined} muted playsInline preload="none" /> : undefined,
          hoverVideo: asset.media_type === 'video',
          copy: <span>{asset.project_id ? '项目素材' : '个人素材'}</span>,
          action: asset.media_type === 'audio' && asset.url && (
            <div className="homeAssetAudio">
              <Button size="small" type="text" aria-label={`${audio === asset.media_id ? '停止试听' : '试听'} ${asset.name}`}
                icon={audio === asset.media_id ? <X size={14} /> : <Play size={14} />}
                onClick={() => setAudio(audio === asset.media_id ? undefined : asset.media_id)} />
              {audio === asset.media_id && <audio ref={playAudioPreview} src={asset.url} controls aria-label={`${asset.name}试听`} />}
            </div>
          ),
        }))}
        count={selected.size ? `已选 ${selected.size}` : undefined}
        selected={selected} onToggle={toggle} loading={!current} error={current?.error} onRetry={() => setRetry((value) => value + 1)}
        pagination={total > pageSize && <Pagination size="small" current={query.page} total={total} pageSize={pageSize}
          showSizeChanger={false} onChange={(page) => update({ page })} />}
        emptyTitle={query.keyword ? '没有匹配的素材' : '这个分类还没有素材'}
        upload={{ accept, multiple: true, onUpload: (files) => setLimitAttempted(onUpload(files)) }} actionError={overLimit || limitAttempted ? homeMaterialLimitMessage : undefined}
        confirmationDisabled={overLimit}
        onCancel={onClose} onConfirm={() => {
          if (!overLimit) onConfirm([...selected].map((id) => itemsById.current.get(id)!));
        }}
      />
    </Modal>
  );
}

function playAudioPreview(audio: HTMLAudioElement | null) {
  if (!audio) return;
  void audio.play().catch(() => undefined);
  return () => audio.pause();
}
