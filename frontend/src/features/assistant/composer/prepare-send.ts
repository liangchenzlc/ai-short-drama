import { ApiError } from '@host/api/http';
import { inspectMaterials, subjectSelectionFor } from '@host/features/assistant/references/assistant-material-service';
import { materialIdentity } from '@host/features/assistant/references/assistant-materials';
import { attemptStorage, requestAttempt } from '@host/features/shared/async/request-receipt';
import type {
  AssistantMessageContext,
  AssistantReference,
  AssistantTaskSendInput,
} from '@host/types/assistant/api';
import type { PrepareAssistantSendInput } from '@host/types/assistant/composer/send';
import type { AssistantPendingSend } from '@host/types/assistant/recovery/assistant-draft';
/** 只为新发送收集输入；受理不明时由调用方复用原载荷和幂等键。 */
export async function prepareAssistantSend({
  inputContext,
  context: captured,
  task,
  submitted,
  countDecision,
  layout,
  modelId,
  confirmUnknown,
  executionTarget,
  skillsDirty,
  director,
  directorSource,
  directorEdit,
  activeSubject,
  skills,
  attemptScope,
  matches,
}: PrepareAssistantSendInput) {
  if (!inputContext) throw new ApiError('输入资料尚未就绪，请稍后重试。', 'assistant_context_loading');
  const input = countDecision ? {} : inputContext.snapshot();
  const selectedMaterials = countDecision ? [] : captured.materials;
  const creative = layout === 'standard' && !director;
  const references: AssistantReference[] = selectedMaterials.map(({ kind, id, revision, workspace_id, episode_id, purpose, field, selection }) => ({
    kind, id, revision, workspace_id, episode_id, purpose, field, selection,
  }));
  const source = directorSource && !references.some(item => item.kind === directorSource.kind && item.id === directorSource.id)
    ? directorSource : undefined;
  const activeSpan = !countDecision && creative && !references.length && activeSubject?.selection ? activeSubject : undefined;
  if (activeSpan) {
    const { name: _name, ...reference } = activeSpan;
    references.push(reference);
  }
  if (source) {
    const { kind, id, revision, workspace_id, episode_id } = source;
    references.push({ kind, id, revision, workspace_id, episode_id });
  }
  let context: AssistantMessageContext | null;
  try {
    context = await captured.prepareContext(false, references,
      director ? 'director-start' : task?.director ? 'director-edit' : undefined);
  } catch (cause) {
    if (
      cause instanceof Error &&
      !(cause instanceof ApiError) &&
      /^(当前|画布|模型偏好|保存期间|作品|引用)/.test(cause.message)
    )
      throw new ApiError(cause.message, 'assistant_context_blocked');
    throw cause;
  }
  if (context && (context.selected?.length ?? 0) > 16)
    throw new ApiError('一条消息最多引用 16 个对象，请减少选择后再发送。', 'assistant_context_limit');
  if (references.length && context?.selected?.length !== references.length)
    throw new ApiError('当前引用尚未就绪或已变化，请重新选择。', 'assistant_context_changed');
  const materials = selectedMaterials.map((material) => ({
    ...material,
    ...context?.selected?.find(
      (item) => materialIdentity({ ...material, ...item }) === materialIdentity(material),
    ),
  }));
  if (source && context && executionTarget) {
    materials.push(...await inspectMaterials(executionTarget.project_id, {
      ...context, selected: context.selected?.filter(item => item.kind === source.kind && item.id === source.id),
    }, [source]));
  }
  const selection = await subjectSelectionFor(task?.id ?? null, materials, creative);
  if (!matches()) throw new ApiError('当前作品或素材已变化，消息草稿已保留，请再次发送。', 'assistant_context_changed');
  const body: AssistantTaskSendInput = {
    content: submitted.trim() || '按引用的剧本拆分镜头。',
    ...input,
    ...(layout === 'standard' ? { script_reference: null } : {}),
    ...(creative ? { creative: true } : {}),
    ...(countDecision ? { count_decision: countDecision } : {}),
    ...(task
      ? { task_id: task.id, ...(task.can_change_model ? { model_config_id: modelId } : {}) }
      : { new_task: true, model_config_id: modelId }),
    ...(confirmUnknown ? { confirm_unknown: true } : {}),
    ...(selection ? { subject_selection: selection } : {}),
    ...(!task
      ? {
          execution_target: creative && executionTarget?.mode === 'standard'
            ? { ...executionTarget, episode_id: undefined } : executionTarget,
        }
      : {}),
  };
  if (!countDecision && creative && activeSubject && executionTarget?.mode === 'standard') {
    const { name: _name, revision, ...reference } = activeSubject;
    const inspected = activeSpan ? context?.selected?.[0] : undefined;
    body.active_subject = { ...reference, ...inspected, revision: inspected?.revision ?? revision ?? '1', workspace_id: executionTarget.workspace_id,
      project_id: executionTarget.project_id, source_kind: 'project', source_id: executionTarget.project_id };
    if (materials.length && body.active_subject.selection) delete body.active_subject.selection;
  }
  if (director || task?.director) {
    if (director) body.director = true;
    if (directorEdit) body.director_edit = directorEdit;
    delete body.skills;
  } else if (!countDecision && skillsDirty)
    body.skills = skills.map(({ id, content_version }) => ({ id, content_version }));
  else delete body.skills;
  const key = await requestAttempt(attemptScope, body, attemptStorage());
  if (!matches()) throw new ApiError('当前作品或素材已变化，消息草稿已保留，请再次发送。', 'assistant_context_changed');
  const pending: AssistantPendingSend & { body: AssistantTaskSendInput } = {
    version: 1,
    body,
    key,
    draft: submitted,
  };
  return pending;
}
