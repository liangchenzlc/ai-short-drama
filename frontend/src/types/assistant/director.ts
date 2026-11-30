import type { AssistantSkillChoice } from './skills/AssistantSkillPicker';

export type DirectorKind = 'image' | 'video';
export type DirectorMode = 'manual' | 'automatic';
export type DirectorShotSize = 'full_shot' | 'medium_shot' | 'close_up' | 'extreme_close_up' | 'wide_shot' | 'two_shot';
export interface DirectorShotValues {
  title: string;
  shot_size: DirectorShotSize | null;
  action: string;
  camera: string;
  duration_seconds: number;
  image_prompt: string;
  video_prompt: string;
  reference_ids: string[];
  inherit_scene_references: boolean;
  first_frame_id: string | null;
  reason: string;
}
export interface DirectorShotVersion { shot_id: string; revision: string }
export interface DirectorEditSelection { shots: DirectorShotVersion[]; prompts_only?: boolean }
export interface DirectorVideo {
  media_id: string;
  destination_id: string;
  preview_url: string | null;
  duration_ms: number | null;
}
export interface DirectorResult {
  generation_id: string;
  kind: DirectorKind;
  version: number;
  revision: string;
  status: 'generating' | 'succeeded' | 'failed' | 'unknown';
  destination_id: string;
  adopted: boolean;
  can_redo: boolean;
  media_id: string | null;
  preview_url: string | null;
  duration_ms: number | null;
  error: string | null;
}
export interface DirectorShot extends DirectorShotValues {
  id: string;
  revision: string;
  built: boolean;
  target_id: string | null;
  pending: boolean;
  error: string | null;
  results: DirectorResult[];
  steps: { kind: DirectorKind; status: 'queued' | 'waiting' | 'blocked'; message?: string | null }[];
  adopted_video: DirectorVideo | null;
}
export interface DirectorScene { revision: string; reference_ids: string[]; direction: string }
export interface DirectorModel { id: string; name: string; revision: string; kind: DirectorKind; reference_images: boolean; first_frame: boolean }
export interface DirectorPlan {
  revision: string;
  mode: DirectorMode;
  skill: AssistantSkillChoice | null;
  shots: DirectorShot[];
  references: { id: string; name: string; preview_url: string | null }[];
  models: DirectorModel[];
  pending: boolean;
  scene: DirectorScene;
  draft_undo?: { id: string; shots: DirectorShotVersion[] } | null;
  proposal: { id: string; before: Record<string, DirectorShotValues>; edits: (DirectorShotVersion & { values: DirectorShotValues })[] } | null;
}
export interface DirectorStep extends DirectorShotVersion {
  kind: DirectorKind;
  model_id: string;
  model_revision: string;
  after_image_shot_id?: string;
  redo_generation_id?: string;
}
export interface DirectorApproval { mode: DirectorMode; scene_revision: string; steps: DirectorStep[] }
