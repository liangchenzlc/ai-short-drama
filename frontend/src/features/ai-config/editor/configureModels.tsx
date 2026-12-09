import { BusyButton } from '@host/shared/ui/busyButton';
import { assistantModelsApi } from '@host/api/ai-config/assistant/models';
import { ApiError, errorMessage } from '@host/api/http';
import { aiModelConfigs } from '@host/features/ai-config/editor/config-api';
import { CredentialField } from '@host/features/ai-config/editor/CredentialField';
import { serviceLabels, modelKinds } from '@host/features/ai-config/editor/config-model';
import { Dialog } from '@host/shared/ui/Dialog';
import type { ConfigureModelsDto, ModelConfigurationOptionsDto, ProviderConnectionDto } from '@host/types/ai-config/api';
import type { AiConfig, ServiceType } from '@host/types/ai-config/editor/config-model';
import type { AgentModel } from '@host/types/assistant/engine';
import { Button, Checkbox, Skeleton, Tooltip } from 'antd';
import { Info, ListChecks, Plus, X } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import './config-form.css';

type DraftModel = ConfigureModelsDto['models'][number] & { key: string };
type Options = Record<ServiceType, ModelConfigurationOptionsDto>;
type SecretDraft = { value: string; clear: boolean };
const defaults = { text: 'chat-completion', image: 'openai-image', video: 'newapi', audio: 'openai-audio' };
const emptySecret = { value: '', clear: false };
const contextWindowPresets = [
  { label: '128K', value: 131_072 },
  { label: '200K', value: 200_000 },
  { label: '1M', value: 1_000_000 },
] as const;
const contextWindowEvidenceLabels = {
  declared: '手动设置',
  probed: '接口探测',
  catalog: '内置目录',
  platform_default: '平台默认',
} as const;

