import { BusyButton } from '@host/shared/ui/busyButton';
import { Button, Spin } from 'antd';
import { Check, FileText, FolderOpen, Image, LoaderCircle, Music2, Search, Upload, Video } from 'lucide-react';
import { useEffect, useRef, type ReactNode, type RefObject } from 'react';
import './assetPickerView.css';

export type AssetPickerMediaKind = 'image' | 'video' | 'audio' | 'text';
export type PickerTile = {
  id: string;
  title: string;
  kindLabel: string;
  disabledReason?: string;
  cover?: ReactNode;
  copy?: ReactNode;
  action?: ReactNode;
  hoverVideo?: boolean;
};

type PickerProps = {
  heading: ReactNode;
  keyword: string;
  onSearch: (keyword: string) => void;
  searchRef?: RefObject<HTMLInputElement | null>;
  filters: ReactNode;
  tiles: PickerTile[];
  selected: ReadonlySet<string>;
  onToggle: (id: string) => void;
  pagination?: ReactNode;
  count?: string;
  loading?: boolean;
  error?: string;
  onRetry?: () => void;
  emptyTitle?: string;
  emptyDescription?: string;
  upload?: { accept: string; multiple: boolean; onUpload: (files: FileList) => void; description?: string };
  uploading?: number;
  working?: boolean;
  footerNote?: string;
  actionError?: string;
  extraAction?: ReactNode;
  confirmLabel?: string;
  confirmationDisabled?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
};

export const assetPickerKindLabels: Record<AssetPickerMediaKind, string> = {
  image: '图片', video: '视频', audio: '音频', text: '文本',
};

export function AssetPickerView({ heading, keyword, onSearch, searchRef, filters, tiles, selected, onToggle,
  pagination, count, loading, error, onRetry, emptyTitle = '没有素材', emptyDescription,
  upload, uploading = 0, working, footerNote, actionError, extraAction, confirmLabel = '使用已选素材',
  confirmationDisabled, onCancel, onConfirm }: PickerProps) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <div className="asset-picker-shell">
      <header className="asset-picker-toolbar">
        <div className="asset-picker-heading"><div className="asset-picker-heading-copy">{heading}</div></div>
        <label className="asset-picker-search">
          <Search aria-hidden />
          <input ref={searchRef} autoFocus={!!searchRef} value={keyword} onChange={(event) => onSearch(event.target.value)} placeholder="搜索素材" aria-label="搜索素材" />
        </label>
        {count && <span className="asset-picker-count">{count}</span>}
      </header>
      <div className="asset-picker-body">
        <nav className="asset-picker-categories" aria-label="素材分类">{filters}</nav>
        <div className="asset-picker-grid-wrap">
          <div className="asset-picker-grid" aria-busy={loading}>
            {error ? (
              <div className="asset-picker-empty" role="alert"><strong>素材读取失败</strong><span>{error}</span>
                <Button onClick={onRetry}>重试</Button></div>
            ) : loading ? (
              <div className="asset-picker-empty" role="status"><Spin size="small" /><strong>正在读取素材</strong></div>
            ) : tiles.length ? (
              tiles.map((tile) => <AssetTile key={tile.id} tile={tile} selected={selected.has(tile.id)} onClick={() => onToggle(tile.id)} />)
            ) : (
              <div className="asset-picker-empty"><FolderOpen /><strong>{emptyTitle}</strong>
                {emptyDescription && <span>{emptyDescription}</span>}</div>
            )}
          </div>
          {pagination}
        </div>
      </div>
      <footer className={`asset-picker-footer${upload ? '' : ' is-compact'}`}>
        {upload ? (
          <>
            <input ref={input} type="file" hidden accept={upload.accept} multiple={upload.multiple} onChange={(event) => {
              if (event.target.files?.length) upload.onUpload(event.target.files);
              event.target.value = '';
            }} />
            <button type="button" className="asset-picker-upload" disabled={working} aria-busy={uploading > 0}
              onClick={() => input.current?.click()}>
              {uploading ? <LoaderCircle className="animate-spin" /> : <Upload />}
              <span><strong>{uploading ? `正在上传 ${uploading} 个素材` : '上传新素材'}</strong>
                {upload.description && <small>{uploading ? '保存完成后会自动选中' : upload.description}</small>}</span>
            </button>
          </>
        ) : <span className="asset-picker-footer-note">{footerNote}</span>}
        {actionError && <span className="asset-picker-footer-error" role="alert">{actionError}</span>}
        <div className="asset-picker-actions">
          {extraAction}
          <Button type="text" onClick={onCancel} disabled={working}>取消</Button>
          <BusyButton type="primary" icon={<Check />} disabled={confirmationDisabled || working || !selected.size}
            loading={working && !uploading} onClick={onConfirm}>{confirmLabel}</BusyButton>
        </div>
      </footer>
    </div>
  );
}

