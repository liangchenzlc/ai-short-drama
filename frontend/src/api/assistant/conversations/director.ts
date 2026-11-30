import { http } from '@host/api/http';
import type { DirectorApproval, DirectorPlan, DirectorScene, DirectorShotValues, DirectorShotVersion } from '@host/types/assistant/director';

const path = (taskId: string) => `/assistant/tasks/${encodeURIComponent(taskId)}/director`;
export const directorApi = {
  async read(taskId: string, signal?: AbortSignal) {
    return (await http.get<DirectorPlan | null>(path(taskId), { signal })).data;
  },
  async edit(taskId: string, body: DirectorShotVersion & { values: DirectorShotValues }) {
    return (await http.patch<DirectorPlan>(`${path(taskId)}/shot`, body)).data;
  },
  async build(taskId: string, shots: DirectorShotVersion[]) {
    return (await http.post<DirectorPlan>(`${path(taskId)}/build`, { shots })).data;
  },
  async editScene(taskId: string, body: DirectorScene) {
    return (await http.patch<DirectorPlan>(`${path(taskId)}/scene`, body)).data;
  },
  async decideProposal(taskId: string, proposal_id: string, decision: 'apply' | 'dismiss' | 'undo') {
    return (await http.post<DirectorPlan>(`${path(taskId)}/proposal`, { proposal_id, decision })).data;
  },
  async approve(taskId: string, body: DirectorApproval, key: string) {
    return (await http.post<DirectorPlan>(`${path(taskId)}/approve`, body, { headers: { 'Idempotency-Key': key } })).data;
  },
  async stopPending(taskId: string) {
    return (await http.post<DirectorPlan>(`${path(taskId)}/mode`, { mode: 'manual' })).data;
  },
  async adopt(taskId: string, shot_id: string, generation_id: string) {
    return (await http.post<DirectorPlan>(`${path(taskId)}/adopt`, { shot_id, generation_id })).data;
  },
};
