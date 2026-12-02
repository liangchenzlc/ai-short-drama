import { http } from '@host/api/http';
import type { ApplyAssetRequest, AssetFilters, MediaAsset, Page } from '@host/types/generations/api';
const root = '/media-library/items';
export const mediaLibrary = {
  originalUrl(id: string) {
    return http.getUri({ url: `${root}/${encodeURIComponent(id)}/download` });
  },
  async list(params: AssetFilters, signal?: AbortSignal) {
    return (await http.get<Page<MediaAsset>>(root, { params, signal })).data;
  },
  async detail(id: string, signal?: AbortSignal) {
    return (await http.get<MediaAsset>(`${root}/${id}`, { signal })).data;
  },
  async rename(id: string, name: string, rowVersion: string) {
    return (
      await http.patch<MediaAsset>(`${root}/${id}`, {
        name,
        row_version: rowVersion,
      })
    ).data;
  },
  async apply(id: string, body: ApplyAssetRequest) {
    return (await http.post(`${root}/${id}/apply`, body)).data;
  },
};
