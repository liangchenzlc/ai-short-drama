import { http } from '@host/api/http';
import type { ShotMutation, ShotRead, ShotVideoHistory, StoryboardApi, StoryboardApplyResult, StoryboardPage, StoryboardResultPage } from '@host/types/creation/storyboard/shots';
import type { ImageGroup } from '@host/types/media/image-groups';
import type { Page } from '@host/types/generations/api';

export function storyboardResultsApi(projectId: string) {
  const root = `/projects/${encodeURIComponent(projectId)}/storyboard-results`;
  return {
    async resultShots(id: string, offset = 0, signal?: AbortSignal) {
      return (await http.get<StoryboardResultPage>(`${root}/${encodeURIComponent(id)}/shots`, { params: { offset, limit: 20 }, signal })).data;
    },
    async apply(id: string, body: Parameters<StoryboardApi['apply']>[1]) {
      return (await http.post<StoryboardApplyResult>(`${root}/${encodeURIComponent(id)}/apply`, body)).data;
    },
  };
}

export function storyboardApi(projectId: string, workspaceId: string, episodeId: string): StoryboardApi {
  const root = `/projects/${encodeURIComponent(projectId)}/workspaces/${encodeURIComponent(workspaceId)}/episodes/${encodeURIComponent(episodeId)}/shots`;
  const target = (id: string) => `${root}/${encodeURIComponent(id)}`;
  return {
    ...storyboardResultsApi(projectId),
    async shots(signal, includeArchived = false, offset = 0, limit = 20) {
      return (await http.get<StoryboardPage>(root, { params: { offset, limit, include_archived: includeArchived }, signal })).data;
    },
    async shot(id, signal) {
      return (await http.get<ShotRead>(target(id), { signal })).data;
    },
    async create(shotsVersion, key) {
      return (await http.post<ShotMutation>(root, { shots_version: shotsVersion }, { headers: { 'Idempotency-Key': key } })).data;
    },
    async update(id, body) {
      return (await http.patch<ShotRead>(target(id), body)).data;
    },
    async assets(id, rowVersion, assetIds) {
      return (await http.put<ShotRead>(`${target(id)}/assets`, { row_version: rowVersion, asset_ids: assetIds })).data;
    },
    async remove(id, body) {
      await http.delete(target(id), { params: body });
    },
    async order(shotsVersion, shotIds) {
      return (await http.put<{ shots_version: string; ordered_ids: string[] }>(`${root}/order`, { shots_version: shotsVersion, shot_ids: shotIds })).data;
    },
    async uploadImages(id, files) {
      const body = new FormData();
      files.forEach((file) => body.append('files', file));
      return (await http.post<ImageGroup>(`${target(id)}/images`, body, { timeout: 120000 })).data;
    },
    async selectImage(id, body) {
      return (await http.put<ImageGroup>(`${target(id)}/current-image`, body)).data;
    },
    async withdrawImage(id, rowVersion) {
      await http.delete(`${target(id)}/current-image`, { params: { row_version: rowVersion } });
    },
    async videos(id, offset = 0, signal) {
      return (await http.get<Page<ShotVideoHistory>>(`${target(id)}/videos`, { params: { offset, limit: 20 }, signal })).data;
    },
    async uploadVideo(id, file) {
      const body = new FormData();
      body.append('file', file);
      return (await http.post<ShotVideoHistory>(`${target(id)}/videos`, body, { timeout: 120000 })).data;
    },
    async selectVideo(id, rowVersion, videoId) {
      return (await http.put<ShotRead>(`${target(id)}/current-video`, { row_version: rowVersion, video_id: videoId })).data;
    },
    async withdrawVideo(id, rowVersion) {
      await http.delete(`${target(id)}/current-video`, { params: { row_version: rowVersion } });
    },
  };
}
