import type {
  AssistantMentionReference,
  AssistantMessageContext,
  AssistantReference,
  TaskExecutionTarget,
} from '@host/types/assistant/api';

import type { EpisodeSummary } from '@host/types/creation/writing/episodes';

export interface AssistantContextProps {
  creative?: import('@host/types/assistant/api').AssistantCreativeContext;
  directorEpisodes?: readonly EpisodeSummary[];
  directorScript?: AssistantMentionReference;
  onDirectorStarted?: (target: TaskExecutionTarget) => Promise<void>;
  workspaceSelection?: readonly string[];
  onDirectorPick?: (ids: readonly string[] | null) => Promise<boolean>;
  onLocateDirectorShot?: (target: TaskExecutionTarget, id: string, take?: { kind: 'image' | 'video'; mediaId: string | null }) => Promise<void> | void;
  onDirectorChange?: (target: TaskExecutionTarget, shotIds: string[]) => void;
  contextPreview?: { key: string; label: string };
  mentionReferences?: readonly AssistantMentionReference[];
  prepareContext: (
    include: boolean,
    references?: readonly AssistantReference[],
    purpose?: 'director-start' | 'director-edit',
  ) => Promise<AssistantMessageContext | null>;
}

export interface AssistantConversationProps extends AssistantContextProps {
  conversationId: string;
  ensureConversation: () => Promise<string>;
  accountId: string;
  projectId: string;
  executionTarget?: TaskExecutionTarget;
  layout?: 'standard';
  discussionHistory?: boolean;
  readOnly: boolean;
  visible?: boolean;
  onOpenModelSettings: () => void;
  onSendingChange: (sending: boolean) => void;
  onConversationTitleChange?: (title: string, rowVersion: string) => void;
}
