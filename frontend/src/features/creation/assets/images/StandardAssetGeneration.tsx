import { BusyButton } from '@host/shared/ui/busyButton';
import { aiModelConfigs } from '@host/api/ai-config/management';
import { errorMessage } from '@host/api/http';
import { ConfigSelect } from '@host/features/ai-config/selection/ModelSelect';
import { AssetPromptInput } from '@host/features/creation/assets/images/AssetPromptInput';
import { PrivateAssetReferences } from '@host/features/creation/assets/images/PrivateAssetReferences';
import {
  assetImageGenerationBlockReason,
  assetPrivateInputBlockReason,
  hasAssetImageContent,
  imageResolutionForModel,
} from '@host/features/creation/assets/images/asset-image-generation';
import { remapAssetPromptReferences } from '@host/features/creation/assets/images/asset-prompt-references';
import { useAssetImageGeneration } from '@host/features/creation/assets/images/useAssetImageGeneration';
import { createPortal } from 'react-dom';
import { GenerationComposer } from '@host/features/creation/shared/generation/GenerationComposer';
import { dateLabel, taskLabel } from '@host/features/generations/presentation/presentation';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { PrivateDraft } from '@host/types/creation/assets/images/StandardAssetGeneration';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetScope, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { CreationDraftValue } from '@host/types/creation/drafts/requests';
import type { GenerationSummary } from '@host/types/generations/api';
import type { ImageGroup } from '@host/types/media/image-groups';
import { Button, Popover, Select, Skeleton, Tabs, Tag } from 'antd';
import { ChevronDown, History, RefreshCw, SlidersHorizontal, X } from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import './assetGenerationHistory.css';
export const emptyAssetGeneration: CreationDraftValue = {
  model_config_id: null,
  input_text: '',
  image_settings: { count: 1 },
  video_settings: null,
  reference_media_ids: [],
};

