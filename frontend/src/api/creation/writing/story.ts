import { http } from '@host/api/http';
import type { StoryDocumentPatch, StoryDocumentRead } from '@host/types/creation/writing/story';

export const storyApi = {
  async get(projectId: string, workspaceId: string) {
    return (await http.get<StoryDocumentRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/story`)).data;
  },
  async patch(projectId: string, workspaceId: string, body: StoryDocumentPatch) {
    return (await http.patch<StoryDocumentRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/story`, body)).data;
  },
};
