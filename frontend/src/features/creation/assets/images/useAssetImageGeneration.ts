import { useWorkbenchGenerations } from '@host/features/creation/workspace/sync/workbenchGenerations';
import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage, isCancelled } from '@host/api/http';
import {
  assetGenerationAcceptanceUnknown,
  isPendingAssetGeneration,
} from '@host/features/creation/assets/images/asset-generation-submission';
import {
  buildAssetImageRequest,
  mergeAssetImageTasks,
  shouldRefreshAssetCandidates,
} from '@host/features/creation/assets/images/asset-image-generation';
import {
  clearRecovery,
  creationScope,
  readRecovery,
  saveRecovery,
} from '@host/features/creation/shared/recovery/creation-recovery';
import { useAuth } from '@host/features/identity/session/AuthSession';
import {
  attemptStorage,
  clearAttempt,
  getAttemptAccount,
  requestAttempt,
} from '@host/features/shared/async/request-receipt';
import type { PendingAssetGeneration } from '@host/types/creation/assets/images/asset-generation-submission';
import type { AssetScope, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { UserCreationDraft } from '@host/types/creation/drafts/requests';
import type { GenerationDetail, GenerationSummary } from '@host/types/generations/api';
import { useCallback, useEffect, useRef, useState } from 'react';
const PAGE_SIZE = 20;

export function useAssetImageGeneration(
  asset: LibraryAssetRead,
  onSaveBeforeGenerate: () => Promise<LibraryAssetRead | null>,
  onCandidatesChanged: () => void,
  onSubmissionBusyChange: (busy: boolean) => void,
  onVersionConflict: ((cause: unknown) => void) | undefined,
  onSavePrivateDraft: () => Promise<UserCreationDraft | null>,
) {
  const auth = useAuth();
  const observed = useWorkbenchGenerations();
  const recoveryScope = creationScope(`asset-generation-submission:${asset.project_id}:${asset.workspace_id}:${asset.id}`);
  const [tasks, setTasks] = useState<GenerationSummary[]>([]);
  const [details, setDetails] = useState<Record<string, GenerationDetail>>({});
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [refreshError, setRefreshError] = useState('');
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [actionTaskId, setActionTaskId] = useState<string>();
  const [uncertain, setUncertain] = useState(false);
  const [reconciling, setReconciling] = useState(false);
  const pendingRequest = useRef<PendingAssetGeneration | null>(null);
  const recoveryBlocked = useRef(false);
  const reconcileLock = useRef(false);
  const sequence = useRef(0);
  const detailSequence = useRef(0);
  const submittingRef = useRef(false);
  const actionRef = useRef(false);
  const loadMoreRef = useRef(false);
  const alive = useRef(true);
  const assetIdRef = useRef(asset.id);
  const tasksRef = useRef<GenerationSummary[]>([]);
  const candidatesChangedRef = useRef(onCandidatesChanged);
  assetIdRef.current = asset.id;
  candidatesChangedRef.current = onCandidatesChanged;
  const accountId = getAttemptAccount();
  const isCurrent = (expectedAssetId: string) =>
    alive.current && assetIdRef.current === expectedAssetId && getAttemptAccount() === accountId;

  useEffect(() => {
    pendingRequest.current = null;
    recoveryBlocked.current = false;
    try {
      const pending = readRecovery(recoveryScope, isPendingAssetGeneration);
      if (pending && pending.body.source?.scene === 'asset_image' && pending.body.source.asset_id === asset.id) {
        pendingRequest.current = pending;
        setUncertain(true);
        setSubmitError('图片生成请求受理结果待核对。原请求已保留，请先核对。');
      } else setUncertain(false);
    } catch (cause) {
      recoveryBlocked.current = true;
      setUncertain(true);
      setSubmitError(errorMessage(cause));
    }
  }, [asset.id, auth.user?.id, recoveryScope]);

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<GenerationSummary[] | undefined> => {
      const requestNo = ++sequence.current;
      setHistoryLoading(true);
      try {
        const latest = await generations.list({ service_type: 'image', source_scene: 'asset_image', source_id: asset.id, offset: 0, limit: PAGE_SIZE }, signal);
        const incoming = latest.items;
        observed.observer?.observe(incoming);
        if (signal?.aborted || requestNo !== sequence.current || assetIdRef.current !== asset.id) return undefined;
        if (shouldRefreshAssetCandidates(tasksRef.current, incoming)) candidatesChangedRef.current();
        setTasks((current) => {
          const next = mergeAssetImageTasks(
            current.filter((task) => task.source?.scene === 'asset_image' && task.source.asset_id === asset.id),
            incoming,
          );
          tasksRef.current = next;
          return next;
        });
        setHistoryTotal(latest.total);
        setHistoryOffset((current) => Math.max(current, latest.items.length));
        setRefreshError('');
        setHistoryLoaded(true);
        return incoming;
      } catch (cause) {
        if (
          !signal?.aborted &&
          !isCancelled(cause) &&
          alive.current &&
          requestNo === sequence.current &&
          assetIdRef.current === asset.id
        ) {
          setRefreshError(
            `读取生成记录失败：${errorMessage(cause)}${tasksRef.current.length ? '已保留上次记录。' : ''}`,
          );
        }
        return undefined;
      } finally {
        if (!signal?.aborted && alive.current && requestNo === sequence.current && assetIdRef.current === asset.id)
          setHistoryLoading(false);
      }
    },
    [asset.id, observed.observer],
  );

  const loadMore = useCallback(async () => {
    if (loadMoreRef.current || historyOffset >= historyTotal) return;
    loadMoreRef.current = true;
    setLoadingMore(true);
    const expectedAssetId = asset.id;
    try {
      const page = await generations.list({
        service_type: 'image',
        source_scene: 'asset_image',
        source_id: expectedAssetId,
        offset: historyOffset,
        limit: PAGE_SIZE,
      });
      if (assetIdRef.current !== expectedAssetId) return;
      setTasks((current) => {
        const next = mergeAssetImageTasks(current, page.items);
        tasksRef.current = next;
        return next;
      });
      setHistoryOffset((current) => current + page.items.length);
      setHistoryTotal(page.total);
      setRefreshError('');
    } catch (cause) {
      if (assetIdRef.current === expectedAssetId) setRefreshError(errorMessage(cause));
    } finally {
      loadMoreRef.current = false;
      if (alive.current && assetIdRef.current === expectedAssetId) setLoadingMore(false);
    }
  }, [asset.id, historyOffset, historyTotal]);

  const loadDetail = useCallback(
    async (id: string, signal?: AbortSignal) => {
      const requestNo = ++detailSequence.current;
      const expectedAssetId = asset.id;
      try {
        const detail = await generations.detail(id, signal);
        if (
          signal?.aborted ||
          requestNo !== detailSequence.current ||
          assetIdRef.current !== expectedAssetId ||
          detail.source?.scene !== 'asset_image' ||
          detail.source.asset_id !== expectedAssetId
        )
          return;
        setDetails((current) => ({ ...current, [id]: detail }));
        setTasks((current) => {
          const next = mergeAssetImageTasks(current, [detail]);
          tasksRef.current = next;
          return next;
        });
        setRefreshError('');
      } catch (cause) {
        if (!signal?.aborted && !isCancelled(cause) && assetIdRef.current === expectedAssetId)
          setRefreshError(errorMessage(cause));
      }
    },
    [asset.id],
  );

  useEffect(() => {
    alive.current = true;
    tasksRef.current = [];
    setTasks([]);
    setDetails({});
    setHistoryOffset(0);
    setHistoryTotal(0);
    setRefreshError('');
    setHistoryLoaded(false);
    setHistoryLoading(true);
    setLoadingMore(false);
    if (!pendingRequest.current && !recoveryBlocked.current) setSubmitError('');
    const controller = new AbortController();
    void refresh(controller.signal);
    const focus = () => { if (!document.hidden) void refresh(controller.signal); };
    window.addEventListener('focus', focus);
    return () => {
      alive.current = false;
      controller.abort();
      window.removeEventListener('focus', focus);
      sequence.current += 1;
      detailSequence.current += 1;
    };
  }, [asset.id, refresh]);

  useEffect(() => {
    const incoming = observed.tasks.filter(task => task.source?.scene === 'asset_image' && task.source.asset_id === asset.id);
    if (!incoming.length) return;
    if (shouldRefreshAssetCandidates(tasksRef.current, incoming)) candidatesChangedRef.current();
    const next = mergeAssetImageTasks(tasksRef.current, incoming);
    tasksRef.current = next; setTasks(next);
  }, [observed.tasks, asset.id]);

  async function submit(scope: AssetScope) {
    if (!isCurrent(asset.id) || submittingRef.current || pendingRequest.current || recoveryBlocked.current) return null;
    submittingRef.current = true;
    setSubmitting(true);
    onSubmissionBusyChange(true);
    setSubmitError('');
    const expectedAssetId = asset.id;
    try {
      const saved = await onSaveBeforeGenerate();
      if (!saved || !isCurrent(expectedAssetId)) return null;
      const privateDraft = await onSavePrivateDraft();
      if (!privateDraft || !isCurrent(expectedAssetId)) return null;
      const body = buildAssetImageRequest(saved, { scope, draft: privateDraft });
      const attemptScope = 'asset-image:' + saved.id;
      const key = await requestAttempt(attemptScope, body, attemptStorage());
      if (!isCurrent(expectedAssetId)) return null;
      const pending = { key, body };
      saveRecovery(recoveryScope, pending);
      pendingRequest.current = pending;
      const receipt = await generations.generateImage(body, key);
      if (!isCurrent(expectedAssetId)) return null;
      candidatesChangedRef.current();
      pendingRequest.current = null;
      setUncertain(false);
      clearRecovery(recoveryScope);
      clearAttempt(attemptScope, attemptStorage());
      if (isCurrent(expectedAssetId)) {
        setTasks((current) => {
          const next = mergeAssetImageTasks(current, [
            {
              ...receipt,
              created_at: new Date().toISOString(),
              source: body.source,
              can_cancel: receipt.status === 'queued' || receipt.status === 'running',
              can_retry: false,
              can_resume: false,
            },
          ]);
          tasksRef.current = next;
          return next;
        });
        void refresh();
      }
      return receipt;
    } catch (cause) {
      if (isCurrent(expectedAssetId)) {
        if (pendingRequest.current && assetGenerationAcceptanceUnknown(cause)) {
          setUncertain(true);
          setSubmitError('图片生成请求受理结果待核对。原请求已保留，请先核对，避免重复生成。');
        } else {
          if (pendingRequest.current) {
            pendingRequest.current = null;
            clearRecovery(recoveryScope);
          }
          setSubmitError(errorMessage(cause));
          onVersionConflict?.(cause);
        }
      }
      return null;
    } finally {
      submittingRef.current = false;
      if (isCurrent(expectedAssetId)) {
        onSubmissionBusyChange(false);
        setSubmitting(false);
      }
    }
  }

  async function reconcileSubmission() {
    if (!isCurrent(asset.id) || !pendingRequest.current || reconcileLock.current) return;
    const pending = pendingRequest.current;
    const expectedAssetId = asset.id;
    reconcileLock.current = true;
    setReconciling(true);
    try {
      const receipt = await generations.lookup('image', pending.key);
      if (!isCurrent(expectedAssetId)) return;
      if (!receipt) {
        setSubmitError('尚未查到原请求的生成记录。受理状态仍待核对，原输入和请求键已保留。');
        return;
      }
      const task = await generations.detail(receipt.generation_id);
      if (!isCurrent(expectedAssetId)) return;
      if (task.source?.scene !== 'asset_image' || task.source.asset_id !== expectedAssetId)
        throw new Error('原生成请求的来源不匹配，请核对任务记录。');
      pendingRequest.current = null;
      clearRecovery(recoveryScope);
      clearAttempt('asset-image:' + expectedAssetId, attemptStorage());
      setUncertain(false);
      setSubmitError('');
      setTasks((current) => {
        const next = mergeAssetImageTasks(current, [task]);
        tasksRef.current = next;
        return next;
      });
      if (task.status === 'succeeded') candidatesChangedRef.current();
      await refresh();
    } catch (cause) {
      if (isCurrent(expectedAssetId)) setSubmitError(`原生成请求核对失败：${errorMessage(cause)}`);
    } finally {
      reconcileLock.current = false;
      if (isCurrent(expectedAssetId)) setReconciling(false);
    }
  }

  async function perform(task: GenerationSummary, action: 'cancel' | 'resume' | 'retry') {
    if (!isCurrent(asset.id) || actionRef.current) return;
    actionRef.current = true;
    setActionTaskId(task.generation_id);
    const expectedAssetId = asset.id;
    try {
      if (action === 'cancel') {
        const updated = await generations.cancel(task.generation_id);
        if (!isCurrent(expectedAssetId)) return;
        const next = mergeAssetImageTasks(tasksRef.current, [updated]);
        tasksRef.current = next;
        setTasks(next);
        candidatesChangedRef.current();
      } else if (action === 'resume') await generations.resume(task.generation_id);
      else {
        const scope = 'asset-image-retry:' + task.generation_id;
        const key = await requestAttempt(scope, {}, attemptStorage());
        if (!isCurrent(expectedAssetId)) return;
        await generations.retry(task.generation_id, key);
        if (!isCurrent(expectedAssetId)) return;
        clearAttempt(scope, attemptStorage());
      }
      if (isCurrent(expectedAssetId)) {
        await refresh();
        await loadDetail(task.generation_id);
      }
    } catch (cause) {
      if (isCurrent(expectedAssetId)) setSubmitError(errorMessage(cause));
    } finally {
      actionRef.current = false;
      if (isCurrent(expectedAssetId)) setActionTaskId(undefined);
    }
  }

  return {
    tasks,
    details,
    hasMore: historyOffset < historyTotal,
    refreshError: refreshError || observed.error,
    historyLoading,
    historyLoaded,
    loadingMore,
    submitError,
    submitting,
    actionTaskId,
    submit,
    perform,
    load: refresh,
    loadMore,
    loadDetail,
    uncertain,
    reconciling,
    reconcileSubmission,
  };
}
