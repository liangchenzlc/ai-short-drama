export type CreationPurpose = 'asset_image' | 'storyboard_image' | 'storyboard_video';
export interface GenerationSettingsSummary {
  prompt_summary: string;
  row_version: string;
  settings_version: string;
}
export type DraftVideoReference =
  | { type: 'asset'; asset_id: string }
  | { type: 'shot_image'; media_id: string };

export interface CreationDraftValue {
  model_config_id: string | null;
  input_text: string;
  image_settings: {
    aspect?: string | null;
    resolution?: string | null;
    count: number;
    layout?: 'single' | 'four' | 'five' | 'nine';
  } | null;
  video_settings: {
    aspect?: string | null;
    resolution?: string | null;
    duration_ms?: number | null;
  } | null;
  reference_media_ids: string[];
  video_references?: DraftVideoReference[];
}

export interface UserCreationDraft extends CreationDraftValue {
  id: string;
  project_id: string;
  workspace_id: string;
  user_id: string;
  object_id: string;
  purpose: CreationPurpose;
  row_version: string;
  draft_version: string;
  source_version: string | null;
  created_at: string | null;
  updated_at: string | null;
  reference_images?: {
    media_id: string;
    name?: string | null;
    url: string | null;
    width?: number | null;
    height?: number | null;
  }[];
}

export interface CreationDraftTransport {
  get(): Promise<UserCreationDraft | null>;
  create(value: CreationDraftValue): Promise<UserCreationDraft>;
  update(version: string, value: CreationDraftValue): Promise<UserCreationDraft>;
}
