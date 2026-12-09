import { BusyButton } from '@host/shared/ui/busyButton';
import { useWorkbenchGenerations } from '@host/features/creation/workspace/sync/workbenchGenerations';
import { aiModelConfigs } from '@host/api/ai-config/management';
import { generations } from '@host/api/generations/tasks/requests';
import { ApiError, errorMessage } from '@host/api/http';
import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { AI_CONFIGS_CHANGED } from '@host/features/ai-config/catalog/config-events';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
import { AssetPromptInput } from '@host/features/creation/assets/images/AssetPromptInput';
import { assetReferenceImage, assetReferenceName, combineAssetPromptReferences,
  remapAssetPromptReferences } from '@host/features/creation/assets/images/asset-prompt-references';
import { CreationDraftFeedback } from '@host/features/creation/shared/feedback/CreationDraftFeedback';
import { GenerationComposer } from '@host/features/creation/shared/generation/GenerationComposer';
import {
  clearRecovery,
  creationScope,
  readRecovery,
  saveRecovery,
} from '@host/features/creation/shared/recovery/creation-recovery';
import { useCreationDraft } from '@host/features/creation/shared/sessions/useCreationDraft';
import { isPendingShotGeneration } from '@host/features/creation/storyboard/editor/shot-generation-submission';
import { useShotImageGeneration } from '@host/features/creation/storyboard/images/useShotImageGeneration';
import { shotVideoRequest, videoBlockReason } from '@host/features/creation/storyboard/videos/shot-video-workflow';
import { ShotGenerationProgress } from '@host/features/creation/storyboard/editor/shotGenerationProgress';
import { ShotMediaHistory } from '@host/features/creation/storyboard/history/shotMediaHistory';
import { TaskDetail } from '@host/features/generations/tasks/TaskDetail';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { StudioFeedback as Alert, feedbackType } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { LibraryAssetRead } from '@host/types/creation/assets/management';
import type { CreationDraftValue, DraftVideoReference } from '@host/types/creation/drafts/requests';
import type { PendingShotGeneration } from '@host/types/creation/storyboard/editor/shot-generation-submission';
import type { PreparedShot } from '@host/types/creation/storyboard/images/shot-image-workflow';
import type { ShotRead, ShotVideoHistory } from '@host/types/creation/storyboard/shots';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, InputNumber, Popover, Spin } from 'antd';
import { Film, Plus, SlidersHorizontal, X } from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
function videoReferenceImage(item: DraftVideoReference, assets: LibraryAssetRead[], shotImage: ShotRead['image']): AssetPromptReference | null {
  if (item.type === 'shot_image') return {
    media_id: item.media_id, name: '分镜图', url: shotImage?.media_id === item.media_id ? shotImage.url : null,
  };
  const asset = assets.find((asset) => asset.id === item.asset_id);
  return asset ? assetReferenceImage(asset) : null;
}

