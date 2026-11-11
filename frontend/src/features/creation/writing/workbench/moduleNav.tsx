import type { WritingModule } from '@host/types/creation/writing/brief/ProjectBrief';
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  FileText,
  Layers,
  Tag,
  type LucideIcon,
} from 'lucide-react';

interface ModuleItem {
  id: WritingModule;
  label: string;
  icon: LucideIcon;
}

const storyModule: ModuleItem = { id: 'story', label: '故事设定', icon: BookOpen };
const episodesModule: ModuleItem = { id: 'episodeGrid', label: '分集', icon: Layers };
const scriptModule: ModuleItem = { id: 'script', label: '剧本正文', icon: FileText };

export function ModuleNav({
  module,
  filled,
  briefLabel,
  series,
  collapsed,
  onSelect,
  onToggle,
}: {
  module: WritingModule;
  filled: Record<WritingModule, boolean>;
  briefLabel: string;
  series: boolean;
  collapsed: boolean;
  onSelect: (module: WritingModule) => void;
  onToggle: () => void;
}) {
  const items = series ? [storyModule, episodesModule] : [storyModule, scriptModule];

  function renderItem(item: ModuleItem) {
    const active = module === item.id;
    return (
      <button
        key={item.id}
        type="button"
        className={`wbNavItem${active ? ' isCurrent' : ''}`}
        aria-current={active ? 'page' : undefined}
        title={collapsed ? item.label : undefined}
        onClick={() => onSelect(item.id)}
      >
        <item.icon size={15} aria-hidden="true" />
        <span className="wbNavLabel">{item.label}</span>
        {filled[item.id] && <span className="wbNavDot" aria-hidden="true" />}
      </button>
    );
  }

  return (
    <nav className={`wbNav${collapsed ? ' isCollapsed' : ''}`} aria-label="剧本创作">
      <button
        type="button"
        className={`wbNavBrief${module === 'brief' ? ' isCurrent' : ''}`}
        title="选题"
        aria-current={module === 'brief' ? 'page' : undefined}
        onClick={() => onSelect('brief')}
      >
        <Tag size={15} aria-hidden="true" />
        <span className="wbNavLabel">{briefLabel}</span>
      </button>
      <div className="wbNavGroup">{items.map(renderItem)}</div>
      <button
        type="button"
        className="wbNavToggle"
        onClick={onToggle}
        aria-label={collapsed ? '展开列表' : '收起列表'}
      >
        {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
      </button>
    </nav>
  );
}
