import { BusyButton } from '@host/shared/ui/busyButton';
import { modelBundles } from '@host/api/ai-config/bundles';
import { errorMessage } from '@host/api/http';
import { aiModelConfigs } from '@host/features/ai-config/editor/config-api';
import { modelKinds, serviceLabels } from '@host/features/ai-config/editor/config-model';
import { Dialog } from '@host/shared/ui/Dialog';
import type { BundleMode } from '@host/types/ai-config/bundles';
import type { AiConfig } from '@host/types/ai-config/editor/config-model';
import { Button, Checkbox, Radio, Skeleton } from 'antd';
import { useEffect, useState, type FormEvent } from 'react';
import './modelBundles.css';

export function ExportModelBundle({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<AiConfig[]>();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [search, setSearch] = useState('');
  const [mode, setMode] = useState<BundleMode>('template');
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void Promise.all(modelKinds.map(async kind => {
      const result: AiConfig[] = [];
      while (!controller.signal.aborted) {
        const page = await aiModelConfigs.list(kind, result.length, 100, controller.signal);
        result.push(...page.items);
        if (!page.items.length || result.length >= page.total) break;
      }
      return result;
    })).then(pages => { if (!controller.signal.aborted) setItems(pages.flat()); })
      .catch(cause => { if (!controller.signal.aborted) setError(errorMessage(cause)); });
    return () => controller.abort();
  }, [retry]);
  const query = search.trim().toLowerCase();
  const visible = (items ?? []).filter(item => [item.name, item.modelKey, item.connection.display_name, serviceLabels[item.serviceType]].some(value => value.toLowerCase().includes(query)));
  const groups = new Map<string, AiConfig[]>();
  for (const item of visible) {
    const group = groups.get(item.connection.id);
    if (group) group.push(item);
    else groups.set(item.connection.id, [item]);
  }

  function toggle(models: AiConfig[], checked: boolean) {
    setSelected(current => {
      const next = new Set(current);
      for (const item of models) if (checked) next.add(item.id); else next.delete(item.id);
      return next;
    });
  }
  async function download(event: FormEvent) {
    event.preventDefault();
    if (!selected.size) return;
    if (mode === 'encrypted' && password !== confirmation) { setError('两次输入的口令不一致。'); return; }
    setPending(true);
    setError('');
    try {
      const document = await modelBundles.export([...selected], mode, password);
      const url = URL.createObjectURL(new Blob([JSON.stringify(document, null, 2)], { type: 'application/json' }));
      const link = window.document.createElement('a');
      link.href = url; link.download = 'model-config-v1.json'; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      onClose();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setPending(false); }
  }
  const allSelected = !!visible.length && visible.every(item => selected.has(item.id));
  const someSelected = visible.some(item => selected.has(item.id));
  return <Dialog title="导出模型配置" className="modelBundleDialog" onClose={onClose} canClose={!pending}>
    <form onSubmit={download}>
      <div className="modelBundleBody modelBundleColumns">
        <section aria-label="选择要导出的模型" className="modelBundleSelection">
          <input aria-label="搜索要导出的模型" placeholder="搜索模型、供应商或类型" value={search} onChange={event => setSearch(event.target.value)} />
          <div className="modelBundleSelectionBar"><Checkbox checked={allSelected} indeterminate={someSelected && !allSelected}
            disabled={!visible.length || pending} onChange={event => toggle(visible, event.target.checked)}>{query ? '全选筛选结果' : '全选模型'}</Checkbox><span>已选 {selected.size} 项</span></div>
          {!items && !error && <Skeleton active paragraph={{ rows: 4 }} />}
          {!items && error && <Button onClick={() => { setError(''); setRetry(value => value + 1); }}>重试加载模型</Button>}
          {items && !visible.length && <p className="modelBundleHint">{query ? '没有匹配的型号。' : '还没有可导出的模型。'}</p>}
          <div className="modelBundleTree">{[...groups].map(([id, models]) => {
            const count = models.filter(item => selected.has(item.id)).length;
            return <div className="modelBundleGroup" key={id}>
              <Checkbox checked={count === models.length} indeterminate={count > 0 && count < models.length} disabled={pending}
                onChange={event => toggle(models, event.target.checked)}><strong>{models[0].connection.display_name}</strong></Checkbox>
              <div>{models.map(item => <Checkbox key={item.id} disabled={pending} checked={selected.has(item.id)} onChange={event => toggle([item], event.target.checked)}>
                <span className="modelBundleRow"><span>{serviceLabels[item.serviceType].slice(0, 2)}</span><strong>{item.name}</strong>{item.modelKey !== item.name && <span title={item.modelKey}>{item.modelKey}</span>}</span>
              </Checkbox>)}</div>
            </div>;
          })}</div>
        </section>
        <fieldset className="modelBundleMode" disabled={pending || !items}>
          <legend>密钥选项</legend>
          <Radio.Group value={mode} onChange={event => { setMode(event.target.value as BundleMode); setError(''); }}>
            <Radio value="template">不含密钥</Radio><Radio value="encrypted">包含密钥（口令加密）</Radio>
          </Radio.Group>
          {mode === 'encrypted' && <>
            <p className="modelBundleHint">密钥原有权限不会随勾选的模型缩小。请另行发送口令。</p>
            <label>分享口令<input type="password" minLength={12} maxLength={1024} required autoComplete="new-password" value={password} onChange={event => { setPassword(event.target.value); setError(''); }} /></label>
            <label>确认口令<input type="password" minLength={12} maxLength={1024} required autoComplete="new-password" value={confirmation} onChange={event => { setConfirmation(event.target.value); setError(''); }} /></label>
          </>}
          {error && <p role="alert" className="form-error">{error}</p>}
        </fieldset>
      </div>
      <div className="dialog-actions modelDialogActions"><Button disabled={pending} onClick={onClose}>取消</Button>
        <BusyButton htmlType="submit" type="primary" disabled={!selected.size} loading={pending}>导出 JSON</BusyButton></div>
    </form>
  </Dialog>;
}
