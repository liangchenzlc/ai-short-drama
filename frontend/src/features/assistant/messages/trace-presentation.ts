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

const readActivityTools = new Set([
  workspaceReadTool,
  'workbench__read_assets',
  'workbench__read_project',
  'workbench__list_projects',
  'runtime__read_selected_subjects',
  'runtime__describe_creation_target',
  'read_file',
  'ls',
  'glob',
  'grep',
]);

export type TraceProcessGroup =
  | { kind: 'step'; key: string; block: AssistantTraceBlock }
  | { kind: 'readGroup'; key: string; items: AssistantTraceBlock[] }
  | { kind: 'reasoningGroup'; key: string; items: AssistantTraceBlock[] };

export const activityTool = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  block?.tool_name ?? operation?.tool_name ?? '';

export const activityStatus = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  block?.status ?? operation?.outcome ?? 'running';

export const isResultTool = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  resultTools.has(activityTool(block, operation));

export const imageResultRefs = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  (block?.result_refs ?? operation?.result_refs ?? []).filter(
    (ref) => typeof ref.image_group_id === 'string' && typeof ref.generated_count === 'number',
  );

export function isProductOutcome(block?: AssistantTraceBlock, operation?: AssistantOperation) {
  const tool = activityTool(block, operation);
  const status = activityStatus(block, operation);
  if (tool === generationWaitTool) {
    return status === 'succeeded' && imageResultRefs(block, operation).length > 0;
  }
  if (!isResultTool(block, operation)) return false;
  return (
    status === 'succeeded' ||
    (tool === generationSubmitTool &&
      (['reconciling', 'unknown', 'waiting_media'].includes(status) ||
        (block?.error ?? operation?.error)?.code === 'assistant_media_batch_failed'))
  );
}

export const isSavedWorkspaceRead = (block?: AssistantTraceBlock, operation?: AssistantOperation) =>
  readActivityTools.has(activityTool(block, operation)) &&
  activityStatus(block, operation) === 'succeeded';

export const traceStatus = (value: string) =>
  ({
    running: '执行中',
    succeeded: '已完成',
    failed: '未完成',
    conflict: '未应用',
    interrupted: '已中断',
    unknown: '待核对',
    reconciling: '核实中',
    cancelled: '已停止',
    waiting_input: '等待回答',
    waiting_media: '等待生成',
    waiting_generation: '等待生成',
  })[value] ?? value;

export const traceChildren = (block: AssistantTraceBlock, blocks: readonly AssistantTraceBlock[]) =>
  blocks
    .filter((item) => item.run_id === block.run_id && item.parent_call_id === block.tool_call_id)
    .sort((a, b) => a.started_seq - b.started_seq);

export const traceRoots = (blocks: readonly AssistantTraceBlock[]) =>
  blocks
    .filter((block) => block.parent_call_id === null)
    .sort((a, b) => a.started_seq - b.started_seq);

export function traceTargetText(block: Pick<AssistantTraceBlock, 'target'>): string {
  const raw = block.target?.display_name?.trim() ?? '';
  if (!raw) return '';
  if (block.target.kind === 'file') {
    return raw.startsWith('/workspace/') ? raw.slice('/workspace/'.length) : raw;
  }
  return raw;
}

export function traceTitle(block: Pick<AssistantTraceBlock, 'action' | 'target'>): string {
  const target = traceTargetText(block);
  if (!target) return block.action;
  return `${block.action} ${target}`;
}

export function formatDuration(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '';
  if (ms < 1000) return `${(ms / 1000).toFixed(1)}s`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const rem = Math.round(seconds % 60);
  return rem ? `${mins}m ${rem}s` : `${mins}m`;
}

export function groupProcessBlocks(blocks: readonly AssistantTraceBlock[]): TraceProcessGroup[] {
  const groups: TraceProcessGroup[] = [];
  for (const block of blocks) {
    if (block.kind === 'reasoning') {
      if (!block.channels.reasoning?.preview?.trim()) continue;
      const last = groups.at(-1);
      if (last?.kind === 'reasoningGroup') {
        last.items.push(block);
      } else {
        groups.push({ kind: 'reasoningGroup', key: `reasoning:${block.block_id}`, items: [block] });
      }
      continue;
    }
    if (isSavedWorkspaceRead(block)) {
      const last = groups.at(-1);
      if (last?.kind === 'readGroup') {
        last.items.push(block);
      } else {
        groups.push({ kind: 'readGroup', key: `reads:${block.block_id}`, items: [block] });
      }
      continue;
    }
    groups.push({ kind: 'step', key: `step:${block.block_id}`, block });
  }
  return groups.map((group) =>
    group.kind === 'readGroup' && group.items.length === 1
      ? { kind: 'step', key: `step:${group.items[0].block_id}`, block: group.items[0] }
      : group,
  );
}
