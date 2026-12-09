import { ArrowLeft, ArrowRight, Ellipsis, Folder, Play, Plus, RefreshCw, Search, SlidersHorizontal, TriangleAlert, User, X } from 'lucide-react';
import type { IconName } from '@host/types/shared/ui/Icon';
import type { CSSProperties } from 'react';
const icons = { warning: TriangleAlert, search: Search, refresh: RefreshCw, play: Play, more: Ellipsis, close: X, back: ArrowLeft, folder: Folder, settings: SlidersHorizontal, arrow: ArrowRight, plus: Plus, person: User };
const paths = {
  film: 'M3 8h18v12H3z M3 8V4h18v4 M7 4l3 4 M13 4l3 4 M19 4l2 3 M10 12l5 3-5 3z',
  library: 'M3 4h5v16H3z M11 4h4v16h-4z M18 4l3 15',
  tasks: 'M9 5h12 M9 12h12 M9 19h12 M3 5l1 1 2-2 M3 12l1 1 2-2 M3 19l1 1 2-2',
  scene: 'M3 4h18v16H3z M3 16l6-6 5 5 3-3 4 4 M16 8h.01',
  prop: 'M4 7l8-4 8 4v10l-8 4-8-4z M4 7l8 4 8-4 M12 11v10',
};
export function Icon({ name, size = 16, style }: { name: IconName; size?: 14 | 16 | 24; style?: CSSProperties }) {
  if (!(name in paths)) {
    const Glyph = icons[name as keyof typeof icons];
    return <Glyph size={size} strokeWidth={1.5} aria-hidden style={style} />;
  }
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={style}
    >
      <path d={paths[name as keyof typeof paths]} />
    </svg>
  );
}
