import { errorMessage, http } from '@host/api/http';
import { useAssistantModels } from '@host/features/assistant/composer/useAssistantModels';
import type { PromptCanvasKind, WorkspaceMode } from '@host/types/projects/management';
import { useEffect, useMemo, useState } from 'react';

type MediaKind = Exclude<PromptCanvasKind, 'agent'>;
type MediaModel = {
  id: string; name: string; model_key: string; connection_id: string; connection_name: string;
  service_type: MediaKind | 'text'; direct_generation: boolean; enabled: boolean; is_default: boolean;
};
type Directory = { models: MediaModel[]; preferences: Partial<Record<`${MediaKind}Model`, string>> };

export function useHomeModels(mode: WorkspaceMode, kind: PromptCanvasKind) {
  const text = useAssistantModels();
  const type = mode === 'standard' || kind === 'agent' ? 'text' : kind;
  const [directory, setDirectory] = useState<Directory>();
  const [failure, setFailure] = useState('');
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);
  const [choices, setChoices] = useState<Partial<Record<MediaKind, string>>>({});
  const fetchMedia = type !== 'text';
  const { setModelRevision } = text;
  useEffect(() => {
    if (!fetchMedia) return;
    const controller = new AbortController();
    setLoading(true);
    setFailure('');
    void http.get<Directory>('/canvas-runtime/workspace/model-config', { signal: controller.signal }).then(
      ({ data }) => { if (!controller.signal.aborted) setDirectory(data); },
      (cause) => { if (!controller.signal.aborted) setFailure(errorMessage(cause)); },
    ).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision, fetchMedia]);
  useEffect(() => {
    const refresh = () => {
      if (fetchMedia) setRevision((value) => value + 1);
      else setModelRevision((value) => value + 1);
    };
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [fetchMedia, setModelRevision]);

  const items = useMemo(() => directory?.models.filter((item) => item.service_type === type && item.enabled && item.direct_generation) ?? [], [type, directory]);
  if (type === 'text') return { type, items: text.models, id: text.modelId,
    onChange: text.setModelId, loading: text.modelsLoading, error: text.modelsError,
    retry: () => text.setModelRevision((value) => value + 1) } as const;
  const preferred = directory?.preferences[`${type}Model`];
  const model = items.find((item) => item.id === choices[type])
    ?? items.find((item) => `host-${item.id}::${item.model_key}` === preferred)
    ?? items.find((item) => item.is_default) ?? items[0];
  return { type, items, id: model?.id, onChange: (id: string) => setChoices((old) => ({ ...old, [type]: id })),
    loading: loading || (!directory && !failure), error: failure,
    retry: () => setRevision((value) => value + 1) } as const;
}
