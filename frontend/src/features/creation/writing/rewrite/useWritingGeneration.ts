import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { clearRecovery, creationScope, readRecovery, readRecoveryText, saveRecovery } from '@host/features/creation/shared/recovery/creation-recovery';
import type { EpisodeEditingSession } from '@host/features/creation/writing/workbench/useWritingWorkspace';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { GenerationReceipt, TextGenerationRequest } from '@host/types/generations/api';
import type { WritingAttempt } from '@host/types/creation/writing/rewrite/useWritingGeneration';
import { confirmAction } from '@host/shared/ui/confirm';
import { useEffect, useRef, useState } from 'react';

export function useWritingGeneration(scope: { projectId: string; workspaceId: string; episodeId: string; accountId: string }, session: EpisodeEditingSession, registerBarrier?: (barrier: NavigationBarrier | null) => void) {
  const storage = creationScope(`writing-generation:${scope.projectId}:${scope.workspaceId}:${scope.episodeId}`, scope.accountId);
  const [attempt, setAttempt] = useState<WritingAttempt | null>(null), [blocked, setBlocked] = useState(false), [submitting, setSubmitting] = useState(false), [error, setError] = useState('');
  const active = useRef(true), sending = useRef(false), pending = useRef(false);
  pending.current = submitting || blocked || (!!attempt && !attempt.generationId);
  useEffect(() => {
    active.current = true;
    try {
      const stored = readRecovery(storage, (value): value is WritingAttempt => isWritingAttempt(value, scope));
      setAttempt(stored);
      setError(stored && !stored.generationId ? '请核对原任务后继续。' : '');
    } catch { setBlocked(true); setError('本机改写请求记录无法读取，请下载并核对原记录。'); }
    return () => { active.current = false; };
  }, [storage]);
  useEffect(() => {
    registerBarrier?.({ hasUnsettled: () => pending.current, flush: async () => !pending.current });
    return () => registerBarrier?.(null);
  }, [registerBarrier]);
  function retain(next: WritingAttempt) { saveRecovery(storage, next); setAttempt(next); }
  function accept(receipt: GenerationReceipt, original: WritingAttempt) { if (active.current) retain({ ...original, generationId: receipt.generation_id }); }
  async function send(original: WritingAttempt) {
    try { const receipt = await generations.generateText(original.body, original.key); accept(receipt, original); return true; }
    catch (cause) {
      if (!active.current) return false;
      const status = (cause as { status?: number }).status;
      if (status && status < 500) { clearRecovery(storage); setAttempt(null); }
      setError(status && status < 500 ? errorMessage(cause) : '改写请求受理结果尚未明确，请核对原任务。');
      return false;
    }
  }
  async function submit(build: () => TextGenerationRequest) {
    if (sending.current || attempt || blocked) return false;
    sending.current = true; setSubmitting(true); setError('');
    try {
      if (!(await session.flush())) { setError('正文尚未保存成功，请先处理同步提示。'); return false; }
      const original: WritingAttempt = { format: 1, key: crypto.randomUUID(), body: build() };
      retain(original); return await send(original);
    } catch (cause) { if (active.current) setError(errorMessage(cause)); return false; }
    finally { sending.current = false; if (active.current) setSubmitting(false); }
  }
  async function resolve(resend = false) {
    if (!attempt || submitting) return;
    setSubmitting(true);
    try { const receipt = await generations.lookup('text', attempt.key); if (!active.current) return; if (receipt) accept(receipt, attempt); else if (resend) await send(attempt); else setError('暂未查到原任务，可以稍后核对或按原请求重试。'); }
    catch (cause) { if (active.current) setError(errorMessage(cause)); }
    finally { if (active.current) setSubmitting(false); }
  }
  useEffect(() => {
    if (!attempt?.generationId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const detail = await generations.detail(attempt!.generationId!, controller.signal);
        if (controller.signal.aborted) return;
        if (detail.status === 'queued' || detail.status === 'running') { timer = setTimeout(() => void poll(), 1500); return; }
        if (detail.status === 'succeeded' && detail.result.business?.kind === 'script_rewrite') {
          if (!(await session.load(true, true))) throw new Error('无法读取改写后的正文，请恢复连接后核对。');
          setError(detail.result.business.status === 'applied' ? '' : '原始改写结果已保留，正文已变化，未覆盖当前内容。');
        } else setError(detail.error?.message ?? (detail.status === 'cancelled' ? '改写已停止，正文保留。' : '改写未更新正文，请查看原任务。'));
        clearRecovery(storage); setAttempt(null);
      } catch (cause) { if (!controller.signal.aborted) { setError(errorMessage(cause)); timer = setTimeout(() => void poll(), 3000); } }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [attempt?.generationId, session, storage]);
  function downloadRecovery() {
    try { const raw = readRecoveryText(storage); if (!raw) return; const url = URL.createObjectURL(new Blob([raw], { type: 'application/json;charset=utf-8' })); const link = document.createElement('a'); link.href = url; link.download = `writing-request-${scope.episodeId}.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 0); }
    catch (cause) { setError(errorMessage(cause)); }
  }
  function rereadRecovery() {
    try { const original = readRecovery(storage, (value): value is WritingAttempt => isWritingAttempt(value, scope)); setAttempt(original); setBlocked(false); setError(original && !original.generationId ? '请核对原任务后继续。' : ''); }
    catch (cause) { setError(errorMessage(cause)); }
  }
  async function clearBlocked() {
    if (!blocked || submitting) return;
    try {
      const raw = readRecoveryText(storage);
      if (!raw) { rereadRecovery(); return; }
      let valid = false;
      try { valid = isWritingAttempt(JSON.parse(raw), scope); } catch { /* Keep the exact damaged record for backup. */ }
      if (valid) { rereadRecovery(); return; }
      if (!await confirmAction('请先下载原请求记录，并核对当前作品的生成状态和已保存内容。清理只移除本机损坏记录，已受理的任务仍会继续。', { title: '清理损坏的请求记录', confirmText: '已核对，清理记录', className: 'standard-creation-dialog' })) return;
      saveRecovery(`${storage}:previous`, { raw }); clearRecovery(storage); setAttempt(null); setBlocked(false); setError('');
    } catch (cause) { setError(errorMessage(cause)); }
  }
  async function stop() { if (attempt?.generationId) try { await generations.cancel(attempt.generationId); } catch (cause) { setError(errorMessage(cause)); } }
  return { submit, resolve, stop, downloadRecovery, rereadRecovery, clearBlocked, submitting, blocked, error, setError, uncertain: !!attempt && !attempt.generationId, busy: !!attempt?.generationId };
}

function isWritingAttempt(value: unknown, scope: { projectId: string; workspaceId: string; episodeId: string }): value is WritingAttempt {
  const item = value as WritingAttempt | null, source = item?.body?.source;
  return item?.format === 1 && typeof item.key === 'string' && !!source && source.scene === 'script_rewrite'
    && source.project_id === scope.projectId && source.workspace_id === scope.workspaceId && source.episode_id === scope.episodeId
    && typeof source.row_version === 'string' && /^[0-9]+$/.test(source.row_version)
    && Number.isInteger(source.start) && Number.isInteger(source.end) && source.start >= 0 && source.end > source.start
    && typeof source.selected_text === 'string' && typeof item.body.instructions === 'string' && !!item.body.parameters && typeof item.body.parameters === 'object'
    && (item.body.config_id === undefined || typeof item.body.config_id === 'string')
    && (item.generationId === undefined || typeof item.generationId === 'string');
}
