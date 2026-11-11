import { aiModelConfigs } from '@host/api/ai-config/management';
import { generations } from '@host/api/generations/tasks/requests';
import { ApiError, errorMessage } from '@host/api/http';
import { mediaLibrary } from '@host/api/media/library';
import { AI_CONFIGS_CHANGED } from '@host/features/ai-config/catalog/config-events';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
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
import { ShotGenerationSettings } from '@host/features/creation/storyboard/editor/ShotGenerationSettings';
import { useShotImageGeneration } from '@host/features/creation/storyboard/images/useShotImageGeneration';
import { shotVideoRequest, videoBlockReason } from '@host/features/creation/storyboard/videos/shot-video-workflow';
import { ShotGenerationProgress } from '@host/features/creation/storyboard/editor/shotGenerationProgress';
import { ShotMediaHistory } from '@host/features/creation/storyboard/history/shotMediaHistory';
import { TaskDetail } from '@host/features/generations/tasks/TaskDetail';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { StudioFeedback as Alert, feedbackType } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { LibraryAssetRead } from '@host/types/creation/assets/management';
import type { CreationDraftValue, DraftVideoReference } from '@host/types/creation/drafts/requests';
import type { PendingShotGeneration } from '@host/types/creation/storyboard/editor/shot-generation-submission';
import type { PreparedShot } from '@host/types/creation/storyboard/images/shot-image-workflow';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { MediaAsset } from '@host/types/generations/api';
import { Button, InputNumber, Popover, Spin } from 'antd';
import { Film, Plus, SlidersHorizontal, X } from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState, type RefObject } from 'react';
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
        icon={<SlidersHorizontal size={11} />}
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
  onTextChange,
  onDurationChange,
  prepareShot,
  onChanged,
  projectId,
  registerBarrier,
  active,
  historyOpen,
  onHistoryOpenChange,
  assets,
  assetsReady,
  referenceRequest,
  handledReference,
}: {
  projectId: string;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  active: boolean;
  historyOpen: boolean;
  onHistoryOpenChange: (open: boolean) => void;
  assets: LibraryAssetRead[];
  assetsReady: boolean;
  referenceRequest: { shotId: string; reference: DraftVideoReference; sequence: number } | null;
  handledReference: RefObject<number>;
  shot: ShotRead;
  disabled: boolean;
  model: string;
  onModelChange: (id: string) => void;
  onTextChange: (script: string) => void;
  onDurationChange: (durationMs: number) => void;
  prepareShot: () => Promise<PreparedShot | null>;
  onChanged: () => void;
}) {
  const [modelFeedback, setModelFeedback] = useState<HTMLDivElement | null>(null);
  const draft = useCreationDraft({
    projectId,
    objectId: shot.id,
    purpose: 'storyboard_video',
    readOnly: disabled,
    registerBarrier,
    initialValue: {
      model_config_id: model || null,
      input_text: '',
      video_settings: {
        aspect: null,
        resolution: shot.video_settings.resolution,
      },
    },
  });
  const selectedSettings = {
    aspect: draft.value.video_settings?.aspect ?? null,
    resolution: draft.value.video_settings?.resolution ?? shot.video_settings.resolution,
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
  const referenceIds = references.flatMap((item) => item.type === 'shot_image' ? [item.media_id] :
    [assets.find((asset) => asset.id === item.asset_id)?.media_id].filter((id): id is string => !!id));
  const referenceCount = new Set(referenceIds).size;
  useEffect(() => {
    if (!referenceRequest || referenceRequest.shotId !== shot.id || !draft.loaded || disabled ||
      handledReference.current === referenceRequest.sequence) return;
    const snapshot = draft.session.getSnapshot();
    const current = snapshot.value.video_references ?? snapshot.saved?.video_references ?? defaults;
    const incoming = referenceRequest.reference;
    const next = current.filter((item) => incoming.type === 'shot_image' ? item.type !== 'shot_image' :
      item.type !== 'asset' || item.asset_id !== incoming.asset_id);
    draft.edit({ video_references: [...next, incoming] });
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
  const scope = `shot-video:${shot.id}`;
  const attemptScope = creationScope(`shot-video-submission:${projectId}:${shot.id}`);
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
    window.addEventListener(AI_CONFIGS_CHANGED, refresh);
    return () => {
      window.removeEventListener('focus', refresh);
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
            const detail = `视频模型能力读取失败：${errorMessage(cause)}`;
            setCapError(detail);
            setMessage(detail);
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) setCapLoading(false);
        });
    return () => controller.abort();
  }, [modelId, revision]);

  const effectiveShot = {
    ...shot,
    video_settings: {
      ...shot.video_settings,
      resolution:
        (selectedSettings.resolution as ShotRead['video_settings']['resolution']) ?? shot.video_settings.resolution,
    },
  };
  const reason =
    capError ||
    (!draft.loaded
      ? '正在载入个人视频设置…'
      : draft.status === 'error' || draft.status === 'conflict'
        ? '请先处理个人生成设置保存提示。'
        : missingReference ? '视频参考素材尚无图片，请移除或先生成图片。'
          : videoBlockReason(effectiveShot, modelId, capabilities, capLoading, referenceCount));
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
      const latestCaps = await aiModelConfigs.capabilities(modelId);
      if (!alive.current || !prepared.isCurrent() || currentModel.current !== modelId) return;
      setCapabilities(latestCaps);
      const block = videoBlockReason(
        {
          ...prepared.shot,
          video_settings: {
            ...prepared.shot.video_settings,
            ...savedDraft.video_settings,
            resolution: (savedDraft.video_settings?.resolution ??
              prepared.shot.video_settings.resolution) as ShotRead['video_settings']['resolution'],
          },
        },
        modelId,
        latestCaps,
        false,
        new Set((savedDraft.video_references ?? []).flatMap((item) => item.type === 'shot_image' ? [item.media_id] :
          [assets.find((asset) => asset.id === item.asset_id)?.media_id].filter((id): id is string => !!id))).size,
      );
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
      setMessage('视频已开始生成。');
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

  async function adoptVideo(asset: MediaAsset) {
    if (mutation.current || disabled) return;
    mutation.current = true;
    setBusy(true);
    setMessage('');
    let prepared: PreparedShot | null = null;
    try {
      prepared = await prepareShot();
      if (!prepared || !prepared.isCurrent() || !alive.current) return;
      const body = {
        target: { type: 'shot_video', id: prepared.shot.id },
        expected_media_id: prepared.shot.video?.media_id ?? null,
        expected_row_version: prepared.shot.row_version,
        expected_context_hash: prepared.shot.video_context_hash,
      } as const;
      try {
        await mediaLibrary.apply(asset.asset_id, body);
      } catch (cause) {
        if (!(cause instanceof ApiError) || cause.code !== 'shot_video_source_changed') throw cause;
        if (!(await confirmAction('此视频基于此前的分镜内容或参考生成。确认将它设为当前视频？', {
          title: '视频来源已变化', confirmText: '设为当前',
        }))) return;
        if (!alive.current || !prepared.isCurrent()) return;
        await mediaLibrary.apply(asset.asset_id, { ...body, acknowledge_stale_source: true });
      }
      if (!alive.current || !prepared.isCurrent()) return;
      setMessage('已设为当前视频。');
      onChanged();
      await history.refresh();
    } catch (cause) {
      if (alive.current) setMessage(errorMessage(cause));
    } finally {
      prepared?.release();
      mutation.current = false;
      if (alive.current) setBusy(false);
    }
  }

  return (
    <section className="shot-video-workspace standard-shot-media">
      <div className="standard-object-preview" aria-label="分镜视频预览">
        {shot.video?.is_stale && <span className="shotStale">内容已更新</span>}
        {shot.video?.url && !previewFailed ? (
          <video className="creation-video-preview" src={shot.video.url} controls playsInline preload="metadata"
            aria-label="当前分镜视频" onError={() => setPreviewFailed(true)} />
        ) : <div className="creation-video-preview creation-preview-state">
          {previewFailed || shot.video ? <><strong>视频暂时无法播放</strong><Button onClick={() => { setPreviewFailed(false); onChanged(); }}>重新加载</Button></> :
            history.loading ? <Spin /> : <><Film size={36} strokeWidth={1.2} /><span>{running ? '视频正在生成' : '生成这个镜头的视频'}</span>
              {history.error && <Button onClick={() => void history.refresh()}>重新读取</Button>}</>}
        </div>}
      </div>
      <ShotGenerationSettings id="storyboard-video-settings" active={active}>
        <ShotGenerationProgress task={progressTask} onRefresh={history.refresh} onBusy={setTaskBusy} quiet={!active} />
        <div className="shotVideoReferences" aria-label="视频参考图片">
          {shotReference && <div className="shotReference isStoryboard">
            {shot.image?.media_id === shotReference.media_id && shot.image.url && <img src={shot.image.url} alt="" />}
            <span>分镜图</span><button type="button" aria-label="移除参考：分镜图" disabled={inputDisabled}
              onClick={() => draft.edit({ video_references: references.filter((item) => item !== shotReference) })}><X size={12} /></button>
          </div>}
          {selectedAssets.map((item) => {
            const asset = assets.find((value) => value.id === item.asset_id);
            return <div className="shotReference" key={item.asset_id}>
              {asset?.image?.url && <img src={asset.image.url} alt="" />}
              <span>{asset?.name ?? '素材'}{asset?.media_id ? '' : ' · 缺图'}</span>
              <button type="button" aria-label={`移除参考：${asset?.name ?? '素材'}`} disabled={inputDisabled}
                onClick={() => draft.edit({ video_references: references.filter((value) => value !== item) })}><X size={12} /></button>
            </div>;
          })}
          <Popover trigger="click" placement="topLeft" overlayClassName="standard-creation-popup" title="视频参考" content={<div className="shotReferenceMenu">
            {shot.image && !shotReference && <button type="button" onClick={() => draft.edit({ video_references: [
              { type: 'shot_image', media_id: shot.image!.media_id }, ...references,
            ] })}>{shot.image.url && <img src={shot.image.url} alt="" />}分镜图</button>}
            {assets.filter((asset) => asset.media_id && !selectedAssets.some((item) => item.asset_id === asset.id))
              .map((asset) => <button type="button" key={asset.id} onClick={() => draft.edit({
                video_references: [...references, { type: 'asset', asset_id: asset.id }],
              })}>{asset.image?.url && <img src={asset.image.url} alt="" />}{asset.name}</button>)}
            {!assets.some((asset) => asset.media_id && !selectedAssets.some((item) => item.asset_id === asset.id)) &&
              (!shot.image || shotReference) && <span className="shotReferenceEmpty">暂无可添加的参考图</span>}
          </div>}><Button type="text" className="standard-reference-add-tile" aria-label="添加视频参考" disabled={inputDisabled} icon={<Plus size={16} />} /></Popover>
        </div>
        <GenerationComposer feedbackRef={setModelFeedback} purpose="video" label="镜头文本" prompt={shot.script} onPrompt={onTextChange}
          maxLength={16000} busy={busy} disabled={inputDisabled} sendDisabled={inputDisabled || !!sendReason}
          sendTitle={running ? '视频正在生成' : sendReason || undefined} sendLabel="生成视频" onSend={() => void generate()}
          model={<CreationModelSelect presentation="standard-creation" optionLayout="compact" feedbackContainer={modelFeedback}
            kind="video" value={draft.value.model_config_id ?? model} label="视频模型" disabled={inputDisabled}
            onResolvedChange={onResolved} onChange={(id) => { setModelId(undefined); setCapabilities(null);
              draft.edit({ model_config_id: id || null }); onModelChange(id); }} />}
          parameters={<ShotVideoParameters settings={selectedSettings} durationMs={shot.duration_ms} disabled={inputDisabled || capLoading}
            capabilities={capabilities} onChange={draft.edit} onDurationChange={onDurationChange} />} />
        <CreationDraftFeedback draft={draft} />
        {capError && <Alert quiet={!active} type="error" message={capError} action={<Button onClick={() => setRevision((value) => value + 1)}>重新读取模型</Button>} />}
        {uncertain && !busy && <Alert quiet={!active} type="warning" message="上次视频请求仍待核对，已保留原请求。"
          action={<Button loading={busy} onClick={() => void resolveUnknown()}>核对原视频请求</Button>} />}
        {history.error && <Alert quiet={!active} type="error" message={history.error} action={<Button onClick={() => void history.refresh()}>重新读取</Button>} />}
        {message && <Alert quiet={!active} type={feedbackType(message)} message={message} />}
      </ShotGenerationSettings>
      {historyOpen && <ShotMediaHistory title="视频生成记录" mediaLabel="历史视频" busy={busy || taskBusy} loading={history.loading}
        error={history.error} tasks={history.tasks} hasMoreTasks={history.hasMoreTasks} onMoreTasks={history.loadMoreTasks}
        onTask={(id) => { setHistoryOpen(false); setTaskId(id); }} onRefresh={() => void history.refresh()}
        onClose={() => setHistoryOpen(false)} renderMedia={() => <>
          {history.loading && !history.candidates.length ? <Spin /> : !history.candidates.length ?
            <div className="storyboardHistoryEmpty"><Film size={30} strokeWidth={1.3} /><span>暂无历史视频</span></div> :
            <div className="shotVideoHistoryGrid">{history.candidates.map((asset) => <article key={asset.asset_id}>
              <HistoryVideo asset={asset} onRefresh={() => void history.refresh()} />
              <div className="shotVideoHistoryMeta"><div><strong>{asset.name}</strong><span>{asset.duration_ms ? `${asset.duration_ms / 1000} 秒` : ''}
                {asset.native_quality && <small title={asset.native_quality.technical_pass ? '音轨检查通过' : '未检测到有效对白音轨'}>
                  {asset.native_quality.technical_pass ? '含音轨' : '音轨待核对'}</small>}</span></div>
                <Button size="small" aria-label={`设为当前视频：${asset.name}`} loading={busy}
                  disabled={disabled || running || asset.media_id === shot.video?.media_id} onClick={() => void adoptVideo(asset)}>
                  {asset.media_id === shot.video?.media_id ? '当前视频' : '设为当前'}</Button></div>
            </article>)}</div>}
          {history.hasMoreCandidates && <Button className="storyboardHistoryMore" onClick={() => void history.loadMoreCandidates()}>加载更多</Button>}
        </>} />}
      {taskId && <TaskDetail presentation="standard-creation" id={taskId} onClose={() => setTaskId(null)}
        onChanged={() => void history.refresh()} onCreated={(task) => { setTaskId(task.generation_id); void history.refresh(); }} />}
    </section>
  );
}

function HistoryVideo({ asset, onRefresh }: { asset: MediaAsset; onRefresh: () => void }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [asset.url]);
  return asset.url && !failed ? (
    <video
      className="creation-video-preview"
      src={asset.url}
      controls
      playsInline
      preload="metadata"
      aria-label={`历史视频 ${asset.name}`}
      onError={() => setFailed(true)}
    />
  ) : (
    <div className="studio-empty">
      <p>视频暂时无法播放，请刷新预览链接。</p>
      <Button onClick={onRefresh}>刷新预览</Button>
    </div>
  );
}
