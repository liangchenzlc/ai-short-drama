import type { ProjectDto } from '@host/types/projects/management';

export interface WorkspaceRead {
  id: string;
  project_id: string;
  sequence: number;
  episodes_version: string;
  archived_at: string | null;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
}

export interface WorkspaceArchiveRead extends WorkspaceRead {
  episode_count: number;
  subject_count: number;
  asset_count: number;
  shot_count: number;
}

export interface WorkspaceRestore {
  project_row_version: string;
  active_workspace_id: string;
}

export interface WorkspaceCreate extends WorkspaceRestore {
  settings_row_version: string;
  archive_current: boolean;
}

export interface WorkspaceSwitchRead {
  project: ProjectDto;
  workspace: WorkspaceRead;
}
