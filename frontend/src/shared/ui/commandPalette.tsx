import { App } from 'antd';
import { Search } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { navigationCommands, searchCommands, type CommandGroup, type PaletteCommand } from './commandSearch';
import './commandPalette.css';

type Props = { commands?: () => PaletteCommand[]; loadAssets?: (signal: AbortSignal, append: (items: PaletteCommand[]) => void) => Promise<void>; navigate: (to: string) => unknown };
export function CommandPalette({commands, loadAssets, navigate}: Props) {
  const dialog = useRef<HTMLDialogElement>(null), input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false), [query, setQuery] = useState(''), [index, setIndex] = useState(0);
  const [expanded, setExpanded] = useState(new Set<CommandGroup>()), [assets, setAssets] = useState<PaletteCommand[]>([]);
  const { message } = App.useApp(); const listId = useId();
  useEffect(() => {
    function keydown(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'k' || e.isComposing || e.defaultPrevented) return;
      if (e.target instanceof Element && e.target.closest('[contenteditable=true], [role=dialog], dialog')) return;
      e.preventDefault(); if (e.repeat) return;
      setQuery(''); setIndex(0); setExpanded(new Set()); setAssets([]); setOpen(true);
      dialog.current?.showModal(); input.current?.focus();
    }
    window.addEventListener('keydown', keydown); return () => window.removeEventListener('keydown', keydown);
  }, []);
  useEffect(() => {
    if (!open || !loadAssets) return;
    const controller = new AbortController();
    void loadAssets(controller.signal, items => { if (!controller.signal.aborted) setAssets(prev => [...prev, ...items]); }).catch(() => { if (!controller.signal.aborted) message.warning('未能加载资产'); });
    return () => controller.abort();
  }, [open, loadAssets, message]);
  const items = useMemo(() => open ? [...(commands?.() || []), ...assets, ...navigationCommands(navigate)] : [], [open, commands, assets, navigate]);
  const results = useMemo(() => searchCommands(items, query, expanded), [items, query, expanded]);
  const rows = results.flatMap(({visible}) => visible);
  const activeIndex = Math.min(index, rows.length - 1), active = rows[activeIndex];
  useEffect(() => { if (open) document.getElementById(listId + activeIndex)?.scrollIntoView({block:'nearest'}); }, [activeIndex, listId, open]);
  function execute(item: PaletteCommand) {
    if (item.disabled) return;
    dialog.current?.close();
    void Promise.resolve().then(item.run).catch((error: unknown) => message.error({content:error instanceof Error ? error.message : '命令执行失败', className:'workspaceActionNotice'}));
  }
  function expand(group: CommandGroup) { setExpanded(current => new Set(current).add(group)); }
  let offset = 0;
  return <dialog ref={dialog} className="commandPalette" aria-label="命令面板" onClose={() => setOpen(false)} onClick={e => { if (e.target === dialog.current) dialog.current?.close(); }} onKeyDown={e => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); dialog.current?.close(); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (rows.length) setIndex((activeIndex + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length); }
    if (e.key === 'Enter' && active && e.target === input.current) { e.preventDefault(); execute(active); }
    if (e.key === 'Tab' && active && results.find(r => r.group === active.group)?.more) { e.preventDefault(); expand(active.group); }
  }}>
    <div className="commandSurface">
      <label className="commandInput"><Search size={24} strokeWidth={1.5} /><input ref={input} role="combobox" aria-label="搜索命令" aria-controls={listId} aria-expanded={open} aria-activedescendant={active ? listId + activeIndex : undefined} placeholder="搜索命令…" value={query} onChange={e => {setQuery(e.target.value); setIndex(0); setExpanded(new Set());}} /></label>
      <div className="commandResults" role="listbox" id={listId} aria-label="搜索结果">{results.map(({group,visible,more}) => <div role="group" aria-label={group} key={group}><h3>{group}</h3>{visible.map(item => {
        const i = offset++; return <button type="button" role="option" aria-disabled={item.disabled || undefined} aria-selected={activeIndex === i} tabIndex={-1} id={listId+i} key={item.id} onPointerMove={() => setIndex(i)} onClick={() => execute(item)}><span>{item.label}</span><kbd>{item.shortcut}</kbd></button>;
      })}{more > 0 && <button className="commandMore" onClick={() => {expand(group);input.current?.focus();}}>还有 {more} 项</button>}</div>)}{rows.length === 0 && <p>没有匹配的命令</p>}</div>
    </div>
  </dialog>;
}
