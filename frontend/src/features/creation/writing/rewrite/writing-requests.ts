import type { ScriptSelection } from '@host/types/creation/writing/rewrite/writing-requests';
import type { EpisodeRead } from '@host/types/creation/writing/episodes';
import type { TextGenerationRequest } from '@host/types/generations/api';
/** DOM textarea offsets are UTF-16; the API's half-open interval counts code points. */
export function codePointSelection(selection: ScriptSelection) {
  const { source, start, end, text } = selection;
  if (start < 0 || end <= start || end > source.length || source.slice(start, end) !== text)
    throw new Error('选中文字已变化，请重新选择。');
  const points = Array.from(source);
  const pointStart = Array.from(source.slice(0, start)).length;
  const pointEnd = Array.from(source.slice(0, end)).length;
  if (points.slice(pointStart, pointEnd).join('') !== text) throw new Error('选区包含不完整字符，请重新选择。');
  return { start: pointStart, end: pointEnd, selected_text: text };
}

export function writingRewriteRequest(
  scope: { projectId: string; workspaceId: string },
  state: EpisodeRead,
  selection: ScriptSelection,
  instructions: string,
  model: string,
): TextGenerationRequest {
  if (state.script !== selection.source) throw new Error('原文已变化，请重新选择需要修改的文字。');
  if (!instructions.trim()) throw new Error('请填写修改要求。');
  return {
    ...(model ? { config_id: model } : {}),
    parameters: {},
    instructions,
    source: {
      scene: 'script_rewrite',
      project_id: scope.projectId,
      workspace_id: scope.workspaceId,
      episode_id: state.id,
      row_version: state.row_version,
      ...codePointSelection(selection),
    },
  };
}