export function ConfigureModels({ kind, saved, existing, onClose, onSaved }: {
  kind: ServiceType;
  saved?: ProviderConnectionDto;
  existing?: AiConfig;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [provider, setProvider] = useState('custom');
  const [options, setOptions] = useState<Options>();
  const [optionRetry, setOptionRetry] = useState(0);
  const [name, setName] = useState(saved?.display_name ?? '');
  const [address, setAddress] = useState(saved?.base_url ?? '');
  const [apiKey, setApiKey] = useState<SecretDraft>(emptySecret);
  const [secretKey, setSecretKey] = useState<SecretDraft>(emptySecret);
  const [headers, setHeaders] = useState<Record<string, SecretDraft>>({});
  const [rows, setRows] = useState<DraftModel[]>(() => existing ? [{
    id: existing.id, key: existing.id, row_version: existing.rowVersion, service_type: existing.serviceType,
    name: existing.name, model_key: existing.modelKey,
    interface_type: existing.runtimeProfile?.protocol ?? existing.interfaceType,
  }] : []);
  const [sourceKind, setSourceKind] = useState(kind);
  const [catalog, setCatalog] = useState<{ kind: ServiceType; protocol: string; ids: string[]; source: string; truncated: boolean }>();
  const [checked, setChecked] = useState<Set<string>>(() => new Set());
  const [search, setSearch] = useState('');
  const [pending, setPending] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [error, setError] = useState('');
  const [discoveryError, setDiscoveryError] = useState('');
  const [loadError, setLoadError] = useState('');
  const [agentModel, setAgentModel] = useState<AgentModel | null>(null);
  const [contextWindowDraft, setContextWindowDraft] = useState('');
  const [contextWindowDirty, setContextWindowDirty] = useState(false);
  const request = useRef({ body: '', key: '' });
  const discovery = useRef<AbortController | null>(null);
  const preset = saved?.preset_key ?? provider;
  const presets = [...new Map(modelKinds.flatMap(type => options?.[type].providers ?? []).map(item => [item.id, item])).values()];
  const custom = preset === 'custom' || !presets.some(item => item.id === preset);
  const protocol = (type: ServiceType) => options?.[type].providers.find(item => item.id === preset)?.interface_type ?? defaults[type];
  const savedVersion = saved?.row_version;
  const extraSecret = saved?.needs_secret_key || rows.some(row => options?.[row.service_type].interfaces.some(item => item.id === row.interface_type && item.requires_secret_key));
  const locked = pending || discovering || !options;
  const addressChanged = !!saved && address.trim() !== saved.base_url;
  const connectionChanged = saved && (addressChanged || name.trim() !== saved.display_name || apiKey.value || apiKey.clear || secretKey.value || secretKey.clear || Object.keys(headers).length > 0);

  useEffect(() => {
    const abort = new AbortController();
    setLoadError('');
    Promise.all(modelKinds.map(async layer => [layer, await aiModelConfigs.options(layer, abort.signal)] as const)).then(settings => {
      if (abort.signal.aborted) return;
      setOptions(Object.fromEntries(settings) as Options);
    }).catch(cause => { if (!abort.signal.aborted) setLoadError(errorMessage(cause)); });
    return () => abort.abort();
  }, [optionRetry]);
  useEffect(() => () => discovery.current?.abort(), []);
  useEffect(() => {
    if (!existing || existing.serviceType !== 'text' || !existing.enabled) return;
    const abort = new AbortController();
    void assistantModelsApi.models(abort.signal).then(page => {
      if (abort.signal.aborted) return;
      const matched = page.items.find(item => item.id === existing.id) ?? null;
      setAgentModel(matched);
      const caps = matched?.input_capabilities;
      setContextWindowDraft(caps?.context_window_evidence === 'declared' && caps.context_window_tokens ? String(caps.context_window_tokens) : '');
    }).catch(() => {});
    return () => abort.abort();
  }, [existing]);

  function switchProvider(value: string) {
    setProvider(value);
    setName('');
    setAddress(presets.find(item => item.id === value)?.connection_base_url ?? '');
    setApiKey(emptySecret);
    setSecretKey(emptySecret);
    setHeaders({});
    setRows(rows.map(row => ({ ...row, interface_type: options?.[row.service_type].providers.find(item => item.id === value)?.interface_type ?? defaults[row.service_type] })));
    setCatalog(undefined);
    setDiscoveryError('');
  }

  function append(ids: string[], type = sourceKind, interfaceType = protocol(type)) {
    setRows(value => [...value, ...ids.filter(id => !id || !value.some(row => row.model_key === id && row.service_type === type && row.interface_type === interfaceType))
      .map(id => ({ key: crypto.randomUUID(), service_type: type, name: id.slice(0, 120), model_key: id, interface_type: interfaceType }))]);
    setCatalog(undefined);
  }

  async function fetchModels() {
    setDiscovering(true);
    setDiscoveryError('');
    setCatalog(undefined);
    const controller = new AbortController();
    discovery.current = controller;
    const item = options?.[sourceKind].providers.find(option => option.id === preset);
    const base = item && address.trim() === item.connection_base_url ? item.base_url : address.trim();
    try {
      const result = await aiModelConfigs.discoverModels({
        base_url: base, service_type: sourceKind, interface_type: protocol(sourceKind),
        ...(apiKey.value || apiKey.clear ? { apikey: apiKey.value || null } : saved ? { connection_id: saved.id } : {}),
      }, controller.signal);
      if (controller.signal.aborted) return;
      setCatalog({ kind: sourceKind, protocol: protocol(sourceKind), ids: result.items.map(model => model.id), source: result.source ?? 'provider', truncated: result.truncated });
      setChecked(new Set());
      setSearch('');
    } catch (cause) {
      if (!controller.signal.aborted) setDiscoveryError(errorMessage(cause));
    } finally { if (!controller.signal.aborted) setDiscovering(false); }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (locked) return;
    setPending(true);
    setError('');
    const connection = saved ? {
      id: saved.id, row_version: savedVersion,
      ...(address.trim() !== saved.base_url ? { base_url: address.trim() } : {}),
      ...(custom && name.trim() !== saved.display_name ? { display_name: name.trim() } : {}),
    } : {
      preset_key: preset, base_url: address.trim(), ...(custom ? { display_name: name.trim() } : {}),
    };
    const body: ConfigureModelsDto = {
      connection: {
        ...connection,
        ...(apiKey.value || apiKey.clear ? { apikey: apiKey.value || null } : {}),
        ...(secretKey.value || secretKey.clear ? { secret_key: secretKey.value || null } : {}),
        ...(Object.keys(headers).length ? { headers: saved?.headers.flatMap(header => {
          const draft = headers[header.name];
          return draft?.clear ? [] : [{ name: header.name, value: draft?.value ?? '' }];
        }) } : {}),
      },
      models: rows.map(({ key: _key, ...row }) => ({ ...row, name: row.name.trim() || row.model_key.trim(), model_key: row.model_key.trim() })),
    };
    const signature = JSON.stringify(body);
    if (signature !== request.current.body) request.current = { body: signature, key: crypto.randomUUID() };
    let parsedWindow: number | null = null;
    if (existing && existing.serviceType === 'text' && existing.enabled && contextWindowDirty) {
      const trimmed = contextWindowDraft.trim();
      parsedWindow = trimmed ? Number(trimmed) : null;
      if (parsedWindow !== null && (!Number.isInteger(parsedWindow) || parsedWindow < 16_384 || parsedWindow > 2_097_152)) {
        setError('上下文窗口需为 16384 到 2097152 之间的整数，或留空自动识别');
        setPending(false);
        return;
      }
    }
    try {
      const configured = await aiModelConfigs.configure(body, request.current.key);
      if (existing && existing.serviceType === 'text' && existing.enabled && contextWindowDirty) {
        const savedModel = configured.models.find(item => item.id === existing.id);
        const caps = agentModel?.input_capabilities;
        await assistantModelsApi.updateModelInputs(existing.id, {
          row_version: savedModel?.row_version ?? agentModel?.row_version ?? existing.rowVersion,
          image: caps?.image ?? true,
          audio: caps?.audio ?? false,
          context_window_tokens: parsedWindow,
        });
      }
      onSaved();
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 409 ? `${errorMessage(cause)}。若配置已变更，请关闭后重新打开。` : errorMessage(cause));
    } finally { setPending(false); }
  }

  const visible = catalog?.ids.filter(id => id.toLowerCase().includes(search.trim().toLowerCase())) ?? [];
  const saveLabel = rows.length > 1 ? `保存 ${rows.length} 个模型` : '保存';
  return <Dialog title={existing ? '编辑模型' : saved ? '添加模型' : '配置模型'} className="modelConfigDialog" onClose={onClose} canClose={!pending}>
    <form className="modelConfigForm" onSubmit={submit}>
      <div className="modelConfigBody">
        {!options && !loadError && <Skeleton active paragraph={{ rows: 4 }} />}
        {loadError && <div role="alert" className="modelFormFeedback">{loadError} <Button onClick={() => setOptionRetry(value => value + 1)}>重试</Button></div>}
        {options && <fieldset disabled={locked}>
          <div className={custom && !saved ? 'modelFieldPair' : undefined}>
            {!saved && <label>供应商<select value={provider} onChange={event => switchProvider(event.target.value)}>
              <optgroup label="常用预设">{presets.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}</optgroup>
              <option value="custom">自定义供应商</option>
            </select></label>}
            {saved && !custom && <div className="modelSavedProvider"><span>供应商</span><strong>{saved.display_name}</strong></div>}
            {custom && <label>供应商名称<input required maxLength={120} value={name} placeholder="例如：团队中转" onChange={event => setName(event.target.value)} /></label>}
          </div>
          <label>请求地址<input required maxLength={2048} value={address} placeholder="https://…/v1" onChange={event => { setAddress(event.target.value); setCatalog(undefined); }} /></label>
          <div className={extraSecret ? 'modelFieldPair' : undefined}>
            <CredentialField label="API Key" value={apiKey.value} stored={saved?.has_api_key ?? false} cleared={apiKey.clear} disabled={locked}
              onChange={(value, clear) => { setApiKey({ value, clear }); setCatalog(undefined); }} />
            {extraSecret && <CredentialField label="Secret Key" value={secretKey.value} stored={saved?.has_secret_key ?? false} cleared={secretKey.clear} disabled={locked} onChange={(value, clear) => setSecretKey({ value, clear })} />}
          </div>
          {!!saved?.headers.length && <div className="modelFieldPair">
            {saved.headers.map(header => <CredentialField key={header.name} label={header.name} value={headers[header.name]?.value ?? ''}
              stored={header.has_value} cleared={headers[header.name]?.clear ?? false} disabled={locked}
              onChange={(value, clear) => setHeaders(current => ({ ...current, [header.name]: { value, clear } }))} />)}
          </div>}
          {connectionChanged && <p className="modelFormNotice">{addressChanged && '更改地址时请重新填写或清除原有鉴权。'}保存会更新此连接下的全部模型。</p>}
          <section className="modelDraftSection" aria-label="模型列表">
            <div className="modelDraftHeading"><h3>模型列表{rows.length > 0 && <span>{rows.length}</span>}</h3><div>
              <select aria-label="待获取模型类型" value={sourceKind} onChange={event => { setSourceKind(event.target.value as ServiceType); setCatalog(undefined); }}>
                {modelKinds.map(type => <option key={type} value={type}>{serviceLabels[type]}</option>)}
              </select>
              <BusyButton htmlType="button" icon={<ListChecks size={16} />} disabled={!address.trim()} loading={discovering} onClick={() => void fetchModels()}>获取模型</BusyButton>
              <Button htmlType="button" icon={<Plus size={16} />} onClick={() => append([''])}>手动添加</Button>
            </div></div>
            {discoveryError && <p role="alert" className="form-error">{discoveryError}。也可以手动添加。</p>}
            {catalog && <div className="modelCandidates">
              <div className="modelCandidateBar"><input aria-label="搜索候选模型" value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索请求模型" />
                <Button htmlType="button" type="primary" disabled={!checked.size} onClick={() => append([...checked], catalog.kind, catalog.protocol)}>加入所选{checked.size ? ` (${checked.size})` : ''}</Button>
              </div>
              <p className="modelFormNotice">{catalog.source === 'builtin' ? '内置目录' : '供应商目录'} · {catalog.ids.length} 个候选{catalog.truncated ? '（仅返回部分）' : ''}</p>
              {visible.length ? <div className="modelCandidateList" aria-label="候选模型">{visible.map(id => <Checkbox key={id} checked={checked.has(id)} onChange={event => setChecked(value => {
                const next = new Set(value); if (event.target.checked) next.add(id); else next.delete(id); return next;
              })}>{id}</Checkbox>)}</div> : <p className="modelFormNotice">没有匹配的候选，可手动添加。</p>}
            </div>}
            {rows.length > 0 && <div className="modelDraftRows">
              <div className="modelDraftLabels" aria-hidden="true"><span>类型</span><span>菜单显示名</span><span>实际请求模型</span><span>接口协议</span></div>
              {rows.map((row, index) => {
                const available = options[row.service_type].interfaces;
                const patch = (changes: Partial<DraftModel>) => setRows(value => value.map(item => item.key === row.key ? { ...item, ...changes } : item));
                return <div className="modelDraftRow" key={row.key}>
                  <select aria-label={`类型 ${index + 1}`} value={row.service_type} disabled={!!row.id} onChange={event => {
                    const type = event.target.value as ServiceType;
                    patch({ service_type: type, interface_type: protocol(type) });
                  }}>{modelKinds.map(type => <option key={type} value={type}>{serviceLabels[type]}</option>)}</select>
                  <input aria-label={`菜单显示名 ${index + 1}`} placeholder="同实际请求模型" maxLength={120} value={row.name} onChange={event => patch({ name: event.target.value })} />
                  <input aria-label={`实际请求模型 ${index + 1}`} required maxLength={255} value={row.model_key} onChange={event => patch({ model_key: event.target.value })} />
                  <select aria-label={`接口协议 ${index + 1}`} value={row.interface_type} onChange={event => patch({ interface_type: event.target.value })}>
                    {!available.some(item => item.id === row.interface_type) && <option value={row.interface_type}>{row.interface_type}</option>}
                    {available.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}
                  </select>
                  <Button htmlType="button" type="text" aria-label={`移除第 ${index + 1} 项`} icon={<X size={16} />} disabled={!!row.id} onClick={() => setRows(value => value.filter(item => item.key !== row.key))} />
                </div>;
              })}
            </div>}
            {existing && existing.serviceType === 'text' && existing.enabled && <div className="modelContextWindowRow">
              <label className="modelContextWindowLabel" htmlFor="modelContextWindowInput">
                <span>上下文窗口</span>
                <Tooltip title={agentModel?.input_capabilities?.context_window_tokens
                  ? `当前生效：${agentModel.input_capabilities.context_window_tokens.toLocaleString()} tokens（${contextWindowEvidenceLabels[agentModel.input_capabilities.context_window_evidence ?? 'platform_default']}）`
                  : '留空按接口探测、内置目录或默认 200K 自动识别'}>
                  <Info size={14} className="modelContextWindowInfo" aria-label="上下文窗口生效说明" />
                </Tooltip>
              </label>
              <div className="modelContextWindowControls">
                <input id="modelContextWindowInput" type="number" min={16_384} max={2_097_152} step={1024}
                  placeholder={agentModel?.input_capabilities?.context_window_tokens ? `自动 (${agentModel.input_capabilities.context_window_tokens.toLocaleString()})` : '自动识别'}
                  value={contextWindowDraft}
                  onChange={event => { setContextWindowDraft(event.target.value); setContextWindowDirty(true); }} />
                <div className="modelContextWindowPresets" role="group" aria-label="快捷上下文窗口">
                  {contextWindowPresets.map(option => <button type="button" key={option.label}
                    className={`modelContextWindowPill${contextWindowDraft === String(option.value) ? ' isSelected' : ''}`}
                    onClick={() => { setContextWindowDraft(String(option.value)); setContextWindowDirty(true); }}>
                    {option.label}
                  </button>)}
                  <button type="button"
                    className={`modelContextWindowPill${contextWindowDraft === '' ? ' isSelected' : ''}`}
                    onClick={() => { setContextWindowDraft(''); setContextWindowDirty(true); }}>
                    自动
                  </button>
                </div>
              </div>
            </div>}
          </section>
        </fieldset>}
        {error && <p className="form-error" role="alert">{error}</p>}
      </div>
      <div className="dialog-actions modelDialogActions"><Button htmlType="button" disabled={pending} onClick={onClose}>取消</Button>
        <BusyButton htmlType="submit" type="primary" aria-label={saveLabel} loading={pending} disabled={locked || (!rows.length && !connectionChanged)}>
          {saveLabel}
        </BusyButton></div>
    </form>
  </Dialog>;
}
