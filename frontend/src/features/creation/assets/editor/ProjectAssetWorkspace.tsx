import { projectAssetsApi } from '@host/api/creation/assets/management';
import { ApiError, errorMessage } from '@host/api/http';
import { LocalAssetEditor, ProjectAssetEditor } from '@host/features/creation/assets/editor/ProjectAssetEditor';
import { remapAssetPromptReferences } from '@host/features/creation/assets/images/asset-prompt-references';
import { ProjectAssetCard } from '@host/features/creation/assets/list/ProjectAssetCard';
import { useAssetLibrary } from '@host/features/creation/assets/list/useAssetLibrary';
import {
  AssetEditingSession,
  assetFields,
  assetRecoveryKey,
  assetRecoveryStorage,
} from '@host/features/creation/assets/sessions/asset-editing-session';
import { blankAssetDraft, localAssetDraftKey } from '@host/features/creation/assets/sessions/local-asset-draft-model';
import { LocalAssetSession } from '@host/features/creation/assets/sessions/local-asset-session';
import { creationScope, saveRecovery } from '@host/features/creation/shared/recovery/creation-recovery';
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
import type { LibraryAssetRead } from '@host/types/creation/assets/management';
import type { LocalAssetDraft } from '@host/types/creation/assets/sessions/local-asset-draft-model';
import type { CreationDraftValue } from '@host/types/creation/drafts/requests';
import type { ResourceView } from '@host/types/creation/shared/resource-view/ResourceViewToggle';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, Input, Pagination, Skeleton, Spin } from 'antd';
import { Image as ImageIcon, Plus, Search, TriangleAlert } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import '../list/index.css';
const labels = { character: '角色', scene: '场景', prop: '道具' };