function ShotVideoParameters({
  settings,
  durationMs,
  disabled,
  capabilities,
  onChange,
  onDurationChange,
}: {
  settings: NonNullable<CreationDraftValue['video_settings']>;
  durationMs: number;
  disabled: boolean;
  capabilities: AiModelCapabilitiesDto | null;
  onChange: (value: Partial<CreationDraftValue>) => void;
  onDurationChange: (durationMs: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const popupId = useId();
  const trigger = useRef<HTMLButtonElement | HTMLAnchorElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  const set = (patch: Partial<NonNullable<CreationDraftValue['video_settings']>>) =>
    onChange({ video_settings: { ...settings, ...patch } });
  const supports = (key: string) => !capabilities?.known || capabilities.parameters.includes(key);
  const durations = capabilities?.video_input?.duration_seconds;
  const seconds = durationMs / 1000;
  useEffect(() => {
    if (!open) return;
    const focus = requestAnimationFrame(() =>
      popup.current?.querySelector<HTMLButtonElement>('button:not([disabled])')?.focus(),
    );
    return () => cancelAnimationFrame(focus);
  }, [open]);
  return (
    <Popover
      trigger="click"
      placement="top"
      arrow={false}
      destroyOnHidden
      open={open && !disabled}
      onOpenChange={setOpen}
      overlayClassName="standard-video-options-popover standard-creation-popup"
      content={
        <div
          id={popupId}
          ref={popup}
          className="standard-image-options standard-video-options"
          role="dialog"
          aria-label="视频生成选项"
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault();
              event.stopPropagation();
              close();
            }
          }}
        >
          <header className="standard-output-options-heading">
            <h4>生成选项</h4>
            <Button type="text" aria-label="关闭生成选项" icon={<X size={16} />} onClick={close} />
          </header>
          <fieldset>
            <legend>比例</legend>
            <div className="standard-image-ratios">
              {['9:16', '2:3', '3:4', '1:1', '4:3', '3:2', '16:9'].map((aspect) => {
                const [x, y] = aspect.split(':').map(Number);
                return (
                  <button
                    key={aspect}
                    type="button"
                    aria-label={`视频比例 ${aspect}`}
                    aria-pressed={settings.aspect === aspect}
                    disabled={disabled || !supports('aspect') || aspect === '2:3' || aspect === '3:2'}
                    onClick={() => set({ aspect })}
                  >
                    <svg width="21" height="21" viewBox="0 0 24 24" aria-hidden="true">
                      <rect
                        x={12 - (x >= y ? 9 : (9 * x) / y)}
                        y={12 - (x >= y ? (9 * y) / x : 9)}
                        width={x >= y ? 18 : (18 * x) / y}
                        height={x >= y ? (18 * y) / x : 18}
                        rx="1.5"
                        fill="none"
                        stroke="currentColor"
                      />
                    </svg>
                    <span>{aspect}</span>
                  </button>
                );
              })}
            </div>
          </fieldset>
          <fieldset>
            <legend>分辨率</legend>
            <div className="standard-image-resolutions">
              {['480p', '720p', '1080p'].map((resolution) => (
                <button
                  key={resolution}
                  type="button"
                  aria-label={`视频分辨率 ${resolution}`}
                  aria-pressed={settings.resolution === resolution}
                  disabled={
                    disabled ||
                    !supports('resolution') ||
                    (!!capabilities?.video_input?.resolutions &&
                      !capabilities.video_input.resolutions.includes(resolution))
                  }
                  onClick={() => set({ resolution })}
                >
                  {resolution}
                </button>
              ))}
            </div>
            <Button
              className="standard-video-default"
              type="text"
              aria-label="使用模型默认视频分辨率"
              aria-pressed={settings.resolution == null}
              disabled={disabled}
              onClick={() => set({ resolution: null })}
            >
              模型默认
            </Button>
          </fieldset>
          <fieldset>
            <legend>选择时长</legend>
            {durations?.length ? (
              <div className="standard-video-durations">
                {[...new Set([...durations, seconds])]
                  .sort((a, b) => a - b)
                  .map((value) => (
                    <button
                      key={value}
                      type="button"
                      aria-label={`视频时长 ${value}秒`}
                      aria-pressed={seconds === value}
                      disabled={disabled || !durations.includes(value)}
                      onClick={() => onDurationChange(value * 1000)}
                    >
                      {value}秒
                    </button>
                  ))}
              </div>
            ) : (
              <InputNumber
                className="standard-video-duration"
                aria-label="视频时长"
                suffix="秒"
                precision={0}
                step={1}
                min={1}
                max={3600}
                value={seconds}
                disabled={disabled}
                onChange={(value) => {
                  if (value !== null) onDurationChange(value * 1000);
                }}
              />
            )}
          </fieldset>
        </div>
      }
    >
      <Button
        ref={trigger}
        className="standard-image-output"
        type="text"
        disabled={disabled}
        aria-label="视频比例与分辨率"
        aria-haspopup="dialog"
        aria-expanded={open && !disabled}
        aria-controls={popupId}
        title="设置比例、分辨率与时长"
        icon={<SlidersHorizontal size={14} />}
      >
        <span>{settings.aspect || '比例'}</span>
        <span className="standard-image-output-separator" aria-hidden="true" />
        <span>{settings.resolution || '默认'}</span>
        <span className="standard-image-output-separator" aria-hidden="true" />
        <span>{seconds}秒</span>
      </Button>
    </Popover>
  );
}

