import type { GenerationSummary } from '@host/types/generations/api';
import type { TaskSourceTarget } from '@host/types/generations/presentation/task-source';
import { isServerId } from '@host/features/shared/async/request-receipt';
import { creationSourcePath } from '@host/shared/navigation/paths';
const sourceStages: Partial<
  Record<NonNullable<GenerationSummary['source']>['scene'], Extract<TaskSourceTarget, { kind: 'project' }>['stage']>
> = {
  script_rewrite: 'source',
  asset_image: 'assets',
  script_shots: 'storyboard',
  shot_image: 'storyboard',
  shot_video: 'storyboard',
  dialogue_extract: 'assembly',
  dialogue_audio: 'assembly',
  character_voice_design: 'assets',
};

/** Read the server's frozen source identifiers, never infer identity from display names. */
export function taskSourceTarget(task: Pick<GenerationSummary, 'source'>): TaskSourceTarget | null {
  const source = task.source;
  if (!source || !('workspace_id' in source) || typeof source.project_id !== 'string' ||
    typeof source.workspace_id !== 'string' || !isServerId(source.project_id) || !isServerId(source.workspace_id)) return null;
  const stage = sourceStages[source.scene];
  if (!stage) return null;
  const selection: Record<string, string> = {};
  if (source.scene === 'script_shots' || source.scene === 'script_rewrite' || source.scene === 'shot_image' || source.scene === 'shot_video') {
    if (typeof source.episode_id !== 'string' || !isServerId(source.episode_id)) return null;
    selection.episode = source.episode_id;
  }
  if (source.scene === 'asset_image' || source.scene === 'character_voice_design') {
    if (typeof source.asset_id !== 'string' || !isServerId(source.asset_id)) return null;
    selection.asset = source.asset_id;
  }
  if (source.scene === 'shot_image' || source.scene === 'shot_video') {
    if (typeof source.shot_id !== 'string' || !isServerId(source.shot_id)) return null;
    selection.shot = source.shot_id;
    if (source.scene === 'shot_video') selection.source_media = 'video';
  }
  if (source.scene === 'dialogue_audio') {
    if (typeof source.line_id !== 'string' || !source.line_id) return null;
    selection.source_line = source.line_id;
  }
  if (source.scene === 'script_rewrite') selection.writing = 'script';
  return { kind: 'project', project_id: source.project_id!, workspace_id: source.workspace_id, stage, selection };
}

export function taskSourceHref(task: Pick<GenerationSummary, 'source'>): string | null {
  const target = taskSourceTarget(task);
  return target ? creationSourcePath(target.project_id, target.workspace_id, target.stage, target.selection) : null;
}
