import { BusyButton } from '@host/shared/ui/busyButton';
import { modelBundles } from '@host/api/ai-config/bundles';
import { ApiError, errorMessage } from '@host/api/http';
import { notifyAiConfigsChanged } from '@host/features/ai-config/catalog/config-events';
import { serviceLabels } from '@host/features/ai-config/editor/config-model';
import { Dialog } from '@host/shared/ui/Dialog';
import { useStudioMessage } from '@host/shared/ui/StudioFeedback';
import type { BundleChoice, BundlePreview, BundleProviderPreview } from '@host/types/ai-config/bundles';
import { Button, Checkbox } from 'antd';
import { FileJson } from 'lucide-react';
import { useRef, useState, type FormEvent } from 'react';
import './modelBundles.css';

export function ImportModelBundle({ onClose, onImported }: { onClose: () => void; onImported: () => void }) {
  const [file, setFile] = useState<File>();
  const [password, setPassword] = useState('');
  const [needPassword, setNeedPassword] = useState(false);
  const [preview, setPreview] = useState<BundlePreview>();
  const [choices, setChoices] = useState<BundleChoice[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [stale, setStale] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const request = useRef({ json: '', key: '' });
  const message = useStudioMessage();

  function chooseFile(next?: File) {
    if (!next) return;
    setFile(next);
    setPreview(undefined);
    setPassword('');
    setNeedPassword(false);
    setError('');
    setStale(false);
    request.current = { json: '', key: '' };
  }

  async function inspectBundle() {
    if (!file) return;
    setBusy(true);
    setError('');
    try {
      const result = await modelBundles.preview(file, password);
      setPreview(result);
      setChoices(result.providers.map(provider => ({
        index: provider.index, action: provider.candidates.length === 1 ? 'link' : 'new',
        connectionId: provider.candidates.length === 1 ? provider.candidates[0].id : undefined,
        name: provider.candidates.length > 1 ? '' : provider.name, excluded: [], variants: {},
      })));
      setStale(false);
    } catch (cause) {
      if (cause instanceof ApiError && ['model_bundle_passphrase_required', 'model_bundle_decryption_failed'].includes(cause.code)) setNeedPassword(true);
      setError(errorMessage(cause));
    } finally { setBusy(false); }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    if (!preview || stale) { await inspectBundle(); return; }
    setBusy(true);
    setError('');
    const selection = { preview: preview.preview, choices };
    const json = JSON.stringify(selection);
    if (request.current.json !== json) request.current = { json, key: crypto.randomUUID() };
    try {
      const result = await modelBundles.import(file, password, selection, request.current.key);
      notifyAiConfigsChanged();
      message.success(`已导入 ${result.model_ids.length} 个模型${result.pending ? `，${result.pending} 个待补凭据` : ''}${result.skipped ? `，跳过 ${result.skipped} 个` : ''}`);
      onImported();
    } catch (cause) {
      setStale(cause instanceof ApiError && cause.status === 409 && errorMessage(cause).includes('重新预览'));
      setError(errorMessage(cause));
    } finally { setBusy(false); }
  }
  const modelCount = preview?.providers.reduce((count, provider) => count + provider.models.length, 0);
  return <Dialog title="导入模型配置" className={`modelBundleDialog ${preview ? 'modelBundleReview' : 'modelBundleImport'}`} onClose={onClose} canClose={!busy}>
    <form onSubmit={submit}>
      <input ref={input} type="file" hidden aria-label="配置文件" accept=".json,application/json" disabled={busy} onChange={event => {
        chooseFile(event.currentTarget.files?.[0]);
        event.currentTarget.value = '';
      }} />
      <div className="modelBundleBody">
        {!preview && <div className="modelBundleUpload" onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault();
          if (!busy) chooseFile(event.dataTransfer.files[0]);
        }}>
          <button type="button" className="modelBundleFileTarget" data-dialog-autofocus disabled={busy} onClick={() => input.current?.click()}>
            <span className="modelBundleFileIcon"><FileJson size={24} aria-hidden="true" /></span>
            <strong title={file?.name}>{file?.name ?? '选择 JSON 文件'}</strong>
            <span className="modelBundleHint">{file ? '点击更换文件' : '或将文件拖到这里'}</span>
          </button>
          {needPassword && <label>分享口令<input type="password" maxLength={1024} required autoComplete="off" value={password} disabled={busy} onChange={event => setPassword(event.target.value)} /></label>}
        </div>}
        {preview && <>
          <div className="modelBundleFileSummary">
            <span className="modelBundleFileIcon"><FileJson size={16} aria-hidden="true" /></span>
            <div><strong title={file?.name}>{file?.name}</strong><span className="modelBundleHint">{preview.providers.length} 个供应商 · {modelCount} 个模型</span></div>
            <Button size="small" disabled={busy} onClick={() => input.current?.click()}>更换文件</Button>
          </div>
          <p className="modelBundleHint">请核对请求地址；导入不会调用供应商或覆盖已有密钥。</p>
          <div className="modelBundleProviders">{preview.providers.map(provider => {
            const choice = choices[provider.index];
            return <BundleProvider key={provider.index} provider={provider} choice={choice} disabled={busy || stale}
              onChange={changes => setChoices(value => value.map(item => item.index === provider.index ? { ...item, ...changes } : item))} />;
          })}</div>
        </>}
        {error && <p role="alert" className="form-error">{error}</p>}
      </div>
      <div className="dialog-actions modelDialogActions">
        {!preview && <a className="modelBundleSchema" href="/api/v1/ai-model-configs/bundles/schema" download="model-bundle-v1.schema.json">下载 JSON 结构定义</a>}
        <Button disabled={busy} onClick={onClose}>取消</Button>
        <BusyButton htmlType="submit" type="primary" loading={busy} disabled={!file}>{stale ? '重新预览' : preview ? '确认导入' : '预览配置'}</BusyButton>
      </div>
    </form>
  </Dialog>;
}

