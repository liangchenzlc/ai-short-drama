import { mediaInfo } from '@host/features/media/library/mediaInfo';
import { AssetBatchControls } from '@host/features/media/library/assetBatchControls';
import { toggleAsset, runAssetBatch } from '@host/features/media/library/assetBatch';
import { BusyButton } from '@host/shared/ui/busyButton';
import { mediaLibrary } from '@host/api/media/library';
import { useRemotePage } from '@host/features/generations/tasks/useRemotePage';
import { isServerId } from '@host/features/shared/async/request-receipt';
import { projectFilesPath } from '@host/shared/navigation/paths';
import { Icon } from '@host/shared/ui/Icon';
import { AccessiblePageTitle } from '@host/shared/ui/Workspace';
import type { AssetFilters, MediaAsset } from '@host/types/generations/api';
import { App, Button, Empty, Input, Pagination, Segmented, Tabs, Tooltip } from 'antd';
import { FileText, Image as ImageIcon, Music2, Video } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import './index.css';
const AssetPreview = lazy(() =>
  import('../../features/media/library/AssetPreview').then((module) => ({
    default: module.AssetPreview,
  })),
);
const pageSize = 36;
const mediaKinds = [
  { value: 'all', label: '全部' },
  { value: 'image', label: '图片' },
  { value: 'video', label: '视频' },
  { value: 'audio', label: '音频' },
];
const mediaIcons = { image: ImageIcon, video: Video, audio: Music2, document: FileText };
const kindLabel = { image: '图片', video: '视频', audio: '音频', document: '文档' };

function MediaCard({ asset, selected, selecting, busy, onToggle, onSelect }: { asset: MediaAsset; selected: boolean; selecting: boolean; busy: boolean; onToggle: (id: string, range: boolean) => void; onSelect: (id: string) => void }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const image = asset.media_type === 'image' ? asset.url : asset.media_type === 'video' ? asset.poster : null;
  const Glyph = mediaIcons[asset.media_type];
  const scope = asset.project_id ? '项目素材' : asset.scope_user_id ? '个人素材' : null;
  const scopeId = useId();
  return (
    <div className="mediaSelectCard" data-selecting={selecting || undefined} data-selected={selected || undefined}>
    <button
      type="button"
      className="media-gallery-card" data-asset-id={asset.asset_id}
      disabled={busy}
      onClick={e => selecting || e.shiftKey ? onToggle(asset.asset_id, e.shiftKey) : onSelect(asset.asset_id)}
      aria-label={`${selecting ? "选择" : "预览"}${asset.name}`}
      aria-pressed={selecting ? selected : undefined}
      aria-describedby={scope ? scopeId : undefined}
      aria-haspopup={selecting ? undefined : "dialog"}
    >
      <span className="mediaGalleryArt">
        {image && image !== failedUrl ? <img src={image} alt="" loading="lazy" decoding="async" width={asset.width ?? 320} height={asset.height ?? 240} onError={() => setFailedUrl(image)} />
          : <span className="media-gallery-placeholder" aria-hidden><Glyph size={24} /></span>}
        <span className="media-gallery-kind" title={kindLabel[asset.media_type]}><Glyph size={14} aria-hidden /></span>
        {scope && <span id={scopeId} className="mediaGalleryScope">{scope}</span>}
      </span>
      <span className="mediaGalleryInfo"><span className="media-gallery-name" title={asset.name}>{asset.name}</span><small>{mediaInfo(asset)}</small></span>
    </button>
    <input type="checkbox" checked={selected} disabled={busy} onChange={() => {}} onClick={event => onToggle(asset.asset_id, event.shiftKey)} aria-label={`选中${asset.name}`} />
    </div>
  );
}

