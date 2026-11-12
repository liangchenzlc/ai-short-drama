import { http } from '@host/api/http';
import type { AssetDraft, AssetKind, LibraryAssetRead, Scope } from '@host/types/creation/assets/management';
import type { Page } from '@host/types/generations/api';
import type { CurrentImageSelection, ImageGroup } from '@host/types/media/image-groups';

const path = (scope: Scope) => `/projects/${encodeURIComponent(scope.projectId)}/workspaces/${encodeURIComponent(scope.workspaceId)}/assets`;
const target = (scope: Scope, id: string) => `${path(scope)}/${encodeURIComponent(id)}`;

export const projectAssetsApi = {
  async list(scope: Scope, params: { kind?: AssetKind; q?: string; offset?: number; limit?: number }, signal?: AbortSignal) {
    return (await http.get<Page<LibraryAssetRead>>(path(scope), { params, signal })).data;
  },
  async create(scope: Scope, body: AssetDraft, key: string) {
    return (await http.post<LibraryAssetRead>(path(scope), body, { headers: { 'Idempotency-Key': key } })).data;
  },
  async unlink(scope: Scope, id: string, rowVersion: string) {
    await http.delete(target(scope, id), { headers: { 'If-Match': `"${rowVersion}"` } });
  },
  async detail(scope: Scope, id: string, signal?: AbortSignal) {
    return (await http.get<LibraryAssetRead>(target(scope, id), { signal })).data;
  },
  async update(scope: Scope, id: string, body: Partial<AssetDraft> & { row_version: string }) {
    return (await http.patch<LibraryAssetRead>(target(scope, id), body)).data;
  },
};

export const assetImagesApi = {
  async upload(scope: Scope, id: string, files: readonly File[]) {
    const body = new FormData();
    files.forEach((file) => body.append('files', file));
    return (await http.post<ImageGroup>(`${target(scope, id)}/images`, body, { timeout: 120_000 })).data;
  },
  async select(scope: Scope, id: string, body: CurrentImageSelection) {
    return (await http.put<ImageGroup>(`${target(scope, id)}/current-image`, body)).data;
  },
  async withdraw(scope: Scope, id: string, rowVersion: string) {
    await http.delete(`${target(scope, id)}/current-image`, { params: { row_version: rowVersion } });
  },
};
