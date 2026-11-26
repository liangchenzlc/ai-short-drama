import { useState } from 'react';
import type { AssistantTraceBlock } from '@host/types/assistant/trace';

export function ReasoningBlock({ block, autoExpand }: { block: AssistantTraceBlock; autoExpand?: boolean }) {
  const [manualOpen, setManualOpen] = useState<boolean>();
  const channel = block.channels.reasoning;
  if (!channel?.preview) return null;
  const open = manualOpen ?? autoExpand ?? false;
  return <details className="assistant-trace-block assistant-reasoning-block" open={open}>
    <summary onClick={event => { event.preventDefault(); setManualOpen(!open); }}>
      思考{channel.truncated ? '（预览已截断）' : ''}
    </summary>
    <pre className="assistant-trace-log" tabIndex={0} onFocus={() => setManualOpen(true)}>{channel.preview}</pre>
  </details>;
}
