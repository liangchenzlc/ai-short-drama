import { FPS, framecode, locateFrame } from '@host/features/creation/assembly/sessions/assembly-editing';
import type { TimelineEntry } from '@host/types/creation/assembly/sessions/assembly-editing';
import { Film } from 'lucide-react';
import { useEffect, useRef, type PointerEvent } from 'react';

type StoryboardPreviewTrackProps = {
  entries: TimelineEntry[];
  frame: number;
  disabled?: boolean;
  onSeek: (frame: number) => void;
};

export function StoryboardPreviewTrack({ entries, frame, disabled = false, onSeek }: StoryboardPreviewTrackProps) {
  const viewport = useRef<HTMLDivElement>(null);
  const rail = useRef<HTMLDivElement>(null);
  const total = entries.at(-1)!.end;
  const shortest = Math.min(...entries.map((entry) => entry.end - entry.start));
  const current = disabled ? undefined : locateFrame(entries, frame)?.clip.id;

  useEffect(() => {
    const container = viewport.current!;
    const x = rail.current!.clientWidth * frame / total;
    if (x < container.scrollLeft + 16) container.scrollLeft = Math.max(0, x - 16);
    else if (x > container.scrollLeft + container.clientWidth - 16) container.scrollLeft = x - container.clientWidth + 48;
  }, [frame, total]);

  function seekPointer(event: PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    onSeek(Math.max(0, Math.min(total, Math.round((event.clientX - bounds.left) / bounds.width * total))));
  }

  return <div className="storyboardPreviewTrack" ref={viewport} aria-label="分镜视频轨道">
    <div className="storyboardPreviewRail" ref={rail} style={{ width: total / shortest * 148 }}>
      <div className="storyboardPreviewRuler" role="slider" tabIndex={disabled ? -1 : 0} aria-label="预览时间指针" aria-disabled={disabled}
        aria-valuemin={0} aria-valuemax={total} aria-valuenow={frame} aria-valuetext={framecode(frame)}
        onPointerDown={(event) => {
          if (disabled || event.button !== 0) return;
          event.preventDefault();
          event.currentTarget.focus();
          event.currentTarget.setPointerCapture(event.pointerId);
          seekPointer(event);
        }} onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) seekPointer(event);
        }} onPointerUp={(event) => {
          event.currentTarget.releasePointerCapture(event.pointerId);
        }} onKeyDown={(event) => {
          if (disabled) return;
          const targets: Record<string, number> = {
            ArrowLeft: frame - 1, ArrowRight: frame + 1, ArrowUp: frame + FPS, ArrowDown: frame - FPS, Home: 0, End: total,
          };
          if (!(event.key in targets)) return;
          event.preventDefault();
          onSeek(Math.max(0, Math.min(total, targets[event.key])));
        }}>
        {entries.map((entry) => <span key={entry.clip.id} style={{ left: `${entry.start / total * 100}%` }}>{framecode(entry.start)}</span>)}
      </div>
      <div className="storyboardPreviewCards">
        {entries.map(({ clip, start, end }) => <button type="button" key={clip.id}
          className={`storyboardPreviewCard${clip.id === current ? ' isCurrent' : ''}`}
          style={{ left: `${start / total * 100}%`, width: `${(end - start) / total * 100}%` }}
          aria-label={`预览镜头 ${clip.shot_position}`} aria-current={clip.id === current ? 'true' : undefined}
          disabled={disabled}
          onClick={() => onSeek(start)}>
          <span className="storyboardPreviewThumbnail">{clip.poster ? <img src={clip.poster} alt="" loading="lazy" draggable={false} /> : <Film size={24} strokeWidth={1.25} />}</span>
          <span className="storyboardPreviewCardMeta"><strong>镜头 {String(clip.shot_position).padStart(2, '0')}</strong><span>{((end - start) / FPS).toFixed(1)}s</span></span>
        </button>)}
      </div>
      <div className="storyboardPreviewPlayhead" aria-hidden="true" style={{ left: `${frame / total * 100}%` }}><span /></div>
    </div>
  </div>;
}
