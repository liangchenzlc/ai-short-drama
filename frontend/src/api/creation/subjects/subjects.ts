import { http } from '@host/api/http';
import type { Page } from '@host/types/projects/management';
import type { SubjectCreate, SubjectKind, SubjectPatch, SubjectRead, SubjectUsage } from '@host/types/creation/subjects/subjects';

const root = (projectId: string, workspaceId: string) => `/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/subjects`;
export const subjectsApi = {
  async list(projectId: string, workspaceId: string, options: { kind?: SubjectKind; archived?: boolean; offset?: number; limit?: number } = {}) {
    return (await http.get<Page<SubjectRead>>(root(projectId, workspaceId), { params: options })).data;
  },
  async get(projectId: string, workspaceId: string, subjectId: string) {
    return (await http.get<SubjectRead>(`${root(projectId, workspaceId)}/${encodeURIComponent(subjectId)}`)).data;
  },
  async create(projectId: string, workspaceId: string, body: SubjectCreate, key: string) {
    return (await http.post<SubjectRead>(root(projectId, workspaceId), body, { headers: { 'Idempotency-Key': key } })).data;
  },
  async patch(projectId: string, workspaceId: string, subjectId: string, body: SubjectPatch) {
    return (await http.patch<SubjectRead>(`${root(projectId, workspaceId)}/${encodeURIComponent(subjectId)}`, body)).data;
  },
  async usage(projectId: string, workspaceId: string, subjectId: string) {
    return (await http.get<SubjectUsage>(`${root(projectId, workspaceId)}/${encodeURIComponent(subjectId)}/usage`)).data;
  },
};