export function MediaLibraryPage({ kind }: { kind: 'all' | MediaAsset['media_type'] }) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const projectId = params.get('project_id') ?? '';
  const projectFiles = params.get('uploads_only') === '1' && isServerId(projectId);
  const rawMode = params.get('workspace_mode');
  const workspaceMode = rawMode === 'standard' || rawMode === 'infinite_canvas' ? rawMode : 'all';
  const name = (params.get('name') ?? '').trim();
  const [search, setSearch] = useState(name);
  const [composing, setComposing] = useState(false);
  const rawOffset = Number(params.get('offset') ?? 0);
  const offset = Number.isSafeInteger(rawOffset) && rawOffset >= 0 ? rawOffset : 0;
  const query: AssetFilters = {
    offset,
    limit: pageSize,
    ...(projectFiles ? { project_id: projectId, uploads_only: true } : {}),
    ...(kind !== 'all' ? { media_type: kind } : {}),
    ...(workspaceMode !== 'all' ? { workspace_mode: workspaceMode } : {}),
    ...(name ? { name } : {}),
  };
  const { data, error, loading, refresh } = useRemotePage(query, mediaLibrary.list);
  const selected = params.get('asset');
  const edge = useRef<{ id: string; from: number; to: number } | null>(null);
  const [checked, setChecked] = useState(new Set<string>());
  const anchor = useRef<string | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const operation = useRef<AbortController | null>(null);
  const { message } = App.useApp();
  useEffect(() => {
    setChecked(new Set()); anchor.current = null; setProgress(null);
    return () => { operation.current?.abort(); operation.current = null; };
  }, [kind, workspaceMode, projectId, projectFiles, name, offset]);
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (!data || selected || operation.current || Array.from(document.querySelectorAll('[role="dialog"],dialog[open]')).some(el => el.getClientRects().length) || (event.target instanceof Element && event.target.closest('input:not([type=checkbox]),textarea,[contenteditable=true]'))) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') { event.preventDefault(); setChecked(new Set(data.items.map(item => item.asset_id))); }
      if (event.key === 'Escape') { setChecked(new Set()); anchor.current = null; }
    };
    window.addEventListener('keydown', keydown); return () => window.removeEventListener('keydown', keydown);
  }, [data, selected]);
  function toggle(id: string, range: boolean) {
    const previous = anchor.current;
    setChecked(current => toggleAsset(data?.items.map(item => item.asset_id) || [], current, id, previous, range));
    if (!range || !previous) anchor.current = id;
  }
  async function download() {
    if (operation.current) return;
    const controller = new AbortController(); operation.current = controller; setProgress(0);
    const {failed, succeeded} = await runAssetBatch([...checked], async id => {
      const response = await fetch(mediaLibrary.originalUrl(id), { signal: controller.signal });
      if (!response.ok) throw new Error('下载失败');
      const blob = await response.blob(); controller.signal.throwIfAborted();
      const url = URL.createObjectURL(blob), link = document.createElement('a');
      link.href = url; link.download = data?.items.find(item => item.asset_id === id)?.name || id;
      link.click(); window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    }, done => { if (!controller.signal.aborted) setProgress(done); });
    if (controller.signal.aborted) return;
    operation.current = null; setProgress(null); setChecked(failed);
    message[failed.size ? 'warning' : 'success']('已发起 ' + succeeded + ' 个下载' + (failed.size ? '，失败 ' + failed.size + ' 个' : ''));
  }
  const filtered = kind !== 'all' || workspaceMode !== 'all' || !!name;
  const updateFilter = useCallback(
    (key: string, value: string, replace = false) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          if (value) next.set(key, value);
          else next.delete(key);
          next.delete('offset');
          next.delete('asset');
          return next;
        },
        { replace },
      );
    },
    [setParams],
  );
  useEffect(() => setSearch(name), [name]);
  useEffect(() => {
    if (composing || search.trim() === name) return;
    const timer = setTimeout(() => updateFilter('name', search.trim(), true), search ? 300 : 0);
    return () => clearTimeout(timer);
  }, [search, name, composing, updateFilter]);
  function selectAsset(id?: string, replace = false) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set('asset', id);
      else next.delete('asset');
      return next;
    }, { replace });
  }
  const index = data?.items.findIndex(asset => asset.asset_id === selected) ?? -1;
  function step(delta: -1 | 1) {
    if (!selected || !data || index < 0) return;
    const neighbor = data.items[index + delta];
    if (neighbor) return () => selectAsset(neighbor.asset_id, true);
    const to = offset + delta * pageSize;
    if (to < 0 || to >= data.total) return;
    return () => {
      edge.current = { id: selected, from: offset, to };
      const page = new URLSearchParams(params); page.set('offset', String(to));
      setParams(page, { replace: true });
    };
  }
  useEffect(() => {
    const jump = edge.current;
    if (!jump) return;
    if (selected !== jump.id || offset !== jump.to) { edge.current = null; return; }
    if (!data && !error) return;
    edge.current = null;
    const item = jump.from < offset ? data?.items[0] : data?.items.at(-1);
    if (!item) message.warning(error || '相邻页已无资产');
    setParams(current => {
      const page = new URLSearchParams(current);
      if (item) page.set('asset', item.asset_id);
      else page.set('offset', String(jump.from));
      return page;
    }, { replace: true });
  }, [data, error, offset, selected, setParams, message]);
  function changeKind(value: string) {
    const next = new URLSearchParams(params);
    next.delete('offset');
    next.delete('asset');
    navigate({ pathname: `/media-library/${value}`, search: next.toString() });
  }
  return (
    <section className="studio-page generation-page media-gallery-page" aria-labelledby="media-library-title">
      {projectFiles ? <h1 id="media-library-title">项目文件</h1> : <AccessiblePageTitle id="media-library-title" title="资产库" />}
      {!projectFiles && <div className="media-gallery-sources">
        <Tabs
          activeKey={workspaceMode}
          aria-label="按项目类型筛选"
          onChange={(value) => updateFilter('workspace_mode', value === 'all' ? '' : value)}
          items={[
            { key: 'all', label: '生成历史' },
            { key: 'standard', label: '短剧' },
            { key: 'infinite_canvas', label: '画布' },
          ]}
        />
      </div>}
      <div className="media-gallery-toolbar">
        <Segmented className="studioSegmented" aria-label="按媒体类型筛选" value={kind} options={mediaKinds} onChange={changeKind} />
        <Input
          type="search"
          className="media-gallery-search"
          aria-label="搜索资产名称"
          placeholder="搜索资产名称"
          allowClear
          maxLength={255}
          prefix={<Icon name="search" size={14} />}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onCompositionStart={() => setComposing(true)}
          onCompositionEnd={() => setComposing(false)}
        />
        <div className="mediaGalleryStatus">
          {error && <div className="mediaGalleryIssue" role="alert">
            <Tooltip title={error} trigger={['hover', 'focus']}><span className="noticeText" tabIndex={0}>{error}</span></Tooltip>
            <BusyButton size="small" onClick={refresh} loading={loading}>重新加载</BusyButton>
          </div>}
          <span className="media-gallery-count" role="status">
            {data ? `共 ${data.total} 个资产` : loading ? '正在加载资产…' : '已保存资产'}
          </span>
        </div>
      </div>
      {(loading || error) && !data ? (
        <MediaSkeleton hidden={!!error} />
      ) : data?.items.length ? (
        <div className="media-gallery-grid" aria-busy={loading}>
          {data.items.map((asset) => (
            <MediaCard key={asset.asset_id} asset={asset} selecting={checked.size > 0} selected={checked.has(asset.asset_id)} busy={progress !== null} onToggle={toggle} onSelect={selectAsset} />
          ))}
        </div>
      ) : (
        <div className="generation-empty">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              filtered
                ? '没有符合条件的资产'
                : projectFiles ? '还没有项目文件' : '还没有资产'
            }
          />
          {!filtered && !error && <Button onClick={() => navigate('/')}>去画布创作</Button>}
          {filtered && !error && <Button onClick={() => navigate(projectFiles ? projectFilesPath(projectId) : '/media-library/all')}>清除筛选</Button>}
        </div>
      )}
      <Pagination
        className="generation-pagination"
        current={Math.floor(offset / pageSize) + 1}
        pageSize={pageSize}
        total={data?.total ?? 0}
        showSizeChanger={false}
        hideOnSinglePage
        onChange={(page) => {
          const next = new URLSearchParams(params);
          next.set('offset', String((page - 1) * pageSize));
          next.delete('asset');
          setParams(next);
        }}
      />
      <AssetBatchControls count={checked.size} progress={progress} onDownload={download} onClear={() => { setChecked(new Set()); anchor.current = null; }} />
      {selected && (
        <Suspense
          fallback={
            <p role="status" className="generation-hint">
              正在加载资产预览…
            </p>
          }
        >
          <AssetPreview id={selected} previous={step(-1)} next={step(1)} projectId={projectFiles ? projectId : undefined} onClose={() => selectAsset()} />
        </Suspense>
      )}
    </section>
  );
}

function MediaSkeleton({ hidden }: { hidden: boolean }) {
  const grid = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState(6);
  useLayoutEffect(() => {
    const el = grid.current!;
    function measure() {
      const card = el.firstElementChild!;
      const columns = getComputedStyle(el).gridTemplateColumns.split(' ').length;
      const rows = Math.ceil((window.innerHeight - el.getBoundingClientRect().top) / (card.getBoundingClientRect().height + parseFloat(getComputedStyle(el).rowGap)));
      setCount(Math.min(pageSize, columns * Math.max(1, rows)));
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el); window.addEventListener('resize', measure);
    return () => { observer.disconnect(); window.removeEventListener('resize', measure); };
  }, []);
  return <div ref={grid} className="media-gallery-grid media-gallery-loading" style={{ visibility: hidden ? 'hidden' : undefined }} role="status" aria-label="正在加载资产">
    {Array.from({ length: count }, (_, i) => <div key={i} className="media-gallery-card" aria-hidden="true"><span className="mediaGalleryArt" /><span className="mediaGalleryInfo"><i /><i /></span></div>)}
  </div>;
}
