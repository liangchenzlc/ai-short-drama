import { BusyButton } from '@host/shared/ui/busyButton';
import { useWorkbenchRefresh } from '@host/features/creation/workspace/sync/workbenchSync';
import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { assetReferenceImage, assetReferenceName } from '@host/features/creation/assets/images/asset-prompt-references';
import { WorkbenchCollection, type WorkbenchItem } from '@host/features/creation/shared/resource-view/workbenchCollection';
import { useResourceView } from '@host/features/creation/shared/resource-view/ResourceViewToggle';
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
import { StoryboardPreviewDialog } from '@host/features/creation/storyboard/preview/storyboardPreviewDialog';
import { useStoryboardAssets } from '@host/features/creation/storyboard/references/useStoryboardAssets';
import { useStoryboardCollection } from '@host/features/creation/storyboard/sessions/useStoryboardCollection';
import { ShotVideoCandidates } from '@host/features/creation/storyboard/videos/ShotVideoCandidates';
import { StoryboardEditorHeader } from '@host/features/creation/storyboard/workbench/views/StoryboardEditorHeader';
import { StoryboardShotActions } from '@host/features/creation/storyboard/workbench/views/StoryboardShotActions';
import { useCreationControls } from '@host/features/creation/workspace/layout/CreationWorkspace';
import '@host/features/creation/workspace/layout/refinement.css';
import { TaskDetail } from '@host/features/generations/tasks/TaskDetail';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { confirmAction } from '@host/shared/ui/confirm';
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
import { Alert as InlineAlert, Button, Checkbox, Skeleton, Tooltip } from 'antd';
import { ArrowLeft, Clapperboard, History, MonitorPlay, Plus, WandSparkles } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ShotInfoPanel } from '../editor/shotInfoPanel';
import './storyboardResult.css';

/** 保存、切镜头、采用与离页共享版本围栏和锁；子视图只接收事件，不另建编辑状态。 */
export function StoryboardWorkspace(props: StoryboardWorkspaceProps) {
  if (!props.episodeId || !props.writingSession) return <div className="storyboard-workspace"><div className="storyboardEmpty"><Clapperboard size={24} strokeWidth={1.5} /><span>请先添加分集</span></div></div>;
  return <EpisodeStoryboard {...props} episodeId={props.episodeId} writingSession={props.writingSession} />;
}

