import { assistantApi } from '@host/api/assistant/conversations/requests';
import { AgentContextComposer } from '@host/features/assistant/attachments/AgentContextComposer';
import { AssistantComposerTools } from '@host/features/assistant/composer/AssistantComposerTools';
import { AssistantMentionTextarea } from '@host/features/assistant/composer/AssistantMentionTextarea';
import { useAssistantComposer } from '@host/features/assistant/composer/useAssistantComposer';
import { AssistantDiscussionHistory } from '@host/features/assistant/history/AssistantDiscussionHistory';
import { DirectorPicker } from '@host/features/assistant/plan/directorPicker';
import { DirectorPlanCard } from '@host/features/assistant/plan/directorPlanCard';
import { sameDirectorTarget } from '@host/features/assistant/plan/directorPresentation';
import { AssistantPlanCard } from '@host/features/assistant/plan/assistantPlanCard';
import { AssistantTranscript } from '@host/features/assistant/messages/AssistantTranscript';
import { AssistantQuestionDock } from '@host/features/assistant/questions/AssistantQuestionDock';
import { materialIdentity } from '@host/features/assistant/references/assistant-materials';
import { skillToken } from '@host/features/assistant/skills/assistant-skill-token';
import type { AssistantComposerToolsController } from '@host/types/assistant/composer/tools';
import type { AssistantConversationProps } from '@host/types/assistant/conversations/AssistantConversationBody';
import { Button, Checkbox, Select, Tooltip } from 'antd';
import { LockKeyhole } from 'lucide-react';
import { useEffect, useRef, type ReactNode } from 'react';
export function AssistantConversationBody(props: AssistantConversationProps) {
  const {
    conversation,
    accountId,
    projectId,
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
    restored,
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
    director,
    setDirector,
    directorEdit,
    setDirectorEdit,
    acceptHistory,
    selectedSkills,
    composerVersion,
    pendingControl,
    busy,
    actionError,
    setActionError,
    uncertain,
    sendLookup,
    checkSend,
    localMessage,
    dismissLocalMessage,
    inputContext,
    active,
    send,
    control,
    addMaterials,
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
    <Select
      className="ai-assistant-model"
      classNames={
        layout === 'standard'
          ? {
              popup: {
                root: 'standard-assistant-select-popup standard-creation-popup',
              },
            }
          : undefined
      }
      variant="borderless"
      size="small"
      aria-label="助手模型"
      value={modelId}
      loading={modelsLoading}
      disabled={runtime.loading || !!busy || contextBusy || !!uncertain || readOnly || runtime.accessEnded}
      placeholder="选择模型"
      options={models.map((item) => ({ value: item.id, label: item.name }))}
      onChange={setModelId}
    />
  );
  const toolsDisabled = contextDisabled || contextBusy || runtime.loading || runtime.accessEnded;
  const composer = useRef<HTMLElement>(null);
  const toolsRef = useRef<AssistantComposerToolsController>(null);
  const toolControl = (
    <><AssistantComposerTools
      ref={toolsRef}
      layout={layout}
      task={task}
      executionTarget={executionTarget}
      toolsDisabled={toolsDisabled}
      contextBlockReason={contextBlockReason}
      inputContext={inputContext}
      mentionReferences={mentionReferences}
      addMaterials={addMaterials}
      setActionError={setActionError}
      selectedSkills={selectedSkills}
      changeSkills={changeSkills}
    />
    {!task && <DirectorPicker target={executionTarget} value={director} onChange={setDirector} disabled={toolsDisabled} />}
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
    ? <AssistantQuestionDock key={conversation.id} accountId={accountId} conversationId={conversation.id}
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
    <div className="ai-assistant-runtime">
      <AssistantTranscript
        accountId={accountId}
        conversationId={conversation.id}
        pinned={pinned}
        runtime={runtime}
        layout={layout}
        active={active}
        stopping={stopping}
        contextDisabled={contextDisabled}
        readOnly={readOnly}
        controlsBlocked={controlsBlocked}
        setDraft={setDraft}
        directorHistory={{ defaultPlanTaskId, reviewedDirectorId, disabled: !!directorEdit || !!busy,
          onToggle: id => setReviewedDirectorId(current => current === id ? undefined : id) }}
        setHistoryRequest={discussionHistory ? setHistoryRequest : undefined}
        onCancelQueued={(run) => { if (run.task_id) void control(run.task_id, { kind: 'stop', queued_run_id: run.id }); }}
        localMessage={localMessage}
        onRetryMessage={localMessage?.text === draft.trim() && !blocked ? () => void send() : undefined}
        onDismissMessage={dismissLocalMessage}
      />
      {planTask?.director ? <DirectorPlanCard key={planTask.id} task={planTask} accountId={accountId}
        active={active && runtime.run?.task_id === planTask.id} visible={props.visible !== false}
        readOnly={readOnly || runtime.accessEnded}
        inCurrentTarget={sameDirectorTarget(planTask.execution_target, executionTarget)}
        workspaceSelection={props.directorSelection} onPick={props.onDirectorPick}
        onLocate={props.onLocateDirectorShot} onChange={props.onDirectorChange}
        onEdit={(selection, numbers) => {
          setDirectorEdit({ taskId: planTask.id, selection, numbers });
          if (selection.prompts_only) setDraft('仅优化所选镜头的图／视频提示词，保持其他字段不变。');
          requestAnimationFrame(() => composer.current?.querySelector('textarea')?.focus());
        }} /> : planTask && <AssistantPlanCard key={planTask.id} task={planTask}
        run={runtime.run?.task_id === planTask.id ? runtime.run : null} />}
      <footer ref={composer} className="ai-assistant-composer">
        {directorEdit && <div className="ai-assistant-notice" role="group" aria-label="定点修改">
          <span>{directorEdit.selection.prompts_only ? '优化提示词' : '修改镜头'}</span>
          <span className="directorEditNumbers">{directorEdit.numbers.map(number => <span key={number}>{number}</span>)}</span>
          <Button type="text" size="small" disabled={!!busy} onClick={() => setDirectorEdit(undefined)}>取消</Button>
        </div>}
        <AgentContextComposer
          key={composerVersion}
          ref={inputContext}
          conversation={{ id: conversation.id, project_id: projectId }}
          layout={layout}
          attachmentApi={assistantApi}
          dialogClassName={`ai-assistant-context-dialog${layout === 'standard' ? ' standard-creation-dialog standard-assistant-dialog' : ''}`}
          materials={materials.map((item) => ({
            key: materialIdentity(item),
            name: item.name,
            kind: item.kind,
            thumbnail: null,
            onRemove: () => setMaterials((previous) => previous.filter((candidate) => candidate !== item)),
          }))}
          initialSkills={composerVersion ? [] : restored.skills}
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
                projectId={projectId}
                references={mentionReferences}
                highlights={[...skills.map(skillToken), ...materials.map((item) => `@${item.name}`)]}
                value={visibleDraft}
                disabled={readOnly || runtime.accessEnded}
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
      {discussionHistory && (
        <AssistantDiscussionHistory
          accountId={accountId}
          conversationId={conversation.id}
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
