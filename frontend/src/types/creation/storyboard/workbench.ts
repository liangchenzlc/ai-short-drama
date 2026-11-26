import type { CreationPreferences } from '@host/types/creation/workspace/model';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { ResourceEditingSnapshot } from '@host/types/creation/shared/sessions/resource-editing-session';
import type { EpisodeRead, EpisodeValues } from '@host/types/creation/writing/episodes';

export type StoryboardWorkspaceProps = {
  value: CreationPreferences;
  readOnly: boolean;
  onChange: (next: CreationPreferences) => void;
  projectId: string;
  episodePosition: number;
  currentScript?: string;

  workspaceId: string;
  episodeId: string | null;
  writingSession: {
    getSnapshot(): ResourceEditingSnapshot<EpisodeRead, EpisodeValues>;
    flush(): Promise<boolean>;
    load(propagateError?: boolean, freshRead?: boolean): Promise<EpisodeRead | null>;
  } | null;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  refreshToken?: number;
  sourceMedia?: 'image' | 'video';
  directorVideo?: { shotId: string; mediaId: string };
  directorPick?: { eligible: readonly string[]; ids: readonly string[]; toggle: (id: string) => void };
};
