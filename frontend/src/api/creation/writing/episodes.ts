import { http } from '@host/api/http';
import type { EpisodeCreate, EpisodeMutationRead, EpisodePage, EpisodePatch, EpisodeRead, EpisodeReorder } from '@host/types/creation/writing/episodes';

const root = (projectId: string, workspaceId: string) => `/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/episodes`;
export const episodesApi = {
  async list(projectId: string, workspaceId: string, offset = 0, limit = 20, signal?: AbortSignal) {
    return (await http.get<EpisodePage>(root(projectId, workspaceId), { params: { offset, limit }, signal })).data;
  },
  async get(projectId: string, workspaceId: string, episodeId: string) {
    return (await http.get<EpisodeRead>(`${root(projectId, workspaceId)}/${encodeURIComponent(episodeId)}`)).data;
  },
  async scriptRevision(projectId: string, workspaceId: string, episodeId: string, revisionId: string) {
    return (await http.get<{ before_content: string; after_content: string }>(
      `${root(projectId, workspaceId)}/${encodeURIComponent(episodeId)}/script-revisions/${encodeURIComponent(revisionId)}`,
    )).data;
  },
  async create(projectId: string, workspaceId: string, body: EpisodeCreate, key: string) {
    return (await http.post<EpisodeMutationRead>(root(projectId, workspaceId), body, { headers: { 'Idempotency-Key': key } })).data;
  },
  async patch(projectId: string, workspaceId: string, episodeId: string, body: EpisodePatch) {
    return (await http.patch<EpisodeRead>(`${root(projectId, workspaceId)}/${encodeURIComponent(episodeId)}`, body)).data;
  },
  async remove(projectId: string, workspaceId: string, episodeId: string, rowVersion: string, episodesVersion: string) {
    await http.delete(`${root(projectId, workspaceId)}/${encodeURIComponent(episodeId)}`, { params: { row_version: rowVersion, episodes_version: episodesVersion } });
  },
  async reorder(projectId: string, workspaceId: string, body: EpisodeReorder) {
    return (await http.put<EpisodePage>(`${root(projectId, workspaceId)}/order`, body)).data;
  },
};
