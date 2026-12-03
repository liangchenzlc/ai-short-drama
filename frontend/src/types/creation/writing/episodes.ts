export interface EpisodeSummary {
  id: string;
  position: number;
  title: string;
  outline_excerpt: string;
  has_outline: boolean;
  has_script: boolean;
  has_storyboard?: boolean;
  row_version: string;
  shots_version: string;
}

export interface EpisodeValues { title: string; outline: string; script: string }
export interface EpisodeRead extends EpisodeValues {
  id: string;
  workspace_id: string;
  position: number;
  row_version: string;
  shots_version: string;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
}

export interface EpisodePage {
  items: EpisodeSummary[];
  total: number;
  offset: number;
  limit: number;
  episodes_version: string;
}
export interface EpisodeCreate extends Partial<EpisodeValues> { episodes_version: string }
export interface EpisodePatch extends Partial<EpisodeValues> {
  row_version: string;
  change_source?: 'edit' | 'import';
}
export interface EpisodeMutationRead { episode: EpisodeRead; episodes_version: string }
export interface EpisodeReorder { episodes_version: string; episode_ids: string[] }
