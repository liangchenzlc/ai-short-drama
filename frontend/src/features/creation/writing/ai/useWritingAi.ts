import { errorMessage } from '@host/api/http';
import {
  runTextGeneration,
  type AiMessage,
} from '@host/features/creation/writing/ai/writingAi';
import { useState } from 'react';

/** 一次生成：提交 → 轮询 → 返回纯文本。失败只留一行错误，不动已有内容。 */
export function useWritingAi(projectId: string, model: string) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run(messages: AiMessage[]): Promise<string | null> {
    if (busy) return null;
    setBusy(true);
    setError('');
    try {
      return await runTextGeneration({ projectId, configId: model, messages });
    } catch (cause) {
      setError(errorMessage(cause));
      return null;
    } finally {
      setBusy(false);
    }
  }

  function fail(cause: unknown) {
    setError(errorMessage(cause));
  }

  return { busy, error, run, fail };
}
