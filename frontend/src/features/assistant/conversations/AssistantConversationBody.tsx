import { ProviderModelPicker } from '@host/features/ai-config/selection/providerModelPicker';
import { assistantApi } from '@host/api/assistant/conversations/requests';
import { AgentContextComposer } from '@host/features/assistant/attachments/AgentContextComposer';
import { AssistantComposerTools } from '@host/features/assistant/composer/AssistantComposerTools';
import { AssistantMentionTextarea } from '@host/features/assistant/composer/AssistantMentionTextarea';
import { useAssistantComposer } from '@host/features/assistant/composer/useAssistantComposer';
import { AssistantDiscussionHistory } from '@host/features/assistant/history/AssistantDiscussionHistory';
import { DirectorPlanCard } from '@host/features/assistant/plan/directorPlanCard';
import { sameDirectorTarget } from '@host/features/assistant/plan/directorPresentation';
import { AssistantPlanCard } from '@host/features/assistant/plan/assistantPlanCard';
import { AssistantStarters } from '@host/features/assistant/messages/assistantStarters';
import { AssistantTranscript } from '@host/features/assistant/messages/AssistantTranscript';
import { AssistantQuestionDock } from '@host/features/assistant/questions/AssistantQuestionDock';
import { materialIdentity } from '@host/features/assistant/references/assistant-materials';
import { skillToken } from '@host/features/assistant/skills/assistant-skill-token';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AssistantSuggestion } from '@host/types/assistant/api';
import type { AssistantComposerToolsController } from '@host/types/assistant/composer/tools';
import type { AssistantConversationProps } from '@host/types/assistant/conversations/AssistantConversationBody';
import { Button, Checkbox, Select, Tooltip } from 'antd';
import { Clapperboard, LockKeyhole } from 'lucide-react';
import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react';
export function AssistantConversationBody(props: AssistantConversationProps) {
  const {
    conversationId,
    ensureConversation,
    accountId,
    executionTarget,
    layout,
    discussionHistory,
    readOnly,
    mentionReferences,
    onOpenModelSettings,
  } = props;
  const {
    runtime,
    recoveryError,
    rereadRecovery,
    cleanupRecovery,
    acceptedSend,
    acceptedControl,
    pinned,
    historyRequest,
    setHistoryRequest,
    setHistoryBusy,
    setHistoryPending,
    draft,
    visibleDraft,
    setDraft,
    skills,
    setSkills,
    setSkillsDirty,
    draftError,
    setDraftError,
    models,
    modelId,
    setModelId,
    modelsLoading,
    modelsError,
    setModelRevision,
    contextBusy,
    setContextBusy,
    contextBlockReason,
    setContextBlockReason,
    materials,
    setMaterials,
    restoreMaterials,
    setRestoreMaterials,
    materialsError,
    setMaterialsError,
    setMaterialsRevision,
    task,
    planTask,
    defaultPlanTaskId,
    reviewedDirectorId,
    setReviewedDirectorId,
    directorStart,
    directorInputState,
    startDirector,
    setDirectorStart,
    directorEdit,
    setDirectorEdit,
    acceptHistory,
    selectedSkills,
    pendingControl,
    busy,
    actionError,
    setActionError,
    uncertain,
    sendLookup,
    checkSend,
    localMessage,
    creatingForSend,
    canDecideCount,
    dismissLocalMessage,
    inputContext,
    active,
    send,
    control,
    addMaterials,
    removeMaterial,
    newTask,
    changeDraft,
    changeSkills,
    contextDisabled,
    stopTaskId,
    canStop,
    controlsBlocked,
    stopping,
    blocked,
    taskModelName,
    canChangeModel,
    needsUnknownConfirmation,
    confirmUnknown,
    setConfirmUnknown,
  } = useAssistantComposer(props);
  useEffect(() => {
    if (runtime.conversationTitle) {
      props.onConversationTitleChange?.(
        runtime.conversationTitle.title,
        runtime.conversationTitle.row_version,
      );
    }
  }, [props.onConversationTitleChange, runtime.conversationTitle]);
  const modelControl = task && !canChangeModel ? (
    <Tooltip title="当前任务执行期间固定使用此模型，暂停或停止并结算后可切换。" trigger={['hover', 'focus', 'click']}>
      <Button
        type="text"
        size="small"
        className="ai-assistant-model ai-assistant-model-locked"
        aria-label={`助手模型：${taskModelName}，当前任务已锁定`}
        icon={<LockKeyhole size={12} aria-hidden="true" />}
      >
        <span className="ai-assistant-model-name">{taskModelName}</span>
      </Button>
    </Tooltip>
  ) : (
    <ProviderModelPicker className="ai-assistant-model" quiet compact label="助手模型" value={modelId}
      loading={modelsLoading} disabled={runtime.loading || !!busy || contextBusy || !!uncertain || readOnly || runtime.accessEnded}
      placeholder="选择模型" items={models.map(item => ({
        value: item.id, label: item.name, detail: item.model_key,
        providerId: item.connection_id, providerName: item.connection_name,
      }))} onChange={id => { if (id) setModelId(id); }} />
  );
  const toolsDisabled = contextDisabled || contextBusy || runtime.loading || runtime.accessEnded;
  const isStarting = !runtime.loading && !runtime.accessEnded && !localMessage && !active && !runtime.messages.length && !runtime.traceBlocks.length;
  const composer = useRef<HTMLElement>(null);
  const toolsRef = useRef<AssistantComposerToolsController>(null);
  const [planSelection, setPlanSelection] = useState<Parameters<NonNullable<ComponentProps<typeof DirectorPlanCard>['onSelection']>>[0]>();
  const preparedSuggestion = useRef<{ text: string; key?: string }>(undefined);
  async function prepareSuggestion(suggestion: AssistantSuggestion) {
    if (executionTarget?.mode !== 'standard') return;
    const previous = preparedSuggestion.current;
    const extra = previous && draft.startsWith(previous.text) ? draft.slice(previous.text.length) : '';
    if (draft.trim() && !extra && draft !== previous?.text && draft !== suggestion.prompt &&
      !await confirmAction('使用建议会替换当前输入的文字，已选引用会保留。', { title: '替换当前草稿', confirmText: '使用建议' })) return;
    const reference = suggestion.reference;
    const item = reference && { ...reference, project_id: executionTarget.project_id,
      workspace_id: executionTarget.workspace_id, source_kind: 'project' as const, source_id: executionTarget.project_id,
      revision: reference.revision ?? '1', project_name: '当前作品', source_name: '工作台' };
    const key = item ? materialIdentity(item) : undefined;
    const kept = materials.filter(value => materialIdentity(value) !== previous?.key);
    const alreadyChosen = !!key && kept.some(value => materialIdentity(value) === key);
    if (item && !alreadyChosen && kept.length === 16) return false;
    setMaterials(item && !alreadyChosen ? [item, ...kept] : kept);
    preparedSuggestion.current = { text: suggestion.prompt, key: alreadyChosen ? undefined : key };
    changeDraft(suggestion.prompt + extra);
    focusInput();
    return true;
  }
  function focusInput(preferEpisode = false) {
    requestAnimationFrame(() => {
      const picker = preferEpisode && composer.current?.querySelector<HTMLInputElement>('.assistantDirectorEpisode input');
      if (picker) { picker.focus(); return; }
      const input = composer.current?.querySelector('textarea');
      input?.focus();
      input?.setSelectionRange(input.value.length, input.value.length);
    });
  }
  const directing = !!directorStart || !!task?.director;
  const selectedPlan = layout === 'standard' && !props.creative?.active?.selection && planSelection?.taskId === planTask?.id
    ? planSelection : undefined;
  const samePlanTarget = sameDirectorTarget(planTask?.execution_target, executionTarget);
  const planEpisode = props.directorEpisodes?.find(episode => episode.id === planTask?.execution_target?.episode_id);
  async function preparePlanSuggestion(promptsOnly: boolean) {
    if (!selectedPlan) return;
    const prompt = promptsOnly ? '只优化所选镜头的图／视频提示词，保持其他字段不变。' : '调整所选镜头的节奏，只改这些镜头的时长。';
    if (await prepareSuggestion({ label: prompt, prompt })) {
      setDirectorStart(undefined);
      setDirectorEdit({ ...selectedPlan, selection: { ...selectedPlan.selection, prompts_only: promptsOnly } });
    }
  }
  const currentContent = props.creative?.active;
  const toolControl = (
    <><AssistantComposerTools
      ref={toolsRef}
      layout={layout}
      task={task}
      executionTarget={executionTarget}
      toolsDisabled={toolsDisabled}
      contextBlockReason={contextBlockReason}
      inputContext={inputContext}
      onAddCanvasSelection={props.workspaceSelection?.length ? () => {
        const ids = new Set(props.workspaceSelection);
        void addMaterials((mentionReferences ?? []).filter(item => item.kind === 'node' && ids.has(item.id)));
      } : undefined}
      onAddCurrentContent={currentContent ? async () => {
        if (await addMaterials([currentContent])) focusInput();
      } : undefined}
      selectedSkills={selectedSkills}
      changeSkills={(next) => {
        if (next.length && directing) newTask();
        changeSkills(next);
      }}
    />
    {executionTarget && layout !== 'standard' && <Button type="text" size="small" className="assistantDirectorToggle"
      icon={<Clapperboard size={15} aria-hidden="true" />} aria-pressed={directing}
      title={directing ? '切回普通聊天' : undefined} disabled={toolsDisabled || active || !!runtime.queuedRuns.length || (executionTarget.mode === 'standard' && !props.directorEpisodes)}
      onClick={() => {
        if (directorStart) setDirectorStart(undefined);
        else if (task?.director) newTask();
        else startDirector({});
        focusInput(!directing);
      }}>导演执导</Button>}
    </>
  );
  // A single action slot: clearing the highest-priority blocker reveals the next one.
  const notice = (message: string, actions: ReactNode) => (
    <div className="ai-assistant-notice" data-assistant-notice role="group" aria-label="需要处理">
      <span role="status">{message}</span>{actions}
    </div>
  );
  const recoveryNotice = runtime.accessEnded
    ? notice(runtime.error || '无法访问此对话。', null)
    : recoveryError || acceptedSend || acceptedControl
      ? notice(actionError || (recoveryError ? '本机记录无法读取，原输入已保留。' : '请求已受理，请清理本机记录。'),
        <>
          {recoveryError && <Button size="small" disabled={!!busy} onClick={rereadRecovery}>重新读取</Button>}
          <Button size="small" disabled={!!busy} onClick={cleanupRecovery}>清理本机记录</Button>
        </>)
      : uncertain && (sendLookup === 'missing' || sendLookup === 'error')
        ? notice('还不能确认上一条消息是否送达。', sendLookup === 'missing' && !readOnly
          ? <Button size="small" disabled={!!busy} onClick={() => void send(uncertain)}
              title="沿原请求提交，不会为同一条消息新建任务">继续提交原消息</Button>
          : <Button size="small" disabled={!!busy} onClick={() => void checkSend(uncertain)}>核对发送结果</Button>)
        : pendingControl && !busy
          ? notice('还不能确认上次操作是否生效。',
            <Button size="small" disabled={readOnly} onClick={() => void control(pendingControl.targetId, pendingControl.body, pendingControl)}>
              按原请求核对
            </Button>)
          : null;
  const question = runtime.pendingQuestions.some((item) => item.status === 'pending' && item.request !== null)
    ? <AssistantQuestionDock key={conversationId} accountId={accountId} conversationId={conversationId}
        questions={runtime.pendingQuestions} runs={runtime.runs} tasks={runtime.tasks}
        disabled={readOnly || runtime.accessEnded || stopping} refresh={runtime.refreshQuestion} />
    : null;
  const nextAction = question ?? (materialsError
    ? notice(materialsError, <>
        {!!restoreMaterials.length && <Button size="small" onClick={() => setMaterialsRevision((value) => value + 1)}>
          重试恢复引用
        </Button>}
        <Button size="small" onClick={() => {
          setRestoreMaterials([]);
          setMaterials([]);
          setMaterialsError('');
        }}>移除旧引用</Button>
      </>)
    : needsUnknownConfirmation && !readOnly
      ? notice('再次调用模型可能产生额外费用。',
        <Checkbox checked={confirmUnknown} disabled={!!busy}
          onChange={(event) => setConfirmUnknown(event.target.checked)}>已核对，允许再次计费</Checkbox>)
      : runtime.error
        ? notice(runtime.error, <Button size="small" onClick={runtime.reconnect}>重新连接</Button>)
        : actionError || draftError
          ? notice(actionError || draftError, actionError
            ? <Button size="small" onClick={() => setActionError('')}>知道了</Button>
            : <Button size="small" onClick={() => setDraftError('')}>知道了</Button>)
          : !readOnly && (!task || canChangeModel) && (modelsError || (!modelsLoading && !models.length))
            ? notice(modelsError || '请先添加并启用文本模型。', modelsError
              ? <Button size="small" onClick={() => setModelRevision((value) => value + 1)}>重新读取</Button>
              : <Button size="small" onClick={onOpenModelSettings}>模型配置</Button>)
            : null);

  return (
    <div className={`ai-assistant-runtime${isStarting ? ' isStarting' : ''}`}>
      <AssistantTranscript
        accountId={accountId}
        conversationId={conversationId}
        pinned={pinned}
        runtime={runtime}
        layout={layout}
        active={active}
        stopping={stopping}
        contextDisabled={contextDisabled}
        readOnly={readOnly}
        controlsBlocked={controlsBlocked}
        isStarting={isStarting}
        directorHistory={{ defaultPlanTaskId, reviewedDirectorId, disabled: !!directorEdit || !!busy,
          onToggle: id => setReviewedDirectorId(current => current === id ? undefined : id) }}
        setHistoryRequest={discussionHistory ? setHistoryRequest : undefined}
        onCancelQueued={(run) => { if (run.task_id) void control(run.task_id, { kind: 'stop', queued_run_id: run.id }); }}
        onCountDecision={canDecideCount ? decision => void send(undefined, undefined, decision) : undefined}
        localMessage={localMessage}
        onRetryMessage={localMessage?.text === draft.trim() && !blocked ? () => void send() : undefined}
        onDismissMessage={dismissLocalMessage}
      />
      {planTask?.director ? <DirectorPlanCard key={planTask.id} task={planTask} accountId={accountId}
        active={active && runtime.run?.task_id === planTask.id} visible={props.visible !== false}
        readOnly={readOnly || runtime.accessEnded}
        inCurrentTarget={samePlanTarget || (executionTarget?.mode === 'standard' && planTask.execution_target?.workspace_id === executionTarget.workspace_id)}
        episodeLabel={planEpisode ? `第 ${planEpisode.position} 集` : undefined}
        workspaceSelection={samePlanTarget ? props.workspaceSelection : undefined} onPick={samePlanTarget ? props.onDirectorPick : undefined}
        onSelection={layout === 'standard' ? setPlanSelection : undefined}
        selectionScope={layout === 'standard' ? props.contextPreview?.key : undefined}
        onLocate={props.onLocateDirectorShot} onChange={props.onDirectorChange}
        onEdit={(selection, numbers) => {
          setDirectorStart(undefined);
          setDirectorEdit({ taskId: planTask.id, selection, numbers });
          if (selection.prompts_only) setDraft('仅优化所选镜头的图／视频提示词，保持其他字段不变。');
          requestAnimationFrame(() => composer.current?.querySelector('textarea')?.focus());
        }} /> : planTask && <AssistantPlanCard key={planTask.id} task={planTask}
        run={runtime.run?.task_id === planTask.id ? runtime.run : null} />}
      <footer ref={composer} className="ai-assistant-composer">
        {!readOnly && !runtime.accessEnded && (selectedPlan || !!props.creative?.suggestions.length) && !directorEdit && (
          <div className="assistantNextSteps" role="group" aria-label="建议下一步">
            <span>建议下一步</span>
            {selectedPlan ? <>
              <Button size="small" disabled={toolsDisabled} onClick={() => void preparePlanSuggestion(false)}>调整所选镜头的节奏</Button>
              <Button size="small" disabled={toolsDisabled} onClick={() => void preparePlanSuggestion(true)}>只优化所选镜头的提示词</Button>
            </> : props.creative?.suggestions.map(suggestion => <Button key={suggestion.label} size="small"
              disabled={toolsDisabled} onClick={() => void prepareSuggestion(suggestion)}>{suggestion.label}</Button>)}
          </div>
        )}
        {directorInputState?.needsEpisode && <Select className="assistantDirectorEpisode" size="small" virtual={false}
          classNames={{ popup: { root: 'standard-assistant-select-popup standard-creation-popup' } }}
          aria-label="选择执导分集" placeholder="选择执导分集" disabled={toolsDisabled}
          options={props.directorEpisodes?.map(item => ({ value: item.id, label: `第 ${item.position} 集${item.title ? ` · ${item.title}` : ''}` }))}
          onChange={(episodeId: string) => { startDirector({ episodeId }); focusInput(); }} />}
        {directorEdit && <div className="ai-assistant-notice" role="group" aria-label="定点修改">
          <span>{layout === 'standard' ? `${planEpisode ? `第 ${planEpisode.position} 集 · ` : ''}镜头` : directorEdit.selection.prompts_only ? '优化提示词' : '修改镜头'}</span>
          <span className="directorEditNumbers">{directorEdit.numbers.map(number => <span key={number}>{number}</span>)}</span>
          <Button type="text" size="small" aria-label="移除选中镜头" disabled={!!busy} onClick={() => setDirectorEdit(undefined)}>{layout === 'standard' ? '×' : '取消'}</Button>
        </div>}
        <AgentContextComposer
          ref={inputContext}
          conversationId={conversationId}
          ensureConversation={ensureConversation}
          layout={layout}
          attachmentApi={assistantApi}
          dialogClassName={`ai-assistant-context-dialog${layout === 'standard' ? ' standard-creation-dialog standard-assistant-dialog' : ''}`}
          materials={materials.map((item) => ({
            key: materialIdentity(item),
            name: item.name,
            kind: item.kind,
            thumbnail: null,
            onRemove: () => removeMaterial(item),
          }))}
          initialSkills={skills}
          onSkills={setSkills}
          onSkillsEdited={() => setSkillsDirty(true)}
          presentation="assistant"
          skillsManaged
          disabled={readOnly || runtime.accessEnded || !!busy || !!uncertain}
          onBusy={setContextBusy}
          onBlockReason={setContextBlockReason}
          feedback={(message, actions) => recoveryNotice ?? (message ? notice(message, actions) : nextAction)}
          input={
            <div className="ai-assistant-input">
              <AssistantMentionTextarea
                layout={layout}
                references={mentionReferences}
                highlights={[...skills.map(skillToken), ...materials.map((item) => `@${item.name}`)]}
                value={visibleDraft}
                placeholder={directorStart && !directorInputState?.source ? '粘贴剧本，然后发送' : directorEdit ? '说说你想怎么改镜头' : undefined}
                disabled={readOnly || runtime.accessEnded || creatingForSend}
                modelControl={modelControl}
                toolControl={toolControl}
                onChange={changeDraft}
                onSubmit={() => void send()}
                action={{
                  generating: !!stopTaskId,
                  stopping,
                  submitting: !!busy,
                  disabled: stopTaskId ? controlsBlocked || stopping : blocked,
                  canStop,
                  onStop: () => { if (stopTaskId) void control(stopTaskId, { kind: 'stop' }); },
                }}
                skillMode={task?.execution_target?.mode ?? executionTarget?.mode}
                onBrowseSkills={() => {
                  toolsRef.current?.openSkills();
                }}
                onSkill={(skill) => {
                  if (contextDisabled || runtime.loading || runtime.accessEnded) return false;
                  if (selectedSkills.length >= 8 && !selectedSkills.some((item) => item.id === skill.id)) {
                    setActionError('一个任务最多手动指定 8 项方法，请先移除其他方法。');
                    return false;
                  }
                  if (directing) newTask();
                  setSkills([
                    ...selectedSkills.filter((item) => item.id !== skill.id),
                    {
                      id: skill.id,
                      name: skill.name,
                      content_version: skill.content_version,
                    },
                  ]);
                  setSkillsDirty(true);
                  return true;
                }}
                onReference={async (reference) => {
                  return addMaterials([reference]);
                }}
              />
            </div>
          }
          modelControl={null}
          sendControl={null}
        />
        {readOnly && <span className="sr-only">当前项目只读，可以查看已有对话。</span>}
      </footer>
      {layout !== 'standard' && isStarting && !readOnly && !directing && <AssistantStarters onPick={(prompt) => {
        setDraft(previous => previous.includes(prompt) ? previous : [previous.trimEnd(), prompt].filter(Boolean).join('\n'));
        focusInput();
      }} />}
      {discussionHistory && conversationId && (
        <AssistantDiscussionHistory
          accountId={accountId}
          conversationId={conversationId}
          request={historyRequest}
          disabled={readOnly || !!busy}
          newRequestBlocked={!!uncertain || !!pendingControl || !!recoveryError}
          accessEnded={runtime.accessEnded}
          onClose={() => setHistoryRequest(null)}
          onAccepted={acceptHistory}
          onBlocked={setHistoryPending}
          onBusy={setHistoryBusy}
          onCorrect={(content) => {
            newTask();
            setDraft(`纠正此前讨论：${content}`);
          }}
        />
      )}
    </div>
  );
}
