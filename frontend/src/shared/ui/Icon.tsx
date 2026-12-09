import { Box, Clapperboard, Image, Library, ListChecks, ArrowLeft, ArrowRight, Ellipsis, Folder, Play, Plus, RefreshCw, Search, SlidersHorizontal, TriangleAlert, User, X } from 'lucide-react';
import type { IconName } from '@host/types/shared/ui/Icon';
import type { CSSProperties } from 'react';
const icons = { film: Clapperboard, library: Library, tasks: ListChecks, scene: Image, prop: Box, warning: TriangleAlert, search: Search, refresh: RefreshCw, play: Play, more: Ellipsis, close: X, back: ArrowLeft, folder: Folder, settings: SlidersHorizontal, arrow: ArrowRight, plus: Plus, person: User };
export function Icon({ name, size = 16, style }: { name: IconName; size?: 14 | 16 | 24; style?: CSSProperties }) {
  const Glyph = icons[name];
  return <Glyph size={size} strokeWidth={1.5} aria-hidden style={style} />;
}
