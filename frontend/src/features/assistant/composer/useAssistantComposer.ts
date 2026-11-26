import { assistantApi } from '@host/api/assistant/conversations/requests';
import { ApiError, errorMessage } from '@host/api/http';
import { prepareAssistantSend } from '@host/features/assistant/composer/prepare-send';
import { sameDirectorTarget } from '@host/features/assistant/plan/directorPresentation';
import { useAssistantModels } from '@host/features/assistant/composer/useAssistantModels';
import {
  clearCorruptAssistantRecovery,
  clearAssistantPendingAction,
  clearAssistantPendingSend,
  readAssistantDraft,
  readAssistantPendingAction,
  readAssistantPendingSend,
  saveAssistantDraft,
  saveAssistantPendingAction,
  saveAssistantPendingSend,
} from '@host/features/assistant/recovery/assistant-draft';
import { inspectMaterials } from '@host/features/assistant/references/assistant-material-service';
import {
  materialIdentity,
  materialReference,
  mergeMaterials,
} from '@host/features/assistant/references/assistant-materials';
import { isAgentRunActive } from '@host/features/assistant/runtime/agent-navigation';
import { assistantSendReceipt, isAssistantAdmissionRejection } from '@host/features/assistant/runtime/assistant-receipt';
import { useAssistantRuntime } from '@host/features/assistant/runtime/useAssistantRuntime';
import { ensureSkillTokens, removeSkillToken, skillToken } from '@host/features/assistant/skills/assistant-skill-token';
import { workflowStorage } from '@host/features/identity/storage/account-storage';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import type { DirectorEditSelection } from '@host/types/assistant/director';
import type { AssistantControlInput, AssistantMentionReference, AssistantTask } from '@host/types/assistant/api';
import type { AgentContextController } from '@host/types/assistant/attachments/AgentContextComposer';
import type { AssistantConversationProps } from '@host/types/assistant/conversations/AssistantConversationBody';
import type { HistoryRequest } from '@host/types/assistant/history/AssistantDiscussionHistory';
import type { AssistantPendingAction, AssistantPendingSend } from '@host/types/assistant/recovery/assistant-draft';
import type { MessageMaterial } from '@host/types/assistant/references/assistant-materials';
import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
import { useEffect, useRef, useState } from 'react';

