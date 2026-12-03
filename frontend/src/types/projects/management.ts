import type { WebProject } from '@host/types/projects/model';

export type WorkspaceMode = 'standard' | 'infinite_canvas';

export interface ProjectDto {
  id: string;
  name: string;
  workspace_mode: WorkspaceMode;
  row_version: string;
  owner_user_id?: string;
  capabilities?: Record<string, boolean>;
  primary_canvas_id?: string | null;
  active_workspace_id: string | null;
  canvas_count?: number;
  cover_url?: string | null;
  last_opened_at: string | null;
  created_at: string | null;
}

export interface RecycledProject {
  id: string;
  name: string;
  workspace_mode: WorkspaceMode;
  row_version: string;
  archived_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

export interface RemoteProject extends WebProject {
  workspaceMode: WorkspaceMode;
  primaryCanvasId: string | null;
  activeWorkspaceId: string | null;
  canvasCount: number;
  rowVersion: string;
  ownerUserId?: string;
  capabilities?: Record<string, boolean>;
  coverUrl: string | null;
}

export interface ProjectFields {
  row_version: string;
  name: string;
}

export interface ProjectCreateFields {
  name: string;
  workspace_mode: WorkspaceMode;
}

export type PromptCanvasKind = 'agent' | 'image' | 'video' | 'audio';
export type PromptUploadKind = 'image' | 'video' | 'audio' | 'text';

export interface PromptDramaSettings {
  origin: 'idea' | 'novel' | 'script' | null;
  visual_style: string;
  aspect_ratio: '9:16' | '16:9';
  format: 'single' | 'series';
  planned_episode_count: number;
}

export type PromptMediaReference = { token: string } & ({ media_id: string } | { upload_id: string });

export interface PromptProjectFields {
  workspace_mode: WorkspaceMode;
  canvas_kind?: PromptCanvasKind;
  prompt: string;
  source_text?: string;
  format_explicit?: boolean;
  count_explicit?: boolean;
  model_config_id: string;
  settings?: PromptDramaSettings;
  skill?: { id: string; content_version: string };
  media_attachment_ids: string[];
  media_references: PromptMediaReference[];
  upload_ids: string[];
  source_upload_ids: string[];
}

export type PromptUploadReceipt = { upload_id: string; kind: PromptUploadKind; text_characters: number };

type PromptConversation = { conversation_id: string; message_id: string };
export type PromptProjectReceipt = { project_id: string } & (
  | ({ destination: 'short_drama'; workspace_mode: 'standard'; workspace_id: string } & PromptConversation)
  | ({ destination: 'canvas_agent'; workspace_mode: 'infinite_canvas'; canvas_source_key: string } & PromptConversation)
  | { destination: 'canvas_node'; workspace_mode: 'infinite_canvas'; canvas_source_key: string; node_id: string }
);