export function AssetPickerFilters({ label, options, active, onChange }: {
  label: string;
  options: { value: string; label: string; count?: number }[];
  active: string;
  onChange: (value: string) => void;
}) {
  return <>
    <span className="asset-picker-nav-label">{label}</span>
    {options.map(({ value, label: name, count }) => (
      <button key={value} type="button" className={`assets-filter-item${active === value ? ' is-active' : ''}`}
        aria-pressed={active === value} onClick={() => onChange(value)}>
        <span className="assets-filter-item-label">{name}</span>
        {count !== undefined && <span className="assets-filter-count">{count}</span>}
      </button>
    ))}
  </>;
}

export function togglePickerSelection(selected: ReadonlySet<string>, id: string, multiple = true) {
  if (!multiple) return new Set(selected.has(id) ? [] : [id]);
  const next = new Set(selected);
  if (!next.delete(id)) next.add(id);
  return next;
}

function AssetTile({ tile, selected, onClick }: { tile: PickerTile; selected: boolean; onClick: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const video = tile.hoverVideo ? button.current?.querySelector('video') : undefined;
    return () => video?.pause();
  }, [tile.hoverVideo]);
  function preview(play: boolean) {
    if (!tile.hoverVideo) return;
    const video = button.current?.querySelector('video');
    if (!video) return;
    if (play) void video.play().catch(() => undefined);
    else video.pause();
  }
  return (
    <article className={`product-collection-card library-card library-card-surface asset-library-card group asset-picker-card${selected ? ' is-selected' : ''}${tile.disabledReason ? ' is-disabled' : ''}`}>
      <button ref={button} type="button" className="asset-picker-card-action" aria-pressed={selected} aria-label={tile.title}
        title={tile.disabledReason || tile.title} disabled={Boolean(tile.disabledReason)} onClick={onClick}
        onMouseEnter={() => preview(true)} onMouseLeave={() => preview(button.current?.matches(':focus-visible') ?? false)}
        onFocus={() => { if (button.current?.matches(':focus-visible')) preview(true); }}
        onBlur={() => preview(button.current?.matches(':hover') ?? false)}>
        <div className="assets-cover asset-picker-card-media">
          {tile.cover ?? <AssetPickerFallback label={tile.kindLabel} />}
          <span className="assets-cover-vignette" aria-hidden />
          <span className="assets-cover-badges" aria-hidden><span className="assets-cover-badge is-kind">{tile.kindLabel}</span></span>
          <span className="asset-picker-card-check" aria-hidden><Check /></span>
          {tile.disabledReason && <span className="asset-picker-card-lock">{tile.disabledReason}</span>}
        </div>
        <div className="asset-picker-card-copy" style={tile.action && !tile.hoverVideo ? { paddingRight: 36 } : undefined}>
          <strong>{tile.title || '未命名素材'}</strong>
          {tile.copy}
        </div>
      </button>
      {tile.action}
    </article>
  );
}

export function AssetPickerFallback({ label }: { label: string }) {
  const Icon = label.includes('视频') ? Video : label.includes('音频') ? Music2 : label.includes('文本') ? FileText : Image;
  return <div className="assets-cover-fallback asset-picker-card-fallback" aria-hidden><Icon /></div>;
}
