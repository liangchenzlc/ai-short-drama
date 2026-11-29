import { Popover } from 'antd';
import { Check, ChevronRight, Search } from 'lucide-react';
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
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
  const panel = useRef<HTMLDivElement>(null);
  const primary = useRef<HTMLDivElement>(null);
  const submenu = useRef<HTMLDivElement>(null);
  const submenuId = useId();
  const focusOnOpen = useRef(false);
  const searchField = useRef<HTMLInputElement>(null);
  const groups = new Map<string, ProviderModelOption[]>();
  for (const item of items) {
    const group = groups.get(item.providerId);
    if (group) group.push(item);
    else groups.set(item.providerId, [item]);
  }
  const providerNames = [...groups.values()].map(group => group[0].providerName);
  const providerLabel = (item: ProviderModelOption) => providerNames.filter(name => name === item.providerName).length > 1
    ? `${item.providerName} · ${item.providerId.slice(-6)}` : item.providerName;
  const query = search.trim().toLowerCase();
  const hits = query ? items.filter(item => [item.providerName, item.label, item.detail, item.title]
    .some(text => text?.toLowerCase().includes(query))) : [];

  useEffect(() => {
    const buttons = menuButtons(primary.current);
    (buttons.at(focusLast ? -1 : 0) ?? primary.current)?.focus();
  }, [focusLast]);

  function setSubmenu(node: HTMLDivElement | null) {
    submenu.current = node;
    if (node && focusOnOpen.current) {
      focusOnOpen.current = false;
      (menuButtons(node)[0] ?? node).focus({ preventScroll: true });
    }
  }

  function openProvider(id: string, focus: boolean) {
    if (provider === id) {
      if (focus && submenu.current) (menuButtons(submenu.current)[0] ?? submenu.current).focus();
      return;
    }
    focusOnOpen.current = focus;
    setProvider(id);
  }

  function handleKeys(event: KeyboardEvent<HTMLDivElement>) {
    const current = event.target as HTMLButtonElement;
    const inSearch = event.target === searchField.current;
    const inSubmenu = submenu.current?.contains(current);
    if (event.key === 'Escape' || (inSubmenu && event.key === 'ArrowLeft')) {
      event.preventDefault(); event.stopPropagation();
      if (query) { setSearch(''); searchField.current?.focus(); }
      else if (provider) {
        if (inSubmenu) menuButtons(primary.current).find(button => button.dataset.provider === provider)?.focus();
        setProvider(undefined);
      } else onClose();
      return;
    }
    if (event.key === 'ArrowRight' && current.dataset.provider) {
      event.preventDefault(); event.stopPropagation(); openProvider(current.dataset.provider, true); return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) || (inSearch && ['Home', 'End'].includes(event.key))) return;
    event.preventDefault(); event.stopPropagation();
    const buttons = menuButtons(inSubmenu ? submenu.current : primary.current);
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

  return <div ref={panel} className="providerModelPanel" onKeyDown={handleKeys}>
    {!!items.length && <label className="providerModelSearch"><Search size={14} aria-hidden="true" />
      <input ref={searchField} aria-label="搜索模型" value={search} placeholder="搜索供应商或模型"
        onChange={event => { setSearch(event.target.value); setProvider(undefined); }} />
    </label>}
    <div ref={primary} className="providerModelMenu" role="menu" aria-label={label} tabIndex={-1}>
      {query ? <div className="providerModelLevel" key="results">
        {hits.length ? hits.map(modelRow) : <div className="providerModelEmpty">没有匹配的模型</div>}
      </div> : <div className="providerModelLevel" key="providers">
        {!!groups.size && <div className="providerModelHeading" aria-hidden="true">供应商</div>}
        {[...groups].map(([id, group]) => {
          const expanded = provider === id;
          const name = providerLabel(group[0]);
          return <Popover key={id} open={expanded} fresh trigger={[]} placement="rightTop" arrow={false} transitionName=""
            align={{ offset: [12, 0], overflow: { adjustX: true, adjustY: true, shiftY: true } }}
            getPopupContainer={() => panel.current!} classNames={{ root: 'providerModelPopover' }} destroyOnHidden
            content={expanded && <div ref={setSubmenu} id={submenuId} className="providerModelPanel providerModelMenu" role="menu" aria-label={name} tabIndex={-1}>
              <div className="providerModelLevel">{group.map(modelRow)}</div>
            </div>}>
            <button type="button" role="menuitem" tabIndex={-1} aria-haspopup="menu" aria-expanded={expanded}
              aria-controls={expanded ? submenuId : undefined} data-provider={id} className="providerModelButton"
              onMouseEnter={() => openProvider(id, false)} onClick={() => openProvider(id, true)}>
              <span className="providerModelIdentity"><strong>{name}</strong></span>
              <span className="providerModelCount">{group.length}</span><ChevronRight size={14} aria-hidden="true" />
            </button>
          </Popover>;
        })}
        {!groups.size && <div className="providerModelEmpty">{empty}</div>}
        {clear && value && <button type="button" role="menuitem" tabIndex={-1} className="providerModelButton providerModelClear" onClick={() => onChoose(undefined)}>清除选择</button>}
      </div>}
    </div>
  </div>;
}

function menuButtons(menu: HTMLDivElement | null) {
  return Array.from(menu?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []);
}
