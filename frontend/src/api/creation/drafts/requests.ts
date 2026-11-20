import { http } from '@host/api/http';
import type { CreationDraftTransport, CreationPurpose, UserCreationDraft } from '@host/types/creation/drafts/requests';
export function creationDraftsApi(
  projectId: string,
  workspaceId: string,
  objectId: string,
  purpose: CreationPurpose,
): CreationDraftTransport {
  const target = `/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/creation-drafts/${purpose}/${encodeURIComponent(objectId)}`;
  return {
    async get() {
      return (await http.get<UserCreationDraft | null>(target)).data;
    },
    async create(value) {
      return (
        await http.put<UserCreationDraft>(target, value)
      ).data;
    },
    async update(row_version, value) {
      return (await http.put<UserCreationDraft>(target, { ...value, row_version })).data;
    },
  };
}