export function AssetGenerationParameters({
  value,
  disabled,
  onChange,
  capabilities,
  countPlacement = 'inline',
}: {
  value: CreationDraftValue;
  disabled: boolean;
  onChange: (value: Partial<CreationDraftValue>) => void;
  capabilities?: AiModelCapabilitiesDto | null;
  countPlacement?: 'inline' | 'options';
}) {
  const settings = value.image_settings ?? { count: 1 };
  const selectedResolution = imageResolutionForModel(settings.resolution, capabilities);
  const set = (patch: Partial<NonNullable<CreationDraftValue['image_settings']>>) =>
    onChange({ image_settings: { ...settings, ...patch } });
  const supports = (key: string) => !capabilities?.known || capabilities.parameters.includes(key);
  const [optionsOpen, setOptionsOpen] = useState(false);
  const optionsId = useId();
  const trigger = useRef<HTMLElement | null>(null);
  const options = useRef<HTMLDivElement | null>(null);
  const closeOptions = useCallback(() => {
    setOptionsOpen(false);
    requestAnimationFrame(() => {
      if (trigger.current?.isConnected) trigger.current.focus({ preventScroll: true });
    });
  }, []);
  useEffect(() => {
    if (!optionsOpen) return;
    const frame = requestAnimationFrame(() => {
      const selected = options.current?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]:not(:disabled)');
      (selected ?? options.current?.querySelector<HTMLButtonElement>('button:not(:disabled)'))?.focus({
        preventScroll: true,
      });
    });
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      closeOptions();
    };
    document.addEventListener('keydown', escape, true);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('keydown', escape, true);
    };
  }, [optionsOpen, closeOptions]);
  const ratios = ['9:16', '2:3', '3:4', '1:1', '4:3', '3:2', '16:9'];
  const aspectUnavailableReason = (aspect: string) =>
    ['2:3', '3:2'].includes(aspect)
      ? `当前暂不支持 ${aspect} 比例`
      : !supports('aspect')
        ? '当前模型不支持比例设置'
        : undefined;
  return (
    <>
      <Popover
        trigger="click"
        placement="top"
        arrow={false}
        destroyOnHidden
        open={optionsOpen}
        onOpenChange={setOptionsOpen}
        overlayClassName={`standard-image-options-popover standard-creation-popup${countPlacement === 'options' ? ' is-asset-options' : ''}`}
        content={
          <div id={optionsId} ref={options} className="standard-image-options" role="dialog" aria-label="生成选项">
            <header className="standard-output-options-heading">
              <span>{countPlacement === 'options' ? '生成选项' : '比例与分辨率'}</span>
              <Button
                type="text"
                aria-label="关闭生成选项"
                title="关闭生成选项"
                icon={<X size={16} />}
                onClick={closeOptions}
              />
            </header>
            <fieldset>
              <legend>比例</legend>
              <div className="standard-image-ratios">
                {ratios.map((aspect) => {
                  const [x, y] = aspect.split(':').map(Number);
                  const unavailableReason = aspectUnavailableReason(aspect);
                  return (
                    <button
                      key={aspect}
                      type="button"
                      aria-label={`画面比例 ${aspect}`}
                      aria-pressed={settings.aspect === aspect}
                      title={unavailableReason}
                      disabled={disabled || !!unavailableReason}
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
              <Button
                type="text"
                size="small"
                className="standard-image-default standard-image-aspect-default"
                aria-label="使用模型默认比例"
                aria-pressed={settings.aspect == null}
                disabled={disabled || !supports('aspect')}
                onClick={() => set({ aspect: null })}
              >
                模型默认
              </Button>
              <p className="standard-image-options-help">
                {supports('aspect') ? '2:3、3:2 比例暂不可用。' : '当前模型不支持比例设置。'}
              </p>
            </fieldset>
            <fieldset>
              <legend>分辨率</legend>
              <div className="standard-image-resolutions">
                {(capabilities?.image_input?.resolutions ?? ['1K', '2K', '4K']).map((resolution) => (
                  <button
                    key={resolution}
                    type="button"
                    aria-pressed={selectedResolution === resolution}
                    title={!supports('resolution') ? '当前模型不支持分辨率设置' : undefined}
                    disabled={disabled || !supports('resolution')}
                    onClick={() => set({ resolution })}
                  >
                    {resolution}
                  </button>
                ))}
              </div>
              <Button
                type="text"
                size="small"
                className="standard-image-default standard-image-resolution-default"
                aria-label="使用模型默认分辨率"
                aria-pressed={selectedResolution == null}
                disabled={disabled || !supports('resolution')}
                onClick={() => set({ resolution: null })}
              >
                模型默认
              </Button>
              {!supports('resolution') && <p className="standard-image-options-help">当前模型不支持分辨率设置。</p>}
            </fieldset>
            {countPlacement === 'options' && (
              <fieldset>
                <legend>选择张数</legend>
                <div className="standard-image-resolutions">
                  {([1, 2, 4] as const).map((count) => (
                    <button
                      key={count}
                      type="button"
                      aria-label={`生成 ${count} 张图片`}
                      aria-pressed={settings.count === count}
                      title={!supports('count') ? '当前模型不支持张数设置' : undefined}
                      disabled={disabled || !supports('count')}
                      onClick={() => set({ count })}
                    >
                      {count} 张
                    </button>
                  ))}
                </div>
                {!supports('count') && <p className="standard-image-options-help">当前模型不支持张数设置。</p>}
              </fieldset>
            )}
          </div>
        }
      >
        <Button
          className="standard-image-output"
          type="text"
          disabled={disabled}
          aria-label="比例与分辨率"
          title={countPlacement === 'options' ? '设置比例、分辨率与张数' : '设置比例与分辨率'}
          aria-haspopup="dialog"
          aria-expanded={optionsOpen}
          aria-controls={optionsId}
          onFocus={(event) => {
            trigger.current = event.currentTarget;
          }}
          onClick={(event) => {
            trigger.current = event.currentTarget;
          }}
          icon={<SlidersHorizontal size={14} />}
        >
          <span>{settings.aspect || '比例'}</span>
          <span className="standard-image-output-separator" aria-hidden="true" />
          <span>{selectedResolution || '默认'}</span>
          {countPlacement === 'options' && (
            <>
              <span className="standard-image-output-separator" aria-hidden="true" />
              <span>{settings.count}张</span>
            </>
          )}
        </Button>
      </Popover>
      {countPlacement === 'inline' && (
        <Select
          classNames={{ popup: { root: 'standard-creation-popup' } }}
          className="standard-image-count"
          aria-label="生成张数"
          value={settings.count}
          disabled={disabled || !supports('count')}
          suffixIcon={<ChevronDown size={14} />}
          options={[1, 2, 4].map((value) => ({ value, label: `${value} 张` }))}
          onChange={(count) => set({ count })}
        />
      )}
    </>
  );
}

export function StandardAssetGeneration({
  asset,
  assets,
  scope,
  draft,
  readOnly,
  disabled,
  currentGroup,
  historyOpen,
  onCloseHistory,
  onSaveBeforeGenerate,
  onCandidatesChanged,
  onSubmissionBusyChange,
  onVersionConflict,
  candidateHistory,
  historyActions,
  feedbackTarget,
}: {
  asset: LibraryAssetRead;
  assets: LibraryAssetRead[];
  scope: Extract<AssetScope, { kind: 'project' }>;
  draft: PrivateDraft;
  readOnly: boolean;
  disabled: boolean;
  currentGroup: ImageGroup | null;
  historyOpen: boolean;
  onCloseHistory: () => void;
  onSaveBeforeGenerate: () => Promise<LibraryAssetRead | null>;
  onCandidatesChanged: () => void;
  onSubmissionBusyChange: (busy: boolean) => void;
  onVersionConflict: (cause: unknown) => void;
  candidateHistory?: ReactNode;
  historyActions?: ReactNode;
  feedbackTarget: HTMLElement | null;
}) {
  const [modelFeedback, setModelFeedback] = useState<HTMLDivElement | null>(null);
  const [presetTarget, setPresetTarget] = useState<HTMLSpanElement | null>(null);
  const promptId = useRef('');
  const [inputError, setInputError] = useState('');
  const generation = useAssetImageGeneration(
    asset,
    onSaveBeforeGenerate,
    onCandidatesChanged,
    onSubmissionBusyChange,
    onVersionConflict,
    draft.flush,
  );
  const { tasks, historyLoaded, historyLoading, refreshError, submitError, submitting, actionTaskId } = generation;
  const [references, setReferences] = useState({
    blocked: true,
    sharedIds: [] as string[],
  });
  const [referenceImages, setReferenceImages] = useState<AssetPromptReference[]>([]);
  const [capabilities, setCapabilities] = useState<AiModelCapabilitiesDto | null>(null);
  const [capabilityError, setCapabilityError] = useState('');
  const [capabilityLoading, setCapabilityLoading] = useState(false);
  const [capabilityRevision, setCapabilityRevision] = useState(0);
  const [historyRevision, setHistoryRevision] = useState(0);
  const configId = draft.value.model_config_id ?? undefined;
  useEffect(() => {
    const controller = new AbortController();
    setCapabilities(null);
    setCapabilityError('');
    if (!configId) {
      setCapabilityLoading(false);
      return;
    }
    setCapabilityLoading(true);
    aiModelConfigs
      .capabilities(configId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setCapabilities(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setCapabilityError(`模型能力读取失败：${errorMessage(cause)}`);
      })
      .finally(() => {
        if (!controller.signal.aborted) setCapabilityLoading(false);
      });
    return () => controller.abort();
  }, [configId, capabilityRevision]);
  const onReferenceState = useCallback((value: { blocked: boolean; sharedIds: string[] }) => setReferences(value), []);
  const selectModel = useCallback(
    (id: string | undefined) => {
      if (draft.loaded && !readOnly) draft.edit({ model_config_id: id ?? null });
    },
    [draft.loaded, draft.edit, readOnly],
  );
  const privateBlocked = !draft.loaded || ['error', 'conflict', 'loading'].includes(draft.status);
  const currentGroupTaskId = currentGroup?.task_id;
  const activeTasks = tasks.filter((task) => task.status === 'queued' || task.status === 'running');
  const activeTask = activeTasks.find((task) => task.generation_id === currentGroupTaskId) ??
    (activeTasks.length === 1 ? activeTasks[0] : undefined);
  const currentGroupTask = tasks.find((task) => task.generation_id === currentGroupTaskId);
  const failure = currentGroupTask?.status === 'failed' ? currentGroupTask : tasks[0]?.status === 'failed' ? tasks[0] : undefined;
  const failedTask = currentGroup?.status === 'needs_review' && currentGroupTaskId === failure?.generation_id ? undefined : failure;
  const generating = submitting || activeTasks.length > 0;
  const taskError = !generating && failedTask?.config?.id === configId ? failedTask?.error?.message : undefined;
  const generationError = submitError || refreshError || taskError;
  const blocked = readOnly || disabled || generating || !!actionTaskId || privateBlocked;
  const protocolIssue = capabilities?.known === false ? '当前模型接口不可用，请在模型配置中选择正确的接口类型。' : '';
  const reason =
    assetImageGenerationBlockReason(configId) ??
    assetPrivateInputBlockReason(
      draft.value.input_text,
      references.sharedIds,
      draft.value.reference_media_ids,
      !!capabilities?.reference_images,
      capabilities?.image_input?.max_references,
    );
  const blockMessage =
    (readOnly ? '只读，无法生成' : '') ||
    capabilityError ||
    protocolIssue ||
    (generation.uncertain ? '上次生成的受理结果待确认，请先核对原请求。' : '') ||
    (privateBlocked ? draft.message || '生成设置尚未就绪，请检查保存状态。' : '') ||
    (references.blocked ? '参考图片尚未就绪，请在参考图片区域重试读取或完成上传。' : '') ||
    (disabled ? '素材存在未解决的编辑或保存状态，请先核对。' : '') ||
    reason ||
    '';
  const retry = async (task: GenerationSummary) => {
    if (await confirmAction('将按原输入重新生成本组，可能再次计费。确定重试？', {
      className: 'standard-creation-dialog',
    })) void generation.perform(task, 'retry');
  };
  return (
    <>
      <GenerationComposer
          header={
            <div className="assetGenerationHeading">
              <PrivateAssetReferences
                presentation="composer"
                assetId={asset.id}
                assets={assets}
                projectId={scope.projectId}
                workspaceId={scope.workspaceId}
                privateIds={draft.value.reference_media_ids}
                saved={draft.saved}
                disabled={blocked}
                onChange={(ids, mapping) => draft.edit({
                  reference_media_ids: ids,
                  input_text: remapAssetPromptReferences(draft.session.getSnapshot().value.input_text, mapping.before, mapping.after),
                })}
                onState={onReferenceState}
                onImagesChange={setReferenceImages}
                onBusyChange={onSubmissionBusyChange}
              />
            </div>
          }
          feedbackRef={setModelFeedback}
          prompt={draft.value.input_text}
          onPrompt={(input_text) => { setInputError(''); draft.edit({ input_text }); }}
          promptInput={(id) => { promptId.current = id; return (
            <AssetPromptInput
              id={id}
              ariaLabel="资产图片提示词"
              value={draft.value.input_text}
              onChange={(input_text) => { setInputError(''); draft.edit({ input_text }); }}
              references={referenceImages}
              presetKind={asset.kind}
              presetTarget={presetTarget}
              disabled={blocked}
            />
          ); }}
          model={
            <ConfigSelect
              presentation="standard-creation"
              optionLayout="compact"
              feedbackContainer={modelFeedback}
              kind="image"
              value={configId}
              onChange={selectModel}
              onResolvedChange={selectModel}
              disabled={blocked}
              label="生图模型"
            />
          }
          parameters={
            <>
              <AssetGenerationParameters value={draft.value} disabled={blocked}
                onChange={draft.edit} capabilities={capabilities} />
              <span className="assetPresetSlot" ref={setPresetTarget} />
            </>
          }
          sendTitle={generating ? (submitting ? '正在提交生成请求…' : undefined) :
            (capabilityLoading ? '正在核对模型能力…' : blockMessage || undefined)}
          sendDisabled={
            blocked || generation.uncertain || references.blocked || capabilityLoading || !!(capabilityError || protocolIssue || reason)
          }
          blocker={protocolIssue ? {
            message: protocolIssue,
            actions: <Button size="small" href="/settings/models?type=image">图片模型配置</Button>,
          } : undefined}
          busy={generating}
          stop={generating ? {
            disabled: readOnly || submitting || !!actionTaskId || !activeTask?.can_cancel,
            onClick: () => { if (activeTask?.can_cancel) void generation.perform(activeTask, 'cancel'); },
          } : undefined}
          disabled={blocked}
          label="图片提示词"
          sendLabel="生成"
          onSend={() => {
            if (!draft.value.input_text.trim() && !hasAssetImageContent(asset) &&
              !references.sharedIds.length && !draft.value.reference_media_ids.length) {
              setInputError('请填写画面要求、主体内容或添加参考图片。');
              document.getElementById(promptId.current)?.focus();
              return;
            }
            setInputError('');
            const settings = draft.value.image_settings;
            if (settings?.resolution && !imageResolutionForModel(settings.resolution, capabilities)) {
              draft.edit({ image_settings: { ...settings, resolution: null } });
            }
            void generation.submit(scope);
          }}
        />
      {feedbackTarget && createPortal(<>
      {!generating && failedTask?.can_retry && !readOnly && <div className="workbenchTaskLine">
        <span>生成失败</span><Button type="text" size="small" disabled={disabled || !!actionTaskId}
          onClick={() => void retry(failedTask)}>重试本组</Button>
      </div>}
      {inputError && <StudioFeedback type="warning" message={inputError} title="图片生成" noticeKey={`asset-image-input:${asset.id}`} />}
      {capabilityError && (
        <StudioFeedback
          type="error"
          title="素材生图模型"
          noticeKey={`asset-capabilities:${asset.id}`}
          message={capabilityError}
          actions={
            <Button size="small" onClick={() => setCapabilityRevision((value) => value + 1)}>
              重试读取能力
            </Button>
          }
        />
      )}
      {draft.message && (
        <StudioFeedback
          type={draft.status === 'conflict' ? 'warning' : draft.status === 'error' ? 'error' : 'info'}
          quiet={draft.status !== 'conflict' && draft.status !== 'error'}
          title={`生成设置 · ${asset.name}`}
          noticeKey={`asset-generation-draft:${asset.id}`}
          message={draft.message}
          actions={
            draft.status === 'error' ? (
              <Button size="small" onClick={() => void draft.retry()}>
                核对并重试保存
              </Button>
            ) : draft.status === 'conflict' ? (
              <Button size="small" onClick={() => void draft.reload()}>
                载入服务端设置
              </Button>
            ) : undefined
          }
        />
      )}
      {generationError && (
        <StudioFeedback
          type={generation.uncertain ? 'warning' : 'error'}
          title={`图片生成 · ${asset.name}`}
          noticeKey={`asset-generation:${submitError || refreshError ? asset.id : failedTask?.generation_id}`}
          message={generationError}
          actions={
            generation.uncertain ? (
              <BusyButton
                size="small"
                loading={generation.reconciling}
                onClick={() => void generation.reconcileSubmission()}
              >
                核对原生成请求
              </BusyButton>
            ) : refreshError ? (
              <Button size="small" onClick={() => void generation.load()}>
                重新读取生成记录
              </Button>
            ) : undefined
          }
        />
      )}
      </>, feedbackTarget)}
      {historyOpen && (
        <Dialog
          title={`${asset.name} · 生成记录`}
          className="asset-generation-history-dialog assetGenerationHistoryDialog standard-creation-dialog"
          onClose={onCloseHistory}
        >
          <Tabs className="assetHistoryTabs" defaultActiveKey="images" tabBarExtraContent={
            <BusyButton type="text" size="small" icon={<RefreshCw size={14} />} loading={historyLoading}
              onClick={() => { setHistoryRevision((value) => value + 1); void generation.load(); }}>刷新</BusyButton>
          } items={[
            { key: 'images', label: '图片历史', children: <div key={historyRevision}>{candidateHistory}</div> },
            { key: 'tasks', label: '生成任务', children: <>
          {refreshError && <StudioFeedback type="error" title="生成任务" noticeKey={`asset-history:${asset.id}`}
            message={refreshError} actions={<Button onClick={() => void generation.load()}>重新读取生成记录</Button>} />}
          {historyLoading && !historyLoaded ? (
            <div className="assetHistoryLoading" role="status" aria-label="正在读取生成任务">
              <Skeleton active paragraph={{ rows: 4 }} />
            </div>
          ) : !tasks.length && !refreshError ? (
            <div className="assetHistoryEmpty"><History size={24} strokeWidth={1.5} aria-hidden="true" /><span>暂无生成任务</span></div>
          ) : (
            <div className="asset-generation-tasks">
              {tasks.map((task) => (
                <article key={task.generation_id} className="assetHistoryTask" title={`任务 ${task.generation_id}`}>
                  <div className="assetHistoryTaskInfo">
                    <strong>{task.config?.name || '图片生成'}</strong>
                    <time>{dateLabel(task.created_at)}</time>
                  </div>
                    <Tag className={'generation-status status-' + task.status}>{taskLabel(task)}</Tag>
                  <div className="assetHistoryTaskActions">
                    {task.can_cancel && !readOnly && (
                      <BusyButton
                        type="link"
                        loading={actionTaskId === task.generation_id}
                        disabled={!!actionTaskId}
                        onClick={async () => {
                          if (
                            await confirmAction('模型调用可能已经发生。仍要请求取消任务吗？', {
                              className: 'standard-creation-dialog',
                            })
                          )
                            void generation.perform(task, 'cancel');
                        }}
                      >
                        请求取消
                      </BusyButton>
                    )}
                    {task.can_resume && !readOnly && (
                      <BusyButton
                        type="link"
                        loading={actionTaskId === task.generation_id}
                        disabled={!!actionTaskId}
                        onClick={async () => {
                          if (
                            await confirmAction('恢复将继续查询或保存既有调用。确定恢复？', {
                              className: 'standard-creation-dialog',
                            })
                          )
                            void generation.perform(task, 'resume');
                        }}
                      >
                        安全恢复
                      </BusyButton>
                    )}
                    {task.can_retry && !readOnly && (
                      <BusyButton
                        type="link"
                        loading={actionTaskId === task.generation_id}
                        disabled={!!actionTaskId}
                        onClick={() => void retry(task)}
                      >
                        按旧输入重新生成
                      </BusyButton>
                    )}
                  </div>
                  {task.error && <p className="assetHistoryTaskError">{task.error.message}</p>}
                </article>
              ))}
            </div>
          )}
          {generation.hasMore && (
            <BusyButton
              className="assetHistoryLoadMore"
              loading={generation.loadingMore}
              disabled={historyLoading}
              onClick={() => void generation.loadMore()}
            >
              加载更多生成记录
            </BusyButton>
          )}
          </> },
          ]} />
          <div className="production-dialog-footer">
            {historyActions}
            <Button onClick={onCloseHistory}>关闭</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
