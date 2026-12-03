import { ApiError, errorMessage } from '@host/api/http';
import { projectsApi } from '@host/api/projects/management';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { attemptStorage } from '@host/features/shared/async/request-receipt';
import { creationSourcePath } from '@host/shared/navigation/paths';
import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
import type { PromptCanvasKind, PromptProjectFields, PromptProjectReceipt, WorkspaceMode } from '@host/types/projects/management';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { DramaSettingsDraft } from '@host/types/creation/writing/settings';
import type { HomeMaterial, HomeReference } from './useHomeUploads';

export type HomeDraft = {
  mode: WorkspaceMode;
  canvasKind: PromptCanvasKind;
  settings: DramaSettingsDraft;
  text: string;
  sourceText: string;
  idea?: string;
  formatExplicit?: boolean;
  countExplicit?: boolean;
  materials: HomeMaterial[];
  references: HomeReference[];
  skill: AssistantSkillChoice | null;
};

export type LaunchError = { message: string; action?: 'check' | 'models' };
type LaunchAttempt = { key: string; sent?: string };

export function usePromptLaunch() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const slot = `short-drama:home-prompt:${user?.id ?? 'anonymous'}`;
  const active = useRef<AbortController | null>(null);
  const pending = useRef<LaunchAttempt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<LaunchError | null>(null);
  const clearError = useCallback(() => setError(null), []);

  const save = useCallback((attempt: LaunchAttempt | null) => {
    pending.current = attempt;
    try {
      const storage = attemptStorage();
      if (attempt) storage?.setItem(slot, attempt.key);
      else storage?.removeItem(slot);
    } catch { /* The active page still has its attempt key. */ }
  }, [slot]);

  const run = useCallback(async (operation: (signal: AbortSignal) => Promise<PromptProjectReceipt | null>) => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(null);
    try {
      const result = await operation(controller.signal);
      if (controller.signal.aborted) return;
      if (!result) {
        setError({ message: '未查到上次提交的受理记录，可以重试。', action: 'check' });
        return;
      }
      save(null);
      if (result.workspace_mode === 'infinite_canvas') {
        const query = new URLSearchParams(result.destination === 'canvas_node'
          ? { node: result.node_id } : { assistant: '1', conversation: result.conversation_id });
        window.location.assign(`/canvas-app/canvas/${encodeURIComponent(result.canvas_source_key)}?${query}`);
      } else {
        navigate(creationSourcePath(result.project_id, result.workspace_id, 'source', {
          assistant: 'open', conversation: result.conversation_id,
        }));
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      const code = cause instanceof ApiError ? cause.code : '';
      if (code === 'prompt_destination_unavailable') save(null);
      const models = ['agent_model_required', 'agent_model_unavailable', 'unsupported_assistant_protocol', 'prompt_model_unavailable'].includes(code);
      setError({ message: errorMessage(cause), action: models ? 'models' : pending.current ? 'check' : undefined });
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }, [navigate, save]);

  const check = useCallback(() => {
    const key = pending.current?.key;
    if (key) void run((signal) => projectsApi.promptReceipt(key, signal));
  }, [run]);

  useEffect(() => {
    try {
      const key = attemptStorage()?.getItem(slot);
      pending.current = key ? { key } : null;
    } catch { /* Storage can be unavailable. */ }
    check();
    return () => {
      active.current?.abort();
      active.current = null;
    };
  }, [check, slot]);

  function submit(fields: PromptProjectFields) {
    void run(async (signal) => {
      const sent = JSON.stringify(fields);
      const previous = pending.current;
      const key = previous?.key ?? crypto.randomUUID();
      if (previous) {
        const result = await projectsApi.promptReceipt(key, signal);
        if (result || signal.aborted) return result;
      }
      save({ key, sent });
      try {
        return await projectsApi.createFromPrompt(fields, key, signal);
      } catch (cause) {
        if (signal.aborted) throw cause;
        const status = cause instanceof ApiError ? cause.status ?? 0 : 0;
        const rejected = cause instanceof ApiError && status >= 400 && status < 500
          && ![408, 425, 429].includes(status) && cause.code !== 'idempotency_conflict';
        if (rejected && (!previous || previous.sent === sent)) {
          save(null);
          throw cause;
        }
        const receipt = await projectsApi.promptReceipt(key, signal);
        if (!receipt && rejected) throw cause;
        return receipt;
      }
    });
  }

  return { busy, active, error, clearError, check, submit };
}
