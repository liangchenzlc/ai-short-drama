import type {
  AssistantMentionReference,
  AssistantMessageContext,
  AssistantReference,
  ProjectAssistantConversation,
  TaskExecutionTarget,
} from '@host/types/assistant/api';

import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
import type { AssistantDraft } from '@host/types/assistant/recovery/assistant-draft';

export type AssistantStartSend = { text: string; modelId: string; materials?: AssistantDraft['materials']; director?: AssistantSkillChoice };

export interface AssistantContextProps {
  directorSelection?: readonly string[];
  onDirectorPick?: (ids: readonly string[] | null) => Promise<boolean>;
  onLocateDirectorShot?: (target: TaskExecutionTarget, id: string, take?: { kind: 'image' | 'video'; mediaId: string | null }) => Promise<void> | void;
  onDirectorChange?: (target: TaskExecutionTarget, shotIds: string[]) => void;
  contextPreview?: { key: string; label: string };
  mentionReferences?: readonly AssistantMentionReference[];
  prepareContext: (
    include: boolean,
    references?: readonly AssistantReference[],
    purpose?: 'director-edit',
  ) => Promise<AssistantMessageContext | null>;
}

export interface AssistantConversationProps extends AssistantContextProps {
  conversation: ProjectAssistantConversation;
  accountId: string;
  projectId: string;
  executionTarget?: TaskExecutionTarget;
  layout?: 'standard';
  discussionHistory?: boolean;
  readOnly: boolean;
  visible?: boolean;
  /** 首屏输入的正文：会话刚建立时由面板带入并立即发送。 */
  pendingSend?: AssistantStartSend | null;
  onOpenModelSettings: () => void;
  onSendingChange: (sending: boolean) => void;
  onConversationTitleChange?: (title: string, rowVersion: string) => void;
}
