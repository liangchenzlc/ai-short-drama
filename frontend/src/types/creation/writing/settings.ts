export interface WorkspaceSettingsValues {
  origin: 'idea' | 'novel' | 'outline' | 'script' | null;
  source_text: string;
  format: 'single' | 'series';
  planned_episode_count: number | null;
  target_episode_duration_seconds: number | null;
  aspect_ratio: '9:16' | '16:9' | null;
  genre: string;
  visual_style: string;
  audience_gender: 'all' | 'female' | 'male' | null;
  audience_age: 'all' | 'young' | 'middle' | 'senior' | null;
}

export interface WorkspaceSettingsSave extends WorkspaceSettingsValues { row_version: string }
export interface WorkspaceSettingsRead extends WorkspaceSettingsSave {
  workspace_id: string;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
}
