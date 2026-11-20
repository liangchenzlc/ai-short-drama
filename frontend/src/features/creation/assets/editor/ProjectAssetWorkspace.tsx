import { WorkbenchSyncContext, useWorkbenchRefresh } from '@host/features/creation/workspace/sync/workbenchSync';
import { projectAssetsApi } from '@host/api/creation/assets/management';
import { ApiError, errorMessage } from '@host/api/http';
import { attemptStorage, clearAttempt, hasAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { ProjectAssetEditor } from '@host/features/creation/assets/editor/ProjectAssetEditor';
import { ProjectAssetCard } from '@host/features/creation/assets/list/ProjectAssetCard';
import { useAssetLibrary } from '@host/features/creation/assets/list/useAssetLibrary';
import {
  AssetEditingSession,
  assetRecoveryKey,
  assetRecoveryStorage,
} from '@host/features/creation/assets/sessions/asset-editing-session';
import { ResourceCollection } from '@host/features/creation/shared/resource-view/resourceCollection';
import { ResourceViewToggle, useResourceView } from '@host/features/creation/shared/resource-view/ResourceViewToggle';
import {
  getStandardSaveSnapshot,
  releaseStandardSession,
  retainStandardSession,
} from '@host/features/creation/shared/sessions/registry';
import { useCollectionBatchProgress } from '@host/features/generations/batches/useCollectionBatchProgress';
import { CreationEditorSlot, useCreationControls } from '@host/features/creation/workspace/layout/CreationWorkspace';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { ProjectAssetScope } from '@host/types/creation/assets/editor/ProjectAssetWorkspace';
import type { AssetKind, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, Dropdown, Input, Pagination, Skeleton, Spin } from 'antd';
import { Image as ImageIcon, Plus, Search, TriangleAlert } from 'lucide-react';
import { useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import '../list/index.css';
const labels = { character: '角色', scene: '场景', prop: '道具' };

export function ProjectAssetWorkspace({
  scope,
  title,
  readOnly = false,
  toolbar,
  registerBarrier,
}: {
  scope: ProjectAssetScope;
  title: string;
  readOnly?: boolean;
  toolbar?: ReactNode;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
}) {
  const auth = useAuth();
  const actor = auth.user?.id ?? (auth.enabled ? 'signed-out' : 'anonymous');
  return (
    <ScopedProjectAssets
      key={`${actor}:${scope.projectId}:${scope.workspaceId}`}
      {...{
        scope,
        title,
        readOnly,
        toolbar,
        registerBarrier,
        actor,
      }}
    />
  );
}

function ScopedProjectAssets({
  scope,
  title,
  readOnly,
  toolbar,
  registerBarrier,
  actor,
}: {
  scope: ProjectAssetScope;
  title: string;
  readOnly: boolean;
  toolbar?: ReactNode;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
  actor: string;
}) {
  const creation = useCreationControls('assets');
  const sync = useContext(WorkbenchSyncContext);
  const [view, setView] = useResourceView('assets');
  const [query, setQuery] = useState('');
  const [detailOpen, setDetailOpen] = useState(false);
  const [visibleCollectionIds, setVisibleCollectionIds] = useState<string[]>([]);
  const { statuses: batchProgress, candidates: batchCandidates, onCandidateState } = useCollectionBatchProgress({ library: 'project', project_id: scope.projectId, workspace_id: scope.workspaceId }, actor, 'asset_image', visibleCollectionIds);
  const [collectionAssets, setCollectionAssets] = useState<LibraryAssetRead[]>([]);
  const [collectionError, setCollectionError] = useState('');
  const [offset, setOffset] = useState(0);
  const { items, total, loading, error, refresh: refreshItems } = useAssetLibrary(scope, 'all', query, offset);
  const collectionRequest = useRef<AbortController | null>(null);
  const refreshCollection = useCallback(async () => {
    collectionRequest.current?.abort();
    const controller = new AbortController(); collectionRequest.current = controller;
    setCollectionError('');
    try {
      const items: LibraryAssetRead[] = [];
      let offset = 0, total = 1;
      while (offset < total) {
        const page = await projectAssetsApi.list(scope, { q: query.trim() || undefined, offset, limit: 100 }, controller.signal);
        items.push(...page.items); offset += page.items.length; total = page.total;
        if (!page.items.length) break;
      }
      if (!controller.signal.aborted) setCollectionAssets(items);
    } catch (cause) { if (!controller.signal.aborted) setCollectionError(errorMessage(cause)); }
  }, [scope.kind, scope.projectId, scope.workspaceId, query]);
  const refresh = useCallback(async () => { await Promise.all([refreshItems(), refreshCollection()]); }, [refreshItems, refreshCollection]);
  useEffect(() => { void refreshCollection(); return () => collectionRequest.current?.abort(); }, [refreshCollection]);
  useWorkbenchRefresh('assets:page', change => change.collections.some(item => item.kind === 'assets'), refreshItems);
  useWorkbenchRefresh('assets:collection', change => change.collections.some(item => item.kind === 'assets'), refreshCollection);
  const createScope = `asset-create:${scope.projectId}:${scope.workspaceId}`;
  const [creatingKind, setCreatingKind] = useState<AssetKind | null>(null);
  const creating = useRef(false);
  const [createNotice, setCreateNotice] = useState<{ kind: AssetKind; unknown: boolean; message: string } | null>(() => {
    const kind = (Object.keys(labels) as AssetKind[]).find((kind) => hasAttempt(`${createScope}:${kind}`, attemptStorage()));
    return kind ? { kind, unknown: true, message: '素材创建结果待核对，请使用原请求恢复。' } : null;
  });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selection = useRef(selectedId);
  selection.current = selectedId;
  const [detail, setDetail] = useState<LibraryAssetRead | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [overrides, setOverrides] = useState<Record<string, LibraryAssetRead>>({});
  const [notice, setNotice] = useState<{
    type: 'warning' | 'error';
    message: string;
    assetId: string;
  } | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const removing = useRef<string | null>(null);
  const removedIds = useRef(new Set<string>());
  const requests = useRef<{
    detail?: AbortController;
  }>({});
  const alive = useRef(true);
  const switching = useRef(false);
  const requestedSubject = useRef<string | null>(null);
  const editorBarrier = useRef<NavigationBarrier | null>(null);
  const registerEditor = useCallback((barrier: NavigationBarrier | null) => {
    editorBarrier.current = barrier;
  }, []);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      requests.current.detail?.abort();
    };
  }, []);
  useEffect(() => {
    const incoming = [...items, ...collectionAssets];
    incoming.forEach(item => removedIds.current.delete(item.id));
    setOverrides(current => {
      let next = current;
      for (const item of incoming) if (current[item.id] && BigInt(item.row_version) >= BigInt(current[item.id].row_version)) {
        if (next === current) next = { ...current };
        next[item.id] = item;
      }
      return next;
    });
  }, [items, collectionAssets]);
  const loadedAssets = useRef<LibraryAssetRead[]>([]);
  loadedAssets.current = [...items, ...collectionAssets, ...(detail ? [detail] : [])].map(item => overrides[item.id] ?? item);
  const loadedAssetIds = [...new Set(loadedAssets.current.map(item => item.id))].sort().join(',');
  useEffect(() => {
    if (!sync) return;
    const unregister = loadedAssetIds.split(',').filter(Boolean).map(id => sync.register(`assets:resource:${id}`, change => {
      const asset = loadedAssets.current.find(item => item.id === id);
      return change.resources.some(item => item.kind === 'asset' && item.id === id || item.kind === 'subject' && item.id === asset?.subject?.id || item.kind === 'generation_settings' && item.target?.kind === 'asset' && item.target.id === id);
    }, () => refreshAsset(id), false));
    return () => unregister.forEach(release => release());
  }, [sync, loadedAssetIds]);
  async function refreshAsset(id: string) {
    try {
      const remote = await projectAssetsApi.detail(scope, id);
      if (!alive.current) return;
      receiveArtwork(remote);
      if (selection.current === id) { setDetail(remote); setDetailError(''); }
    } catch (cause) { if (alive.current && selection.current === id) setDetailError(errorMessage(cause)); }
  }
  useWorkbenchRefresh(`assets:detail:${selectedId ?? ''}`, () => false, () => {
    const id = selection.current;
    if (id) return refreshAsset(id);
  });

  useEffect(() => {
    registerBarrier?.({
      hasUnsettled: () => creating.current || !!editorBarrier.current?.hasUnsettled(),
      hasMemoryOnlyChanges: () => !!editorBarrier.current?.hasMemoryOnlyChanges?.(),
      flush: async () => !creating.current && (!editorBarrier.current?.hasUnsettled() || await editorBarrier.current.flush()),
    });
    return () => registerBarrier?.(null);
  }, [registerBarrier]);
  const known = items.filter((item) => !removedIds.current.has(item.id)).map((item) => overrides[item.id] ?? item);
  const receiveArtwork = useCallback(
    (asset: LibraryAssetRead) => {
      if (!alive.current || removedIds.current.has(asset.id)) return;
      setOverrides((current) => ({ ...current, [asset.id]: asset }));
      if (selection.current === asset.id && new URLSearchParams(window.location.search).get('asset') === asset.id) {
        creation.selectSubject?.({
          type: 'asset',
          id: asset.id,
          label: `${labels[asset.kind]} · ${asset.name}`,
          revision: asset.row_version,
        });
      }
    },
    [creation.selectSubject],
  );

  async function selectAsset(id: string, seed?: LibraryAssetRead, reveal = true) {
    if (reveal) setDetailOpen(true);
    if (switching.current || removing.current || id === selection.current) return;
    switching.current = true;
    try {
      if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
      requests.current.detail?.abort();
      selection.current = id;
      setSelectedId(id);
      setDetailError('');
      if (reveal) creation.revealPanel?.();
      creation.selectSubject?.({
        type: 'asset',
        id,
        label: seed ? `${labels[seed.kind]} · ${seed.name}` : '当前素材',
        revision: seed?.row_version,
      });
      void readDetail(id, seed);
    } finally {
      switching.current = false;
    }
  }
  async function readDetail(id: string, seed?: LibraryAssetRead) {
    requests.current.detail?.abort();
    const controller = new AbortController();
    requests.current.detail = controller;
    setDetail((current) => current?.id === id ? current : null);
    setDetailLoading(true);
    setDetailError('');
    try {
      const remote = await projectAssetsApi.detail(scope, id, controller.signal);
      if (controller.signal.aborted || selection.current !== id || !alive.current) return;
      const asset = { ...seed, ...remote };
      setDetail(asset);
      receiveArtwork(asset);
    } catch (cause) {
      if (!controller.signal.aborted && alive.current) setDetailError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted && alive.current) setDetailLoading(false);
    }
  }
  useEffect(() => {
    const requested = creation.subject?.type === 'asset' ? creation.subject.id : null;
    const changed = requested !== requestedSubject.current;
    requestedSubject.current = requested;
    const activeId = selection.current;
    if (changed && requested && requested !== selection.current) {
      void selectAsset(
        requested,
        known.find((item) => item.id === requested),
        true,
      );
      return;
    }
    if (activeId && requests.current.detail?.signal.aborted) {
      void readDetail(
        activeId,
        known.find((item) => item.id === activeId),
      );
      return;
    }
    if (!selection.current && !requested && !loading && !error) {
      if (known[0]) void selectAsset(known[0].id, known[0], false);
    }
  }, [
    creation.subject?.type,
    creation.subject?.id,
    selectedId,
    loading,
    items,
    query,
    error,
  ]);

  async function createAsset(kind: AssetKind) {
    if (readOnly || creating.current || removing.current || (createNotice?.unknown && createNotice.kind !== kind)) return;
    creating.current = true;
    setCreatingKind(kind);
    setCreateNotice(null);
    const requestScope = `${createScope}:${kind}`;
    const body = { kind, name: '未命名资产' };
    try {
      const key = await requestAttempt(requestScope, body, attemptStorage());
      const saved = await projectAssetsApi.create(scope, body, key);
      clearAttempt(requestScope, attemptStorage());
      if (!alive.current) return;
      setOverrides((current) => ({ ...current, [saved.id]: saved }));
      refresh();
    } catch (cause) {
      const status = cause instanceof ApiError ? cause.status : undefined;
      const unknown = status === undefined || status >= 500 || status === 408;
      if (!unknown) clearAttempt(requestScope, attemptStorage());
      if (alive.current) setCreateNotice({ kind, unknown, message: unknown
        ? '素材创建结果待核对，原请求已保留。'
        : `素材创建失败：${errorMessage(cause)}` });
    } finally {
      creating.current = false;
      if (alive.current) setCreatingKind(null);
    }
  }
  const createMenu = {
    items: Object.entries(labels).map(([key, label]) => ({ key, label })),
    onClick: ({ key }: { key: string }) => void createAsset(key as AssetKind),
  };
  async function removeSaved(asset: LibraryAssetRead) {
    if (readOnly || removing.current) return;
    removing.current = asset.id;
    let session: AssetEditingSession | null = null;
    try {
      if (
        !(await confirmAction(
          `删除素材“${asset.name}”？素材将从当前工作台移除，无法恢复；镜头关联会自动解除，镜头图视频会保留。`,
          {
            title: '删除素材',
            confirmText: '删除素材',
            className: 'standard-creation-dialog',
          },
        ))
      )
        return;
      setRemovingId(asset.id);
      setNotice(null);
      if (
        selection.current === asset.id &&
        editorBarrier.current?.hasUnsettled() &&
        !(await editorBarrier.current.flush())
      ) {
        setNotice({
          type: 'warning',
          assetId: asset.id,
          message: '素材仍有未完成或未能保存的操作，未删除。输入已保留，请从保存详情处理后重试。',
        });
        return;
      }
      const generationSave = getStandardSaveSnapshot().find(
        (entry) => entry.key === `generation-draft:${scope.projectId}:${scope.workspaceId}:${asset.id}:asset_image`,
      );
      if (generationSave && !['saved', 'idle'].includes(generationSave.status) && !(await generationSave.flush?.())) {
        setNotice({
          type: 'warning',
          assetId: asset.id,
          message: '素材的生成设置尚未保存或存在版本冲突，未删除。私人输入已保留，请从保存详情处理后重试。',
        });
        return;
      }
      const current = overrides[asset.id] ?? asset;
      session = retainStandardSession(
        actor,
        `asset:${scope.projectId}:${scope.workspaceId}:${asset.id}`,
        () =>
          new AssetEditingSession(
            current,
            (id, body) => projectAssetsApi.update(scope, id, body),
            assetRecoveryStorage(
              assetRecoveryKey(actor, scope.projectId, scope.workspaceId, asset.id),
            ),
            1000,
            (id) => projectAssetsApi.detail(scope, id),
          ),
        { label: `素材 · ${current.name}`, projectId: scope.projectId, workspaceId: scope.workspaceId },
      );
      const saved = await session.flush();
      if (!saved) {
        setNotice({
          type: 'warning',
          assetId: asset.id,
          message: '素材编辑尚未保存或存在版本冲突，未删除。草稿已保留，请核对后重试。',
        });
        return;
      }
      await projectAssetsApi.unlink(scope, asset.id, saved.row_version);
      if (!alive.current) return;
      removedIds.current.add(asset.id);
      if (selection.current === asset.id) {
        requests.current.detail?.abort();
        selection.current = null;
        setSelectedId(null);
        setDetail(null);
        setDetailError('');
        setDetailLoading(false);
        creation.selectSubject?.(null);
      }
      if (offset > 0 && known.length === 1) setOffset((value) => Math.max(0, value - 20));
      refresh();
    } catch (cause) {
      if (alive.current)
        setNotice({
          type: cause instanceof ApiError && cause.status === 409 ? 'warning' : 'error',
          assetId: asset.id,
          message: `删除素材失败：${errorMessage(cause)}。素材与当前输入已保留。`,
        });
    } finally {
      if (session) releaseStandardSession(actor, `asset:${scope.projectId}:${scope.workspaceId}:${asset.id}`);
      removing.current = null;
      if (alive.current) setRemovingId(null);
    }
  }

  const editor = detail && detail.id === selectedId ? (
    <ProjectAssetEditor
      key={detail.id}
      asset={detail}
      scope={scope}
      actor={actor}
      readOnly={readOnly || !!removingId}
      registerBarrier={registerEditor}
      onArtwork={receiveArtwork}
      onRemove={() => void removeSaved(overrides[detail.id] ?? detail)}
    />
  ) : (
    <section className="standard-object-panel standard-asset-empty" aria-label="素材工作区">
      {detailLoading ? (
        <div className="standard-asset-workspace-state" role="status">
          <Spin />
          <strong>正在加载作品</strong>
        </div>
      ) : detailError ? (
        <div className="standard-asset-workspace-state" role="alert">
          <TriangleAlert size={30} />
          <strong>作品加载失败</strong>
          <StudioFeedback type="error" title="素材工作区" noticeKey="asset-detail" message={detailError}
            actions={<Button onClick={() => selectedId && void readDetail(selectedId)}>重新读取素材</Button>} />
          <Button onClick={() => selectedId && void readDetail(selectedId)}>重新读取素材</Button>
        </div>
      ) : (
        <div className="standard-asset-workspace-state">
          <ImageIcon size={30} />
          <strong>选择一个对象开始制作</strong>
          {!readOnly && <Dropdown menu={createMenu} trigger={['click']} disabled={!!creatingKind || !!createNotice?.unknown}>
            <Button loading={!!creatingKind}>新增素材</Button>
          </Dropdown>}
        </div>
      )}
    </section>
  );

  return (
    <section className={`standard-assets-list resource-view-${view}`} aria-label={title}>
      <header className="standard-assets-heading">
        <h2>
          <span className="standard-assets-title-text">资产库</span>{' '}
          <small>{total}</small>
        </h2>
        <div className="standard-assets-tools">
          <ResourceViewToggle value={view} onChange={setView} options={['list', 'grid']} />
          {toolbar}
        </div>
      </header>
      <div className="standard-assets-filters">
        <Input
          prefix={<Search size={15} aria-hidden="true" />}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setOffset(0);
          }}
          aria-label="搜索素材"
          placeholder="搜索名称或描述"
          allowClear
        />
      </div>
      {notice && (
        <StudioFeedback
          type={notice.type}
          title="删除素材"
          noticeKey={`asset-remove:${notice.assetId}`}
          message={notice.message}
          actions={
            <Button
              onClick={() => {
                refresh();
                if (selection.current === notice.assetId)
                  void readDetail(notice.assetId);
              }}
            >
              重新读取素材
            </Button>
          }
        />
      )}
      {createNotice && <StudioFeedback type={createNotice.unknown ? 'warning' : 'error'}
        title="新增资产" noticeKey="asset-create" message={createNotice.message}
        actions={<Button loading={!!creatingKind} onClick={() => void createAsset(createNotice.kind)}>
          {createNotice.unknown ? '核对原创建请求' : '重试创建'}
        </Button>} />}
      <div className="standard-assets-scroll" aria-busy={loading}>
        {error && (
            <StudioFeedback
              type="error"
              title="素材列表"
              noticeKey={`asset-list`}
              message={error}
              actions={<Button onClick={refresh}>重新加载素材</Button>}
            />
          )}
        {loading && !known.length ? (
          <div role="status" aria-label="正在加载素材列表">
            {[0, 1, 2].map((index) => (
              <div className="standard-asset-skeleton" key={index}>
                <Skeleton.Image active />
                <Skeleton active title={false} paragraph={{ rows: 1 }} />
              </div>
            ))}
          </div>
        ) : (
          known.map((item) => (
            <ProjectAssetCard
              key={item.id}
              asset={item}
              selected={selectedId === item.id}
              disabled={!!removingId}
              readOnly={readOnly}
              removing={removingId === item.id}
              onOpen={() => void selectAsset(item.id, item)}
              onRemove={() => void removeSaved(item)}
            />
          ))
        )}
        {!loading && !error && !known.length && (
          <div className="standard-assets-list-state">
            <ImageIcon size={30} />
            <strong>{query ? '没有匹配的条目' : '还没有资产'}</strong>
            <p>{query ? '试试其他关键词。' : '点击下方创建，添加角色、场景或道具。'}</p>
          </div>
        )}
        <Pagination
          size="small"
          current={Math.floor(offset / 20) + 1}
          pageSize={20}
          total={total}
          hideOnSinglePage
          showSizeChanger={false}
          onChange={(page) => setOffset((page - 1) * 20)}
        />
      </div>
      <Dropdown menu={createMenu} trigger={['click']} disabled={readOnly || !!creatingKind || !!createNotice?.unknown || !!removingId}>
        <Button className="resource-create-button" type="text" aria-label="创建资产"
          icon={<Plus size={16} />} loading={!!creatingKind}
          disabled={readOnly || !!createNotice?.unknown || !!removingId}>
          {creatingKind ? '正在新增' : '创建'}
        </Button>
      </Dropdown>
      <CreationEditorSlot stage="assets">
        <ResourceCollection
          title="资产工作区"
          mode="grid"
          selectedIds={selectedId ? [selectedId] : []}
          detailOpen={detailOpen}
          onCloseDetail={() => { void (async () => {
            if (!editorBarrier.current?.hasUnsettled() || await editorBarrier.current.flush()) setDetailOpen(false);
          })(); }}
          selectable={false}
          onVisibleChange={setVisibleCollectionIds}
          onCandidateState={onCandidateState}
          onToggle={() => {}}
          onOpen={(id) => {
            void selectAsset(id, collectionAssets.find((item) => item.id === id));
          }}
          items={collectionAssets.filter((item) => !removedIds.current.has(item.id)).map((source) => {
            const item = overrides[source.id] ?? source;
            const candidate = batchCandidates[item.id];
            const showCandidate = !!candidate && candidate.mediaId !== item.media_id;
            return {
              id: item.id,
              label: item.name,
              selectionLabel: `选择资产：${item.name}`,
              description: [item.subject?.summary || item.subject?.description, item.generation_settings?.prompt_summary].filter(Boolean).join(' · '),
              image: showCandidate ? candidate.url : item.image?.url ?? null,
              imageCandidate: showCandidate,
              status: `主图：${item.media_id ? '已设置' : '未设置'}${batchProgress.asset_image[item.id] ? ` · ${batchProgress.asset_image[item.id]}` : ''}`,
            };
          })}
          toolbar={collectionError && <StudioFeedback type="error" title="资产工作区"
            noticeKey="asset-collection" message={collectionError} actions={<Button onClick={refresh}>重新加载素材</Button>} />}
        >{editor}</ResourceCollection>
      </CreationEditorSlot>
    </section>
  );
}
