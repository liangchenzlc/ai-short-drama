import { BusyButton } from '@host/shared/ui/busyButton';
import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { GenerationSummary } from '@host/types/generations/api';
import { Spin } from 'antd';
import { useEffect, useState } from 'react';

export function ShotGenerationProgress({ task, onRefresh, onBusy, quiet, disabled }: {
  task: GenerationSummary | undefined;
  onRefresh: () => Promise<void>;
  onBusy: (busy: boolean) => void;
  quiet: boolean;
  disabled: boolean;
}) {
  const [now, setNow] = useState(Date.now);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const running = task?.status === 'queued' || task?.status === 'running';
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running, task?.generation_id]);
  async function perform(action: 'cancel' | 'retry') {
    if (!task || busy) return;
    setBusy(true); onBusy(true); setError('');
    try {
      if (action === 'cancel') await generations.cancel(task.generation_id);
      else {
        const scope = `shot-generation-retry:${task.generation_id}`;
        const key = await requestAttempt(scope, { generation_id: task.generation_id }, attemptStorage());
        await generations.retry(task.generation_id, key);
        clearAttempt(scope, attemptStorage());
      }
      await onRefresh();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); onBusy(false); }
  }
  if (!task || (!running && task.status !== 'failed' && task.status !== 'cancelled')) return null;
  const seconds = Math.max(0, Math.floor((now - new Date(task.created_at).getTime()) / 1000));
  return <div className="shotProgress" role="status">
    {error && <StudioFeedback type="error" message={error} quiet={quiet} />}
    {running && <Spin size="small" />}
    <span>{running ? task.status === 'queued' ? '排队中' : '正在生成' : task.status === 'failed' ? '生成失败' : '已停止'}</span>
    {running && <time>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</time>}
    {task.error && <StudioFeedback type="error" message={task.error.message} quiet={quiet} noticeKey={`shot-task:${task.generation_id}`} />}
    {!disabled && running && task.can_cancel && <BusyButton type="text" size="small" loading={busy} onClick={() => void perform('cancel')}>停止生成</BusyButton>}
    {!disabled && !running && task.can_retry && <BusyButton type="text" size="small" loading={busy} onClick={() => void perform('retry')}>重试</BusyButton>}
  </div>;
}
