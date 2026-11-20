import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { clearRecovery, creationScope, readRecovery, readRecoveryText, saveRecovery } from '@host/features/creation/shared/recovery/creation-recovery';
import { confirmAction } from '@host/shared/ui/confirm';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { TextGenerationRequest } from '@host/types/generations/api';
import { useEffect, useRef, useState } from 'react';

type Attempt = { format: 1; key: string; body: TextGenerationRequest };
type Scope = { projectId: string; workspaceId: string; episodeId: string; account: string };

export function useStoryboardGeneration(scope: Scope, onSubmitted: () => void, registerBarrier: (barrier: NavigationBarrier | null) => void) {
  const storage = creationScope(`storyboard-generation:${scope.projectId}:${scope.workspaceId}:${scope.episodeId}`, scope.account);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [blocked, setBlocked] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const active = useRef(true), sending = useRef(false), pending = useRef(false);
  pending.current = busy || blocked || !!attempt;
  function reread() {
    try {
      const original = readRecovery(storage, (value): value is Attempt => validAttempt(value, scope));
      setAttempt(original); setBlocked(false); setError(original ? '请核对原分镜拆分请求后继续。' : '');
    } catch { setBlocked(true); setError('本机分镜拆分请求记录无法读取，请下载并核对原记录。'); }
  }
  useEffect(() => { active.current = true; reread(); return () => { active.current = false; }; }, [storage]);
  useEffect(() => {
    registerBarrier({ hasUnsettled: () => pending.current, flush: async () => !pending.current });
    return () => registerBarrier(null);
  }, [registerBarrier]);
  function accepted() { clearRecovery(storage); if (active.current) { setAttempt(null); setError(''); onSubmitted(); } }
  async function send(original: Attempt) {
    try { await generations.generateText(original.body, original.key); accepted(); return true; }
    catch (cause) {
      if (!active.current) return false;
      const status = (cause as { status?: number }).status;
      if (status && status < 500 && status !== 408) { clearRecovery(storage); setAttempt(null); setError(errorMessage(cause)); }
      else setError('分镜拆分请求受理结果尚未明确，请核对原请求。');
      return false;
    }
  }
  async function submit(body: TextGenerationRequest) {
    if (sending.current || attempt || blocked) return false;
    sending.current = true; setBusy(true); setError('');
    try {
      const original: Attempt = { format: 1, key: crypto.randomUUID(), body };
      saveRecovery(storage, original); setAttempt(original);
      return await send(original);
    } catch (cause) { if (active.current) setError(errorMessage(cause)); return false; }
    finally { sending.current = false; if (active.current) setBusy(false); }
  }
  async function resolve(resend = false) {
    if (!attempt || sending.current) return;
    sending.current = true; setBusy(true);
    try {
      const receipt = await generations.lookup('text', attempt.key);
      if (!active.current) return;
      if (receipt) accepted();
      else if (resend) await send(attempt);
      else setError('暂未查到原任务，可以稍后核对或按原请求重试。');
    } catch (cause) { if (active.current) setError(errorMessage(cause)); }
    finally { sending.current = false; if (active.current) setBusy(false); }
  }
  function download() {
    try {
      const raw = readRecoveryText(storage); if (!raw) return;
      const url = URL.createObjectURL(new Blob([raw], { type: 'application/json;charset=utf-8' }));
      const link = document.createElement('a'); link.href = url; link.download = `storyboard-request-${scope.episodeId}.json`; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (cause) { setError(errorMessage(cause)); }
  }
  async function clearBlocked() {
    if (!blocked || busy) return;
    try {
      const raw = readRecoveryText(storage); if (!raw) { reread(); return; }
      let valid = false; try { valid = validAttempt(JSON.parse(raw), scope); } catch { /* Preserve the original for backup. */ }
      if (valid) { reread(); return; }
      if (!(await confirmAction('请先下载原请求记录，并核对本集的生成状态。清理只移除本机损坏记录，已受理任务仍会继续。', { title: '清理损坏的请求记录', confirmText: '已核对，清理记录', className: 'standard-creation-dialog' }))) return;
      saveRecovery(`${storage}:previous`, { raw }); clearRecovery(storage); setAttempt(null); setBlocked(false); setError('');
    } catch (cause) { setError(errorMessage(cause)); }
  }
  return { submit, resolve, download, reread, clearBlocked, busy, blocked, uncertain: !!attempt, error };
}

function validAttempt(value: unknown, scope: Scope): value is Attempt {
  const item = value as Attempt | null, source = item?.body?.source;
  return item?.format === 1 && typeof item.key === 'string' && source?.scene === 'script_shots'
    && source.project_id === scope.projectId && source.workspace_id === scope.workspaceId && source.episode_id === scope.episodeId
    && typeof source.row_version === 'string' && /^\d+$/.test(source.row_version)
    && typeof item.body.instructions === 'string' && !!item.body.storyboard && !!item.body.parameters;
}
