import { http } from '@host/api/http';
import type {
  AssistantAttachmentMetadata,
  AssistantControlAccepted,
  AssistantControlInput,
  AssistantSettings,
  AssistantSettingsPatch,
  AssistantQuestionAnswer,
  AssistantQuestionAnswerReceipt,
  AssistantOperation,
  AssistantSubjectKind,
  AssistantSubjectMetadata,
  AssistantSubjectOption,
  AssistantSubjectReference,
  AssistantTaskAccepted,
  AssistantTaskSendInput,
  AssistantTaskSnapshot,
  DiscussionEligibility,
  DiscussionRevision,
  DiscussionRevisionInput,
  ProjectAssistantConversation,
} from '@host/types/assistant/api';
import type { AgentAttachment, AgentMessage, AgentMessagePage } from '@host/types/assistant/engine';
import type { Page } from '@host/types/generations/api';
import type { AssistantTracePage, AssistantTraceResourceRead } from '@host/types/assistant/trace';
const root = '/assistant';
const conversationPath = (id: string) => `${root}/conversations/${encodeURIComponent(id)}`;
const globalPath = (id: string) => `${root}/global/conversations/${encodeURIComponent(id)}`;

export const assistantApi = {
  async tracePage(id: string, runId: string, beforeSeq?: number, signal?: AbortSignal) {
    return (await http.get<AssistantTracePage>(
      `${conversationPath(id)}/runs/${encodeURIComponent(runId)}/trace`,
      { params: { before_seq: beforeSeq, limit: 50 }, signal },
    )).data;
  },
  async traceResource(id: string, runId: string, blockId: string, resourceId: string, signal?: AbortSignal) {
    return (await http.get<AssistantTraceResourceRead>(
      `${conversationPath(id)}/runs/${encodeURIComponent(runId)}/trace/${encodeURIComponent(blockId)}/resources/${encodeURIComponent(resourceId)}`,
      { signal },
    )).data;
  },
  async answerQuestion(id: string, body: AssistantQuestionAnswer, key: string) {
    return (
      await http.post<AssistantQuestionAnswerReceipt>(`${root}/operations/${encodeURIComponent(id)}/answer`, body, {
        headers: { 'Idempotency-Key': key },
      })
    ).data;
  },
  async settings(signal?: AbortSignal) {
    return (await http.get<AssistantSettings>(`${root}/settings`, { signal })).data;
  },
  async updateSettings(body: AssistantSettingsPatch) {
    return (await http.patch<AssistantSettings>(`${root}/settings`, body)).data;
  },
  async discussionEligibility(id: string, messageId: string, signal?: AbortSignal) {
    return (
      await http.get<DiscussionEligibility>(
        `${globalPath(id)}/messages/${encodeURIComponent(messageId)}/revision-eligibility`,
        { signal },
      )
    ).data;
  },
  async reviseDiscussion(id: string, messageId: string, body: DiscussionRevisionInput, key: string) {
    return (
      await http.post<AssistantTaskAccepted>(
        `${globalPath(id)}/messages/${encodeURIComponent(messageId)}/revisions`,
        body,
        { headers: { 'Idempotency-Key': key } },
      )
    ).data;
  },
  async discussionRevisions(id: string, messageId: string, offset = 0, signal?: AbortSignal) {
    return (
      await http.get<Page<DiscussionRevision>>(
        `${globalPath(id)}/messages/${encodeURIComponent(messageId)}/revisions`,
        { params: { offset, limit: 30 }, signal },
      )
    ).data;
  },
  async globalConversations(projectId: string, offset = 0, signal?: AbortSignal, query = '') {
    return (
      await http.get<Page<ProjectAssistantConversation>>(`${root}/global/conversations`, {
        params: {
          project_id: projectId,
          offset,
          limit: 20,
          query: query.trim() || undefined,
        },
        signal,
      })
    ).data;
  },
  async createGlobalConversation(projectId: string, key: string) {
    return (
      await http.post<ProjectAssistantConversation>(
        `${root}/global/conversations`,
        { project_id: projectId },
        { headers: { 'Idempotency-Key': key } },
      )
    ).data;
  },
  async globalConversation(id: string, signal?: AbortSignal) {
    return (await http.get<ProjectAssistantConversation>(globalPath(id), { signal })).data;
  },
  async renameGlobalConversation(id: string, row_version: string, title: string) {
    return (
      await http.patch<ProjectAssistantConversation>(globalPath(id), {
        row_version,
        title,
      })
    ).data;
  },
  async deleteGlobalConversation(
    id: string,
    row_version: string,
    key: string,
  ) {
    return (
      await http.delete<ProjectAssistantConversation>(globalPath(id), {
        data: {
          row_version,
        },
        headers: { 'Idempotency-Key': key },
      })
    ).data;
  },
  async taskState(id: string, signal?: AbortSignal, beforeTaskId?: string) {
    return (
      await http.get<AssistantTaskSnapshot>(`${globalPath(id)}/state`, {
        params: { before_task_id: beforeTaskId, limit: 20 },
        signal,
      })
    ).data;
  },
  async taskMessages(id: string, offset = 0, signal?: AbortSignal) {
    return (
      await http.get<AgentMessagePage>(`${globalPath(id)}/messages`, {
        params: { offset, limit: 50 },
        signal,
      })
    ).data;
  },
  async sendTask(id: string, body: AssistantTaskSendInput, key: string) {
    return (
      await http.post<AssistantTaskAccepted>(`${globalPath(id)}/messages`, body, {
        headers: { 'Idempotency-Key': key },
      })
    ).data;
  },
  async taskMessageReceipt(id: string, key: string, signal?: AbortSignal) {
    return (await http.get<AgentMessage | null>(`${globalPath(id)}/messages/receipt`, {
      headers: { 'Idempotency-Key': key },
      signal,
    })).data;
  },
  async controlTask(id: string, body: AssistantControlInput, key: string) {
    return (
      await http.post<AssistantControlAccepted>(`${root}/tasks/${encodeURIComponent(id)}/control`, body, {
        headers: { 'Idempotency-Key': key },
      })
    ).data;
  },
  async subjects(taskId: string, signal?: AbortSignal) {
    return (
      await http.get<AssistantSubjectMetadata>(`${root}/tasks/${encodeURIComponent(taskId)}/subjects`, { signal })
    ).data;
  },
  async taskAttachments(taskId: string, signal?: AbortSignal) {
    return (
      await http.get<AssistantAttachmentMetadata>(`${root}/tasks/${encodeURIComponent(taskId)}/attachments`, { signal })
    ).data;
  },
  async subjectDirectory(projectId: string, kind: Extract<AssistantSubjectKind, 'asset' | 'shot' | 'node' | 'image_group' | 'image_slot' | 'sound_line'>, query = '', offset = 0, signal?: AbortSignal, location?: { workspace_id: string; episode_id?: string }) {
    return (
      await http.get<Page<AssistantSubjectOption>>(`${root}/subjects`, {
        params: { project_id: projectId, kind, query, offset, limit: 20, ...location },
        signal,
      })
    ).data;
  },
  async inspectSubjects(subjects: AssistantSubjectReference[], signal?: AbortSignal) {
    return (await http.post<AssistantSubjectReference[]>(`${root}/subjects/metadata`, { subjects }, { signal })).data;
  },
  async operations(taskId: string, afterId?: string, signal?: AbortSignal) {
    return (
      await http.get<{
        items: AssistantOperation[];
        has_more: boolean;
        next_after_id: string | null;
        snapshot_cursor: number;
      }>(`${root}/tasks/${encodeURIComponent(taskId)}/operations`, {
        params: { after_id: afterId, limit: 50 },
        signal,
      })
    ).data;
  },
  async operation(id: string, signal?: AbortSignal) {
    return (
      await http.get<AssistantOperation & { result: Record<string, unknown> | null }>(
        `${root}/operations/${encodeURIComponent(id)}`,
        { signal },
      )
    ).data;
  },
  async undoPreview(id: string) {
    return (await http.get<{ preview_hash: string; items: { key: string; kind: string; id: string; allowed: boolean; reason?: string }[] }>(
      `${root}/operations/${encodeURIComponent(id)}/undo-preview`,
    )).data;
  },
  async undo(id: string, previewHash: string, selectedKeys: string[], key: string) {
    return (await http.post<Pick<AssistantOperation, 'workbench_change'>>(
      `${root}/operations/${encodeURIComponent(id)}/undo`,
      { preview_hash: previewHash, selected_keys: selectedKeys }, { headers: { 'Idempotency-Key': key } },
    )).data;
  },
  async adoptSubjects(id: string, selected: number[]) {
    return (await http.post<Pick<AssistantOperation, 'workbench_change'>>(
      `${root}/operations/${encodeURIComponent(id)}/adopt-subjects`, { selected },
    )).data;
  },
  async attachments(id: string, offset = 0, signal?: AbortSignal) {
    return (
      await http.get<Page<AgentAttachment>>(`${conversationPath(id)}/attachments`, {
        params: { offset, limit: 50, pending: true },
        signal,
      })
    ).data;
  },
  async uploadAttachment(id: string, file: File, key: string) {
    const body = new FormData();
    body.append('file', file);
    return (
      await http.post<AgentAttachment>(`${conversationPath(id)}/attachments/uploads`, body, {
        headers: { 'Idempotency-Key': key },
        timeout: 120_000,
      })
    ).data;
  },
  async referenceAttachment(id: string, source_type: 'media' | 'asset', source_id: string, key: string) {
    return (
      await http.post<AgentAttachment>(
        `${conversationPath(id)}/attachments/references`,
        { source_type, source_id },
        { headers: { 'Idempotency-Key': key } },
      )
    ).data;
  },
  async removeAttachment(id: string, attachmentId: string) {
    await http.delete(`${conversationPath(id)}/attachments/${encodeURIComponent(attachmentId)}`);
  },
};
