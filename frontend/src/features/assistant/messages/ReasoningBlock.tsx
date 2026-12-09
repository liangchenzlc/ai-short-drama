import { formatDuration } from '@host/features/assistant/messages/trace-presentation';
import type { AssistantTraceBlock } from '@host/types/assistant/trace';
import { ChevronRight, Sparkles } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

type ReasoningBlockProps = {
  block?: AssistantTraceBlock;
  items?: readonly AssistantTraceBlock[];
  autoExpand?: boolean;
};

export function ReasoningBlock({ block, items, autoExpand }: ReasoningBlockProps) {
  const list = items?.length ? items : block ? [block] : [];
  const segments = list
    .map((item) => item.channels.reasoning?.preview?.trim() ?? '')
    .filter(Boolean);
  const [manualOpen, setManualOpen] = useState<boolean>();
  const logRef = useRef<HTMLPreElement>(null);

  const running = list.some((item) => item.status === 'running');
  const open = manualOpen ?? (running || autoExpand) ?? false;
  const combined = segments.join('\n\n---\n\n');

  useEffect(() => {
    if (running && open && logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [combined, open, running]);

  if (!segments.length) return null;

  const totalMs = list.reduce((sum, item) => sum + (item.duration_ms ?? 0), 0);
  const duration = !running && totalMs > 0 ? formatDuration(totalMs) : '';
  const heading = running
    ? '思考中...'
    : segments.length > 1
      ? `思考过程 · ${segments.length} 段`
      : '思考过程';

  return (
    <div className={`traceReasoning${running ? ' isRunning' : ''}`} data-expanded={open}>
      <button
        type="button"
        className="traceReasoningToggle"
        aria-expanded={open}
        onClick={() => setManualOpen(!open)}
      >
        <Sparkles className="traceReasoningIcon" size={14} aria-hidden="true" />
        <span className="traceReasoningLabel">{heading}</span>
        {duration ? <span className="traceDuration">{duration}</span> : null}
        <ChevronRight className="traceChevron" size={14} aria-hidden="true" />
      </button>
      <div className="traceDisclosure" data-expanded={open} aria-hidden={!open}>
        <div className="traceDisclosureClip">
          <pre ref={logRef} className="traceReasoningBody" tabIndex={open ? 0 : -1}>
            {combined}
          </pre>
        </div>
      </div>
    </div>
  );
}
