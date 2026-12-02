import { http } from '@host/api/http';
import type { WorkspaceSettingsRead, WorkspaceSettingsPatch } from '@host/types/creation/writing/settings';

export const settingsApi = {
  async get(projectId: string, workspaceId: string) {
    return (await http.get<WorkspaceSettingsRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/settings`)).data;
  },
  async patch(projectId: string, workspaceId: string, body: WorkspaceSettingsPatch) {
    return (await http.patch<WorkspaceSettingsRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/settings`, body)).data;
  },
};
