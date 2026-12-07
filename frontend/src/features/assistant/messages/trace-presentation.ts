import type { AssistantOperation } from '@host/types/assistant/api';
import type { AssistantTraceBlock } from '@host/types/assistant/trace';

export const workspaceReadTool = 'workbench__read_standard_workspace';
export const generationSubmitTool = 'workbench__submit_generation_batch';
export const generationWaitTool = 'runtime__wait_generation';
export const imagePrimaryTool = 'workbench__set_image_group_primary';
const resultTools = new Set([
  'workbench__edit_standard_writing',
  'workbench__edit_standard_assets',
  'workbench__edit_standard_storyboard',
  'workbench__save_generation_settings',
  'runtime__propose_subjects',
  'workbench__apply_canvas_patch',
  generationSubmitTool,
  imagePrimaryTool,
]);

export const activityTool = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  block?.tool_name ?? operation?.tool_name ?? '';

export const activityStatus = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  operation?.phase === 'terminal' || operation?.outcome === 'reconciling'
    ? operation.outcome : (block?.status ?? operation?.outcome ?? 'running');

export const isResultTool = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  resultTools.has(activityTool(block, operation));

export const imageResultRefs = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  (operation?.result_refs ?? block?.result_refs ?? []).filter(
    ref => typeof ref.image_group_id === 'string' && typeof ref.generated_count === 'number',
  );

export function isProductOutcome(block?: AssistantTraceBlock, operation?: AssistantOperation) {
  const tool = activityTool(block, operation);
  const status = activityStatus(block, operation);
  if (tool === generationWaitTool) return status === 'succeeded' && imageResultRefs(block, operation).length > 0;
  if (!isResultTool(block, operation)) return false;
  return status === 'succeeded' || (tool === generationSubmitTool && (
    ['reconciling', 'unknown', 'waiting_media'].includes(status) ||
    (operation?.error ?? block?.error)?.code === 'assistant_media_batch_failed'
  ));
}

export const isSavedWorkspaceRead = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  activityTool(block, operation) === workspaceReadTool && activityStatus(block, operation) === 'succeeded';
export const traceStatus = (value: string) => ({ running: '执行中', succeeded: '已完成', failed: '未完成', conflict: '未应用', interrupted: '已中断', unknown: '结果待核对', reconciling: '核实中', cancelled: '已停止', waiting_input: '等待回答', waiting_media: '等待生成', waiting_generation: '等待生成' }[value] ?? value);
export const traceChildren = (block: AssistantTraceBlock, blocks: readonly AssistantTraceBlock[]) =>
  blocks.filter(item => item.run_id === block.run_id && item.parent_call_id === block.tool_call_id).sort((a, b) => a.started_seq - b.started_seq);
export const traceRoots = (blocks: readonly AssistantTraceBlock[]) => blocks.filter(block => block.parent_call_id === null).sort((a, b) => a.started_seq - b.started_seq);

export const traceTitle = (block: Pick<AssistantTraceBlock, 'action' | 'target'>) =>
  block.target.kind === 'command' ? block.action : `${block.action}《${block.target.display_name}》`;
