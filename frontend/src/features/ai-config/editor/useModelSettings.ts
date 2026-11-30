import { ApiError, errorMessage, isCancelled } from '@host/api/http';
import { aiModelConfigs } from '@host/features/ai-config/editor/config-api';
import { useStudioMessage } from '@host/shared/ui/StudioFeedback';
import type { ProviderConnectionDto } from '@host/types/ai-config/api';
import type { AiConfig, ServiceType } from '@host/types/ai-config/editor/config-model';
import { useEffect, useState } from 'react';

const PAGE_SIZE = 20;

export function useModelSettings(serviceType: ServiceType) {
  const message = useStudioMessage();
  const [items, setItems] = useState<AiConfig[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [total, setTotal] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [form, setForm] = useState<{ saved?: ProviderConnectionDto; existing?: AiConfig } | null>(null);
  const [testing, setTesting] = useState<AiConfig | null>(null);
  const [deleting, setDeleting] = useState<AiConfig | null>(null);
  const [deleteError, setDeleteError] = useState('');
  const [deleteConflict, setDeleteConflict] = useState(false);
  const reload = () => setRevision(value => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    aiModelConfigs.list(serviceType, 0, PAGE_SIZE, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setItems(result.items);
      setTotal(result.total);
      setLoading(false);
    }).catch(cause => {
      if (controller.signal.aborted || isCancelled(cause)) return;
      setError(errorMessage(cause));
      setLoading(false);
    });
    return () => controller.abort();
  }, [serviceType, revision]);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const page = await aiModelConfigs.list(serviceType, items.length, PAGE_SIZE);
      setItems(current => [...new Map([...current, ...page.items].map(item => [item.id, item])).values()]);
      setTotal(page.total);
    } catch (cause) { message.error(errorMessage(cause)); }
    finally { setLoadingMore(false); }
  }

  async function openModel(item: AiConfig, mode: 'edit' | 'add') {
    setBusyId(item.id);
    try {
      const latest = await aiModelConfigs.get(item.id);
      setForm({ saved: latest.connection, existing: mode === 'edit' ? latest : undefined });
    } catch (cause) { message.error(errorMessage(cause)); }
    finally { setBusyId(null); }
  }

  async function change(item: AiConfig, action: 'default' | 'enabled') {
    setBusyId(item.id);
    try {
      if (action === 'default') {
        await aiModelConfigs.setDefault(item.id, item.rowVersion);
        reload();
      } else {
        const updated = await aiModelConfigs.setEnabled(item.id, item.rowVersion, !item.enabled);
        setItems(current => current.map(model => model.id === updated.id ? updated : model));
      }
    } catch (cause) { message.error(errorMessage(cause)); }
    finally { setBusyId(null); }
  }

  async function remove() {
    if (!deleting) return;
    setBusyId(deleting.id);
    setDeleteError('');
    try {
      await aiModelConfigs.remove(deleting.id, deleting.rowVersion);
      setDeleting(null);
      reload();
    } catch (cause) {
      setDeleteError(errorMessage(cause));
      setDeleteConflict(cause instanceof ApiError && [404, 409].includes(cause.status ?? 0));
    } finally { setBusyId(null); }
  }

  return {
    items, total, loadingMore, loading, error, busyId, reload, loadMore,
    form, testing, deleting, deleteError, deleteConflict,
    setTesting, setDeleting, remove,
    edit: (item: AiConfig) => openModel(item, 'edit'),
    addToConnection: (item: AiConfig) => openModel(item, 'add'),
    setDefault: (item: AiConfig) => change(item, 'default'),
    toggleEnabled: (item: AiConfig) => change(item, 'enabled'),
    add() { setForm({}); },
    closeForm() { setForm(null); },
    confirmDelete(item: AiConfig) { setDeleting(item); setDeleteError(''); setDeleteConflict(false); },
  };
}
