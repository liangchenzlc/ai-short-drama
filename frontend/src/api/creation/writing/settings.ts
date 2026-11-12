import { http } from '@host/api/http';
import type { WorkspaceSettingsRead, WorkspaceSettingsSave } from '@host/types/creation/writing/settings';

export const settingsApi = {
  async get(projectId: string, workspaceId: string) {
    return (await http.get<WorkspaceSettingsRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/settings`)).data;
  },
  async save(projectId: string, workspaceId: string, body: WorkspaceSettingsSave) {
    return (await http.put<WorkspaceSettingsRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/settings`, body)).data;
  },
};
