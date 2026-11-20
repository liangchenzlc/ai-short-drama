import type { Page } from '@host/types/generations/api';
import type { GenerationSettingsSummary } from '@host/types/creation/drafts/requests';

export interface ShotImage {
  media_id: string;
  media_asset_id: string | null;
  url: string | null;
  width: number | null;
  height: number | null;
  layout: 'single' | 'four' | 'five' | 'nine' | null;
  aspect: '16:9' | '9:16' | '1:1' | '4:3' | '3:4' | null;
  resolution: string | null;
  is_stale: boolean;
}
export interface ShotVideo {
  id: string;
  media_id: string;
  media_asset_id: string | null;
  url: string | null;
  resolution: string | null;
  duration_ms: number | null;
  first_frame_media_id: string | null;
  is_stale: boolean;
}
export type ShotSize = 'full_shot' | 'medium_shot' | 'close_up' | 'extreme_close_up' | 'wide_shot' | 'two_shot';
export interface ShotRead {
  generation_settings?: GenerationSettingsSummary | null;
  id: string;
  project_id: string;
  workspace_id: string;
  episode_id: string;
  position: number;
  title: string;
  shot_size: ShotSize | null;
  script: string;
  details: { camera_angle?: string; camera_movement?: string };
  duration_ms: number;
  source_excerpt: string;
  row_version: string;
  asset_ids: string[];
  context_hash: string;
  image: ShotImage | null;
  has_image: boolean;
  has_video: boolean;
  video_default_prompt: string;
  video_system_prompt: string;
  video_context_hash: string;
  native_speech: {
    mode: 'native'; reviewed: boolean;
    voices: { character_id: string; media_id: string | null; duration_ms: number | null }[];
  } | null;
  video: ShotVideo | null;
  deleted_at: string | null;
}
export interface StoryboardPage extends Page<ShotRead> {
  project_id: string;
  workspace_id: string;
  episode_id: string;
  shots_version: string;
}
export interface StoryboardResultAsset {
  id: string;
  kind: 'character' | 'prop' | 'scene' | null;
  name: string;
  available: boolean;
  snapshot_missing: boolean;
}
export interface StoryboardResultShot {
  position: number;
  title: string;
  shot_size: ShotSize | null;
  script: string;
  duration_ms: number;
  source_excerpt: string;
  story_beat: string;
  asset_ids: string[];
  assets: StoryboardResultAsset[];
}
export interface StoryboardResultPage extends Page<StoryboardResultShot> {
  generation_id: string;
  total_duration_ms: number;
  applied: {
    mode: 'append' | 'replace';
    shot_ids: string[];
    applied_at: string | null;
    workspace_id: string | null;
    episode_id: string | null;
    before_shots_version: string | null;
    after_shots_version: string | null;
  } | null;
}
export interface ShotMutation { shot: ShotRead; shots_version: string }
export interface StoryboardApplyResult {
  generation_id: string;
  mode: 'append' | 'replace';
  shot_ids: string[];
  workspace_id: string;
  episode_id: string;
  before_shots_version: string;
  after_shots_version: string;
  already_applied: boolean;
}
export interface ShotVideoHistory {
  id: string;
  project_id: string;
  shot_id: string;
  media_id: string;
  is_current: boolean;
  media: { id: string; mime_type: string; width: number | null; height: number | null; duration_ms: number | null };
  url: string | null;
  record_id: string | null;
  request_duration_ms: number | null;
  created_at: string | null;
  updated_at: string | null;
  created_by: string | null;
  updated_by: string | null;
}
export interface StoryboardApi {
  shots(signal?: AbortSignal, includeArchived?: boolean, offset?: number, limit?: number): Promise<StoryboardPage>;
  shot(id: string, signal?: AbortSignal): Promise<ShotRead>;
  create(shotsVersion: string, key: string): Promise<ShotMutation>;
  update(id: string, body: Partial<Pick<ShotRead, 'title' | 'shot_size' | 'script' | 'details' | 'duration_ms'>> & { row_version: string }): Promise<ShotRead>;
  assets(id: string, rowVersion: string, assetIds: string[]): Promise<ShotRead>;
  remove(id: string, body: { row_version: string; shots_version: string }): Promise<void>;
  order(shotsVersion: string, shotIds: string[]): Promise<{ shots_version: string; ordered_ids: string[] }>;
  resultShots(id: string, offset?: number, signal?: AbortSignal): Promise<StoryboardResultPage>;
  apply(generationId: string, body: { mode: 'append' | 'replace'; row_version: string; shots_version: string; confirm_replace: boolean }): Promise<StoryboardApplyResult>;
  uploadImages(id: string, files: readonly File[]): Promise<import('@host/types/media/image-groups').ImageGroup>;
  selectImage(id: string, body: import('@host/types/media/image-groups').CurrentImageSelection): Promise<import('@host/types/media/image-groups').ImageGroup>;
  withdrawImage(id: string, rowVersion: string): Promise<void>;
  videos(id: string, offset?: number, signal?: AbortSignal): Promise<Page<ShotVideoHistory>>;
  uploadVideo(id: string, file: File): Promise<ShotVideoHistory>;
  selectVideo(id: string, rowVersion: string, videoId: string): Promise<ShotRead>;
  withdrawVideo(id: string, rowVersion: string): Promise<void>;
}
