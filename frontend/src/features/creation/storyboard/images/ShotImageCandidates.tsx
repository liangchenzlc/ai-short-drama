import { aiModelConfigs } from '@host/api/ai-config/management';
import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { generations } from '@host/api/generations/tasks/requests';
import { ApiError, errorMessage } from '@host/api/http';
import { AI_CONFIGS_CHANGED } from '@host/features/ai-config/catalog/config-events';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
import { AssetPromptInput } from '@host/features/creation/assets/images/AssetPromptInput';
import { hasAssetImageContent, imageResolutionForModel } from '@host/features/creation/assets/images/asset-image-generation';
import { AssetGenerationParameters } from '@host/features/creation/assets/images/StandardAssetGeneration';
import {
  remapAssetPromptReferences,
} from '@host/features/creation/assets/images/asset-prompt-references';
import { CreationDraftFeedback } from '@host/features/creation/shared/feedback/CreationDraftFeedback';
import { GenerationComposer } from '@host/features/creation/shared/generation/GenerationComposer';
import {
  clearRecovery,
  creationScope,
  readRecovery,
  saveRecovery,
} from '@host/features/creation/shared/recovery/creation-recovery';
import { PrivateReferenceImages } from '@host/features/creation/shared/references/PrivateReferenceImages';
import { useCreationDraft } from '@host/features/creation/shared/sessions/useCreationDraft';
import { ShotGenerationSettings } from '@host/features/creation/storyboard/editor/ShotGenerationSettings';
import { isPendingShotGeneration } from '@host/features/creation/storyboard/editor/shot-generation-submission';
import {
  imageGenerationBlockReason,
} from '@host/features/creation/storyboard/images/shot-image-workflow';
import { useShotImageGeneration } from '@host/features/creation/storyboard/images/useShotImageGeneration';
import { ShotGenerationProgress } from '@host/features/creation/storyboard/editor/shotGenerationProgress';
import { ShotMediaHistory } from '@host/features/creation/storyboard/history/shotMediaHistory';
import { TaskDetail } from '@host/features/generations/tasks/TaskDetail';
import { ImageGroupHistory } from '@host/features/media/image-groups/ImageGroupHistory';
import { ImageGroupPreview } from '@host/features/media/image-groups/ImageGroupPreview';
import { useImageGroup } from '@host/features/media/image-groups/useImageGroup';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { confirmAction } from '@host/shared/ui/confirm';
import { StudioFeedback as Alert, feedbackType } from '@host/shared/ui/StudioFeedback';
import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetRead } from '@host/types/creation/assets/management';
import type { PendingShotGeneration } from '@host/types/creation/storyboard/editor/shot-generation-submission';
import type { ImageCapabilities, PreparedShot } from '@host/types/creation/storyboard/images/shot-image-workflow';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { ReferenceImage } from '@host/types/generations/references/requests';
import { Button } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
export function ShotImageCandidates({
  shot,
  disabled,
  modelId,
  capabilities,
  onRefreshCapabilities,
  onChanged,
  onUseForVideo,
  prepareShot,
  projectId,
  modelSelection,
  onModelChange,
  onResolvedModel,
  registerBarrier,
  assets,
  assetsReady,
  active,
  historyOpen,
  onHistoryOpenChange,
  availableReferences,
  onMediaActions,
}: {
  projectId: string;
  onMediaActions: (actions: { upload: (file: File) => Promise<void>; withdraw: () => Promise<void> } | null) => void;
  modelSelection: string;
  onModelChange: (id: string) => void;
  onResolvedModel: (id: string | undefined) => void;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  assets: AssetRead[];
  assetsReady: boolean;
  active: boolean;
  historyOpen: boolean;
  onHistoryOpenChange: (open: boolean) => void;
  availableReferences: ReferenceImage[];
  shot: ShotRead;
  disabled: boolean;
  modelId: string | undefined;
  capabilities: ImageCapabilities | null;
  onRefreshCapabilities: () => void;
  onChanged: () => void;
  onUseForVideo: (mediaId: string) => void;
  prepareShot: (purpose?: 'generation' | 'adoption') => Promise<PreparedShot | null>;
}) {
  const [modelFeedback, setModelFeedback] = useState<HTMLDivElement | null>(null);
  const promptId = useRef('');
  const draft = useCreationDraft({
    projectId,
    workspaceId: shot.workspace_id,
    objectId: shot.id,
    purpose: 'storyboard_image',
    readOnly: disabled,
    initialValue: {
      model_config_id: modelId ?? null,
      image_settings: {
        layout: 'single',
        count: 1,
      },
    },
  });
  const referencesReady = assetsReady;
  const savedSettingsVersion = useRef<string | undefined>(undefined);
  useEffect(() => {
    const version = draft.saved?.row_version;
    if (!version || version === savedSettingsVersion.current) return;
    savedSettingsVersion.current = version;
    onChanged();
  }, [draft.saved?.row_version]);
  const [selectedModelId, setSelectedModelId] = useState<string>();
  const actualModelId = selectedModelId;
  const resolved = useRef({ onResolvedModel, draft });
  resolved.current = { onResolvedModel, draft };
  const handleResolved = useCallback((id: string | undefined) => {
    setSelectedModelId(id);
    resolved.current.onResolvedModel(id);
  }, []);
  useEffect(() => {
    if (actualModelId && draft.loaded && referencesReady && !draft.value.model_config_id) draft.edit({ model_config_id: actualModelId });
  }, [actualModelId, draft.loaded, draft.value.model_config_id, draft.session, referencesReady]);
  const [privateCapabilities, setPrivateCapabilities] = useState<AiModelCapabilitiesDto | null>(null);
  const [privateCapsLoading, setPrivateCapsLoading] = useState(false);
  const [privateCapsError, setPrivateCapsError] = useState('');
  const [privateCapsRevision, setPrivateCapsRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setPrivateCapsLoading(!!actualModelId);
    setPrivateCapabilities(null);
    setPrivateCapsError('');
    if (actualModelId)
      void aiModelConfigs
        .capabilities(actualModelId, controller.signal)
        .then((result) => {
          if (!controller.signal.aborted) setPrivateCapabilities(result);
        })
        .catch((cause) => {
          if (!controller.signal.aborted) setPrivateCapsError(`图片模型能力读取失败：${errorMessage(cause)}`);
        })
        .finally(() => {
          if (!controller.signal.aborted) setPrivateCapsLoading(false);
        });
    return () => controller.abort();
  }, [actualModelId, privateCapsRevision]);
  useEffect(() => {
    const refresh = () => setPrivateCapsRevision((value) => value + 1);
    window.addEventListener('focus', refresh);
    window.addEventListener(AI_CONFIGS_CHANGED, refresh);
    return () => {
      window.removeEventListener('focus', refresh);
      window.removeEventListener(AI_CONFIGS_CHANGED, refresh);
    };
  }, []);
  const setHistoryOpen = onHistoryOpenChange;
  const [referenceBusy, setReferenceBusy] = useState(false);
  const [referenceImages, setReferenceImages] = useState<AssetPromptReference[]>([]);
  const history = useShotImageGeneration({ shotId: shot.id, enabled: true });

  const [taskId, setTaskId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [toolBusy, setToolBusy] = useState(false);
  const images = useImageGroup('shot', shot.id, onChanged);
  const [message, setMessage] = useState('');
  const attemptScope = creationScope(`shot-image-submission:${projectId}:${shot.workspace_id}:${shot.episode_id}:${shot.id}`);
  const currentScope = useRef(attemptScope);
  currentScope.current = attemptScope;
  const [uncertain, setUncertain] = useState<PendingShotGeneration | null>(null);
  const [recoveryBlocked, setRecoveryBlocked] = useState(false);
  const mutation = useRef(false);
  const alive = useRef(true);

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
      if (pending && (pending.body.source?.scene !== 'shot_image' || pending.body.source.shot_id !== shot.id))
        throw new Error('生成记录与镜头不一致。');
      setUncertain(pending);
    } catch (cause) {
      setRecoveryBlocked(true);
      setMessage(errorMessage(cause));
    }
  }, [attemptScope, shot.id]);
  const defaultReferences = useMemo(() => [...assets
    .filter((asset) => shot.asset_ids.includes(asset.id) && asset.media_id)
    .map((asset) => ({ media_id: asset.media_id!, name: asset.name, url: asset.image?.url ?? null }))], [assets, shot.asset_ids]);
  const referenceMetadata = useMemo(() => [...availableReferences, ...defaultReferences], [availableReferences, defaultReferences]);
  const initialized = useRef<typeof draft.session | null>(null);
  useEffect(() => {
    if (disabled || !draft.loaded || !referencesReady || initialized.current === draft.session) return;
    initialized.current = draft.session;
    if (draft.status === 'idle') draft.edit({
      input_text: draft.value.input_text || shot.script,
      reference_media_ids: [...new Set(defaultReferences.map((item) => item.media_id))],
    });
  }, [disabled, draft.loaded, draft.session, draft.status, referencesReady, defaultReferences, shot.script]);
  const activeTask = history.tasks.find((task) => task.status === 'queued' || task.status === 'running');
  const running = !!activeTask || images.group?.status === 'generating';
  const [taskBusy, setTaskBusy] = useState(false);
  const inputDisabled = disabled || busy || toolBusy || referenceBusy || taskBusy || running || !draft.loaded || !referencesReady;
  const refreshGeneration = useCallback(async () => { await Promise.all([history.refresh(), images.refresh()]); }, [history.refresh, images.refresh]);
  const blockReason = privateCapsError || imageGenerationBlockReason(actualModelId, privateCapabilities ?? capabilities,
    draft.value.reference_media_ids.length, privateCapsLoading) || (!draft.loaded ? '正在载入生成设置…' :
      draft.status === 'error' || draft.status === 'conflict' ? '请先处理生成设置保存提示。' : '') ||
    (!referencesReady ? '正在读取参考图片…' : '');
  const sendReason = uncertain
    ? '上次图片请求仍待核对，已保留原请求。'
    : recoveryBlocked
      ? '生成恢复记录无法读取，请从保存详情处理恢复记录。'
      : disabled
        ? '镜头存在未解决的编辑或保存状态，请先核对。'
        : toolBusy
          ? '图片操作正在进行，请稍候。'
          : referenceBusy
            ? '参考图片正在上传，请稍候。'
            : blockReason;
  async function generate() {
    if (mutation.current || running || disabled || toolBusy || referenceBusy || blockReason || uncertain || recoveryBlocked)
      return;
    if (!draft.value.input_text.trim() && !shot.script.trim() &&
      (!shot.title?.trim() || ['未命名分镜', '未命名镜头'].includes(shot.title.trim())) &&
      !draft.value.reference_media_ids.length && !assets.some((asset) =>
        shot.asset_ids.includes(asset.id) && hasAssetImageContent({ name: '', subject: asset.subject }))) {
      setMessage('请填写画面要求、镜头内容或添加参考图片。');
      document.getElementById(promptId.current)?.focus();
      return;
    }
    mutation.current = true;
    setBusy(true);
    setMessage('');
    let prepared: PreparedShot | null = null;
    let submitted = false;
    try {
      prepared = await prepareShot();
      if (!prepared || !alive.current || !prepared.isCurrent()) return;
      const current = prepared.shot;
      const latestCaps = await aiModelConfigs.capabilities(draft.value.model_config_id ?? actualModelId!);
      if (!alive.current || !prepared.isCurrent()) return;
      setPrivateCapabilities(latestCaps);
      const reason = imageGenerationBlockReason(actualModelId, latestCaps, draft.value.reference_media_ids.length, false);
      if (reason) { setMessage(reason); return; }
      const settings = draft.value.image_settings;
      if (settings?.resolution && !imageResolutionForModel(settings.resolution, latestCaps)) {
        draft.edit({ image_settings: { ...settings, resolution: null } });
      }
      const savedDraft = await draft.flush();
      if (!savedDraft || !prepared.isCurrent() || !alive.current) return;
      const body = {
        config_id: savedDraft.model_config_id ?? actualModelId,
        source: {
          scene: 'shot_image' as const,
          project_id: current.project_id, workspace_id: current.workspace_id, episode_id: current.episode_id,
          shot_id: current.id, row_version: current.row_version, context_hash: current.context_hash,
          context_mode: 'saved' as const, layout: savedDraft.image_settings?.layout ?? 'single',
          draft_id: savedDraft.id, draft_version: savedDraft.draft_version,
        },
        input: { prompt: '', reference_media_ids: [] },
        parameters: { count: savedDraft.image_settings?.count ?? 1,
          aspect: savedDraft.image_settings?.aspect ?? undefined,
          resolution: savedDraft.image_settings?.resolution ?? undefined },
      };
      const scope = `shot-image:${projectId}:${shot.workspace_id}:${shot.episode_id}:${shot.id}`;
      const key = await requestAttempt(scope, body, attemptStorage());
      if (!alive.current || !prepared.isCurrent()) return;
      const pending: PendingShotGeneration = { format: 1, key, body };
      saveRecovery(attemptScope, pending);
      setUncertain(pending);
      submitted = true;
      await generations.generateImage(body, key);
      clearRecovery(attemptScope);
      if (!alive.current || currentScope.current !== attemptScope) return;
      clearAttempt(scope, attemptStorage());
      setUncertain(null);
      setMessage('分镜图已开始生成。');
      await refreshGeneration();
    } catch (cause) {
      const rejected = cause instanceof ApiError && !!cause.status && cause.status < 500 && cause.status !== 408;
      if (submitted && rejected) clearRecovery(attemptScope);
      if (alive.current && currentScope.current === attemptScope) {
        if (submitted && rejected) setUncertain(null);
        setMessage(
          cause instanceof ApiError &&
            [
              'generation_unsupported_parameters',
              'generation_unsupported_image_size',
              'reference_limit_exceeded',
            ].includes(cause.code)
            ? '当前模型不支持所选画幅、分辨率、张数或参考图数量。请核对模型与图片设置；不会自动丢弃参考图或更换参数。'
            : errorMessage(cause),
        );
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
      const receipt = await generations.lookup('image', uncertain.key);
      if (!alive.current || currentScope.current !== attemptScope) return;
      if (!receipt) {
        setMessage('暂未查到原图片任务，请稍后再次核对。当前不会重新提交。');
        return;
      }
      clearRecovery(attemptScope);
      clearAttempt(`shot-image:${projectId}:${shot.workspace_id}:${shot.episode_id}:${shot.id}`, attemptStorage());
      setUncertain(null);
      setMessage(`已找到原图片任务 ${receipt.generation_id}。`);
      await refreshGeneration();
    } catch (cause) {
      if (alive.current && currentScope.current === attemptScope)
        setMessage(`原图片请求核对失败：${errorMessage(cause)}`);
    } finally {
      mutation.current = false;
      if (alive.current) setBusy(false);
    }
  }

  const imagePreparation = useRef<PreparedShot | null>(null);
  const imageBusy = useCallback((next: boolean) => {
    setToolBusy(next);
    if (!next) { imagePreparation.current?.release(); imagePreparation.current = null; }
  }, []);
  const beforeImageChange = useCallback(async () => {
    const prepared = await prepareShot('adoption');
    if (!prepared?.isCurrent()) { prepared?.release(); return false; }
    imagePreparation.current = prepared;
    return true;
  }, [prepareShot]);
  const api = storyboardApi(projectId, shot.workspace_id, shot.episode_id);
  async function uploadArtwork(file: File) {
    if (disabled || mutation.current) return;
    mutation.current = true; setBusy(true); setMessage('');
    let prepared: PreparedShot | null = null;
    try {
      prepared = await prepareShot('adoption');
      if (!prepared?.isCurrent()) return;
      const group = await api.uploadImages(shot.id, [file]);
      const item = group.items[0];
      await api.selectImage(shot.id, { group_id: group.id, item_id: item.id,
        expected_target_version: prepared.shot.row_version,
        expected_primary_version: group.primary_version, expected_item_version: item.item_version });
      onChanged(); await images.refresh();
    } catch (cause) { if (alive.current) setMessage(errorMessage(cause)); await images.refresh(); }
    finally { prepared?.release(); mutation.current = false; if (alive.current) setBusy(false); }
  }
  async function withdrawArtwork() {
    if (disabled || mutation.current || !shot.image) return;
    if (!(await confirmAction('撤下当前分镜图？图片仍保留在历史中，可以重新采用。', { className: 'standard-creation-dialog' }))) return;
    mutation.current = true; setBusy(true); setMessage('');
    let prepared: PreparedShot | null = null;
    try {
      prepared = await prepareShot('adoption');
      if (!prepared?.isCurrent()) return;
      await api.withdrawImage(shot.id, prepared.shot.row_version);
      onChanged(); await images.refresh();
    } catch (cause) { if (alive.current) setMessage(errorMessage(cause)); }
    finally { prepared?.release(); mutation.current = false; if (alive.current) setBusy(false); }
  }
  useEffect(() => { onMediaActions({ upload: uploadArtwork, withdraw: withdrawArtwork }); return () => onMediaActions(null); });
  const pending = useRef(false);
  pending.current = busy || toolBusy || referenceBusy || taskBusy || !!uncertain || recoveryBlocked;
  useEffect(() => {
    registerBarrier({ hasUnsettled: () => draft.session.hasUnsettled() || pending.current,
      hasMemoryOnlyChanges: () => draft.session.hasMemoryOnlyChanges(),
      flush: async () => !pending.current && !!(await draft.flush()) });
    return () => registerBarrier(null);
  }, [registerBarrier, draft.session, draft.flush]);
  const addReference = useCallback(
    async (mediaId: string) => {
      if (!draft.loaded) throw new Error('个人生成设置仍在载入');
      const value = draft.session.getSnapshot().value;
      const reference_media_ids = [...new Set([...value.reference_media_ids, mediaId])];
      if (reference_media_ids.length > 16) throw new Error('私人参考图最多 16 张');
      const known = new Map(referenceImages.map((item) => [item.media_id, item]));
      const resolve = (ids: string[]) =>
        ids.map((id) => known.get(id) ?? { media_id: id, url: null, name: '参考图片' });
      if (resolve(reference_media_ids).length > 16) throw new Error('最多使用 16 张参考图片，请先移除一张个人参考图');
      draft.edit({
        reference_media_ids,
        input_text: remapAssetPromptReferences(
          value.input_text,
          resolve(value.reference_media_ids),
          resolve(reference_media_ids),
        ),
      });
      if (!(await draft.flush())) throw new Error('私人参考图未能保存，请核对生成设置');
    },
    [draft.loaded, draft.session, draft.edit, draft.flush, referenceImages],
  );
  return (
    <section className="shot-image-candidates standard-shot-media">
      <div className="standard-object-preview" aria-label="分镜图片预览">
        <ImageGroupPreview presentation="asset-creation" group={images.group} loading={images.loading} error={images.error}
          label="分镜图" currentImage={shot.image} primaryStale={shot.image?.is_stale} disabled={disabled || busy}
          imageModelId={actualModelId} onRefresh={() => void images.refresh()} onBeforeChange={beforeImageChange}
          onChanged={onChanged} onAddReference={addReference} onUseForVideo={onUseForVideo} onBusyChange={imageBusy} />
      </div>
      <ShotGenerationSettings id="storyboard-image-settings" active={active}>
        <ShotGenerationProgress task={activeTask ?? history.tasks[0]} onRefresh={refreshGeneration} onBusy={setTaskBusy} quiet={!active} />
        <GenerationComposer feedbackRef={setModelFeedback} prompt={draft.value.input_text} label="分镜图画面要求"
          header={<PrivateReferenceImages projectId={projectId} draft={draft} disabled={inputDisabled} onBusy={setReferenceBusy}
            references={referenceMetadata} onImagesChange={setReferenceImages} />}
          onPrompt={(input_text) => draft.edit({ input_text })} busy={busy} disabled={inputDisabled}
          promptInput={(id) => { promptId.current = id; return <AssetPromptInput id={id} value={draft.value.input_text}
            onChange={(input_text) => draft.edit({ input_text })} references={referenceImages} disabled={inputDisabled} />; }}
          sendLabel="生成分镜图" sendDisabled={inputDisabled || !!sendReason} sendTitle={running ? '分镜图正在生成' : sendReason || undefined}
          onSend={() => void generate()} model={<CreationModelSelect presentation="standard-creation" optionLayout="compact"
            feedbackContainer={modelFeedback} kind="image" label="分镜生图模型" value={draft.value.model_config_id ?? modelSelection}
            disabled={inputDisabled} onResolvedChange={handleResolved} onChange={(id) => {
              draft.edit({ model_config_id: id || null }); onModelChange(id);
            }} />} parameters={<AssetGenerationParameters countPlacement="options" value={draft.value}
              disabled={inputDisabled || privateCapsLoading} onChange={draft.edit} capabilities={privateCapabilities} />} />
        <CreationDraftFeedback draft={draft} />
        {privateCapsError && <Alert quiet={!active} type="error" message={privateCapsError}
          action={<Button onClick={() => { setPrivateCapsRevision((value) => value + 1); onRefreshCapabilities(); }}>重新读取</Button>} />}
        {uncertain && !busy && <Alert quiet={!active} type="warning" message="上次图片请求仍待核对，已保留原请求。"
          action={<Button loading={busy} onClick={() => void resolveUnknown()}>核对原图片请求</Button>} />}
        {message && <Alert quiet={!active} type={feedbackType(message)} message={message} />}
      </ShotGenerationSettings>
      {historyOpen && <ShotMediaHistory title="分镜图生成记录" mediaLabel="历史图片" busy={busy || toolBusy || taskBusy}
        loading={history.loading} error={history.error} tasks={history.tasks} hasMoreTasks={history.hasMoreTasks}
        onMoreTasks={history.loadMoreTasks} onTask={(id) => { setHistoryOpen(false); setTaskId(id); }}
        onRefresh={() => void refreshGeneration()} onClose={() => setHistoryOpen(false)} renderMedia={(revision) =>
          <ImageGroupHistory key={revision} presentation="asset-creation" kind="shot" targetId={shot.id}
            disabled={disabled || busy || toolBusy} onBeforeChange={beforeImageChange} onBusyChange={imageBusy}
            onChanged={() => { onChanged(); void images.refresh(); }} />} />}
      {taskId && <TaskDetail presentation="standard-creation" id={taskId} onClose={() => setTaskId(null)}
        onChanged={() => void refreshGeneration()} onCreated={(task) => { setTaskId(task.generation_id); void refreshGeneration(); }} />}
    </section>
  );
}