function BundleProvider({ provider, choice, onChange, disabled }: {
  provider: BundleProviderPreview; choice: BundleChoice; disabled: boolean; onChange: (changes: Partial<BundleChoice>) => void;
}) {
  const linked = provider.candidates.find(item => item.id === choice.connectionId);
  const canEnterCredentials = choice.action === 'new' || (!!linked && !linked.has_api_key && !linked.has_secret_key && !linked.headers.some(header => header.has_value));
  const hasKey = !!choice.apiKey || !!linked?.has_api_key || (choice.action === 'new' && provider.hasBundledKey);
  return <fieldset className="modelBundleProvider" aria-label={provider.name} disabled={disabled}>
    <div className="modelBundleProviderHead">
      <div><h3>{provider.name}</h3><code>{provider.baseUrl}</code></div>
      <select aria-label={`${provider.name} 导入方式`} value={choice.connectionId ? `link:${choice.connectionId}` : choice.action} onChange={event => {
        const value = event.target.value;
        onChange({ action: value.startsWith('link:') ? 'link' : value === 'skip' ? 'skip' : 'new', connectionId: value.startsWith('link:') ? value.slice(5) : undefined,
          apiKey: undefined, secretKey: undefined, headers: undefined, variants: {} });
      }}>
        {provider.candidates.map(item => <option key={item.id} value={`link:${item.id}`}>使用 {item.display_name}（{item.has_api_key ? '保留本地密钥' : `待补凭据 · ${item.id.slice(-5)}`}）</option>)}
        <option value="new">新建独立连接</option><option value="skip">跳过此供应商</option>
      </select>
    </div>
    {choice.action === 'new' && (provider.candidates.length > 0 || provider.preset === 'custom') && <label>供应商名称<input required maxLength={120} value={choice.name ?? ''} onChange={event => onChange({ name: event.target.value })} /></label>}
    {canEnterCredentials && <details className="modelBundleKeys"><summary>{choice.action === 'new' && provider.hasBundledKey ? '已包含密钥 · 使用自己的凭据' : '补填密钥（可选）'}</summary>
      <label>API Key<input type="password" autoComplete="new-password" value={choice.apiKey ?? ''} onChange={event => onChange({ apiKey: event.target.value || undefined })} /></label>
      {provider.needsSecretKey && <label>Secret Key<input type="password" autoComplete="new-password" value={choice.secretKey ?? ''} onChange={event => onChange({ secretKey: event.target.value || undefined })} /></label>}
      {provider.headerNames.map(name => <label key={name}>{name}<input type="password" autoComplete="new-password" value={choice.headers?.find(item => item.name === name)?.value ?? ''} onChange={event => {
        const values = [...(choice.headers ?? []).filter(item => item.name !== name), { name, value: event.target.value }].filter(item => item.value);
        onChange({ headers: values.length ? values : undefined });
      }} /></label>)}
    </details>}
    {choice.action !== 'skip' && <div className="modelBundlePreviewRows">{provider.models.map(model => {
      const match = linked ? model.matches[linked.id] : undefined;
      return <div key={model.index}>
        <Checkbox checked={match !== 'skip' && !choice.excluded.includes(model.index)} disabled={match === 'skip'} onChange={event => onChange({
          excluded: event.target.checked ? choice.excluded.filter(index => index !== model.index) : [...choice.excluded, model.index],
        })}><span className="modelBundleRow"><span>{serviceLabels[model.type].slice(0, 2)}</span><strong>{model.displayName}</strong>{model.requestModel !== model.displayName && <span>{model.requestModel}</span>}</span></Checkbox>
        <span className="modelBundleHint">{match === 'skip' ? '已存在 · 跳过' : match === 'conflict' ? '冲突 · 默认跳过' : hasKey ? '新增' : '待补凭据'}</span>
        {model.baseUrl !== provider.baseUrl && <code className="modelBundleEffective">{model.baseUrl}</code>}
        {match === 'conflict' && !choice.excluded.includes(model.index) && <input maxLength={120} aria-label={`${model.displayName} 的独立显示名`} placeholder="输入新名称可另存变体" value={choice.variants[model.index] ?? ''} onChange={event => {
          const variants = { ...choice.variants };
          if (event.target.value.trim()) variants[model.index] = event.target.value; else delete variants[model.index];
          onChange({ variants });
        }} />}
      </div>;
    })}</div>}
  </fieldset>;
}
