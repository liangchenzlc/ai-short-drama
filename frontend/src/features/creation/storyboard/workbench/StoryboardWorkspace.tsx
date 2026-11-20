import { useWorkbenchRefresh } from '@host/features/creation/workspace/sync/workbenchSync';
import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { ResourceCollection } from '@host/features/creation/shared/resource-view/resourceCollection';
import { ResourceViewToggle, useResourceView } from '@host/features/creation/shared/resource-view/ResourceViewToggle';
import { createShotMutations } from '@host/features/creation/storyboard/editor/shot-mutations';
import { ShotInformation } from '@host/features/creation/storyboard/editor/ShotInformation';
import { StoryboardGenerateDialog } from '@host/features/creation/storyboard/history/storyboardGenerateDialog';
import { useStoryboardGeneration } from '@host/features/creation/storyboard/history/useStoryboardGeneration';
import { StoryboardHistory } from '@host/features/creation/storyboard/history/StoryboardHistory';
import { useStoryboardTasks } from '@host/features/creation/storyboard/history/useStoryboardTasks';
import { prepareShotOperation } from '@host/features/creation/storyboard/images/shot-image-workflow';
import { ShotImageCandidates } from '@host/features/creation/storyboard/images/ShotImageCandidates';
import { useShotImageCapabilities } from '@host/features/creation/storyboard/images/useShotImageCapabilities';
import '@host/features/creation/storyboard/list/index.css';
import { StoryboardShotList } from '@host/features/creation/storyboard/list/StoryboardShotList';
import { StoryboardPreviewDialog } from '@host/features/creation/storyboard/preview/storyboardPreviewDialog';
import { useStoryboardAssets } from '@host/features/creation/storyboard/references/useStoryboardAssets';
import { useStoryboardCollection } from '@host/features/creation/storyboard/sessions/useStoryboardCollection';
import { ShotVideoCandidates } from '@host/features/creation/storyboard/videos/ShotVideoCandidates';
import { StoryboardEditorHeader } from '@host/features/creation/storyboard/workbench/views/StoryboardEditorHeader';
import { StoryboardShotActions } from '@host/features/creation/storyboard/workbench/views/StoryboardShotActions';
import { CreationEditorSlot, useCreationControls } from '@host/features/creation/workspace/layout/CreationWorkspace';
import '@host/features/creation/workspace/layout/refinement.css';
import { TaskDetail } from '@host/features/generations/tasks/TaskDetail';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { confirmAction } from '@host/shared/ui/confirm';
import { Icon } from '@host/shared/ui/Icon';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback as Alert, feedbackType } from '@host/shared/ui/StudioFeedback';
import type { ShotDeleteNotice } from '@host/types/creation/storyboard/editor/mutations';
import type { PreparedShot } from '@host/types/creation/storyboard/images/shot-image-workflow';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { AssetRead } from '@host/types/creation/assets/management';
import type { DraftVideoReference } from '@host/types/creation/drafts/requests';
import type { StoryboardWorkspaceProps } from '@host/types/creation/storyboard/workbench';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { GenerationSummary } from '@host/types/generations/api';
import { Button, Checkbox, Input, Skeleton, Tooltip } from 'antd';
import { Clapperboard, History, MonitorPlay, Plus, WandSparkles } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ShotInfoPanel } from '../editor/shotInfoPanel';
import './storyboardView.css';
import './storyboardResult.css';

/** 保存、切镜头、采用与离页共享版本围栏和锁；子视图只接收事件，不另建编辑状态。 */
export function StoryboardWorkspace(props: StoryboardWorkspaceProps) {
  if (!props.episodeId || !props.writingSession) return <div className="storyboard-workspace"><div className="storyboardEmpty"><Clapperboard size={36} strokeWidth={1.3} /><span>请先添加分集</span></div></div>;
  return <EpisodeStoryboard {...props} episodeId={props.episodeId} writingSession={props.writingSession} />;
}