export function ShotVideoCandidates({
  shot,
  disabled,
  model,
  onModelChange,
  onDurationChange,
  prepareShot,
  onChanged,
  projectId,
  registerBarrier,
  information,
  historyOpen,
  locateVideoId,
  onHistoryOpenChange,
  assets,
  assetsReady,
  referenceRequest,
  handledReference,
  onMediaActions,
}: {
  projectId: string;
  onMediaActions: (actions: { upload: (file: File) => Promise<void>; withdraw: () => Promise<void> } | null) => void;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  information: ReactNode;
  historyOpen: boolean;
  locateVideoId?: string;
  onHistoryOpenChange: (open: boolean) => void;
  assets: LibraryAssetRead[];
  assetsReady: boolean;
  referenceRequest: { shotId: string; reference: DraftVideoReference; sequence: number } | null;
  handledReference: RefObject<number>;
  shot: ShotRead;
  disabled: boolean;
  model: string;
  onModelChange: (id: string) => void;
  onDurationChange: (durationMs: number) => void;
  prepareShot: () => Promise<PreparedShot | null>;
  onChanged: () => void;
}) {
  const { observer } = useWorkbenchGenerations();
  const [modelFeedback, setModelFeedback] = useState<HTMLDivElement | null>(null);
  const draft = useCreationDraft({
    projectId,
    workspaceId: shot.workspace_id,
    objectId: shot.id,
    purpose: 'storyboard_video',
    readOnly: disabled,
    initialValue: {
      model_config_id: model || null,
      input_text: '',
      video_settings: {
        aspect: null,
        resolution: null,
      },
    },
  });
  const selectedSettings = {
    aspect: draft.value.video_settings?.aspect ?? null,
    resolution: draft.value.video_settings?.resolution ?? null,
  };
  const defaults: DraftVideoReference[] = assets
    .filter((asset) => shot.asset_ids.includes(asset.id) && asset.media_id)
    .map((asset) => ({ type: 'asset', asset_id: asset.id }));
  useEffect(() => {
    if (draft.loaded && assetsReady && draft.value.video_references === undefined && !disabled)
      draft.edit({ video_references: defaults });
  }, [draft.loaded, assetsReady, draft.value.video_references, draft.session, disabled, JSON.stringify(defaults)]);
  const references = draft.value.video_references ?? draft.saved?.video_references ?? defaults;
  const selectedAssets = references.filter((item): item is Extract<DraftVideoReference, { type: 'asset' }> => item.type === 'asset');
  const shotReference = references.find((item): item is Extract<DraftVideoReference, { type: 'shot_image' }> => item.type === 'shot_image');
  const missingReference = selectedAssets.some((item) => !assets.find((asset) => asset.id === item.asset_id)?.media_id);
  const resolveReferences = (items: DraftVideoReference[]) => combineAssetPromptReferences(
    items.map((item) => videoReferenceImage(item, assets, shot.image)).filter((item) => item !== null), [],
  );
  const referenceImages = resolveReferences(references);
  const referenceCount = referenceImages.length;
  function updateReferences(next: DraftVideoReference[]) {
    const { value, saved } = draft.session.getSnapshot();
    const current = value.video_references ?? saved?.video_references ?? defaults;
    draft.edit({ video_references: next,
      input_text: remapAssetPromptReferences(value.input_text, resolveReferences(current), resolveReferences(next)) });
  }
  useEffect(() => {
    if (!referenceRequest || referenceRequest.shotId !== shot.id || !draft.loaded || disabled ||
      handledReference.current === referenceRequest.sequence) return;
    const snapshot = draft.session.getSnapshot();
    const current = snapshot.value.video_references ?? snapshot.saved?.video_references ?? defaults;
    const incoming = referenceRequest.reference;
    const next = current.filter((item) => incoming.type === 'shot_image' ? item.type !== 'shot_image' :
      item.type !== 'asset' || item.asset_id !== incoming.asset_id);
    updateReferences([...next, incoming]);
    handledReference.current = referenceRequest.sequence;
  }, [referenceRequest, shot.id, draft.loaded, disabled, JSON.stringify(defaults)]);
  const [modelId, setModelId] = useState<string>();
  const onResolved = useCallback((id: string | undefined) => {
    setModelId(id);
  }, []);
  useEffect(() => {
    if (modelId && draft.loaded && !draft.value.model_config_id) draft.edit({ model_config_id: modelId });
  }, [modelId, draft.loaded, draft.value.model_config_id, draft.session]);
  const [capabilities, setCapabilities] = useState<AiModelCapabilitiesDto | null>(null);
  const [capLoading, setCapLoading] = useState(true);
  const [capError, setCapError] = useState('');
  const [revision, setRevision] = useState(0);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const setHistoryOpen = onHistoryOpenChange;
  const [taskId, setTaskId] = useState<string | null>(null);
  const [previewFailed, setPreviewFailed] = useState(false);
  const scope = `shot-video:${projectId}:${shot.workspace_id}:${shot.episode_id}:${shot.id}`;
  const attemptScope = creationScope(`shot-video-submission:${projectId}:${shot.workspace_id}:${shot.episode_id}:${shot.id}`);
  const currentScope = useRef(attemptScope);
  currentScope.current = attemptScope;
  const [uncertain, setUncertain] = useState<PendingShotGeneration | null>(null);
  const [recoveryBlocked, setRecoveryBlocked] = useState(false);
  const history = useShotImageGeneration({
    shotId: shot.id,
    enabled: true,
    kind: 'video',
  });
  const activeTask = history.tasks.find((task) => task.status === 'queued' || task.status === 'running');
  const running = !!activeTask;
  const progressTask = activeTask ?? history.tasks[0];
  const [taskBusy, setTaskBusy] = useState(false);
  const inputDisabled = disabled || busy || taskBusy || running || !draft.loaded || !assetsReady;
  const refreshedResults = useRef('');
  useEffect(() => {
    if (history.loading) return;
    const results = [
      ...history.tasks.filter((task) => task.status === 'succeeded').map((task) => `task:${task.generation_id}`),
      ...history.candidates.map((asset) => `asset:${asset.asset_id}`),
    ]
      .sort()
      .join(',');
    if (!results || refreshedResults.current === results) return;
    refreshedResults.current = results;
    onChanged();
  }, [history.loading, history.tasks, history.candidates, onChanged]);
  const mutation = useRef(false);
  const alive = useRef(true);
  const currentModel = useRef(modelId);
  currentModel.current = modelId;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    setUncertain(null);
    setRecoveryBlocked(false);
    try {
      const pending = readRecovery(attemptScope, isPendingShotGeneration);
      if (pending && (pending.body.source?.scene !== 'shot_video' || pending.body.source.shot_id !== shot.id))
        throw new Error('生成记录与镜头不一致。');
      setUncertain(pending);
    } catch (cause) {
      setRecoveryBlocked(true);
      setMessage(errorMessage(cause));
    }
  }, [attemptScope, shot.id]);
  useEffect(() => {
    setPreviewFailed(false);
  }, [shot.video?.url]);
  useEffect(() => {
    const refresh = () => setRevision((value) => value + 1);
    window.addEventListener('focus', refresh);
    window.addEventListener('online', refresh);
    window.addEventListener(AI_CONFIGS_CHANGED, refresh);
    return () => {
      window.removeEventListener('focus', refresh);
      window.removeEventListener('online', refresh);
      window.removeEventListener(AI_CONFIGS_CHANGED, refresh);
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setCapabilities(null);
    setCapLoading(!!modelId);
    setCapError('');
    if (modelId)
      void aiModelConfigs
        .capabilities(modelId, controller.signal)
        .then((result) => {
          if (!controller.signal.aborted) setCapabilities(result);
        })
        .catch((cause) => {
          if (!controller.signal.aborted) {
            setCapError(`视频模型能力读取失败：${errorMessage(cause)}`);
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) setCapLoading(false);
        });
    return () => controller.abort();
  }, [modelId, revision]);

  const reason =
    capError ||
    (!draft.loaded
      ? '正在载入个人视频设置…'
      : draft.status === 'error' || draft.status === 'conflict'
        ? '请先处理个人生成设置保存提示。'
        : missingReference ? '视频参考素材尚无图片，请移除或先生成图片。'
          : !draft.value.input_text.trim() ? '请填写分镜视频提示词。'
            : videoBlockReason(shot, modelId, capabilities, capLoading, referenceCount, selectedSettings.resolution));
  const sendReason = uncertain
    ? '上次视频请求仍待核对，已保留原请求。'
    : recoveryBlocked
      ? '生成恢复记录无法读取，请从保存详情处理恢复记录。'
      : disabled
        ? '镜头存在未解决的编辑或保存状态，请先核对。'
        : reason;
  async function generate() {
    if (mutation.current || running || disabled || reason || uncertain || recoveryBlocked || !modelId) return;
    mutation.current = true;
    setBusy(true);
    setMessage('');
    let prepared: PreparedShot | null = null;
    let submitted = false;
    try {
      prepared = await prepareShot();
      if (!prepared || !alive.current || !prepared.isCurrent()) return;
      const savedDraft = await draft.flush();
      if (!savedDraft || !prepared.isCurrent() || !alive.current) return;
      if (!savedDraft.input_text.trim()) {
        setMessage('请填写分镜视频提示词。');
        return;
      }
      const latestCaps = await aiModelConfigs.capabilities(modelId);
      if (!alive.current || !prepared.isCurrent() || currentModel.current !== modelId) return;
      setCapabilities(latestCaps);
      const block = videoBlockReason(prepared.shot, modelId, latestCaps, false,
        new Set((savedDraft.video_references ?? []).flatMap((item) => item.type === 'shot_image' ? [item.media_id] :
          [assets.find((asset) => asset.id === item.asset_id)?.media_id].filter((id): id is string => !!id))).size,
        savedDraft.video_settings?.resolution);
      if (block) {
        setMessage(block);
        return;
      }
      const request = shotVideoRequest(prepared.shot, modelId);
      const body = {
        ...request,
        source: {
          ...request.source!,
          draft_id: savedDraft.id,
          draft_version: savedDraft.draft_version,
        },
        parameters: {
          ...request.parameters,
          ...savedDraft.video_settings,
          aspect: savedDraft.video_settings?.aspect ?? undefined,
          resolution: savedDraft.video_settings?.resolution ?? undefined,
          duration_ms: prepared.shot.duration_ms,
        },
      };
      const key = await requestAttempt(scope, body, attemptStorage());
      if (!alive.current || !prepared.isCurrent()) return;
      const pending: PendingShotGeneration = { format: 1, key, body };
      saveRecovery(attemptScope, pending);
      setUncertain(pending);
      submitted = true;
      await generations.generateVideo(body, key);
      clearRecovery(attemptScope);
      if (!alive.current || currentScope.current !== attemptScope) return;
      clearAttempt(scope, attemptStorage());
      setUncertain(null);
      await history.refresh();
    } catch (cause) {
      const rejected = cause instanceof ApiError && !!cause.status && cause.status < 500 && cause.status !== 408;
      if (submitted && rejected) clearRecovery(attemptScope);
      if (alive.current && currentScope.current === attemptScope) {
        if (submitted && rejected) setUncertain(null);
        setMessage(errorMessage(cause));
      }
    } finally {
      prepared?.release();
      mutation.current = false;
      if (alive.current) setBusy(false);
    }
  }

  async function resolveUnknown() {
    if (!uncertain || mutation.current) return;
    mutation.current = true;
    setBusy(true);
    try {
      const receipt = await generations.lookup('video', uncertain.key);
      if (!alive.current || currentScope.current !== attemptScope) return;
      if (!receipt) {
        setMessage('暂未查到原视频任务，请稍后再次核对。当前不会重新提交。');
        return;
      }
      observer?.admit(receipt.generation_id, { targetKind: 'shot', targetId: shot.id });
      clearRecovery(attemptScope);
      clearAttempt(scope, attemptStorage());
      setUncertain(null);
      setMessage(`已找到原视频任务 ${receipt.generation_id}。`);
      await history.refresh();
    } catch (cause) {
      if (alive.current && currentScope.current === attemptScope)
        setMessage(`原视频请求核对失败：${errorMessage(cause)}`);
    } finally {
      mutation.current = false;
      if (alive.current) setBusy(false);
    }
  }

  const api = storyboardApi(projectId, shot.workspace_id, shot.episode_id);
  const [videos, setVideos] = useState<ShotVideoHistory[]>([]);
  const [videoTotal, setVideoTotal] = useState(0);
  const [videoLoading, setVideoLoading] = useState(false);
  const [videoError, setVideoError] = useState('');
  const videoRequest = useRef(0);
  async function refreshVideos(append = false) {
    const ticket = ++videoRequest.current;
    setVideoLoading(true); setVideoError('');
    try {
      const page = await api.videos(shot.id, append ? videos.length : 0);
      if (!alive.current || ticket !== videoRequest.current) return;
      setVideos((current) => append ? [...current, ...page.items.filter((item) => !current.some((prior) => prior.id === item.id))] : page.items);
      setVideoTotal(page.total);
    } catch (cause) { if (alive.current && ticket === videoRequest.current) setVideoError(errorMessage(cause)); }
    finally { if (alive.current && ticket === videoRequest.current) setVideoLoading(false); }
  }
  useEffect(() => { if (historyOpen) void refreshVideos(); }, [historyOpen, shot.video?.id]);
  const locatedVideo = useRef<HTMLElement>(null);
  const historyHasLocatedVideo = historyOpen && videos.some(video => video.media.id === locateVideoId);
  useEffect(() => {
    if (!historyHasLocatedVideo) return;
    locatedVideo.current?.focus({ preventScroll: true });
    locatedVideo.current?.scrollIntoView({ block: 'nearest' });
  }, [historyHasLocatedVideo, locateVideoId]);
  async function changeVideo(action: (prepared: PreparedShot) => Promise<void>) {
    if (mutation.current || disabled) return;
    mutation.current = true; setBusy(true); setMessage('');
    let prepared: PreparedShot | null = null;
    try {
      prepared = await prepareShot();
      if (!prepared?.isCurrent()) return;
      await action(prepared); onChanged(); await refreshVideos();
    } catch (cause) { if (alive.current) setMessage(errorMessage(cause)); await refreshVideos(); }
    finally { prepared?.release(); mutation.current = false; if (alive.current) setBusy(false); }
  }
  async function uploadArtwork(file: File) {
    await changeVideo(async (prepared) => {
      const video = await api.uploadVideo(shot.id, file);
      await api.selectVideo(shot.id, prepared.shot.row_version, video.id);
    });
  }
  async function withdrawArtwork() {
    if (!shot.video || !(await confirmAction('撤下当前视频？视频仍保留在历史中，可以重新采用。', { className: 'standard-creation-dialog' }))) return;
    await changeVideo((prepared) => api.withdrawVideo(shot.id, prepared.shot.row_version));
  }
  const adoptVideo = (video: ShotVideoHistory) => changeVideo(async (prepared) => {
    await api.selectVideo(shot.id, prepared.shot.row_version, video.id);
  });
  useEffect(() => { onMediaActions({ upload: uploadArtwork, withdraw: withdrawArtwork }); return () => onMediaActions(null); });
  const pending = useRef(false);
  pending.current = busy || taskBusy || !!uncertain || recoveryBlocked;
  useEffect(() => {
    registerBarrier({ hasUnsettled: () => draft.session.hasUnsettled() || pending.current,
      hasMemoryOnlyChanges: () => draft.session.hasMemoryOnlyChanges(),
      flush: async () => !pending.current && !!(await draft.flush()) });
    return () => registerBarrier(null);
  }, [registerBarrier, draft.session, draft.flush]);

  return (
    <section className="workbenchBody shotVideoWorkbench">
      <div className="workbenchCompose" aria-label="视频生成设置">
        <GenerationComposer feedbackRef={setModelFeedback} purpose="video" label="分镜视频提示词" prompt={draft.value.input_text}
          onPrompt={(input_text) => draft.edit({ input_text })}
          promptInput={(id) => <AssetPromptInput id={id} ariaLabel="分镜视频提示词" value={draft.value.input_text}
            references={referenceImages} disabled={inputDisabled} maxLength={16000} onChange={(input_text) => draft.edit({ input_text })} />}
          header={<div className="shotVideoReferences" aria-label="视频参考图片">
          {references.map((item) => {
            const image = videoReferenceImage(item, assets, shot.image);
            const asset = item.type === 'asset' ? assets.find((value) => value.id === item.asset_id) : undefined;
            const name = image?.name ?? (asset ? assetReferenceName(asset) : '素材');
            const index = referenceImages.findIndex((value) => value.media_id === image?.media_id);
            return <div className={`shotReference${item.type === 'shot_image' ? ' isStoryboard' : ''}`}
              title={index >= 0 ? `图片${index + 1} · ${name}` : name}
              key={item.type === 'asset' ? `asset:${item.asset_id}` : `shot:${item.media_id}`}>
              {image?.url && <img src={image.url} alt="" />}
              <span>{name}{image ? '' : ' · 缺图'}</span>
              <button type="button" aria-label={`移除参考：${name}`} disabled={inputDisabled}
                onClick={() => updateReferences(references.filter((value) => value !== item))}><X size={14} /></button>
            </div>;
          })}
          <Popover trigger="click" placement="topLeft" overlayClassName="standard-creation-popup" title="视频参考" content={<div className="shotReferenceMenu">
            {shot.image && !shotReference && <button type="button" onClick={() => updateReferences([
              ...references, { type: 'shot_image', media_id: shot.image!.media_id },
            ])}>{shot.image.url && <img src={shot.image.url} alt="" />}分镜图</button>}
            {assets.filter((asset) => asset.media_id && !selectedAssets.some((item) => item.asset_id === asset.id))
              .map((asset) => <button type="button" key={asset.id} onClick={() => updateReferences([
                ...references, { type: 'asset', asset_id: asset.id },
              ])}>{asset.image?.url && <img src={asset.image.url} alt="" />}{assetReferenceName(asset)}</button>)}
            {!assets.some((asset) => asset.media_id && !selectedAssets.some((item) => item.asset_id === asset.id)) &&
              (!shot.image || shotReference) && <span className="shotReferenceEmpty">暂无可添加的参考图</span>}
          </div>}><Button type="text" className="standard-reference-add-tile" aria-label="添加视频参考" disabled={inputDisabled} icon={<Plus size={16} />}>参考图</Button></Popover>
        </div>}
          maxLength={16000} busy={busy} disabled={inputDisabled} sendDisabled={inputDisabled || !!sendReason}
          sendTitle={running ? '视频正在生成' : sendReason || undefined} sendLabel="生成视频" onSend={() => void generate()}
          model={<CreationModelSelect presentation="standard-creation" optionLayout="compact" feedbackContainer={modelFeedback}
            kind="video" value={draft.value.model_config_id ?? model} label="视频模型" disabled={inputDisabled}
            onResolvedChange={onResolved} onChange={(id) => { setModelId(undefined); setCapabilities(null);
              draft.edit({ model_config_id: id || null }); onModelChange(id); }} />}
          parameters={<ShotVideoParameters settings={selectedSettings} durationMs={shot.duration_ms} disabled={inputDisabled || capLoading}
            capabilities={capabilities} onChange={draft.edit} onDurationChange={onDurationChange} />} />
      </div>
      <div className="workbenchInspector">
        <section className="workbenchPreview" aria-label="分镜视频预览">
      <div className="standard-object-preview">
        {shot.video?.is_stale && <span className="shotStale">内容已更新</span>}
        {shot.video?.url && !previewFailed ? (
          <video className="creation-video-preview" src={shot.video.url} controls playsInline preload="metadata"
            aria-label="当前分镜视频" onError={() => setPreviewFailed(true)} />
        ) : <div className="creation-video-preview creation-preview-state">
          {previewFailed || shot.video ? <><strong>视频暂时无法播放</strong><Button onClick={() => { setPreviewFailed(false); onChanged(); }}>重新加载</Button></> :
            history.loading ? <Spin /> : <><Film size={24} strokeWidth={1.5} /><span>{running ? '视频正在生成' : '生成这个镜头的视频'}</span>
              {history.error && <Button onClick={() => void history.refresh()}>重新读取</Button>}</>}
        </div>}
      </div>
          <ShotGenerationProgress task={progressTask} onRefresh={history.refresh} onBusy={setTaskBusy} quiet={false} disabled={disabled} />
        <CreationDraftFeedback draft={draft} />
        {capError && <Alert type="error" scope="read" message={capError} action={<Button onClick={() => setRevision((value) => value + 1)}>重新读取模型</Button>} />}
        {uncertain && !busy && <Alert type="warning" message="上次视频请求仍待核对，已保留原请求。"
          action={<BusyButton loading={busy} onClick={() => void resolveUnknown()}>核对原视频请求</BusyButton>} />}
        {history.error && <Alert type="error" scope="read" message={history.error} action={<Button onClick={() => void history.refresh()}>重新读取</Button>} />}
        {message && <Alert type={feedbackType(message)} message={message} />}
        </section>
        <div className="workbenchInfo">{information}</div>
      </div>
      {historyOpen && <ShotMediaHistory title="视频生成记录" mediaLabel="历史视频" busy={busy || taskBusy} loading={history.loading}
        error={history.error} tasks={history.tasks} hasMoreTasks={history.hasMoreTasks} onMoreTasks={history.loadMoreTasks}
        onTask={(id) => { setHistoryOpen(false); setTaskId(id); }} onRefresh={() => { void history.refresh(); void refreshVideos(); }}
        onClose={() => setHistoryOpen(false)} renderMedia={() => <>
          {videoError && <Alert type="error" scope="read" message={videoError} action={<Button onClick={() => void refreshVideos()}>重新读取视频</Button>} />}
          {videoLoading && !videos.length ? <Spin /> : !videos.length ?
            <div className="storyboardHistoryEmpty"><Film size={24} strokeWidth={1.5} /><span>暂无历史视频</span></div> :
            <div className="shotVideoHistoryGrid">{videos.map((video) => <article key={video.id}
              tabIndex={video.media.id === locateVideoId ? -1 : undefined} ref={video.media.id === locateVideoId ? locatedVideo : undefined}>
              <HistoryVideo video={video} onRefresh={() => void refreshVideos()} />
              <div className="shotVideoHistoryMeta"><div><strong>{video.record_id ? '生成视频' : '上传视频'}</strong>
                <span>{video.media.duration_ms == null ? '' : `${video.media.duration_ms / 1000} 秒`}</span></div>
                <BusyButton size="small" aria-label={`设为当前视频：${video.id}`} loading={busy}
                  disabled={disabled || video.id === shot.video?.id} onClick={() => void adoptVideo(video)}>
                  {video.id === shot.video?.id ? '当前视频' : '设为当前'}</BusyButton></div>
            </article>)}</div>}
          {videos.length < videoTotal && <BusyButton className="storyboardHistoryMore" loading={videoLoading} onClick={() => void refreshVideos(true)}>加载更多</BusyButton>}
        </>} />}

      {taskId && <TaskDetail presentation="standard-creation" id={taskId} onClose={() => setTaskId(null)}
        onChanged={() => void history.refresh()} onCreated={(task) => { setTaskId(task.generation_id); void history.refresh(); }} />}
    </section>
  );
}

function HistoryVideo({ video, onRefresh }: { video: ShotVideoHistory; onRefresh: () => void }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [video.url]);
  return video.url && !failed ? (
    <video
      className="creation-video-preview"
      src={video.url}
      controls
      playsInline
      preload="metadata"
      aria-label={`历史视频 ${video.id}`}
      onError={() => setFailed(true)}
    />
  ) : (
    <div className="studio-empty">
      <p>视频暂时无法播放，请刷新预览链接。</p>
      <Button onClick={onRefresh}>刷新预览</Button>
    </div>
  );
}
