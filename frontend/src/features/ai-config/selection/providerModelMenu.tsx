import { ArrowLeft, Check, ChevronRight, Search } from 'lucide-react';
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import './providerModelPicker.css';

export type ProviderModelOption = {
  value: string;
  providerId: string;
  providerName: string;
  label: string;
  detail?: string;
  title?: string;
  icon?: ReactNode;
  disabled?: boolean;
};

export function ProviderModelMenu({ items, value, label, empty, clear, onChoose, onClose, focusLast = false }: {
  items: ProviderModelOption[];
  value?: string;
  label: string;
  empty: ReactNode;
  clear?: boolean;
  onChoose: (value: string | undefined) => void;
  onClose: () => void;
  focusLast?: boolean;
}) {
  const [provider, setProvider] = useState<string>();
  const [search, setSearch] = useState('');
  const reference = useRef<HTMLDivElement>(null);
  const searchField = useRef<HTMLInputElement>(null);
  const backTo = useRef<string | undefined>(undefined);
  const groups = new Map<string, ProviderModelOption[]>();
  for (const item of items) {
    const group = groups.get(item.providerId);
    if (group) group.push(item);
    else groups.set(item.providerId, [item]);
  }
  const providerNames = [...groups.values()].map(group => group[0].providerName);
  const providerLabel = (item: ProviderModelOption) => providerNames.filter(name => name === item.providerName).length > 1
    ? `${item.providerName} · ${item.providerId.slice(-6)}` : item.providerName;
  const models = provider ? groups.get(provider) : undefined;
  const query = search.trim().toLowerCase();
  const hits = query ? items.filter(item => [item.providerName, item.label, item.detail, item.title]
    .some(text => text?.toLowerCase().includes(query))) : [];

  useEffect(() => {
    const buttons = reference.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
    if (!buttons?.length) { reference.current?.focus(); return; }
    const previous = backTo.current && [...buttons].find(button => button.dataset.provider === backTo.current);
    backTo.current = undefined;
    const first = models ? [...buttons].find(button => button.getAttribute('role') === 'menuitemradio') ?? buttons[0] : buttons[0];
    (previous || (!provider && focusLast ? buttons[buttons.length - 1] : first))?.focus();
  // Focus is moved when traversing levels, not when a parent updates its options.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider, focusLast]);

  function back() { backTo.current = provider; setProvider(undefined); }
  function handleKeys(event: KeyboardEvent<HTMLDivElement>) {
    const current = event.target as HTMLButtonElement;
    const inSearch = event.target === searchField.current;
    if (event.key === 'Escape' || (models && !query && !inSearch && event.key === 'ArrowLeft')) {
      event.preventDefault(); event.stopPropagation();
      if (query) { setSearch(''); searchField.current?.focus(); }
      else if (models) back(); else onClose();
      return;
    }
    if (event.key === 'ArrowRight' && current.dataset.provider && !models) {
      event.preventDefault(); setProvider(current.dataset.provider); return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) || (inSearch && ['Home', 'End'].includes(event.key))) return;
    event.preventDefault(); event.stopPropagation();
    const buttons = Array.from(reference.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []);
    if (!buttons.length) return;
    const index = buttons.indexOf(current);
    const next = event.key === 'Home' || (index < 0 && event.key === 'ArrowDown') ? 0
      : event.key === 'End' || index < 0 ? buttons.length - 1
      : (index + buttons.length + (event.key === 'ArrowDown' ? 1 : -1)) % buttons.length;
    buttons[next]?.focus();
  }

  const modelRow = (item: ProviderModelOption) => <button key={item.value} type="button" role="menuitemradio" tabIndex={-1}
    aria-checked={value === item.value} disabled={item.disabled} className="providerModelButton"
    title={item.title || item.detail || item.label} onClick={() => onChoose(item.value)}>
    {item.icon}<span className="providerModelIdentity"><strong>{item.label}</strong>
      {(query || item.detail) && <span>{query && providerLabel(item)}{query && item.detail && ' · '}{item.detail}</span>}</span>
    {value === item.value && <Check size={14} aria-hidden="true" />}
  </button>;

  return <div className="providerModelPanel" onKeyDown={handleKeys}>
    {!!items.length && <label className="providerModelSearch"><Search size={14} aria-hidden="true" />
      <input ref={searchField} aria-label="搜索模型" value={search} placeholder="搜索供应商或模型" onChange={event => setSearch(event.target.value)} />
    </label>}
    <div ref={reference} className="providerModelMenu" role="menu" aria-label={models && !query ? providerLabel(models[0]) : label} tabIndex={-1}>
      {query ? <div className="providerModelLevel" key="results">
        {hits.length ? hits.map(modelRow) : <div className="providerModelEmpty">没有匹配的模型</div>}
      </div> : models ? <div className="providerModelLevel" key={provider}>
        <button type="button" className="providerModelBack" role="menuitem" tabIndex={-1} aria-label="返回供应商" onClick={back}>
          <ArrowLeft size={15} aria-hidden="true" /><strong>{providerLabel(models[0])}</strong>
        </button>
        {models.map(modelRow)}
      </div> : <div className="providerModelLevel" key="providers">
        {!!groups.size && <div className="providerModelHeading" aria-hidden="true">供应商</div>}
        {[...groups].map(([id, group]) => <button type="button" key={id} role="menuitem" tabIndex={-1} aria-haspopup="menu" data-provider={id}
          className="providerModelButton" onClick={() => setProvider(id)}>
          <span className="providerModelIdentity"><strong>{providerLabel(group[0])}</strong></span>
          <span className="providerModelCount">{group.length}</span><ChevronRight size={14} aria-hidden="true" />
        </button>)}
        {!groups.size && <div className="providerModelEmpty">{empty}</div>}
        {clear && value && <button type="button" role="menuitem" tabIndex={-1} className="providerModelButton providerModelClear" onClick={() => onChoose(undefined)}>清除选择</button>}
      </div>}
    </div>
  </div>;
}