function EpisodeStoryboard({
  value,
  readOnly,
  onChange,
  projectId,
  episodePosition,
  currentScript = '',
  workspaceId,
  episodeId,
  writingSession,
  registerBarrier,
  refreshToken = 0,
  sourceMedia
}: StoryboardWorkspaceProps & { episodeId: string; writingSession: NonNullable<StoryboardWorkspaceProps['writingSession']> }) {
  const api = storyboardApi(projectId, workspaceId, episodeId);
  const {
    assets,
    setAssets,
    assetsLoading,
    setAssetsLoading,
    assetsError,
    setAssetsError,
    setAssetsRevision
  } =
    useStoryboardAssets(projectId, workspaceId, refreshToken);
  const {
    tasks,
    setTasks,
    tasksTotal,
    setTasksTotal,
    tasksLoading,
    setTasksLoading,
    tasksLoaded,
    setTasksLoaded,
    tasksError,
    setTasksError,
    setTaskRevision
  } = useStoryboardTasks(projectId, workspaceId, episodeId);
  const { user } = useAuth();
  const account = user?.id ?? 'anonymous';
  const [view, setView] = useResourceView('storyboard');
  const [detailOpen, setDetailOpen] = useState(new URLSearchParams(window.location.search).has('shot'));
  const [collectionShots, setCollectionShots] = useState<ShotRead[]>([]);
  const [collectionLoading, setCollectionLoading] = useState(true);
  const [collectionError, setCollectionError] = useState('');
  const { revealPanel, subject, selectSubject } = useCreationControls('storyboard');
  const [candidate, setCandidate] = useState<GenerationSummary | null>(null);
  const [taskDetailId, setTaskDetailId] = useState<string | null>(null);
  const shotMutation = useRef<symbol | null>(null);
  const [busy, setBusy] = useState(false);
  const [deletingShotId, setDeletingShotId] = useState<string | null>(null);
  const [deleteNotice, setDeleteNotice] = useState<ShotDeleteNotice | null>(null);
  const [message, setMessage] = useState('');
  const [historyOpen, setHistoryOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [actionsOrigin, setActionsOrigin] = useState<'main' | 'history' | null>(null);
  const [assetsShot, setAssetsShot] = useState<ShotRead | null>(null);
  const actionsTrigger = useRef<HTMLButtonElement | null>(null);
  const [mediaHistoryOpen, setMediaHistoryOpen] = useState<'image' | 'video' | null>(null);
  const [mediaTab, setMediaTab] = useState<'image' | 'video'>(sourceMedia ?? 'video');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<'all' | 'image' | 'video'>('all');

  const privateBarriers = useRef(new Map<string, NavigationBarrier>());
  const [generateOpen, setGenerateOpen] = useState(false);
  const registerGeneration = useCallback((barrier: NavigationBarrier | null) => {
    if (barrier) privateBarriers.current.set('storyboard', barrier);
    else privateBarriers.current.delete('storyboard');
  }, []);
  const submitted = useCallback(() => { setTaskRevision((revision) => revision + 1); setGenerateOpen(false); }, []);
  const generation = useStoryboardGeneration({ projectId, workspaceId, episodeId, account }, submitted, registerGeneration);
  const mediaActions = useRef(new Map<'image' | 'video', { upload: (file: File) => Promise<void>; withdraw: () => Promise<void> }>());
  const registerImageActions = useCallback((actions: { upload: (file: File) => Promise<void>; withdraw: () => Promise<void> } | null) => {
    if (actions) mediaActions.current.set('image', actions); else mediaActions.current.delete('image');
  }, []);
  const registerVideoActions = useCallback((actions: { upload: (file: File) => Promise<void>; withdraw: () => Promise<void> } | null) => {
    if (actions) mediaActions.current.set('video', actions); else mediaActions.current.delete('video');
  }, []);
  const artworkInput = useRef<HTMLInputElement>(null);
  const pendingUpload = useRef<((file: File) => Promise<void>) | undefined>(undefined);
  const registerImageDraft = useCallback((barrier: NavigationBarrier | null) => {
    if (barrier) privateBarriers.current.set('image', barrier);
    else privateBarriers.current.delete('image');
  }, []);
  const registerVideoDraft = useCallback((barrier: NavigationBarrier | null) => {
    if (barrier) privateBarriers.current.set('video', barrier);
    else privateBarriers.current.delete('video');
  }, []);
  const [videoReferenceRequest, setVideoReferenceRequest] = useState<{
    shotId: string; reference: DraftVideoReference; sequence: number;
  } | null>(null);
  const handledVideoReference = useRef(0);
  const taskMoreLock = useRef(false);
  const shotLocks = useRef(new Map<string, symbol>());
  const [lockedShots, setLockedShots] = useState<ReadonlySet<string>>(new Set());
  const mounted = useRef(false);
  const contextEpoch = useRef(0);
  const preparationEpoch = useRef(0);
  const adoptionEpoch = useRef(0);
  const contextKey = `${projectId}:${workspaceId}:${episodeId}`;
  const currentContext = useRef(contextKey);

  const {
    editing,
    editingSnapshot,
    page,
    pageRef,
    extraShots,
    removedShotIds,
    storyboardVersionFloor,
    detailLoading,
    detailError,
    setDetailRetry,
    unavailableDraftId,
    loading,
    setLoading,
    loadError,
    setLoadError,
    selectedShotId,
    selectedShotRef,
    initialSelectionPending,
    selectionEpoch,
    locateShot,
    moreLoading,
    storyboardRevision,
    setStoryboardRevision,
    setPage,
    getShot,
    setShot,
    selectShotId,
    mergeLoadedPage,
    restoreShotDraft,
    downloadShotDraft,
    downloadShotRecovery,
  } = useStoryboardCollection({
    projectId,
    workspaceId,
    episodeId,
      account,
    refreshToken,
    collectionShots,
    subject,
    selectSubject,
    shotLocks,
    context: { epoch: contextEpoch, isCurrent: isCurrentContext },
    setMessage,
  });
  const currentAccess = useRef({ readOnly, busy, loading, loadError });
  const { imageModelId, imageCapabilities, onResolvedImageModel, refreshCapabilities } =
    useShotImageCapabilities(value.models.storyboardImage, preparationEpoch);

  const collectionRequest = useRef<AbortController | null>(null);
  const refreshCollection = useCallback(async () => {
    collectionRequest.current?.abort();
    const controller = new AbortController(); collectionRequest.current = controller;
      setCollectionLoading(true);
      setCollectionError('');
      try {
        const items: ShotRead[] = [];
        let total = 0;
        let loadedVersion = '0';
        do {
          const result = await storyboardApi(projectId, workspaceId, episodeId).shots(controller.signal, false, items.length, 100);
          items.push(...result.items);
          total = result.total;
          loadedVersion = result.shots_version;
          if (!result.items.length) break;
        } while (items.length < total);
        if (!controller.signal.aborted && BigInt(loadedVersion) >= BigInt(storyboardVersionFloor.current)) {
          for (const shot of items) {
            if (getShot(shot.id) && !shotLocks.current.has(shot.id))
              setShot(restoreShotDraft(shot, loadedVersion), loadedVersion, false);
          }
          setCollectionShots(items);
        }
      } catch (cause) {
        if (!controller.signal.aborted) setCollectionError(errorMessage(cause));
      } finally {
        if (!controller.signal.aborted) setCollectionLoading(false);
      }
  }, [contextKey]);
  useEffect(() => { void refreshCollection(); return () => collectionRequest.current?.abort(); }, [refreshCollection, storyboardRevision, refreshToken, page?.shots_version]);
  useWorkbenchRefresh(`shots:grid:${episodeId}`, change => change.collections.some(item => item.kind === 'shots' && item.episodeId === episodeId), refreshCollection);


  useLayoutEffect(() => {
    mounted.current = true;
    currentContext.current = contextKey;
    setDeletingShotId(null);
    setDeleteNotice(null);
    setAssets([]);
    setAssetsLoading(true);
    setAssetsError('');
    setTasks([]);
    setTasksTotal(0);
    setTasksLoading(true);
    setTasksLoaded(false);
    setTasksError('');
    setCandidate(null);
    setMessage('');
    setBusy(false);
    setLockedShots(new Set());
    setTaskDetailId(null);
    setPreviewOpen(false);
    shotMutation.current = null;
    setMediaTab(sourceMedia ?? 'video');
    setVideoReferenceRequest(null);
    handledVideoReference.current = 0;
    return () => {
      mounted.current = false;
      contextEpoch.current++;
      preparationEpoch.current++;
      shotLocks.current.clear();
    };
  }, [contextKey]);

  useLayoutEffect(() => {
    currentAccess.current = { readOnly, busy, loading, loadError };
  });

  useLayoutEffect(() => {
    preparationEpoch.current++;
  }, [readOnly, value.models.storyboardImage, imageModelId]);

  useLayoutEffect(() => {
    adoptionEpoch.current++;
  }, [readOnly]);

  function isCurrentContext(epoch: number) {
    return mounted.current && currentContext.current === contextKey && contextEpoch.current === epoch;
  }

  function updateLocal(
    id: string,
    patch: Partial<
      Pick<
        ShotRead,
        'title' | 'shot_size' | 'script' | 'details' | 'duration_ms'
      >
    >,
  ) {
    const shot = getShot(id);
    if (
      !shot ||
      !isCurrentContext(contextEpoch.current) ||
      currentAccess.current.readOnly ||
      shotMutation.current ||
      shotLocks.current.has(id) ||
      shot.deleted_at
    )
      return;
    const next = { ...shot, ...patch };
    editing.ensure(shot);
    editing.edit(next);
    setShot(next);
  }

  async function saveShot(id: string): Promise<boolean> {
    if (currentAccess.current.readOnly) return false;
    const saved = await editing.flushShot(id);
    const resource = editing.get(id);
    if (saved && resource && mounted.current) setShot(resource.shot);
    return saved;
  }

  async function reloadShot(id: string, keepLocal = false) {
    if (shotLocks.current.has(id)) return;
    const epoch = contextEpoch.current,
      token = Symbol(id);
    shotLocks.current.set(id, token);
    setLockedShots(new Set(shotLocks.current.keys()));
    try {
      const resource = await editing.reload(id, keepLocal);
      const local = editing.get(id);
      if (resource && local && isCurrentContext(epoch)) {
        setShot(local.shot);
        setMessage('');
      }
    } catch (cause) {
      if (isCurrentContext(epoch)) setMessage(errorMessage(cause));
    } finally {
      if (shotLocks.current.get(id) === token) shotLocks.current.delete(id);
      if (isCurrentContext(epoch)) setLockedShots(new Set(shotLocks.current.keys()));
    }
  }

  async function prepareShot(
    id: string,
    purpose: 'generation' | 'adoption' = 'generation',
  ): Promise<PreparedShot | null> {
    const epoch = contextEpoch.current;
    // Adopting an existing image does not depend on the next generation model.
    // A native confirmation can restore window focus and refresh capabilities.
    const operationEpoch = purpose === 'adoption' ? adoptionEpoch : preparationEpoch;
    const preparation = operationEpoch.current;
    const access = currentAccess.current;
    const shot = getShot(id);
    if (
      !isCurrentContext(epoch) ||
      access.readOnly ||
      access.busy ||
      access.loading ||
      access.loadError ||
      !shot ||
      shot.deleted_at ||
      shotLocks.current.has(id)
    )
      return null;
    const token = Symbol(id);
    shotLocks.current.set(id, token);
    setLockedShots(new Set(shotLocks.current.keys()));
    const release = () => {
      if (shotLocks.current.get(id) !== token) return;
      shotLocks.current.delete(id);
      if (isCurrentContext(epoch)) setLockedShots(new Set(shotLocks.current.keys()));
    };
    try {
      return await prepareShotOperation({
        save: () => saveShot(id),
        local: () => getShot(id),
        read: () => api.shot(id),
        valid: () => {
          if (!isCurrentContext(epoch)) return false;
          const current = getShot(id);
          const valid =
            operationEpoch.current === preparation &&
            !currentAccess.current.readOnly &&
            !!current &&
            !current.deleted_at &&
            !editing.unsettledIds().has(id);
          if (!valid) setMessage('分镜或本集设置已变化，请核对后重新操作。未保存的输入仍保留。');
          return valid;
        },
        accept: (remote) => {
          setShot(remote);
        },
        changed: () => setMessage('分镜上下文、图片或设置已变化，已刷新当前分镜，请核对后重新操作。'),
        release,
      });
    } catch (cause) {
      if (isCurrentContext(epoch)) setMessage(errorMessage(cause));
      return null;
    }
  }

  async function flushAll() {
    if (!(await editing.flush())) return false;
    if (mounted.current)
      for (const id of editing.ids()) {
        const resource = editing.get(id);
        if (resource) setShot(resource.shot);
      }
    for (const barrier of privateBarriers.current.values())
      if (barrier.hasUnsettled() && !(await barrier.flush())) return false;
    return true;
  }

  useEffect(() => {
    const barrier: NavigationBarrier = {
      hasUnsettled: () =>
        [...privateBarriers.current.values()].some((barrier) => barrier.hasUnsettled()) ||
        shotLocks.current.size > 0 ||
        editing.hasUnsettled(),
      flush: async () =>
        shotLocks.current.size === 0 &&
        (await flushAll()) &&
        shotLocks.current.size === 0,
    };
    registerBarrier(barrier);
    return () => registerBarrier(null);
  });

  async function add() {
    const epoch = contextEpoch.current;
    const selection = selectionEpoch.current;
    const current = pageRef.current;
    if (!current || readOnly || busy || shotLocks.current.size || !(await flushAll()) || shotLocks.current.size) return;
    setBusy(true);
    setMessage('');
    const scope = `new-shot:${projectId}:${workspaceId}:${episodeId}`;
    try {
      const body = { shots_version: pageRef.current!.shots_version };
      const idempotencyKey = await requestAttempt(scope, body, attemptStorage());
      const result = await api.create(body.shots_version, idempotencyKey);
      clearAttempt(scope, attemptStorage());
      if (!isCurrentContext(epoch)) return;
      setShot(result.shot, result.shots_version);
      if (selectionEpoch.current === selection) {
        selectShotId(result.shot.id);
        selectSubject?.({
          type: 'shot',
          id: result.shot.id,
          label: `分镜 ${String(result.shot.position).padStart(2, '0')}`,
        });
        revealPanel?.();
        locateShot.current = result.shot.id;
      }
      setStoryboardRevision((revision) => revision + 1);
    } catch (cause) {
      if (isCurrentContext(epoch)) setMessage(errorMessage(cause));
    } finally {
      if (isCurrentContext(epoch)) setBusy(false);
    }
  }

  async function loadMoreTasks() {
    if (taskMoreLock.current || tasks.length >= tasksTotal) return;
    const epoch = contextEpoch.current;
    taskMoreLock.current = true;
    setTasksLoading(true);
    setTasksError('');
    try {
      const page = await generations.list({
        service_type: 'text',
        project_id: projectId,
        source_scene: 'script_shots',
        workspace_id: workspaceId,
        episode_id: episodeId,
        offset: tasks.length,
        limit: 20,
      });
      if (!isCurrentContext(epoch)) return;
      setTasks((current) => [
        ...current,
        ...page.items.filter((item) => !current.some((own) => own.generation_id === item.generation_id)),
      ]);
      setTasksTotal(page.total);
    } catch (cause) {
      if (isCurrentContext(epoch)) setTasksError(errorMessage(cause));
    } finally {
      taskMoreLock.current = false;
      if (isCurrentContext(epoch)) setTasksLoading(false);
    }
  }

  async function applyResult(mode: 'append' | 'replace') {
    if (!candidate || busy || readOnly || shotLocks.current.size) return;
    const source = candidate.source;
    if (source?.scene !== 'script_shots' || source.project_id !== projectId || source.workspace_id !== workspaceId || source.episode_id !== episodeId) {
      setMessage('该结果的原始工作台或分集无法核实，未采用。'); return;
    }
    if (mode === 'replace' && !(await confirmAction('替换本集分镜？现有镜头将移出当前分镜表，媒体与生成历史保留。', { className: 'standard-creation-dialog' }))) return;
    setBusy(true); setMessage('');
    try {
      if (!(await writingSession.flush()) || !(await flushAll())) return;
      const episode = writingSession.getSnapshot().value;
      const current = await api.shots();
      if (!episode) return;
      const result = await api.apply(candidate.generation_id, { mode, row_version: episode.row_version, shots_version: current.shots_version, confirm_replace: mode === 'replace' });
      storyboardVersionFloor.current = result.after_shots_version;
      for (const id of editing.ids()) editing.forget(id);
      extraShots.current.clear(); setPage(null); selectShotId(null); selectSubject?.(null);
      await writingSession.load(true);
      setStoryboardRevision((revision) => revision + 1); setTaskRevision((revision) => revision + 1); setCandidate(null);
    } catch (cause) { setMessage(errorMessage(cause)); }
    finally { setBusy(false); }
  }

  const selectedShot = selectedShotId ? getShot(selectedShotId) : undefined;
  useEffect(() => {
    if (selectedShot && subject?.id === selectedShot.id)
      selectSubject?.({
        type: 'shot',
        id: selectedShot.id,
        label: `分镜 ${String(selectedShot.position).padStart(2, '0')}`,
        revision: selectedShot.row_version,
      });
  }, [selectedShot?.id, selectedShot?.position, selectedShot?.row_version, subject?.id, selectSubject]);
  const selectionDisabled = loading || !!loadError || moreLoading || deletingShotId !== null;

  async function selectShot(id: string) {
    if (selectionDisabled) return;
    const loaded = collectionShots.find((shot) => shot.id === id);
    if (loaded && !getShot(id)) setShot(loaded);
    const epoch = contextEpoch.current;
    const selection = selectionEpoch.current;
    if (!(await flushAll())) return;
    if (!isCurrentContext(epoch) || selectionEpoch.current !== selection) return;
    selectShotId(id);
    const shot = getShot(id);
    if (shot)
      selectSubject?.({
        type: 'shot',
        id,
        label: `分镜 ${String(shot.position).padStart(2, '0')}`,
        revision: shot.row_version,
      });
    revealPanel?.();
    setDetailOpen(true);
  }

  useEffect(() => { if (subject?.type === 'shot') { setDetailOpen(true); revealPanel?.(); } }, [subject?.type, subject?.id]);
  useEffect(() => {
    if (sourceMedia) setMediaTab(sourceMedia);
  }, [sourceMedia]);
  const { mutateShot, deleteShot } = createShotMutations({
    api,
    collection: {
      pageRef,
      getShot,
      setPage,
      setShot,
      mergeLoadedPage,
      restoreShotDraft,
      removedShotIds,
      storyboardVersionFloor,
      extraShots,
      editing,
    },
    selection: { selectedShotRef, selectionEpoch, selectShotId, selectSubject },
    lifecycle: { contextEpoch, isCurrentContext, currentAccess },
    locks: { shotMutation, shotLocks },
    state: { setBusy, setMessage, setDeletingShotId, setDeleteNotice, setLoading, setLoadError, setStoryboardRevision },
    flushAll,
  });

  async function refreshShot(id: string) {
    const epoch = contextEpoch.current;
    try { const shot = await api.shot(id); if (isCurrentContext(epoch)) setShot(shot); }
    catch (cause) { if (isCurrentContext(epoch)) setMessage(errorMessage(cause)); }
  }
  async function generateStoryboard(options: { modelId: string; durationMs: number; instructions: string }) {
    if (!(await writingSession.flush()) || !(await flushAll())) return;
    const episode = writingSession.getSnapshot().value;
    if (!episode?.script.trim()) { setMessage('请先完成本集正文。'); return; }
    await generation.submit({ config_id: options.modelId,
      source: { scene: 'script_shots', project_id: projectId, workspace_id: workspaceId, episode_id: episodeId, row_version: episode.row_version },
      storyboard: { average_shot_duration_ms: options.durationMs }, instructions: options.instructions, parameters: {} });
  }
  const renderShotActions = (origin: 'main' | 'history') => (
    <StoryboardShotActions readOnly={readOnly} selectedShot={selectedShot}
      total={page?.total ?? null} open={actionsOrigin === origin} selectionDisabled={selectionDisabled}
      mediaLabel={mediaTab === 'image' ? '图片' : '视频'} hasMedia={!!(mediaTab === 'image' ? selectedShot?.image : selectedShot?.video)}
      mediaDisabled={selectedDisabled} onUpload={() => {
        pendingUpload.current = mediaActions.current.get(mediaTab)?.upload;
        if (artworkInput.current) { artworkInput.current.accept = mediaTab === 'image' ? 'image/png,image/jpeg,image/webp' : 'video/*'; artworkInput.current.click(); }
      }} onWithdraw={() => void mediaActions.current.get(mediaTab)?.withdraw()}
      onAssets={() => { if (selectedShot) setAssetsShot(selectedShot); }}
      triggerRef={actionsTrigger} onOpenChange={(open) => setActionsOrigin(open ? origin : null)}
      onAction={(action) => { setActionsOrigin(null); if (selectedShot) void mutateShot(selectedShot.id, action); }} />
  );
  const viewByShot = useRef(new Map<string, 'image' | 'video'>());
  useEffect(() => {
    setActionsOrigin(null);
    setMediaHistoryOpen(null);
    setMediaTab(viewByShot.current.get(selectedShotId ?? '') ?? sourceMedia ?? 'video');
  }, [selectedShotId]);
  function changeMedia(tab: 'image' | 'video') {
    if (selectedShotId) viewByShot.current.set(selectedShotId, tab);
    setMediaTab(tab);
  }
  const availableReferences = useMemo(() => assets.filter((asset) => asset.media_id && asset.image?.url)
    .map((asset) => ({ media_id: asset.media_id!, name: asset.name, url: asset.image!.url })), [assets]);
  const shotInformation = selectedShot ? <ShotInformation shot={selectedShot} reloading={lockedShots.has(selectedShot.id)}
    disabled={readOnly || busy || lockedShots.has(selectedShot.id)} onChange={(patch) => updateLocal(selectedShot.id, patch)}
    hasPrevious={editing.hasPrevious(selectedShot.id)} status={editing.status(selectedShot.id)}
    onDownloadRecovery={() => downloadShotRecovery(selectedShot.id)}
    onRetry={() => editing.retry()} onReload={(keep) => reloadShot(selectedShot.id, keep)} /> : null;
  const allShots = collectionShots.filter((shot) => !removedShotIds.current.has(shot.id))
    .map((shot) => getShot(shot.id) ?? shot).sort((left, right) => left.position - right.position);
  const visibleShots = allShots.filter((shot) =>
    (!search.trim() || `${shot.position} ${shot.title ?? ''} ${shot.script}`.toLowerCase().includes(search.trim().toLowerCase())) &&
    (filter === 'all' || (filter === 'image' ? !shot.image : !shot.video)));
  useEffect(() => {
    if (!initialSelectionPending.current || loading || loadError || !page || selectedShotRef.current || subject?.type === 'shot') return;
    const first = page.items[0];
    if (first) { selectShotId(first.id); selectSubject?.({ type: 'shot', id: first.id, label: `分镜 ${String(first.position).padStart(2, '0')}`, revision: first.row_version }); }
  }, [page, loading, loadError, subject?.id]);

  async function reorderShots(id: string, target: string) {
    if (readOnly || busy || collectionLoading || collectionError || shotLocks.current.size || !(await flushAll())) return;
    const ids = allShots.map((shot) => shot.id);
    const from = ids.indexOf(id), to = ids.indexOf(target);
    if (from < 0 || to < 0 || from === to || !pageRef.current) return;
    ids.splice(to, 0, ...ids.splice(from, 1));
    setBusy(true);
    try { await api.order(pageRef.current.shots_version, ids); setStoryboardRevision((revision) => revision + 1); }
    catch (cause) { setMessage(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  const clearFilter = () => { setSearch(''); setFilter('all'); };
  const openHistory = () => { setHistoryOpen(true); setCandidate(null); setTaskRevision((revision) => revision + 1); };
  const openPreview = () => {
    document.querySelectorAll<HTMLVideoElement>('.storyboardResultMain video').forEach((video) => video.pause());
    setPreviewOpen(true);
  };
  const selectedDisabled = readOnly || busy || !!selectedShot && (lockedShots.has(selectedShot.id) || ['error', 'conflict'].includes(editing.status(selectedShot.id) ?? ''));
  async function saveAssets(assetIds: string[]) {
    if (!assetsShot) return false;
    const prepared = await prepareShot(assetsShot.id, 'adoption');
    if (!prepared?.isCurrent()) { prepared?.release(); return false; }
    try {
      const saved = await api.assets(assetsShot.id, prepared.shot.row_version, assetIds);
      if (!prepared.isCurrent()) return false;
      editing.accept(saved);
      setShot(saved);
      setStoryboardRevision((revision) => revision + 1);
      return true;
    } finally { prepared.release(); }
  }
  return <div className="storyboard-workspace">
    <input ref={artworkInput} type="file" hidden onChange={(event) => {
      const file = event.target.files?.[0]; event.target.value = ''; if (file) void pendingUpload.current?.(file);
    }} />
    {generation.error && <Alert type="warning" message={generation.error} action={<>
      {generation.uncertain && <><Button loading={generation.busy} onClick={() => void generation.resolve()}>核对原拆分请求</Button><Button disabled={generation.busy} onClick={() => void generation.resolve(true)}>按原请求重试</Button></>}
      <Button onClick={generation.download}>下载原请求记录</Button>
      {generation.blocked && <><Button onClick={generation.reread}>重新读取记录</Button><Button onClick={() => void generation.clearBlocked()}>清理损坏记录</Button></>}
    </>} />}
    {deleteNotice && <Alert type={deleteNotice.type} title="分镜删除" noticeKey={`shot:${deleteNotice.id}:delete`}
      message={deleteNotice.message} description={deleteNotice.description} action={<Button onClick={() => setStoryboardRevision((revision) => revision + 1)}>重新加载列表</Button>} />}
    {message && <Alert type={feedbackType(message)} message={message} action={unavailableDraftId ? <Button onClick={downloadShotDraft}>下载分镜草稿</Button> : undefined} />}
    {detailError && <Alert type="error" message={'分镜详情加载失败：' + detailError} action={<Button onClick={() => setDetailRetry((revision) => revision + 1)}>重新加载详情</Button>} />}
    {assetsError && <Alert type="error" message={'素材加载失败：' + assetsError} action={<Button onClick={() => setAssetsRevision((revision) => revision + 1)}>重新加载素材</Button>} />}
    {(loadError || collectionError) && <Alert type="error" message={loadError || collectionError} action={<Button onClick={() => setStoryboardRevision((revision) => revision + 1)}>重新加载分镜</Button>} />}
    <CreationEditorSlot stage="storyboard">
      <ResourceCollection title="分镜工作区" mode="grid" selectable={false} selectedIds={selectedShotId ? [selectedShotId] : []} onToggle={() => {}}
        detailOpen={detailOpen} onCloseDetail={() => { void (async () => { if (await flushAll()) setDetailOpen(false); })(); }}
        onOpen={(id) => { void selectShot(id); }}
        items={visibleShots.map((shot) => ({ id: shot.id, label: `${String(shot.position).padStart(2, '0')} · ${shot.title || '未命名分镜'}`,
          selectionLabel: `选择分镜 ${shot.position}`, description: [shot.script, shot.generation_settings?.prompt_summary].filter(Boolean).join(' · '), image: shot.image?.url ?? null,
          status: [`${shot.duration_ms / 1000} 秒 · 分镜图：${shot.image ? shot.image.is_stale ? '待更新' : '已生成' : '未生成'}`, `视频：${shot.video ? shot.video.is_stale ? '待更新' : '已生成' : '未生成'}`] }))}
        toolbar={<span className="storyboardScope">第 {String(episodePosition).padStart(2, '0')} 集<span>{allShots.length} 个镜头</span></span>}>
        <div className="standard-storyboard-panel storyboardView storyboardProduction">
          <StoryboardEditorHeader selectedShot={selectedShot} disabled={selectedDisabled}
            onTitleChange={(title) => { if (selectedShot) updateLocal(selectedShot.id, { title }); }}>
            <div className="storyboardMediaTabs" role="tablist" aria-label="镜头制作视图">
              {(['video', 'image'] as const).map((tab) => <button type="button" key={tab} role="tab" id={`shot-${tab}-tab`}
                aria-selected={mediaTab === tab} aria-controls={`shot-${tab}-panel`} tabIndex={mediaTab === tab ? 0 : -1}
                onKeyDown={(event) => {
                  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                  event.preventDefault();
                  const next = event.key === 'Home' ? 'video' : event.key === 'End' ? 'image' : tab === 'video' ? 'image' : 'video';
                  changeMedia(next);
                  document.getElementById(`shot-${next}-tab`)?.focus();
                }} onClick={() => changeMedia(tab)}>{tab === 'video' ? '视频' : '分镜图'}</button>)}
            </div>
            <div className="storyboardEditorActions"><Button type="text" icon={<History size={15} />}
              disabled={!selectedShot} onClick={() => setMediaHistoryOpen(mediaTab)}>生成记录</Button>{renderShotActions('main')}</div>
          </StoryboardEditorHeader>
          {selectedShot ? <div className="storyboardResultBody">
            <div className="storyboardResultMain">
              <div role="tabpanel" id="shot-video-panel" aria-labelledby="shot-video-tab" hidden={mediaTab !== 'video'}>
                <ShotVideoCandidates key={selectedShot.id} projectId={projectId} onMediaActions={registerVideoActions} assets={assets} assetsReady={!assetsLoading && !assetsError} referenceRequest={videoReferenceRequest}
                  handledReference={handledVideoReference} active={mediaTab === 'video'}
                  historyOpen={mediaHistoryOpen === 'video'} onHistoryOpenChange={(open) => setMediaHistoryOpen(open ? 'video' : null)}
                  registerBarrier={registerVideoDraft} shot={selectedShot} disabled={selectedDisabled}
                  onTextChange={(script) => updateLocal(selectedShot.id, { script })}
                  onDurationChange={(duration_ms) => updateLocal(selectedShot.id, { duration_ms })}
                  model={value.models.video} onModelChange={(id) => onChange({ ...value, models: { ...value.models, video: id } })}
                  prepareShot={() => prepareShot(selectedShot.id, 'adoption')} onChanged={() => void refreshShot(selectedShot.id)} />
              </div>
              <div role="tabpanel" id="shot-image-panel" aria-labelledby="shot-image-tab" hidden={mediaTab !== 'image'}>
                <ShotImageCandidates key={selectedShot.id} projectId={projectId} onMediaActions={registerImageActions} assets={assets} assetsReady={!assetsLoading && !assetsError}
                  active={mediaTab === 'image'}
                  historyOpen={mediaHistoryOpen === 'image'} onHistoryOpenChange={(open) => setMediaHistoryOpen(open ? 'image' : null)}
                  availableReferences={availableReferences} registerBarrier={registerImageDraft}
                  modelSelection={value.models.storyboardImage} onModelChange={(id) => onChange({ ...value, models: { ...value.models, storyboardImage: id } })}
                  onResolvedModel={onResolvedImageModel} shot={selectedShot} disabled={selectedDisabled} modelId={imageModelId}
                  capabilities={imageCapabilities} onRefreshCapabilities={refreshCapabilities}
                  prepareShot={(purpose) => prepareShot(selectedShot.id, purpose)} onChanged={() => void refreshShot(selectedShot.id)}
                  onUseForVideo={(mediaId) => { setVideoReferenceRequest((current) => ({ shotId: selectedShot.id,
                    reference: { type: 'shot_image', media_id: mediaId }, sequence: (current?.sequence ?? 0) + 1 })); changeMedia('video'); }} />
              </div>
            </div>
            <ShotInfoPanel shot={selectedShot} information={shotInformation} onImage={() => changeMedia('image')} />
          </div> : <div className="storyboardEmpty"><Clapperboard size={36} strokeWidth={1.3} /><span>{detailLoading || loading ? '正在载入镜头…' : '开始制作这一集'}</span>
            {!loading && <div><Button disabled={readOnly || busy} onClick={() => void add()}>新增镜头</Button><Button type="primary" disabled={readOnly || busy || !currentScript.trim()} onClick={() => setGenerateOpen(true)}>从正文生成分镜</Button></div>}</div>}
        </div>
      </ResourceCollection>
    </CreationEditorSlot>
    <section className={`standard-storyboard-list resource-view-${view}`} aria-label="分镜创作区域">
      <header className="storyboard-editor-heading"><h3>分镜表 <span className="shotCount">{allShots.length}</span></h3>
        <div className="storyboard-heading-actions"><ResourceViewToggle value={view} onChange={setView} options={['list', 'grid']} />
          <Button type="text" aria-label="查看分镜拆分记录" title="分镜拆分记录" icon={<History size={16} />} onClick={openHistory} />
          <Button type="text" aria-label="分镜预览" title="分镜预览" icon={<MonitorPlay size={16} />}
            disabled={collectionLoading || !!collectionError} onClick={openPreview} /></div></header>
      <div className="standard-storyboard-filters"><Input prefix={<Icon name="search" size={14} />} aria-label="搜索镜头" value={search}
        placeholder="搜索镜头" allowClear onChange={(event) => setSearch(event.target.value)} />
        <div className="storyboardFilterTabs" aria-label="镜头筛选">{([{ key: 'all', label: '全部' }, { key: 'video', label: '缺视频' }, { key: 'image', label: '缺图' }] as const)
          .map((item) => <button type="button" key={item.key} aria-pressed={filter === item.key} onClick={() => setFilter(item.key)}>{item.label}</button>)}</div></div>
      <StoryboardShotList shots={visibleShots} loading={collectionLoading} selectedId={selectedShotId} disabled={selectionDisabled || busy}
        readOnly={readOnly} onSelect={(id) => { void selectShot(id); }} onDelete={(id) => void deleteShot(id)}
        onReorder={(id, target) => void reorderShots(id, target)} onClearFilter={clearFilter} deletingId={deletingShotId} />
      <div className="storyboardCreateActions"><Button type="text" icon={<Plus size={15} />} disabled={readOnly || busy || loading || !!loadError}
        onClick={() => { clearFilter(); void add(); }}>新增镜头</Button>
        <Tooltip title={!currentScript.trim() ? '请先完成本集正文' : undefined}><span><Button type="text" icon={<WandSparkles size={15} />}
          disabled={readOnly || busy || !currentScript.trim()} onClick={() => setGenerateOpen(true)}>从正文生成</Button></span></Tooltip></div>
    </section>
    {generateOpen && <StoryboardGenerateDialog episodePosition={episodePosition} script={currentScript} existingCount={page?.total ?? 0}
      model={value.models.storyboardText} onModel={(id) => onChange({ ...value, models: { ...value.models, storyboardText: id } })}
      onClose={() => setGenerateOpen(false)} onGenerate={generateStoryboard} error={generation.error} blocked={generation.uncertain || generation.blocked} />}
    {previewOpen && <StoryboardPreviewDialog projectId={projectId} workspaceId={workspaceId} episodeId={episodeId} episodePosition={episodePosition} initialShots={allShots} onClose={() => setPreviewOpen(false)} />}
    {assetsShot && <ShotAssetsDialog shot={assetsShot} assets={assets} loading={assetsLoading} error={assetsError}
      onRetry={() => setAssetsRevision((revision) => revision + 1)} onSave={saveAssets} onClose={() => setAssetsShot(null)} />}
    {historyOpen && <StoryboardHistory projectId={projectId} busy={busy} candidate={candidate} setCandidate={setCandidate} readOnly={readOnly}
      loading={loading} loadError={loadError} hasPage={!!page} message={message} setMessage={setMessage} applyResult={applyResult}
      tasksLoading={tasksLoading} tasks={tasks} tasksError={tasksError} setTaskRevision={setTaskRevision} tasksLoaded={tasksLoaded}
      setTaskDetailId={setTaskDetailId} tasksTotal={tasksTotal} loadMoreTasks={loadMoreTasks}
      setActionsOrigin={setActionsOrigin} setHistoryOpen={setHistoryOpen} />}
    {taskDetailId && <TaskDetail presentation="standard-creation" id={taskDetailId} onClose={() => setTaskDetailId(null)}
      onChanged={() => setTaskRevision((revision) => revision + 1)} onCreated={(task) => { setTaskDetailId(task.generation_id); setTaskRevision((revision) => revision + 1); }} />}
  </div>;
}

function ShotAssetsDialog({ shot, assets, loading, error, onRetry, onSave, onClose }: {
  shot: ShotRead;
  assets: AssetRead[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSave: (ids: string[]) => Promise<boolean>;
  onClose: () => void;
}) {
  const [ids, setIds] = useState(shot.asset_ids);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  async function save() {
    setBusy(true); setMessage('');
    try {
      if (await onSave(ids)) onClose();
      else setMessage('镜头尚未保存，请核对后重试。');
    } catch (cause) { setMessage(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  return <Dialog title="关联资产" className="standard-creation-dialog shotAssetsDialog" canClose={!busy} onClose={onClose}>
    <div className="production-dialog-section">
      {error ? <Alert type="error" message={error} action={<Button onClick={onRetry}>重试</Button>} /> :
        loading ? <Skeleton active paragraph={{ rows: 3 }} /> : assets.length ?
          <Checkbox.Group className="shotAssetsOptions" aria-label="镜头关联资产" value={ids} disabled={busy}
            options={assets.map((asset) => ({ value: asset.id, label: asset.name }))} onChange={setIds} /> : <p>暂无资产</p>}
      {message && <Alert type="error" message={message} />}
    </div>
    <div className="production-dialog-footer"><Button disabled={busy} onClick={onClose}>取消</Button>
      <Button type="primary" loading={busy} disabled={loading || !!error} onClick={() => void save()}>保存关联</Button></div>
  </Dialog>;
}
