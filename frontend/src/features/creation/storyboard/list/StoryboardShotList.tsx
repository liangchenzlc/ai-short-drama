import { StoryboardShotCard } from './StoryboardShotCard';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import { Button } from 'antd';

export function StoryboardShotList({ shots, loading, selectedId, disabled, readOnly, onSelect, onDelete, onReorder,
  onClearFilter, deletingId }: {
  shots: ShotRead[];
  loading: boolean;
  selectedId: string | null;
  disabled: boolean;
  readOnly: boolean;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onReorder: (id: string, target: string) => void;
  onClearFilter: () => void;
  deletingId: string | null;
}) {
  return <div className="storyboard-list lazy-scroll" aria-busy={loading} onKeyDown={(event) => {
    if (!['ArrowUp', 'ArrowDown'].includes(event.key) || event.target instanceof HTMLInputElement) return;
    const index = shots.findIndex((shot) => shot.id === selectedId);
    const next = shots[index + (event.key === 'ArrowUp' ? -1 : 1)];
    if (!next || disabled) return;
    event.preventDefault();
    onSelect(next.id);
    requestAnimationFrame(() => document.querySelector<HTMLButtonElement>(`#storyboard-shot-${next.id} .storyboard-summary`)?.focus());
  }}>
    {loading && !shots.length ? Array.from({ length: 3 }, (_, index) => <div className="storyboard-card-skeleton" key={index}
      role={index === 0 ? 'status' : undefined} aria-label={index === 0 ? '正在加载分镜' : undefined}><span /><div><i /><i /></div></div>) :
      shots.map((shot) => <StoryboardShotCard key={shot.id} shot={shot} selected={selectedId === shot.id} disabled={disabled}
        onSelect={() => onSelect(shot.id)} onDelete={readOnly ? undefined : () => onDelete(shot.id)}
        deleting={deletingId === shot.id} deleteDisabled={disabled} onReorder={readOnly ? undefined : onReorder} />)}
    {!loading && !shots.length && <div className="studio-empty"><p>没有匹配的镜头</p><Button type="text" onClick={onClearFilter}>清空筛选</Button></div>}
  </div>;
}