function EpisodeStoryboard({
  value,
  readOnly,
  onChange,
  projectId,
  episodePosition,
  currentScript,
  workspaceId,
  episodeId,
  writingSession,
  registerBarrier,
  refreshToken = 0,
  sourceMedia,
  directorPick,
  directorVideo,
}: StoryboardWorkspaceProps & { episodeId: string; writingSession: NonNullable<StoryboardWorkspaceProps['writingSession']> }) {
  const api = storyboardApi(projectId, workspaceId, episodeId);
  const { user } = useAuth();
  const account = user?.id ?? 'anonymous';
  const [view, setView] = useResourceView('storyboard');
  const { subject, selectSubject } = useCreationControls('storyboard');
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
  const [mediaHistoryOpen, setMediaHistoryOpen] = useState(false);
  const [imageHistoryOpen, setImageHistoryOpen] = useState(false);
  const [imageShotId, setImageShotId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('all');

  const privateBarriers = useRef(new Map<string, NavigationBarrier>());
  const [generateOpen, setGenerateOpen] = useState(false);
  const registerGeneration = useCallback((barrier: NavigationBarrier | null) => {
    if (barrier) privateBarriers.current.set('storyboard', barrier);
    else privateBarriers.current.delete('storyboard');
  }, []);
  const videoActions = useRef<{ upload: (file: File) => Promise<void>; withdraw: () => Promise<void> } | null>(null);
  const registerVideoActions = useCallback((actions: typeof videoActions.current) => { videoActions.current = actions; }, []);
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
    selectionEpoch,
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
    refreshShot,
  } = useStoryboardCollection({
    projectId,
    workspaceId,
    episodeId,
      account,
    refreshToken,
    subject,
    selectSubject,
    shotLocks,
    context: { epoch: contextEpoch, isCurrent: isCurrentContext },
    setMessage,
  });
  // Keep the first shot page ahead of background reads; direct detail/history still loads on demand.
  const listSettled = !!page || !loading;
  const {
    assets,
    setAssets,
    assetsLoading,
    setAssetsLoading,
    assetsError,
    setAssetsError,
    setAssetsRevision
  } =
    useStoryboardAssets(projectId, workspaceId, refreshToken, listSettled || subject?.type === 'shot');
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
  } = useStoryboardTasks(projectId, workspaceId, episodeId, listSettled || historyOpen);
  const submitted = useCallback(() => { setTaskRevision((revision) => revision + 1); setGenerateOpen(false); }, []);
  const generation = useStoryboardGeneration({ projectId, workspaceId, episodeId, account }, submitted, registerGeneration);
  const currentAccess = useRef({ readOnly, busy, loading, loadError });
  const { imageModelId, imageCapabilities, onResolvedImageModel, refreshCapabilities } =
    useShotImageCapabilities(value.models.storyboardImage, preparationEpoch);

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
    setImageShotId(null);
    setImageHistoryOpen(false);
    setBusy(false);
    setLockedShots(new Set());
    setTaskDetailId(null);
    setPreviewOpen(false);
    shotMutation.current = null;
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
  const selectionDisabled = (loading && !page) || !!loadError || deletingShotId !== null;

  async function selectShot(id: string) {
    if (selectionDisabled || selectedShotId === id) return;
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
  }

  async function closeDetail() {
    if (shotLocks.current.size || !(await flushAll())) return;
    setImageShotId(null);
    selectShotId(null);
    selectSubject(null);
  }
  useEffect(() => {
    if (subject?.type !== 'shot') return;
    if (sourceMedia === 'image') setImageShotId(subject.id);
  }, [sourceMedia, subject?.type, subject?.id]);
  const { mutateShot, deleteShot } = createShotMutations({
    api,
    collection: {
      pageRef,
      getShot,
      setPage,
      mergeLoadedPage,
      removedShotIds,
      storyboardVersionFloor,
      extraShots,
      editing,
    },
    selection: { selectedShotRef, selectShotId, selectSubject },
    lifecycle: { contextEpoch, isCurrentContext, currentAccess },
    locks: { shotMutation, shotLocks },
    state: { setBusy, setMessage, setDeletingShotId, setDeleteNotice, setLoading, setLoadError, setStoryboardRevision },
    flushAll,
  });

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
      canReorder={canReorder} total={page?.total ?? null} open={actionsOrigin === origin} selectionDisabled={selectionDisabled}
      mediaLabel="视频" hasMedia={!!selectedShot?.video}
      mediaDisabled={selectedDisabled} onUpload={() => {
        pendingUpload.current = videoActions.current?.upload;
        artworkInput.current?.click();
      }} onWithdraw={() => void videoActions.current?.withdraw()}
      onAssets={() => { if (selectedShot) setAssetsShot(selectedShot); }}
      triggerRef={actionsTrigger} onOpenChange={(open) => setActionsOrigin(open ? origin : null)}
      onAction={(action) => { setActionsOrigin(null); if (selectedShot) void moveShot(selectedShot, action); }} />
  );
  useEffect(() => {
    setActionsOrigin(null);
    setMediaHistoryOpen(false);
  }, [selectedShotId]);
  useEffect(() => {
    if (directorVideo?.shotId === selectedShotId) setMediaHistoryOpen(true);
  }, [directorVideo, selectedShotId]);
  async function closeImageDialog(mediaId?: string) {
    if (shotLocks.current.size || !(await flushAll())) return;
    setImageHistoryOpen(false);
    setImageShotId(null);
    if (mediaId && selectedShotId) setVideoReferenceRequest(current => ({ shotId: selectedShotId,
      reference: { type: 'shot_image', media_id: mediaId }, sequence: (current?.sequence ?? 0) + 1 }));
  }
  const availableReferences = useMemo(() => assets.map(assetReferenceImage).filter((image) => image !== null), [assets]);
  const hasOldSource = (shot: ShotRead) =>
    currentScript !== undefined && !!shot.source_excerpt.trim() && !currentScript.includes(shot.source_excerpt);
  const shotInformation = selectedShot ? <ShotInformation shot={selectedShot} oldSource={hasOldSource(selectedShot)} reloading={lockedShots.has(selectedShot.id)}
    disabled={readOnly || busy || lockedShots.has(selectedShot.id)} onChange={(patch) => updateLocal(selectedShot.id, patch)}
    hasPrevious={editing.hasPrevious(selectedShot.id)} status={editing.status(selectedShot.id)}
    onDownloadRecovery={() => downloadShotRecovery(selectedShot.id)}
    onRetry={() => editing.retry()} onReload={(keep) => reloadShot(selectedShot.id, keep)} /> : null;
  const allShots = (page?.items ?? []).filter(shot => !shot.deleted_at);
  const keyword = search.trim().toLowerCase();
  const canReorder = filter === 'all' && !keyword && !readOnly && !selectionDisabled && !busy && !loading;
  const visibleShots = allShots.filter(shot =>
    (!keyword || `${String(shot.position).padStart(2, '0')} ${shot.title ?? ''} ${shot.script}`.toLowerCase().includes(keyword)) &&
    (filter === 'all' || (filter === 'made') === !!(shot.video || shot.has_video)));
  function galleryItem(shot: ShotRead): WorkbenchItem {
    const position = String(shot.position).padStart(2, '0');
    return { id: shot.id, title: shot.title || '未命名镜头', number: position, label: `选择分镜 ${position}`,
      description: shot.script, image: shot.image?.url, video: shot.video?.url,
      status: `${shot.video || shot.has_video ? '已制作' : '未制作'}${hasOldSource(shot) ? ' · 旧来源' : ''}`, duration: `${shot.duration_ms / 1000} 秒` };
  }
  function moveShot(shot: ShotRead, action: 'up' | 'down') {
    const index = allShots.findIndex(item => item.id === shot.id);
    const target = allShots[index + (action === 'up' ? -1 : 1)];
    if (canReorder && target) return mutateShot(shot.id, target.id);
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
    <input ref={artworkInput} type="file" accept="video/*" hidden onChange={(event) => {
      const file = event.target.files?.[0]; event.target.value = ''; if (file) void pendingUpload.current?.(file);
    }} />
    {generation.error && <Alert type="warning" message={generation.error} action={<>
      {generation.uncertain && <><BusyButton loading={generation.busy} onClick={() => void generation.resolve()}>核对原拆分请求</BusyButton><Button disabled={generation.busy} onClick={() => void generation.resolve(true)}>按原请求重试</Button></>}
      <Button onClick={generation.download}>下载原请求记录</Button>
      {generation.blocked && <><Button onClick={generation.reread}>重新读取记录</Button><Button onClick={() => void generation.clearBlocked()}>清理损坏记录</Button></>}
    </>} />}
    {deleteNotice && <Alert type={deleteNotice.type} title="分镜删除" noticeKey={`shot:${deleteNotice.id}:delete`}
      message={deleteNotice.message} description={deleteNotice.description} action={<Button onClick={() => setStoryboardRevision((revision) => revision + 1)}>重新加载列表</Button>} />}
    {message && <Alert type={feedbackType(message)} message={message} action={unavailableDraftId ? <Button onClick={downloadShotDraft}>下载分镜草稿</Button> : undefined} />}
    {detailError && <Alert type="error" scope="read" message={'分镜详情加载失败：' + detailError} action={<Button onClick={() => setDetailRetry((revision) => revision + 1)}>重新加载详情</Button>} />}
    {assetsError && <Alert type="error" scope="read" message={'素材加载失败：' + assetsError} action={<Button onClick={() => setAssetsRevision((revision) => revision + 1)}>重新加载素材</Button>} />}
    <WorkbenchCollection title="分镜" items={visibleShots.map(galleryItem)}
      loadFailure={loadError && <InlineAlert type="error" message={'分镜加载失败：' + loadError}
        action={<Button onClick={() => setStoryboardRevision((revision) => revision + 1)}>重新加载分镜</Button>} />}
      selected={!directorPick && selectedShotId ? selectedShot ? galleryItem(selectedShot) : { id: selectedShotId, title: '分镜', status: '' } : null}
      pick={directorPick}
      view={view} onView={setView} query={search} onQuery={setSearch} filter={filter} onFilter={setFilter}
      filters={[{ key: 'all', label: '全部' }, { key: 'made', label: '已制作' }, { key: 'unmade', label: '未制作' }]}
      loading={loading} disabled={selectionDisabled || busy} onOpen={id => void selectShot(id)}
      onRemove={readOnly ? undefined : id => void deleteShot(id)} onReorder={canReorder ? (id, target) => void mutateShot(id, target) : undefined}
      actions={<>
        <Button type="text" aria-label="查看分镜拆分记录" title="分镜拆分记录" icon={<History size={16} />} onClick={openHistory} />
        <Button type="text" aria-label="分镜预览" title="分镜预览" icon={<MonitorPlay size={16} />} disabled={loading || !!loadError} onClick={openPreview} />
        {!readOnly && <>
          <Tooltip title={!currentScript?.trim() ? '请先完成本集正文' : '从正文生成分镜'}><Button type="text"
            aria-label="从正文生成分镜" icon={<WandSparkles size={16} />} disabled={busy || !currentScript?.trim()} onClick={() => setGenerateOpen(true)} /></Tooltip>
          <Button type="primary" icon={<Plus size={16} />} disabled={busy || loading || !!loadError}
            onClick={() => { clearFilter(); void add(); }}>新增镜头</Button>
        </>}
      </>} detail={
        <div className="storyboardProduction">
          <StoryboardEditorHeader key={`header:${selectedShotId}`} selectedShot={selectedShot} disabled={selectedDisabled}
            back={<Button type="text" data-workbench-back aria-label="返回分镜" icon={<ArrowLeft size={16} />} onClick={() => void closeDetail()} />}
            onTitleChange={title => { if (selectedShot) { updateLocal(selectedShot.id, { title }); void saveShot(selectedShot.id); } }}>
            {selectedShot && <div className="storyboardEditorActions">
              <Button type="text" icon={<History size={16} />} onClick={() => setMediaHistoryOpen(true)}>生成记录</Button>
              {renderShotActions('main')}
            </div>}
          </StoryboardEditorHeader>
          {selectedShot ? <ShotVideoCandidates key={selectedShot.id} projectId={projectId} onMediaActions={registerVideoActions}
            assets={assets} assetsReady={!assetsLoading && !assetsError} referenceRequest={videoReferenceRequest} handledReference={handledVideoReference}
            locateVideoId={directorVideo?.shotId === selectedShotId ? directorVideo?.mediaId : undefined}
            historyOpen={mediaHistoryOpen} onHistoryOpenChange={setMediaHistoryOpen} registerBarrier={registerVideoDraft}
            shot={selectedShot} disabled={selectedDisabled}
            onDurationChange={duration_ms => updateLocal(selectedShot.id, { duration_ms })}
            model={value.models.video} onModelChange={id => onChange({ ...value, models: { ...value.models, video: id } })}
            prepareShot={() => prepareShot(selectedShot.id, 'adoption')} onChanged={() => void refreshShot(selectedShot.id)}
            information={<ShotInfoPanel shot={selectedShot} information={shotInformation} onImage={() => setImageShotId(selectedShot.id)} />} />
          : (detailLoading || loading) && <div className="storyboardEmpty" role="status">正在载入镜头…</div>}
        </div>
      } />
    {selectedShot && imageShotId === selectedShot.id && <Dialog title="分镜图" className="standard-creation-dialog shotImageDialog"
      onClose={() => void closeImageDialog()}>
      <ShotImageCandidates key={selectedShot.id} projectId={projectId} assets={assets} assetsReady={!assetsLoading && !assetsError}
        historyOpen={imageHistoryOpen} onHistoryOpenChange={setImageHistoryOpen} availableReferences={availableReferences} registerBarrier={registerImageDraft}
        modelSelection={value.models.storyboardImage} onModelChange={id => onChange({ ...value, models: { ...value.models, storyboardImage: id } })}
        onResolvedModel={onResolvedImageModel} shot={selectedShot} disabled={selectedDisabled} modelId={imageModelId}
        capabilities={imageCapabilities} onRefreshCapabilities={refreshCapabilities}
        prepareShot={purpose => prepareShot(selectedShot.id, purpose)} onChanged={() => void refreshShot(selectedShot.id)}
        onUseForVideo={mediaId => void closeImageDialog(mediaId)} />
    </Dialog>}
    {generateOpen && <StoryboardGenerateDialog episodePosition={episodePosition} script={currentScript ?? ''} existingCount={page?.total ?? 0}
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
            options={assets.map((asset) => ({ value: asset.id, label: assetReferenceName(asset) }))} onChange={setIds} /> : <p>暂无资产</p>}
      {message && <Alert type="error" message={message} />}
    </div>
    <div className="production-dialog-footer"><Button disabled={busy} onClick={onClose}>取消</Button>
      <BusyButton type="primary" loading={busy} disabled={loading || !!error} onClick={() => void save()}>保存关联</BusyButton></div>
  </Dialog>;
}
