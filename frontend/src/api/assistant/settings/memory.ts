import { http } from '@host/api/http';
import type { MemoryCreate, MemoryItem, MemoryListParams, MemoryPage, MemoryPatch } from '@host/types/assistant/settings/memory';

const path = '/assistant/memory';
export const memoryApi = {
  async list(params: MemoryListParams) {
    return (await http.get<MemoryPage>(path, { params })).data;
  },
  async create(body: MemoryCreate, idempotencyKey: string) {
    return (await http.post<MemoryItem>(path, body, { headers: { 'Idempotency-Key': idempotencyKey } })).data;
  },
  async get(id: string) {
    return (await http.get<MemoryItem>(`${path}/${id}`)).data;
  },
  async patch(id: string, body: MemoryPatch) {
    return (await http.patch<MemoryItem>(`${path}/${id}`, body)).data;
  },
  async remove(id: string, content_version: string) {
    return (await http.delete<MemoryItem>(`${path}/${id}`, { data: { content_version } })).data;
  },
};
