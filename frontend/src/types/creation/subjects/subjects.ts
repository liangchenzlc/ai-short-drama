export type SubjectKind = 'character' | 'scene' | 'prop';
export interface SubjectValues {
  name: string;
  summary: string;
  description: string;
  profile: Record<string, string>;
  archived: boolean;
}
export interface SubjectCreate {
  kind: SubjectKind;
  name: string;
  summary?: string;
  description?: string;
  profile?: Record<string, string>;
}
export interface SubjectPatch extends Partial<SubjectValues> { row_version: string }
export interface SubjectRead extends SubjectValues {
  id: string;
  workspace_id: string;
  kind: SubjectKind;
  row_version: string;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
}
export interface SubjectUsage { bound_asset_count: number; script_match_episode_count: number }
