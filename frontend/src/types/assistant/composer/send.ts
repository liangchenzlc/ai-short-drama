import type { AssistantMentionReference, AssistantTask, TaskExecutionTarget } from '@host/types/assistant/api';
import type { AgentContextController } from '@host/types/assistant/attachments/AgentContextComposer';
import type { AssistantContextProps } from '@host/types/assistant/conversations/AssistantConversationBody';
import type { MessageMaterial } from '@host/types/assistant/references/assistant-materials';
import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
export interface PrepareAssistantSendInput {
  inputContext: AgentContextController | null;
  context: { materials: MessageMaterial[]; prepareContext: AssistantContextProps['prepareContext'] };
  task: AssistantTask | null;
  submitted: string;
  countDecision?: import('@host/types/assistant/api').EpisodeCountDecision;
  director?: boolean;
  directorSource?: AssistantMentionReference;
  directorEdit?: import('@host/types/assistant/director').DirectorEditSelection;
  activeSubject?: AssistantMentionReference;
  layout?: 'standard';
  modelId?: string;
  confirmUnknown?: boolean;
  executionTarget?: TaskExecutionTarget;
  skillsDirty: boolean;
  skills: AssistantSkillChoice[];
  attemptScope: string;
  matches: () => boolean;
}
