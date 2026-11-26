import { Button, Dropdown, Input, Spin } from 'antd';
import { Check, ChevronLeft, ChevronRight, Ellipsis, Image as ImageIcon, Search, SlidersHorizontal, Trash2 } from 'lucide-react';
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import type { ResourceView } from '@host/types/creation/shared/resource-view/ResourceViewToggle';
import { ResourceViewToggle } from './ResourceViewToggle';
import './workbenchCollection.css';

export type WorkbenchItem = {
  id: string;
  title: string;
  label?: string;
  image?: string | null;
  video?: string | null;
  status: string;
  description?: string | null;
  number?: string;
  duration?: string;
  candidate?: string;
};

type WorkbenchCollectionProps = {
  title: string;
  view: ResourceView;
  onView: (view: ResourceView) => void;
  items: WorkbenchItem[];
  selected: WorkbenchItem | null;
  loading: boolean;
  loadFailure?: ReactNode;
  disabled?: boolean;
  query: string;
  onQuery: (query: string) => void;
  filter: string;
  filters: { key: string; label: string }[];
  onFilter: (key: string) => void;
  actions: ReactNode;
  detail: ReactNode;
  onOpen: (id: string) => void;
  pick?: { eligible: readonly string[]; ids: readonly string[]; toggle: (id: string) => void };
  onRemove?: (id: string) => void;
  onReorder?: (id: string, target: string) => void;
  onVisibleChange?: (ids: string[]) => void;
  onCandidateState?: (id: string, url: string, loaded: boolean) => void;
};

