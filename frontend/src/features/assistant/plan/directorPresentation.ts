import type { TaskExecutionTarget } from '@host/types/assistant/api';
import type { DirectorPlan, DirectorShot, DirectorShotSize } from '@host/types/assistant/director';

export const sizes: Record<DirectorShotSize, string> = {
  wide_shot: '远景', full_shot: '全景', medium_shot: '中景', close_up: '近景', extreme_close_up: '特写', two_shot: '双人镜头',
};
export const unit = { image: '张图片', video: '条视频' } as const;
export const kindLabel = { image: '图片', video: '视频' } as const;
export const shotNumber = (index: number) => String(index + 1).padStart(2, '0');
export const shotVersion = (shot: DirectorShot) => ({ shot_id: shot.id, revision: shot.revision });
export function effectiveReferenceIds(plan: DirectorPlan, shot: Pick<DirectorShot, 'reference_ids' | 'inherit_scene_references'>) {
  return [...new Set([...shot.reference_ids, ...(shot.inherit_scene_references ? plan.scene.reference_ids : [])])];
}

export function sameDirectorTarget(a?: TaskExecutionTarget | null, b?: TaskExecutionTarget | null) {
  if (!a || !b || a.project_id !== b.project_id) return false;
  if (a.mode === 'standard' && b.mode === 'standard')
    return a.workspace_id === b.workspace_id && a.episode_id === b.episode_id;
  return a.mode === 'infinite_canvas' && b.mode === 'infinite_canvas' && a.canvas_id === b.canvas_id;
}
