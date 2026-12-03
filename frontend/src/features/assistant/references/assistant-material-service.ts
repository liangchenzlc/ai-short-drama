import { assistantApi } from '@host/api/assistant/conversations/requests';
import { materialReference, retainedSubjectKeys } from '@host/features/assistant/references/assistant-materials';
import type { AssistantMessageContext, AssistantSubjectSelection } from '@host/types/assistant/api';
import type { MessageMaterial, MessageMaterialDraft } from '@host/types/assistant/references/assistant-materials';
/** 添加素材时读取一次元数据，供药丸显示名称；版本以读到的为准。 */
export async function inspectMaterials(
  projectId: string,
  context: AssistantMessageContext,
  references: readonly MessageMaterialDraft[],
): Promise<MessageMaterial[]> {
  if (!context.selected?.length) return [];
  const inspected = await assistantApi.inspectSubjects(
    context.selected.map((item) => ({
      project_id: projectId,
      workspace_id: item.workspace_id ?? context.workspace_id,
      episode_id: item.episode_id,
      purpose: item.purpose,
      field: item.field,
      selection: item.selection,
      source_kind: context.kind,
      source_id: context.id,
      kind: item.kind,
      id: item.id,
      revision: item.revision ?? context.revision,
    })),
  );
  return inspected.map((item) => ({
    ...item,
    name: references.find((reference) => reference.kind === item.kind && reference.id === item.id &&
      (reference.field ?? null) === (item.field ?? null))?.name ?? item.id,
    project_name: '当前作品',
    source_name: context.id,
  }));
}

/**
 * 组装本条消息的引用集合：保留任务里已有快照（历史素材模型仍认得），
 * 再并入本条消息新增的素材。水位发送前现读，避免与其它输入互相覆盖。
 */
export async function subjectSelectionFor(
  taskId: string | null,
  materials: readonly MessageMaterial[],
  complete = false,
): Promise<AssistantSubjectSelection | null> {
  if (!complete && !materials.length) return null;
  const metadata = taskId ? await assistantApi.subjects(taskId) : null;
  return {
    expected_input_revision: metadata?.input_revision ?? '0',
    retain_keys: complete ? [] : retainedSubjectKeys(metadata?.items ?? [], materials),
    subjects: materials.map(materialReference),
  };
}
