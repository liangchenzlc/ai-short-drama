import { BusyButton } from '@host/shared/ui/busyButton';
import { WorkbenchSyncContext, useWorkbenchRefresh } from '@host/features/creation/workspace/sync/workbenchSync';
import { projectAssetsApi } from '@host/api/creation/assets/management';
import { ApiError, errorMessage } from '@host/api/http';
import { attemptStorage, clearAttempt, hasAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { assetReferenceName } from '@host/features/creation/assets/images/asset-prompt-references';
import { ProjectAssetEditor } from '@host/features/creation/assets/editor/ProjectAssetEditor';
import { useAssetLibrary } from '@host/features/creation/assets/list/useAssetLibrary';
import {
  AssetEditingSession,
  assetRecoveryKey,
  assetRecoveryStorage,
} from '@host/features/creation/assets/sessions/asset-editing-session';
import { WorkbenchCollection, type WorkbenchItem } from '@host/features/creation/shared/resource-view/workbenchCollection';
import { useResourceView } from '@host/features/creation/shared/resource-view/ResourceViewToggle';
import {
  getStandardSaveSnapshot,
  releaseStandardSession,
  retainStandardSession,
} from '@host/features/creation/shared/sessions/registry';
import { useCollectionBatchProgress } from '@host/features/generations/batches/useCollectionBatchProgress';
import { useCreationControls } from '@host/features/creation/workspace/layout/CreationWorkspace';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { ProjectAssetScope } from '@host/types/creation/assets/editor/ProjectAssetWorkspace';
import type { AssetDraft, AssetKind, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, Dropdown, Spin } from 'antd';
import { ArrowLeft, Plus } from 'lucide-react';
import { useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import '../list/index.css';
type CreateNotice = { kind: AssetKind; subjectId?: string; unknown: boolean; message: string };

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
  const [filter, setFilter] = useState('all');
  const [visibleCollectionIds, setVisibleCollectionIds] = useState<string[]>([]);
  const { statuses: batchProgress, candidates: batchCandidates, onCandidateState } = useCollectionBatchProgress({ library: 'project', project_id: scope.projectId, workspace_id: scope.workspaceId }, actor, 'asset_image', visibleCollectionIds);
  const { items, loading, error, refresh } = useAssetLibrary(scope);
  useWorkbenchRefresh('assets:collection', change => change.collections.some(item => item.kind === 'assets'), refresh);
  const createScope = `asset-create:${scope.projectId}:${scope.workspaceId}`;
  const createAttemptScope = (kind: AssetKind, subjectId?: string) =>
    `${createScope}:${kind}${subjectId ? `:form:${subjectId}` : ''}`;
  const [creatingKind, setCreatingKind] = useState<AssetKind | null>(null);
  const creating = useRef(false);
  const [createNotice, setCreateNotice] = useState<CreateNotice | null>(() => {
    const kind = (Object.keys(labels) as AssetKind[]).find((kind) => hasAttempt(createAttemptScope(kind), attemptStorage()));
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
    const incoming = items;
    incoming.forEach(item => removedIds.current.delete(item.id));
    setOverrides(current => {
      let next = current;
      for (const item of incoming) if (current[item.id] && BigInt(item.row_version) >= BigInt(current[item.id].row_version)) {
        if (next === current) next = { ...current };
        next[item.id] = item;
      }
      return next;
    });
  }, [items]);
  const loadedAssets = useRef<LibraryAssetRead[]>([]);
  loadedAssets.current = [...items, ...(detail ? [detail] : [])].map(item => overrides[item.id] ?? item);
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

  async function selectAsset(id: string, seed?: LibraryAssetRead) {
    if (switching.current || removing.current || id === selection.current) return;
    switching.current = true;
    try {
      if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
      requests.current.detail?.abort();
      selection.current = id;
      setSelectedId(id);
      setDetailError('');
      creation.selectSubject?.({
        type: 'asset',
        id,
        label: seed ? `${labels[seed.kind]} · ${seed.name}` : '当前素材',
        revision: seed?.row_version,
      });
    } finally {
      switching.current = false;
    }
  }
  async function readDetail(id: string) {
    requests.current.detail?.abort();
    const controller = new AbortController();
    requests.current.detail = controller;
    setDetail((current) => current?.id === id ? current : null);
    setDetailLoading(true);
    setDetailError('');
    try {
      const remote = await projectAssetsApi.detail(scope, id, controller.signal);
      if (controller.signal.aborted || selection.current !== id || !alive.current) return;
      setDetail(remote);
      receiveArtwork(remote);
    } catch (cause) {
      if (!controller.signal.aborted && alive.current) setDetailError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted && alive.current) setDetailLoading(false);
    }
  }
  useEffect(() => {
    if (selectedId) void readDetail(selectedId);
  }, [selectedId]);

  async function closeDetail() {
    if (switching.current || removing.current) return;
    switching.current = true;
    try {
      if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
      requests.current.detail?.abort();
      selection.current = null;
      setSelectedId(null);
      setDetail(null);
      setDetailError('');
      setDetailLoading(false);
      creation.selectSubject(null);
    } finally { switching.current = false; }
  }
  useEffect(() => {
    const requested = creation.subject?.type === 'asset' ? creation.subject.id : null;
    if (requested !== requestedSubject.current) {
      requestedSubject.current = requested;
      if (requested) void selectAsset(requested, known.find(item => item.id === requested));
    }
    if (creation.active && !requested && selection.current) void closeDetail();
  }, [creation.active, creation.subject?.type, creation.subject?.id]);

  async function createAsset(kind: AssetKind, subjectId?: string) {
    const requestScope = createAttemptScope(kind, subjectId);
    if (readOnly || creating.current || removing.current || switching.current ||
      (pendingCreate?.unknown && requestScope !== createAttemptScope(pendingCreate.kind, pendingCreate.subjectId))) return;
    creating.current = true;
    setCreatingKind(kind);
    const sourceId = selection.current;
    const body: AssetDraft = subjectId ? { kind, subject_id: subjectId, name: '未命名形态' } : { kind, name: '未命名资产' };
    const title = subjectId ? '形态' : '素材';
    try {
      if (subjectId && editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
      setCreateNotice(null);
      const key = await requestAttempt(requestScope, body, attemptStorage());
      const saved = await projectAssetsApi.create(scope, body, key);
      clearAttempt(requestScope, attemptStorage());
      if (!alive.current) return;
      setOverrides((current) => ({ ...current, [saved.id]: saved }));
      refresh();
      if (subjectId && selection.current === sourceId) await selectAsset(saved.id, saved);
    } catch (cause) {
      const status = cause instanceof ApiError ? cause.status : undefined;
      const unknown = status === undefined || status >= 500 || status === 408;
      if (!unknown) clearAttempt(requestScope, attemptStorage());
      if (alive.current) setCreateNotice({ kind, subjectId, unknown, message: unknown
        ? `${title}创建结果待核对，原请求已保留。`
        : `${title}创建失败：${errorMessage(cause)}` });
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

  function galleryItem(item: LibraryAssetRead): WorkbenchItem {
    const name = assetReferenceName(item);
    return { id: item.id, title: name, label: `选择资产：${name}`,
      image: item.image?.url, candidate: batchCandidates[item.id]?.url,
      description: item.subject?.description || item.subject?.summary,
      status: [labels[item.kind], item.media_id ? '已制作' : '未制作', batchProgress.asset_image[item.id]].filter(Boolean).join(' · ') };
  }
  const keyword = query.trim().toLowerCase();
  const visible = known.filter(item => (filter === 'all' || item.kind === filter) &&
    (!keyword || [assetReferenceName(item), item.subject?.description, item.subject?.summary].some(text => text?.toLowerCase().includes(keyword))));
  const current = selectedId ? overrides[selectedId] ?? detail ?? known.find(item => item.id === selectedId) : null;
  const currentSubjectId = current?.id === selectedId && current.kind === 'character' ? current.subject_id : null;
  const pendingCreate: CreateNotice | null = createNotice ?? (!creatingKind && currentSubjectId &&
    hasAttempt(createAttemptScope('character', currentSubjectId), attemptStorage())
    ? { kind: 'character', subjectId: currentSubjectId, unknown: true, message: '形态创建结果待核对，请使用原请求恢复。' }
    : null);
  const selected = selectedId ? current?.id === selectedId ? galleryItem(current) : { id: selectedId, title: '资产', status: '' } : null;
  const back = <Button type="text" data-workbench-back aria-label="返回资产" icon={<ArrowLeft size={16} />} onClick={() => void closeDetail()} />;
  const editor = detail && detail.id === selectedId ?
    <ProjectAssetEditor key={detail.id} back={back} asset={detail} scope={scope} actor={actor} assets={known} readOnly={readOnly || !!removingId}
      registerBarrier={registerEditor} onArtwork={receiveArtwork} onRemove={() => void removeSaved(overrides[detail.id] ?? detail)}
      onSelectForm={form => void selectAsset(form.id, form)}
      onCreateForm={!readOnly && !creatingKind && !pendingCreate?.unknown ? subjectId => void createAsset('character', subjectId) : undefined} />
  : <>
    <header className="workbenchToolbar">{back}</header>
    <div className="standard-asset-workspace-state" role="status">
      {detailLoading && <Spin />}
      {detailError && <StudioFeedback type="error" title="资产" noticeKey="asset-detail" message={detailError}
        actions={<Button onClick={() => selectedId && void readDetail(selectedId)}>重新读取素材</Button>} />}
    </div>
  </>;
  return <section className="assetWorkbench" aria-label={title}>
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
      {pendingCreate && <StudioFeedback type={pendingCreate.unknown ? 'warning' : 'error'}
        title={pendingCreate.subjectId ? '新建形态' : '新增资产'} noticeKey="asset-create" message={pendingCreate.message}
        actions={!readOnly && <BusyButton loading={!!creatingKind} onClick={() => void createAsset(pendingCreate.kind, pendingCreate.subjectId)}>
          {pendingCreate.unknown ? '核对原创建请求' : '重试创建'}
        </BusyButton>} />}
    {error && <StudioFeedback type="error" title="资产" noticeKey="asset-list" message={error}
      actions={<Button onClick={refresh}>重新加载素材</Button>} />}
    <WorkbenchCollection title="资产" items={visible.map(galleryItem)} selected={selected} loading={loading} disabled={!!removingId}
      view={view} onView={setView} query={query} onQuery={setQuery} filter={filter} onFilter={setFilter}
      filters={[{ key: 'all', label: '全部' }, ...Object.entries(labels).map(([key, label]) => ({ key, label }))]}
      detail={editor} onOpen={id => void selectAsset(id, known.find(item => item.id === id))}
      onVisibleChange={setVisibleCollectionIds} onCandidateState={onCandidateState}
      onRemove={readOnly ? undefined : id => { const item = known.find(item => item.id === id); if (item) void removeSaved(item); }}
      actions={<>{toolbar}{!readOnly && <Dropdown menu={createMenu} trigger={['click']} disabled={!!creatingKind || !!pendingCreate?.unknown || !!removingId}>
        <BusyButton type="primary" aria-label="创建资产" icon={<Plus size={16} />} loading={!!creatingKind}
          disabled={!!pendingCreate?.unknown || !!removingId}>新建资产</BusyButton>
      </Dropdown>}</>} />
  </section>;
}
