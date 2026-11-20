import type { AgentSubject } from '@host/types/assistant/references/agent-scope';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { RefObject } from 'react';
export interface StoryboardCollectionOptions {
  projectId: string;
  workspaceId: string;
  episodeId: string;
  account: string;
  refreshToken: number;
  collectionShots: ShotRead[];
  subject: AgentSubject | null;
  selectSubject?: (subject: AgentSubject | null) => void;
  shotLocks: RefObject<Map<string, symbol>>;
  context: { epoch: RefObject<number>; isCurrent: (epoch: number) => boolean };
  setMessage: (message: string) => void;
}
