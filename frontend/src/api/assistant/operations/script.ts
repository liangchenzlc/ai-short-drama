import { http } from '@host/api/http';
import type { AssistantScriptProposal } from '@host/types/assistant/api';
export const assistantScriptApi = {
  async preview(operationId: string, signal?: AbortSignal) {
    return (
      await http.get<AssistantScriptProposal>(
        `/assistant/operations/${encodeURIComponent(operationId)}/script-proposal`,
        { signal },
      )
    ).data;
  },
};
