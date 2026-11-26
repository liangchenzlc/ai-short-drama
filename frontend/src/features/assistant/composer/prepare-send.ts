import { ApiError } from '@host/api/http';
import { subjectSelectionFor } from '@host/features/assistant/references/assistant-material-service';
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
  layout,
  modelId,
  confirmUnknown,
  executionTarget,
  skillsDirty,
  director,
  directorEdit,
  skills,
  attemptScope,
  matches,
}: PrepareAssistantSendInput) {
  if (!inputContext) throw new ApiError('输入资料尚未就绪，请稍后重试。', 'assistant_context_loading');
  const input = inputContext.snapshot();
  let context: AssistantMessageContext | null;
  try {
    context = await captured.prepareContext(
      false,
      captured.materials.map(({ kind, id, revision, workspace_id, episode_id, purpose }) => ({
        kind: kind as AssistantReference['kind'],
        id,
        revision,
        workspace_id,
        episode_id,
        purpose,
      })),
      directorEdit ? 'director-edit' : undefined,
    );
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
  const materials = captured.materials.map((material) => ({
    ...material,
    ...context?.selected?.find(
      (item) => materialIdentity({ ...material, ...item }) === materialIdentity(material),
    ),
  }));
  const selection = await subjectSelectionFor(task?.id ?? null, materials);
  if (!matches()) throw new ApiError('当前作品或素材已变化，消息草稿已保留，请再次发送。', 'assistant_context_changed');
  const body: AssistantTaskSendInput = {
    content: submitted.trim(),
    ...input,
    ...(layout === 'standard' ? { script_reference: null } : {}),
    ...(task
      ? { task_id: task.id, ...(task.can_change_model ? { model_config_id: modelId } : {}) }
      : { new_task: true, model_config_id: modelId }),
    ...(confirmUnknown ? { confirm_unknown: true } : {}),
    ...(selection ? { subject_selection: selection } : {}),
    ...(!task
      ? {
          execution_target: executionTarget,
        }
      : {}),
  };
  if (director && !task) {
    body.director = true;
    body.skills = [{ id: director.id, content_version: director.content_version }];
  } else if (directorEdit) {
    body.director_edit = directorEdit;
    delete body.skills;
  } else if (skillsDirty)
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
