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
import { App, Button, Empty, Input, Pagination, Skeleton, Tabs, Tooltip } from 'antd';
import { FileText, Music2 } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useId, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import './index.css';
const AssetPreview = lazy(() =>
  import('../../features/media/library/AssetPreview').then((module) => ({
    default: module.AssetPreview,
  })),
);
const pageSize = 24;
const mediaKinds = [
  { key: 'all', label: '全部' },
  { key: 'image', label: '图片' },
  { key: 'video', label: '视频' },
  { key: 'audio', label: '音频' },
];
const kindLabel = { image: '图片', video: '视频', audio: '音频', document: '文档' };

function MediaCard({ asset, selected, selecting, busy, onToggle, onSelect }: { asset: MediaAsset; selected: boolean; selecting: boolean; busy: boolean; onToggle: (id: string, range: boolean) => void; onSelect: (id: string) => void }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const available = asset.url && asset.url !== failedUrl;
  const scope = asset.project_id ? '项目素材' : asset.scope_user_id ? '个人素材' : null;
  const scopeId = useId();
  return (
    <div className="mediaSelectCard" data-selecting={selecting || undefined} data-selected={selected || undefined}>
    <button
      type="button"
      className="media-gallery-card"
      disabled={busy}
      onClick={e => selecting || e.shiftKey ? onToggle(asset.asset_id, e.shiftKey) : onSelect(asset.asset_id)}
      aria-label={`${selecting ? "选择" : "预览"}${asset.name}`}
      aria-pressed={selecting ? selected : undefined}
      aria-describedby={scope ? scopeId : undefined}
      aria-haspopup={selecting ? undefined : "dialog"}
    >
      {asset.media_type === 'audio' || asset.media_type === 'document' ? (
        <span className="media-gallery-placeholder" aria-hidden="true">
          {asset.media_type === 'document' ? <FileText size={24} /> : <Music2 size={24} />}
        </span>
      ) : available ? (
        asset.media_type === 'video' ? (
          <video
            src={asset.url!}
            preload="metadata"
            muted
            playsInline
            aria-hidden="true"
            onError={() => setFailedUrl(asset.url)}
          />
        ) : (
          <img
            src={asset.url!}
            alt=""
            loading="lazy"
            decoding="async"
            width={asset.width ?? undefined}
            height={asset.height ?? undefined}
            onError={() => setFailedUrl(asset.url)}
          />
        )
      ) : (
        <span className="media-gallery-placeholder" aria-hidden="true">
          <Icon name={asset.media_type === 'video' ? 'film' : 'scene'} size={24} />
        </span>
      )}
      {asset.media_type !== 'image' && (
        <span className="media-gallery-kind" aria-hidden="true">
          {kindLabel[asset.media_type]}
        </span>
      )}
      {scope && <span id={scopeId} className="mediaGalleryScope">{scope}</span>}
      <span className="media-gallery-name" title={asset.name}>
        {asset.name}
      </span>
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
  function selectAsset(id?: string) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set('asset', id);
      else next.delete('asset');
      return next;
    });
  }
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
        <div className="media-gallery-filters" role="group" aria-label="按媒体类型筛选">
          {mediaKinds.map((item) => (
            <Button key={item.key} aria-pressed={kind === item.key} onClick={() => changeKind(item.key)}>
              {item.label}
            </Button>
          ))}
        </div>
        <Input
          type="search"
          className="media-gallery-search"
          aria-label="搜索资产名称"
          placeholder="搜索资产名称"
          allowClear
          maxLength={255}
          prefix={<Icon name="search" size={16} />}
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
        <div className="media-gallery-grid media-gallery-loading" style={{ visibility: error ? 'hidden' : undefined }} role="status" aria-label="正在加载资产">
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton.Node key={index} active />
          ))}
        </div>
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
                : projectFiles ? '还没有项目文件' : '还没有资产，在工作台生成图片、视频或音频后会显示在这里'
            }
          />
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
          <AssetPreview key={selected} id={selected} projectId={projectFiles ? projectId : undefined} onClose={() => selectAsset()} />
        </Suspense>
      )}
    </section>
  );
}
