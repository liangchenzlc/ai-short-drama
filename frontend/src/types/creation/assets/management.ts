import type { SubjectRead } from '@host/types/creation/subjects/subjects';
import type { GenerationSettingsSummary } from '@host/types/creation/drafts/requests';

export type AssetKind = 'character' | 'scene' | 'prop';
export interface AssetImage {
  media_id: string;
  url: string;
  width?: number | null;
  height?: number | null;
}
export interface AssetRead {
  id: string;
  project_id: string;
  workspace_id: string;
  kind: AssetKind;
  name: string;
  subject_id: string | null;
  subject: SubjectRead | null;
  generation_settings?: GenerationSettingsSummary | null;
  row_version: string;
  media_id: string | null;
  current_version_id: string | null;
  image: AssetImage | null;
  reference_count: number;
  created_at: string | null;
  updated_at: string | null;
  created_by: string | null;
  updated_by: string | null;
}
export interface LibraryAssetRead extends AssetRead { position: number }
export interface AssetDraft { kind: AssetKind; name: string; subject_id?: string | null }
export type Scope = { kind: 'project'; projectId: string; workspaceId: string };
export type AssetScope = Scope;
