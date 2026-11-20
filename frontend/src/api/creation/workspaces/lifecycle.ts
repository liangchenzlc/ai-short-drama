import { http } from '@host/api/http';
import type { Page } from '@host/types/projects/management';
import type { WorkspaceArchiveRead, WorkspaceCreate, WorkspaceRestore, WorkspaceSwitchRead } from '@host/types/creation/workspaces/lifecycle';

export const workspacesApi = {
  async list(projectId: string, offset = 0, limit = 20, signal?: AbortSignal) {
    return (await http.get<Page<WorkspaceArchiveRead>>(`/projects/${encodeURIComponent(projectId)}/workspaces`, { params: { offset, limit }, signal })).data;
  },
  async create(projectId: string, body: WorkspaceCreate, key: string) {
    return (await http.post<WorkspaceSwitchRead>(`/projects/${encodeURIComponent(projectId)}/workspaces`, body, { headers: { 'Idempotency-Key': key } })).data;
  },
  async restore(projectId: string, workspaceId: string, body: WorkspaceRestore) {
    return (await http.post<WorkspaceSwitchRead>(`/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/restore`, body)).data;
  },
};