export function WorkbenchCollection({ title, view, onView, items, selected, loading, loadFailure, disabled,
  query, onQuery, filter, filters, onFilter, actions, detail, onOpen, onRemove, onReorder,
  onVisibleChange, onCandidateState, pick }: WorkbenchCollectionProps) {
  const gallery = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const frame = useRef<HTMLElement>(null);
  const scroll = useRef(0);
  const returnFocus = useRef<string | null>(null);
  const wasDetail = useRef(false);
  const selectedId = selected?.id;
  const candidateIds = items.map(item => item.id).join(',');
  const [dropId, setDropId] = useState<string | null>(null);

  useLayoutEffect(() => {
    if (selectedId) {
      if (!wasDetail.current) frame.current?.querySelector<HTMLElement>('[data-workbench-back]')?.focus({ preventScroll: true });
      strip.current?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      wasDetail.current = true;
    } else if (gallery.current) {
      gallery.current.scrollTop = scroll.current;
      if (wasDetail.current) {
        const trigger = [...gallery.current.querySelectorAll<HTMLButtonElement>('[data-open-item]')]
          .find(button => button.dataset.openItem === returnFocus.current);
        (trigger ?? frame.current?.querySelector<HTMLElement>('.workbenchSearch input'))?.focus({ preventScroll: true });
      }
      wasDetail.current = false;
    }
  }, [selectedId, view]);

  useEffect(() => {
    if (!onVisibleChange) return;
    const root = selectedId ? strip.current : gallery.current;
    if (!root) return;
    const visible = new Set<string>();
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const id = (entry.target as HTMLElement).dataset.openItem!;
        if (entry.isIntersecting) visible.add(id);
        else visible.delete(id);
      }
      onVisibleChange([...visible]);
    }, { root });
    root.querySelectorAll('[data-open-item]').forEach(node => observer.observe(node));
    return () => observer.disconnect();
  }, [selectedId, candidateIds, view, onVisibleChange]);

  if (selected) {
    const dockItems = items.some(item => item.id === selected.id) ? items : [...items, selected];
    function moveStrip(direction: number) {
      const node = strip.current;
      node?.scrollBy({ left: direction * node.clientWidth * .75,
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
    }
    return <section className="creationCollection" ref={frame}>
      {loadFailure}
      <div className="workbenchDetail">{detail}</div>
      <nav className="workbenchDock" aria-label={`${title}胶片带`}>
        <Button type="text" aria-label="向左滚动" icon={<ChevronLeft size={17} />} onClick={() => moveStrip(-1)} />
        <div ref={strip} className="workbenchStrip">
          {dockItems.map(item => <button key={item.id} type="button" className="workbenchFrame" data-open-item={item.id}
            aria-current={item.id === selected.id ? 'true' : undefined} aria-label={item.label ?? item.title}
            disabled={disabled} onClick={() => onOpen(item.id)}>
            <CollectionCover item={item} onCandidateState={onCandidateState} />
            <span title={item.title}>{item.number ? `${item.number} · ` : ''}{item.title}</span>
          </button>)}
        </div>
        <Button type="text" aria-label="向右滚动" icon={<ChevronRight size={17} />} onClick={() => moveStrip(1)} />
      </nav>
    </section>;
  }

  return <section className="creationCollection" ref={frame} aria-label={title}>
    <header className="workbenchToolbar">
      <h2>{title} {(!loadFailure || items.length > 0) && <span>{items.length}</span>}</h2>
      <div className={`workbenchSearch${query ? ' hasQuery' : ''}`}>
        <Input value={query} prefix={<Search size={16} aria-hidden="true" />} aria-label={`搜索${title}`}
          placeholder={`搜索${title}`} allowClear onChange={event => onQuery(event.target.value)} />
      </div>
      <Dropdown trigger={['click']} placement="bottomRight" menu={{ items: filters, selectable: true,
        selectedKeys: [filter], onClick: ({ key }) => onFilter(key) }}>
        <Button type={filter === 'all' ? 'text' : 'default'} aria-label={`筛选${title}`} title={`筛选：${filters.find(item => item.key === filter)?.label}`}
          icon={<SlidersHorizontal size={16} />} />
      </Dropdown>
      <ResourceViewToggle value={view} onChange={onView} />
      {actions}
    </header>
    {loadFailure}
    <div ref={gallery} className={`workbenchGallery ${view === 'list' ? 'isList' : 'isGrid'}`} aria-busy={loading}
      onScroll={event => { scroll.current = event.currentTarget.scrollTop; }}>
      {items.map((item, index) => <article key={item.id} className={`workbenchCard${dropId === item.id ? ' isDropTarget' : ''}`}
        draggable={!pick && !!onReorder && !disabled}
        onDragStart={event => { event.dataTransfer.setData('application/x-storyboard-shot', item.id); event.dataTransfer.effectAllowed = 'move'; }}
        onDragOver={event => {
          if (pick || !onReorder || disabled || !event.dataTransfer.types.includes('application/x-storyboard-shot')) return;
          event.preventDefault(); setDropId(item.id);
        }}
        onDragEnd={() => setDropId(null)} onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDropId(null); }}
        onDrop={event => {
          event.preventDefault(); setDropId(null);
          const id = event.dataTransfer.getData('application/x-storyboard-shot');
          if (!pick && id && id !== item.id && !disabled) onReorder?.(id, item.id);
        }}>
        <button type="button" className="workbenchCardOpen" data-open-item={item.id} aria-label={item.label ?? item.title}
          aria-pressed={pick ? pick.ids.includes(item.id) : undefined}
          disabled={disabled || !!pick && !pick.eligible.includes(item.id)} aria-keyshortcuts={!pick && onReorder ? 'Alt+ArrowUp Alt+ArrowDown' : undefined}
          onKeyDown={event => {
            if (pick || !onReorder || !event.altKey || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
            const target = items[index + (event.key === 'ArrowUp' ? -1 : 1)];
            if (target) { event.preventDefault(); onReorder(item.id, target.id); }
          }}
          onClick={() => { if (pick) pick.toggle(item.id); else { returnFocus.current = item.id; onOpen(item.id); } }}>
          {pick?.eligible.includes(item.id) && <span className="workbenchPickMark" aria-hidden>{pick.ids.includes(item.id) && <Check size={13} />}</span>}
          <CollectionCover item={item} onCandidateState={onCandidateState} />
          <span className="workbenchCardCopy">
            <strong title={item.title}>{item.title}</strong>
            {item.description && <span className="workbenchCardDescription">{item.description}</span>}
            <span className="workbenchCardStatus">{item.status}{item.duration && ` · ${item.duration}`}</span>
          </span>
        </button>
        {!pick && onRemove && <Dropdown trigger={['click']} placement="bottomRight" menu={{ items: [
          { key: 'remove', label: `删除${title}`, icon: <Trash2 size={14} />, danger: true },
        ], onClick: () => onRemove(item.id) }}>
          <Button type="text" className="workbenchCardMenu" title="更多操作" aria-label={`${item.title}：更多操作`}
            disabled={disabled} icon={<Ellipsis size={16} />} />
        </Dropdown>}
      </article>)}
      {!items.length && !loadFailure && <div className="workbenchCollectionEmpty" role="status">{loading ? <Spin /> : query || filter !== 'all' ? '没有匹配的条目' : `暂无${title}`}</div>}
    </div>
  </section>;
}

function CollectionCover({ item, onCandidateState }: { item: WorkbenchItem; onCandidateState?: WorkbenchCollectionProps['onCandidateState'] }) {
  const cover = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const [videoFailed, setVideoFailed] = useState<string>();
  const [videoReady, setVideoReady] = useState<string>();
  const [imageFailed, setImageFailed] = useState<string>();
  const video = item.video && item.video !== videoFailed ? item.video : undefined;
  const image = item.image || item.candidate;
  useEffect(() => {
    if (!video || !cover.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      setVisible(entry.isIntersecting);
      if (!entry.isIntersecting) setVideoReady(undefined);
    });
    observer.observe(cover.current);
    return () => observer.disconnect();
  }, [video]);
  return <span ref={cover} className="workbenchCover">
    {video && visible && <video key={video} src={video} preload="auto" muted playsInline aria-hidden="true" tabIndex={-1}
      className={videoReady === video ? 'isReady' : undefined} onLoadedData={() => setVideoReady(video)} onError={() => setVideoFailed(video)} />}
    {image && imageFailed !== image ? <img src={image} alt="" draggable={false} loading="lazy" decoding="async"
      onLoad={() => { if (image === item.candidate) onCandidateState?.(item.id, image, true); }}
      onError={() => { setImageFailed(image); if (image === item.candidate) onCandidateState?.(item.id, image, false); }} /> : <ImageIcon size={22} aria-hidden="true" />}
    {item.number && <span className="workbenchNumber">{item.number}</span>}
  </span>;
}
