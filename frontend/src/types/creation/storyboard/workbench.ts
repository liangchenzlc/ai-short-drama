import type { CreationPreferences } from '@host/types/creation/workspace/model';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { EpisodeEditingSession } from '@host/features/creation/writing/workbench/useWritingWorkspace';

export type StoryboardWorkspaceProps = {
  value: CreationPreferences;
  readOnly: boolean;
  onChange: (next: CreationPreferences) => void;
  projectId: string;
  episodeNumber?: number;
  currentScript?: string;
  onResolveEpisode: (episode: number) => Promise<void>;

  workspaceId: string;
  episodeId: string | null;
  writingSession: EpisodeEditingSession | null;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  refreshToken?: number;
  sourceMedia?: 'image' | 'video';
};