/** 集中维护会话输入、恢复记录与幂等操作；视图只绑定当前状态和事件。 */
export function useAssistantComposer({
  conversation,
  accountId,
  projectId,
  executionTarget,
  layout,
  readOnly,
  contextPreview,
  prepareContext,
  pendingSend,
  onSendingChange,
}: AssistantConversationProps) {
  const runtime = useAssistantRuntime(conversation.id);
  const pinned = useRef(true);
  const [historyRequest, setHistoryRequest] = useState<HistoryRequest | null>(null);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyPending, setHistoryPending] = useState(false);
  const [restored] = useState(() => readAssistantDraft(accountId, conversation.id, workflowStorage()));
  const [restoredSend, setRestoredSend] = useState(() => readAssistantPendingSend(accountId, conversation.id, workflowStorage()));
  const [restoredControl, setRestoredControl] = useState(() =>
    readAssistantPendingAction(accountId, conversation.id, 'control', workflowStorage()),
  );
  const [draft, setDraft] = useState(() =>
    ensureSkillTokens(restored.text || pendingSend?.text || '', restored.skills),
  );
  const [skills, setSkills] = useState(restored.skills);
  const [skillsDirty, setSkillsDirty] = useState(restored.skillsDirty ?? restored.skills.length > 0);
  const [draftError, setDraftError] = useState('');
  const { models, modelId, setModelId, modelsLoading, modelsError, setModelRevision } = useAssistantModels(
    restored.modelId || pendingSend?.modelId,
  );
  const [contextBusy, setContextBusy] = useState(false);
  const [contextBlockReason, setContextBlockReason] = useState('');
  const [materials, setMaterials] = useState<MessageMaterial[]>([]);
  const [restoreMaterials, setRestoreMaterials] = useState(restored.materials ?? pendingSend?.materials ?? []);
  const [restoringMaterials, setRestoringMaterials] = useState(restoreMaterials.length > 0);
  const [materialsError, setMaterialsError] = useState(
    restored.materialsInvalid ? '本机引用记录无法读取，请移除后重新选择引用。' : '',
  );
  const [materialsRevision, setMaterialsRevision] = useState(0);
  const [taskId, setTaskId] = useState(restored.taskId ?? '');
  const [independent, setIndependent] = useState(restored.newTask ?? false);
  const [director, setDirector] = useState(pendingSend?.director);
  const [directorEdit, setDirectorEdit] = useState<{ taskId: string; selection: DirectorEditSelection; numbers: string[] }>();
  const [reviewedDirectorId, setReviewedDirectorId] = useState<string>();
  const task = directorEdit ? runtime.tasks.find((item) => item.id === directorEdit.taskId) ?? null
    : independent ? null
      : runtime.tasks.find((item) => item.id === taskId && item.status !== 'succeeded') ?? runtime.task;
  const invalidDirectorTarget = !!directorEdit && !sameDirectorTarget(task?.execution_target, executionTarget);
  useEffect(() => {
    if (invalidDirectorTarget) setDirectorEdit(undefined);
  }, [invalidDirectorTarget]);
  const latestTask = runtime.tasks.reduce<AssistantTask | null>((latest, item) =>
    !latest || BigInt(item.id) > BigInt(latest.id) ? item : latest, null);
  const runTask = runtime.run
    ? runtime.tasks.find((item) => item.id === runtime.run?.task_id) ?? null
    : runtime.task;
  const defaultPlanTask = independent ? null : runTask ?? (latestTask?.director ? latestTask : null);
  const planTask = (directorEdit ? task : runtime.tasks.find((item) => item.id === reviewedDirectorId && item.director))
    ?? defaultPlanTask;
  const selectedSkills = skillsDirty ? skills : (task?.skills ?? []);
  const taskRun = task
    ? [...(runtime.run ? [runtime.run] : []), ...runtime.queuedRuns, ...runtime.runs]
        .filter((run) => run.task_id === task.id)
        .sort((a, b) => (BigInt(a.id) > BigInt(b.id) ? -1 : BigInt(a.id) < BigInt(b.id) ? 1 : 0))[0]
    : undefined;
  const canChangeModel = task?.can_change_model === true;
  const [confirmedUnknownRun, setConfirmedUnknownRun] = useState('');
  const needsUnknownConfirmation = canChangeModel && taskRun?.error?.accepted_unknown === true;
  const confirmUnknown = confirmedUnknownRun === taskRun?.id;
  useEffect(() => {
    if (canChangeModel && taskRun) setModelId(taskRun.model_config_id);
  }, [canChangeModel, taskRun?.id, taskRun?.model_config_id, setModelId]);
  const [composerVersion, setComposerVersion] = useState(0);
  const [pendingControl, setPendingControl] = useState<Extract<AssistantPendingAction, { kind: 'control' }> | null>(
    restoredControl.pending?.kind === 'control' ? restoredControl.pending : null,
  );
  const [busy, setBusy] = useState<'save' | 'send' | 'stop' | ''>('');
  const [actionError, setActionError] = useState('');
  const [acceptedSend, setAcceptedSend] = useState<string | null>(null);
  const [acceptedControl, setAcceptedControl] = useState<string | null>(null);
  const recoveryError = restoredSend.error || restoredControl.error;
  const [uncertain, setUncertain] = useState<AssistantPendingSend | null>(restoredSend.pending);
  const [sendLookup, setSendLookup] = useState<'checking' | 'missing' | 'error' | null>(null);
  const [localMessage, setLocalMessage] = useState<{ text: string; receipt?: string; error?: string } | null>(
    () => pendingSend ? { text: pendingSend.text } : null,
  );
  const inputContext = useRef<AgentContextController>(null);
  const locked = useRef(false);
  const alive = useRef(true);
  const current = useRef({
    draft,
    readOnly,
    prepareContext,
    contextKey: contextPreview?.key,
    materials,
    accessEnded: runtime.accessEnded,
    uncertainKey: uncertain?.key,
  });
  current.current = {
    draft,
    readOnly,
    prepareContext,
    contextKey: contextPreview?.key,
    materials,
    accessEnded: runtime.accessEnded,
    uncertainKey: uncertain?.key,
  };
  const active = isAgentRunActive(runtime.run?.status);
  const model = models.find((item) => item.id === modelId);
  const attemptScope = `assistant-send:${conversation.id}`;
  const previousTask = useRef(task?.id);
  useEffect(() => {
    if (!task && previousTask.current && !skillsDirty) {
      setSkills([]);
      setComposerVersion((value) => value + 1);
    }
    previousTask.current = task?.id;
  }, [task?.id, skillsDirty]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (!restoreMaterials.length) {
      setRestoringMaterials(false);
      return;
    }
    const controller = new AbortController();
    setRestoringMaterials(true);
    setMaterialsError('');
    assistantApi
      .inspectSubjects(
        restoreMaterials.map(({ name: _name, ...reference }) => reference),
        controller.signal,
      )
      .then((items) => {
        if (controller.signal.aborted) return;
        if (
          items.length !== restoreMaterials.length ||
          items.some(
            (item) =>
              !restoreMaterials.some(
                (original) =>
                  materialIdentity(original) === materialIdentity(item) &&
                  original.revision === item.revision &&
                  (!original.checksum || original.checksum === item.checksum),
              ),
          )
        ) {
          setMaterialsError('引用版本已变化，请移除旧引用并重新选择。当前输入已保留。');
          return;
        }
        setMaterials(
          items.map((item) => ({
            ...item,
            name:
              restoreMaterials.find((original) => materialIdentity(original) === materialIdentity(item))?.name ??
              item.id,
            project_name: '已恢复引用',
            source_name: item.source_id,
          })),
        );
        setRestoreMaterials([]);
        setMaterialsError('');
      })
      .catch((cause) => {
        if (!controller.signal.aborted)
          setMaterialsError(`引用恢复未完成：${errorMessage(cause)} 请重试读取，或移除后重新选择引用。`);
      })
      .finally(() => {
        if (!controller.signal.aborted) setRestoringMaterials(false);
      });
    return () => controller.abort();
  }, [restoreMaterials, materialsRevision]);
  useEffect(() => {
    onSendingChange(!!busy || historyBusy);
    return () => onSendingChange(false);
  }, [busy, historyBusy, onSendingChange]);
  useEffect(() => {
    if (restored.materialsInvalid && materialsError) return;
    setDraftError(
      saveAssistantDraft(
        accountId,
        conversation.id,
        {
          version: 1,
          text: draft,
          modelId,
          skills,
          skillsDirty,
          taskId,
          newTask: independent,
          materials: restoreMaterials.length
            ? restoreMaterials
            : materials.map((item) => ({
                ...materialReference(item),
                name: item.name,
              })),
        },
        workflowStorage(),
      )
        ? ''
        : '浏览器未能保存对话草稿，请在离开前复制当前输入。',
    );
  }, [
    accountId,
    conversation.id,
    draft,
    modelId,
    skills,
    skillsDirty,
    taskId,
    independent,
    materials,
    restoreMaterials,
    materialsError,
    restored.materialsInvalid,
  ]);
  function finishSend(pending: AssistantPendingSend, acceptedTaskId: string) {
    const storage = workflowStorage();
    const cleared = clearAssistantPendingSend(accountId, conversation.id, pending.key, storage);
    if (cleared) clearAttempt(attemptScope, attemptStorage());
    if (!alive.current) {
      const saved = readAssistantDraft(accountId, conversation.id, storage);
      if (saved.text === pending.draft)
        saveAssistantDraft(accountId, conversation.id, { ...saved, text: '' }, storage);
      return;
    }
    setUncertain(cleared ? null : pending);
    setAcceptedSend(cleared ? null : pending.key);
    setLocalMessage(null);
    setTaskId(acceptedTaskId);
    setDirector(undefined);
    setDirectorEdit(undefined);
    setReviewedDirectorId(undefined);
    setIndependent(false);
    if (current.current.draft === pending.draft) {
      inputContext.current?.sent(pending.body.attachment_ids ?? []);
      setMaterials([]);
      setSkills([]);
      setSkillsDirty(false);
      setComposerVersion((value) => value + 1);
      setDraft('');
    }
  }
  async function checkSend(request: AssistantPendingSend, signal?: AbortSignal) {
    setSendLookup('checking');
    try {
      const message = await assistantApi.taskMessageReceipt(conversation.id, request.key, signal);
      if (!alive.current || signal?.aborted || current.current.accessEnded || current.current.uncertainKey !== request.key) return;
      if (!message?.task_id) {
        setSendLookup('missing');
        return;
      }
      runtime.acceptMessage(message);
      finishSend(request, message.task_id);
    } catch {
      if (alive.current && !signal?.aborted) setSendLookup('error');
    }
  }
  const receivedMessage = localMessage?.receipt
    ? runtime.messages.find((message) => message.send_receipt === localMessage.receipt)
    : undefined;
  useEffect(() => {
    if (!uncertain || acceptedSend || runtime.accessEnded) return;
    if (receivedMessage?.task_id) {
      finishSend(uncertain, receivedMessage.task_id);
      return;
    }
    const controller = new AbortController();
    void checkSend(uncertain, controller.signal);
    return () => controller.abort();
  }, [uncertain?.key, acceptedSend, runtime.accessEnded, receivedMessage?.id]);
  async function send(retry?: AssistantPendingSend) {
    if (locked.current || (retry
      ? readOnly || runtime.accessEnded || historyBusy || sendLookup !== 'missing' || uncertain?.key !== retry.key
      : blocked)) return;
    if (!retry && restoringMaterials) {
      setMaterialsError('部分引用尚未就绪，请重试恢复或移除旧引用。');
      return;
    }
    if (!retry && (materialsError || contextBlockReason)) return;
    const submitted = retry?.draft ?? current.current.draft;
    const captured = current.current;
    const matches = () =>
      alive.current &&
      !current.current.readOnly &&
      !current.current.accessEnded &&
      current.current.contextKey === captured.contextKey &&
      current.current.materials === captured.materials;
    locked.current = true;
    pinned.current = true;
    setLocalMessage({ text: submitted.trim() });
    setBusy('save');
    setActionError('');
    try {
      const pending = retry ?? await prepareAssistantSend({
        inputContext: inputContext.current,
        context: captured,
        task,
        submitted,
        layout,
        modelId,
        confirmUnknown,
        executionTarget,
        skillsDirty,
        skills,
        director,
        directorEdit: directorEdit?.selection,
        attemptScope,
        matches,
      });
      const { body, key } = pending;
      const receipt = await assistantSendReceipt(conversation.id, key);
      if (!alive.current) return;
      if (!retry && !matches()) throw new ApiError('引用已变化，请重新发送。', 'assistant_context_changed');
      setLocalMessage({ text: body.content, receipt });
      const storage = workflowStorage();
      if (!saveAssistantPendingSend(accountId, conversation.id, pending, storage)) {
        const existing = readAssistantPendingSend(accountId, conversation.id, storage);
        setUncertain(existing.pending);
        throw new ApiError(
          existing.error || '浏览器无法保存发送记录，本次尚未发送。请允许本机存储后重试。',
          'assistant_recovery_unavailable',
        );
      }
      setBusy('send');
      try {
        const result = await assistantApi.sendTask(conversation.id, body, key);
        if (alive.current) runtime.accept(result);
        finishSend(pending, result.task.id);
      } catch (cause) {
        const rejected = cause instanceof ApiError && isAssistantAdmissionRejection(cause);
        const cleared = rejected && clearAssistantPendingSend(accountId, conversation.id, key, storage);
        if (cleared) clearAttempt(attemptScope, attemptStorage());
        if (alive.current) {
          if (cleared) {
            setUncertain(null);
            setLocalMessage({ text: submitted.trim(), error: errorMessage(cause) });
          } else {
            setUncertain(pending);
            if (retry) void checkSend(pending);
            else setSendLookup(null);
          }
        }
      }
    } catch (cause) {
      if (alive.current) setLocalMessage(cause instanceof ApiError && cause.code === 'assistant_attachments_loading'
        ? null : { text: submitted.trim(), error: errorMessage(cause) });
    } finally {
      locked.current = false;
      if (alive.current) setBusy('');
    }
  }
  async function control(controlTaskId: string, body: AssistantControlInput, retry?: typeof pendingControl) {
    if (locked.current || historyBusy || readOnly || runtime.accessEnded || restoredControl.error ||
      (!retry && (uncertain || pendingControl || historyPending))) return false;
    locked.current = true;
    setBusy('stop');
    setActionError('');
    const scope = `assistant-control:${controlTaskId}:${body.kind}`;
    try {
      const request: Extract<AssistantPendingAction, { kind: 'control' }> = retry ?? {
        version: 1,
        kind: 'control',
        targetId: controlTaskId,
        body,
        key: await requestAttempt(scope, body, attemptStorage()),
      };
      const storage = workflowStorage();
      if (!saveAssistantPendingAction(accountId, conversation.id, request, storage))
        throw new ApiError(
          '浏览器无法保存停止/继续的记录，本次尚未执行。请允许本机存储后重试。',
          'assistant_recovery_unavailable',
        );
      setPendingControl(request);
      try {
        const result = await assistantApi.controlTask(request.targetId, request.body, request.key);
        const cleared = clearAssistantPendingAction(accountId, conversation.id, 'control', request.key, storage);
        if (cleared) clearAttempt(scope, attemptStorage());
        if (alive.current) {
          setPendingControl(cleared ? null : request);
          setAcceptedControl(cleared ? null : request.key);
          runtime.acceptControl(result);
          if (!cleared) setActionError('操作已受理，本机记录清理失败；清理完成后才能继续。');
        }
      } catch (cause) {
        if (
          cause instanceof ApiError &&
          isAssistantAdmissionRejection(cause) &&
          clearAssistantPendingAction(accountId, conversation.id, 'control', request.key, storage)
        ) {
          clearAttempt(scope, attemptStorage());
          if (alive.current) setPendingControl(null);
        }
        throw cause;
      }
      return true;
    } catch (cause) {
      if (alive.current) {
        setActionError(errorMessage(cause));
        void runtime.reload();
      }
      return false;
    } finally {
      locked.current = false;
      if (alive.current) setBusy('');
    }
  }
  function rereadRecovery() {
    const storage = workflowStorage();
    const nextSend = readAssistantPendingSend(accountId, conversation.id, storage);
    const nextControl = readAssistantPendingAction(accountId, conversation.id, 'control', storage);
    setRestoredSend(nextSend);
    setRestoredControl(nextControl);
    if (!nextSend.error) setUncertain(nextSend.pending);
    if (!nextControl.error) setPendingControl(nextControl.pending?.kind === 'control' ? nextControl.pending : null);
    setActionError('');
    void runtime.reload();
    return { nextSend, nextControl };
  }
  function cleanupRecovery() {
    const storage = workflowStorage();
    // 已确认受理才允许仅清本机记录；未知受理仍只能以原键核对。
    const sendCleared = restoredSend.error
      ? clearCorruptAssistantRecovery(accountId, conversation.id, 'send', storage)
      : acceptedSend ? clearAssistantPendingSend(accountId, conversation.id, acceptedSend, storage) : true;
    const controlCleared = restoredControl.error
      ? clearCorruptAssistantRecovery(accountId, conversation.id, 'control', storage)
      : acceptedControl ? clearAssistantPendingAction(accountId, conversation.id, 'control', acceptedControl, storage) : true;
    const reread = rereadRecovery();
    if (sendCleared && acceptedSend) { setAcceptedSend(null); clearAttempt(`assistant-send:${conversation.id}`, attemptStorage()); }
    if (controlCleared && acceptedControl) { setAcceptedControl(null); if (pendingControl) clearAttempt(`assistant-control:${pendingControl.targetId}:${pendingControl.body.kind}`, attemptStorage()); }
    if (!sendCleared || !controlCleared) setActionError(
      (reread.nextSend.pending && !acceptedSend) || (reread.nextControl.pending && !acceptedControl)
        ? '已读到有效的待核对请求，请按原请求核对后继续。'
        : '本机记录清理失败，请允许浏览器存储后重试。',
    );
  }
  /** 素材卡片/分镜卡片与上传文件走同一条素材行：添加后进输入框顶部，发送后清空。 */
  async function addMaterials(selected: readonly AssistantMentionReference[]) {
    const reason = pendingControl ? '停止操作的结果还未确认，请先核对这次操作，再添加素材。'
      : uncertain ? '上一条消息的结果还未确认，请先核对原消息，再添加素材。'
      : readOnly || runtime.accessEnded ? '当前无法添加素材，请核对编辑与项目访问权限。'
      : recoveryError ? '本机待核对记录无法读取，请先恢复记录，再添加素材。'
      : locked.current || contextDisabled || contextBusy ? '当前操作尚未完成，请稍后再添加素材。' : '';
    if (reason) { setActionError(reason); return false; }
    locked.current = true;
    setBusy('save');
    setActionError('');
    try {
      const context = await current.current.prepareContext(
        false,
        selected.map(({ name: _name, ...reference }) => reference),
      );
      if (!context?.selected?.length) throw new ApiError('当前素材尚未保存或已不可用。', 'assistant_context_blocked');
      const incoming = await inspectMaterials(
        projectId,
        context,
        selected.map(({ kind, id, name, revision }) => ({
          kind,
          id,
          name,
          ...(revision ? { revision } : {}),
        })),
      );
      if (alive.current) setMaterials((previous) => mergeMaterials(previous, incoming));
      return true;
    } catch (cause) {
      if (alive.current) setActionError(errorMessage(cause));
      return false;
    } finally {
      locked.current = false;
      if (alive.current) setBusy('');
    }
  }
  function newTask() {
    setIndependent(true);
    setTaskId('');
    setDirector(undefined);
    setDirectorEdit(undefined);
    setReviewedDirectorId(undefined);
    if (!skillsDirty) setSkills([]);
    setSkillsDirty(true);
  }
  /** 正文是方法选择的唯一入口：只有删掉原本存在的 /名称 才卸载该方法。 */
  function changeDraft(next: string) {
    const previous = draft;
    setDraft(next);
    const dropped = skills.filter((skill) => previous.includes(skillToken(skill)) && !next.includes(skillToken(skill)));
    if (dropped.length) {
      setSkills((previousSkills) => previousSkills.filter((skill) => !dropped.some((item) => item.id === skill.id)));
      setSkillsDirty(true);
    }
  }
  /** 从 Skill 面板增删方法时同步正文，避免出现看不见的已加载方法。 */
  function changeSkills(next: AssistantSkillChoice[]) {
    const removed = selectedSkills.filter((skill) => !next.some((old) => old.id === skill.id));
    let text = draft;
    removed.forEach((skill) => {
      text = removeSkillToken(text, skillToken(skill));
    });
    text = ensureSkillTokens(text, next);
    setSkills(next);
    setSkillsDirty(true);
    if (text !== draft) setDraft(text);
  }
  const contextDisabled =
    readOnly ||
    !!busy ||
    historyBusy ||
    historyPending ||
    !!uncertain ||
    !!pendingControl ||
    !!restoredControl.error ||
    restoringMaterials ||
    !!materialsError;
  const stopTaskId = active && runtime.run?.status !== 'queued' ? runtime.run?.task_id : undefined;
  const stopTask = runtime.tasks.find((item) => item.id === stopTaskId);
  const stopping =
    !!stopTaskId && (runtime.run?.stopping === true || stopTask?.control_state === 'stop_pending');
  const controlsBlocked = readOnly || runtime.accessEnded || !!busy || historyBusy || historyPending ||
    !!uncertain || !!pendingControl || !!restoredControl.error;
  const blocked =
    readOnly ||
    runtime.loading ||
    runtime.accessEnded ||
    !!busy ||
    historyBusy ||
    historyPending ||
    !!uncertain ||
    !!pendingControl ||
    !!restoredSend.error ||
    !!restoredControl.error ||
    (needsUnknownConfirmation && !confirmUnknown) ||
    invalidDirectorTarget ||
    (!!task?.director && active) ||
    !draft.trim();
  const startedSend = useRef(false);
  useEffect(() => {
    if (!pendingSend || startedSend.current || modelsLoading) return;
    if (modelsError || !model) {
      startedSend.current = true;
      setLocalMessage(null);
      return;
    }
    if (blocked || contextBusy || restoringMaterials || materialsError) return;
    startedSend.current = true;
    void send();
  }, [pendingSend, modelsLoading, modelsError, model?.id, blocked, contextBusy, restoringMaterials, materialsError]);
  const taskModelName = taskRun?.model_name || '沿用当前任务模型';

  return {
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
    visibleDraft: localMessage && !localMessage.error && draft.trim() === localMessage.text ? '' : draft,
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
    restoringMaterials,
    materialsError,
    setMaterialsError,
    setMaterialsRevision,
    task,
    planTask,
    defaultPlanTaskId: defaultPlanTask?.id,
    reviewedDirectorId,
    setReviewedDirectorId,
    director,
    setDirector,
    directorEdit,
    setDirectorEdit,
    acceptHistory: (result: Parameters<typeof runtime.accept>[0]) => {
      setIndependent(false);
      runtime.accept(result);
    },
    selectedSkills,
    composerVersion,
    pendingControl,
    busy,
    actionError,
    setActionError,
    uncertain,
    sendLookup,
    checkSend,
    localMessage: runtime.accessEnded || receivedMessage ? null : localMessage,
    dismissLocalMessage: () => {
      if (!localMessage?.error) return;
      setDraft((previous) => previous.trim() === localMessage.text
        ? previous : [localMessage.text, previous].filter(Boolean).join('\n\n'));
      setLocalMessage(null);
    },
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
    canStop: stopTask?.interruptions?.stop === true,
    controlsBlocked,
    stopping,
    blocked,
    taskModelName,
    canChangeModel,
    needsUnknownConfirmation,
    confirmUnknown,
    setConfirmUnknown: (value: boolean) => setConfirmedUnknownRun(value ? taskRun?.id ?? '' : ''),
  };
}