export function ProjectAssetWorkspace({
  scope,
  title,
  readOnly = false,
  toolbar,
  refreshToken = 0,
  registerBarrier,
}: {
  scope: ProjectAssetScope;
  title: string;
  readOnly?: boolean;
  toolbar?: ReactNode;
  refreshToken?: number;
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
        refreshToken,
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
  refreshToken,
  registerBarrier,
  actor,
}: {
  scope: ProjectAssetScope;
  title: string;
  readOnly: boolean;
  toolbar?: ReactNode;
  refreshToken: number;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
  actor: string;
}) {
  const creation = useCreationControls();
  const [view, setView] = useResourceView('assets');
  const [query, setQuery] = useState('');
  const [collectionMode, setCollectionMode] = useState<ResourceView>('single');
  const [visibleCollectionIds, setVisibleCollectionIds] = useState<string[]>([]);
  const { statuses: batchProgress, candidates: batchCandidates, onCandidateState } = useCollectionBatchProgress({ library: 'project', project_id: scope.projectId, workspace_id: scope.workspaceId }, actor, 'asset_image', visibleCollectionIds);
  const [collectionAssets, setCollectionAssets] = useState<LibraryAssetRead[]>([]);
  const [collectionError, setCollectionError] = useState('');
  const [offset, setOffset] = useState(0);
  const { items, total, loading, error, refresh: refreshItems } = useAssetLibrary(scope, 'all', query, offset);
  const [collectionRevision, setCollectionRevision] = useState(0);
  const refresh = useCallback(() => {
    refreshItems();
    setCollectionRevision((value) => value + 1);
  }, [refreshItems]);
  useEffect(() => {
    const controller = new AbortController();
    async function loadCollection() {
      setCollectionError('');
      try {
        const items: LibraryAssetRead[] = [];
        let offset = 0;
        let total = 0;
        do {
          const page = await projectAssetsApi.list(scope, {
            q: query.trim() || undefined,
            offset,
            limit: 100,
          }, controller.signal);
          items.push(...page.items);
          offset += page.items.length;
          total = page.total;
          if (!page.items.length) break;
        } while (offset < total);
        if (!controller.signal.aborted) setCollectionAssets(items);
      } catch (cause) {
        if (!controller.signal.aborted) setCollectionError(errorMessage(cause));
      }
    }
    void loadCollection();
    return () => controller.abort();
  }, [scope.kind, scope.projectId, scope.workspaceId, query, collectionRevision]);
  const recoveryKey = localAssetDraftKey(actor, scope.projectId, scope.workspaceId);
  const localResource = `asset-new:${scope.projectId}:${scope.workspaceId}`;
  const localSession = useMemo(
    () =>
      retainStandardSession(
        actor,
        localResource,
        () =>
          new LocalAssetSession(
            recoveryKey,
            {
              create: (body, key) => projectAssetsApi.create(scope, body, key),
              preserveCreated: (saved, current) => {
                if (current.generation)
                  saveRecovery(creationScope(`generation-draft:${scope.projectId}:${scope.workspaceId}:${saved.id}:asset_image`, actor), {
                    row_version: null,
                    value: current.generation,
                  });
                const storage = assetRecoveryStorage(assetRecoveryKey(actor, scope.projectId, scope.workspaceId, saved.id));
                if (
                  JSON.stringify(assetFields(saved)) !==
                  JSON.stringify(
                    assetFields({
                      ...current,
                      kind: current.kind ?? saved.kind,
                    }),
                  )
                ) {
                  storage.save({
                    base: saved,
                    fields: assetFields({
                      ...current,
                      kind: current.kind ?? saved.kind,
                    }),
                  });
                  const resource = `asset:${scope.projectId}:${scope.workspaceId}:${saved.id}`;
                  retainStandardSession(
                    actor,
                    resource,
                    () =>
                      new AssetEditingSession(saved, (id, body) => projectAssetsApi.update(scope, id, body), storage, 1000, (id) => projectAssetsApi.detail(scope, id)),
                    {
                      label: `素材 · ${current.name}`,
                      projectId: scope.projectId,
                      workspaceId: scope.workspaceId,
                    },
                  );
                  releaseStandardSession(actor, resource);
                }
              },
            },
            readOnly,
          ),
        { label: '新素材', projectId: scope.projectId, workspaceId: scope.workspaceId },
      ),
    [actor, localResource, recoveryKey, readOnly, scope.projectId, scope.workspaceId],
  );
  const localState = useSyncExternalStore(localSession.subscribe, localSession.getSnapshot);
  const { drafts, recoveryError } = localState;
  useEffect(() => () => releaseStandardSession(actor, localResource), [localSession, actor, localResource]);
  const draftsRef = useRef(drafts);
  draftsRef.current = drafts;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selection = useRef(selectedId);
  selection.current = selectedId;
  const [detail, setDetail] = useState<LibraryAssetRead | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [overrides, setOverrides] = useState<Record<string, LibraryAssetRead>>({});
  const [privateInitial, setPrivateInitial] = useState<Record<string, CreationDraftValue>>({});
  const [notice, setNotice] = useState<{
    type: 'warning' | 'error';
    message: string;
    assetId: string;
  } | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const removing = useRef<string | null>(null);
  const removedIds = useRef(new Set<string>());
  const entries = useRef(new Map<string, HTMLButtonElement>());
  const requests = useRef<{
    detail?: AbortController;
    import?: AbortController;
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
      requests.current.import?.abort();
    };
  }, [recoveryKey]);
  useEffect(() => {
    if (!refreshToken) return;
    setOverrides({});
    refresh();
    const id = selection.current;
    if (id && !id.startsWith('draft:')) void readDetail(id);
  }, [refreshToken, refresh]);
  useEffect(() => {
    registerBarrier?.({
      hasUnsettled: () => !!editorBarrier.current?.hasUnsettled() || localSession.hasUnsettled(),
      hasMemoryOnlyChanges: () =>
        localSession.hasMemoryOnlyChanges() || !!editorBarrier.current?.hasMemoryOnlyChanges?.(),
      flush: async () => {
        if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return false;
        return localSession.flush();
      },
    });
    return () => registerBarrier?.(null);
  }, [registerBarrier, localSession]);
  function keepDrafts(next: LocalAssetDraft[]) {
    localSession.replace(next);
    draftsRef.current = next;
  }
  function editDraft(id: string, patch: Partial<LocalAssetDraft>) {
    localSession.edit(id, patch);
    draftsRef.current = localSession.getSnapshot().drafts;
  }
  const localSelected = drafts.find((draft) => draft.id === selectedId);
  const known = items.filter((item) => !removedIds.current.has(item.id)).map((item) => overrides[item.id] ?? item);
  const visibleDrafts = drafts.filter(
    (item) =>
      (!query.trim() || item.name.includes(query.trim())),
  );

  const receiveArtwork = useCallback(
    (asset: LibraryAssetRead) => {
      if (!alive.current || removedIds.current.has(asset.id)) return;
      setOverrides((current) => ({ ...current, [asset.id]: asset }));
      if (selection.current === asset.id) {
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
    setCollectionMode('single');
    if (switching.current || removing.current || id === selection.current) return;
    switching.current = true;
    try {
      if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
      requests.current.detail?.abort();
      selection.current = id;
      setSelectedId(id);
      setDetailError('');
      if (reveal) creation.revealPanel?.();
      if (id.startsWith('draft:')) {
        setDetail(null);
        setDetailLoading(false);
        creation.selectSubject?.(null);
        return;
      }
      if (seed)
        creation.selectSubject?.({
          type: 'asset',
          id,
          label: `${labels[seed.kind]} · ${seed.name}`,
          revision: seed.row_version,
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
    setDetail(null);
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
    if (activeId && !activeId.startsWith('draft:') && requests.current.detail?.signal.aborted) {
      void readDetail(
        activeId,
        known.find((item) => item.id === activeId),
      );
      return;
    }
    if (changed && requested && requested !== selection.current) {
      void selectAsset(
        requested,
        known.find((item) => item.id === requested),
        false,
      );
      return;
    }
    if (!selection.current && !requested && !loading && !error && !recoveryError) {
      const pendingDraft = visibleDrafts.find((draft) => draft.status !== 'local');
      if (pendingDraft) void selectAsset(pendingDraft.id, undefined, false);
      else if (known[0]) void selectAsset(known[0].id, known[0], false);
      else if (visibleDrafts[0]) void selectAsset(visibleDrafts[0].id, undefined, false);
    }
  }, [
    creation.subject?.type,
    creation.subject?.id,
    selectedId,
    loading,
    items,
    drafts,
    query,
    error,
    recoveryError,
  ]);

  async function addDraft() {
    if (readOnly || recoveryError || switching.current || removing.current) return;
    setCollectionMode('single');
    if (editorBarrier.current?.hasUnsettled() && !(await editorBarrier.current.flush())) return;
    const draft = blankAssetDraft('all');
    keepDrafts([...draftsRef.current, draft]);
    setQuery('');
    selection.current = draft.id;
    setSelectedId(draft.id);
    setDetail(null);
    setDetailError('');
    setDetailLoading(false);
    creation.selectSubject?.(null);
    creation.revealPanel?.();
    requestAnimationFrame(() => entries.current.get(draft.id)?.scrollIntoView({ block: 'nearest' }));
  }
  const createdSeen = useRef(new Set<string>());
  useEffect(() => {
    for (const [id, result] of Object.entries(localState.created)) {
      if (createdSeen.current.has(id)) continue;
      createdSeen.current.add(id);
      if (result.generation)
        setPrivateInitial((value) => ({
          ...value,
          [result.asset.id]: result.generation!,
        }));
      setOverrides((value) => ({ ...value, [result.asset.id]: result.asset }));
      if (selection.current === id) {
        selection.current = result.asset.id;
        setSelectedId(result.asset.id);
        setDetail(result.asset);
        receiveArtwork(result.asset);
      }
      refresh();
    }
  }, [localState.created, receiveArtwork, refresh]);
  const createDraft = (id: string) => localSession.create(id);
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

  const editor = localSelected ? (
    <LocalAssetEditor
      draft={localSelected}
      readOnly={readOnly || !!recoveryError || !!removingId}
      registerBarrier={registerEditor}
      onUploadBusyChange={(busy) => localSession.setUploadBusy(localSelected.id, busy)}
      onChange={(patch) => editDraft(localSelected.id, patch)}
      onReferencesChange={(ids, mapping) => {
        const current = localSession.getSnapshot().drafts.find((item) => item.id === localSelected.id);
        if (current)
          editDraft(current.id, {
            generation: {
              model_config_id: null,
              image_settings: null,
              video_settings: null,
              ...current.generation,
              input_text: remapAssetPromptReferences(
                current.generation?.input_text ?? '',
                mapping.before,
                mapping.after,
              ),
              reference_media_ids: ids,
            },
          });
      }}
      onRetry={() => void createDraft(localSelected.id)}
    />
  ) : detail && detail.id === selectedId ? (
    <ProjectAssetEditor
      key={detail.id}
      asset={detail}
      scope={scope}
      actor={actor}
      readOnly={readOnly || !!removingId}
      initialGeneration={privateInitial[detail.id]}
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
          {!readOnly && <Button onClick={() => void addDraft()}>新增素材</Button>}
        </div>
      )}
    </section>
  );

  return (
    <section className={`standard-assets-list resource-view-${view}`} aria-label={title}>
      <header className="standard-assets-heading">
        <h2>
          <span className="standard-assets-title-text">资产库</span>{' '}
          <small>{total + visibleDrafts.length}</small>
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
                if (selection.current === notice.assetId && !notice.assetId.startsWith('draft:'))
                  void readDetail(notice.assetId);
              }}
            >
              重新读取素材
            </Button>
          }
        />
      )}
      {recoveryError && (
        <StudioFeedback
          type="error"
          title="素材恢复记录"
          noticeKey={`asset-recovery`}
          message={recoveryError}
          actions={
            <>
              <Button
                onClick={() => {
                  let content = JSON.stringify(draftsRef.current, null, 2);
                  try {
                    content = localStorage.getItem(recoveryKey) ?? content;
                  } catch {
                    /* The current in-memory draft can still be exported. */
                  }
                  const url = URL.createObjectURL(new Blob([content], { type: 'application/json' }));
                  const link = document.createElement('a');
                  link.href = url;
                  link.download = `project-${scope.projectId}-asset-drafts.json`;
                  link.click();
                  setTimeout(() => URL.revokeObjectURL(url), 1000);
                }}
              >
                下载本机恢复记录
              </Button>
              <Button
                onClick={async () => {
                  if (
                    !(await confirmAction('明确清除本机素材恢复记录？此操作不会删除服务端素材。', {
                      className: 'standard-creation-dialog',
                    }))
                  )
                    return;
                  localSession.discardRecovery();
                }}
              >
                清除本机恢复记录
              </Button>
            </>
          }
        />
      )}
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
              entryRef={(node) => {
                if (node) entries.current.set(item.id, node);
                else entries.current.delete(item.id);
              }}
              onOpen={() => void selectAsset(item.id, item)}
              onRemove={() => void removeSaved(item)}
            />
          ))
        )}
        {visibleDrafts.map((item) => (
          <ProjectAssetCard
            key={item.id}
            asset={item}
            selected={selectedId === item.id}
            disabled={!!removingId}
            readOnly={readOnly || !!recoveryError}
            entryRef={(node) => {
              if (node) entries.current.set(item.id, node);
              else entries.current.delete(item.id);
            }}
            onOpen={() => void selectAsset(item.id)}
          />
        ))}
        {!loading && !error && !known.length && !visibleDrafts.length && (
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
      <Button
        className="resource-create-button"
        type="text"
        aria-label="创建资产"
        icon={<Plus size={16} />}
        disabled={readOnly || !!recoveryError || !!removingId}
        onClick={() => void addDraft()}
      >
        创建
      </Button>
      <CreationEditorSlot stage="assets">
        <ResourceCollection
          title="资产工作区"
          mode={collectionMode}
          selectedIds={[]}
          selectable={false}
          onVisibleChange={setVisibleCollectionIds}
          onCandidateState={onCandidateState}
          onMode={setCollectionMode}
          onToggle={() => {}}
          onOpen={(id) => {
            setCollectionMode('single');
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
              description: item.subject?.summary ?? '',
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
