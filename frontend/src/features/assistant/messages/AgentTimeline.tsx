import { Bubble } from '@ant-design/x';
import { AssistantMessage, AssistantReply } from '@host/features/assistant/messages/AssistantMessage';
import { AssistantTraceBlock } from '@host/features/assistant/messages/AssistantTraceBlock';
import { buildTimeline } from '@host/features/assistant/messages/agent-timeline';
import type { BubbleItems, TimelineProps } from '@host/types/assistant/messages/AgentTimeline';
import type { AssistantTurnPart, TimelineEntry } from '@host/types/assistant/messages/agent-timeline';
import { ChevronDown, ChevronRight } from 'lucide-react';

const RESULT_TOOLS = new Set([
  'workbench__apply_standard_patch',
  'workbench__apply_canvas_patch',
  'workbench__submit_generation_batch',
  'workbench__set_image_group_primary',
]);

function visibleOutcome(part: AssistantTurnPart) {
  if (part.kind === 'text') return part.message?.interrupted || part.message?.kind === 'notice';
  return part.kind === 'activity' &&
    RESULT_TOOLS.has(part.block?.tool_name ?? part.operation?.tool_name ?? '') &&
    ['succeeded', 'failed', 'conflict', 'interrupted'].includes(part.block?.status ?? part.operation?.outcome ?? '');
}

function renderPart(
  part: AssistantTurnPart,
  props: TimelineProps,
  blocks: NonNullable<TimelineProps['traceBlocks']>,
) {
  if (part.kind === 'text') {
    if (!part.message) return <div className="ai-assistant-streaming"><AssistantReply text={part.text} /></div>;
    return (
      <AssistantMessage
        message={part.message}
        layout={props.layout}
        historyDisabled={props.historyDisabled}
        onHistory={props.onHistory ? (mode) => props.onHistory?.(part.message!, mode) : undefined}
      />
    );
  }
  return (
    <AssistantTraceBlock
      key={part.key}
      block={part.block}
      operation={part.operation}
      blocks={blocks}
      conversationId={props.conversationId ?? ''}
      expandedItems={props.expandedItems}
      onExpandedChange={props.onExpandedChange}
    />
  );
}

function AssistantAgentTurn({ entry, props }: { entry: Extract<TimelineEntry, { kind: 'assistant_turn' }>; props: TimelineProps }) {
  const blocks = props.traceBlocks ?? [];
  const hasTools = entry.parts.some((part) => part.kind === 'activity' && part.block?.kind !== 'reasoning');
  const lastActivityIndex = hasTools ? entry.parts.reduce(
    (last, part, index) => part.kind === 'activity' ? index : last,
    -1,
  ) : -1;
  const beforeReply = entry.parts.slice(0, lastActivityIndex + 1);
  const receipts = beforeReply.filter(visibleOutcome);
  const processParts = beforeReply.filter((part) => !visibleOutcome(part));
  const replyParts = entry.parts.slice(lastActivityIndex + 1).filter((part) => part.kind === 'text');
  // 更早用户尚未载入时段 key 仍会变化；展开选择跟随持久活动，不跟随消息页边界。
  const expansionIds = processParts.map(part => `process:${entry.run_id}:${part.key}`);
  const expanded = expansionIds.some(id => props.expandedItems.has(id));
  return (
    <article className="ai-assistant-turn ai-assistant-agent-turn" data-run-id={entry.run_id}>
      {processParts.length > 0 ? (
        <section className="assistant-process" aria-label="执行详情">
          <button
            type="button"
            className="assistant-process-summary"
            aria-expanded={expanded}
            onClick={() => props.onExpandedChange(expansionIds, !expanded)}
          >
            {expanded ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
            <span>执行详情</span>
          </button>
          {expanded ? (
            <div className="assistant-process-details" role="list">
              {processParts.map((part) => <div key={part.key} role="listitem">{renderPart(part, props, blocks)}</div>)}
            </div>
          ) : null}
        </section>
      ) : null}
      {receipts.map((part) => <div key={part.key}>{renderPart(part, props, blocks)}</div>)}
      {replyParts.map((part) => <div className="assistant-reply-part" key={part.key}>{renderPart(part, props, blocks)}</div>)}
    </article>
  );
}

export function timelineBubbles(props: TimelineProps): BubbleItems {
  const blocks = props.traceBlocks ?? [];
  return buildTimeline(
    props.messages,
    props.operations,
    blocks,
    props.runs,
    props.streamingParts,
    props.streamingRunId,
  ).filter((entry) => entry.kind !== 'assistant_turn' || entry.parts.length > 0).map((entry) => {
    if (entry.kind === 'assistant_turn') {
      return {
        key: entry.key,
        role: 'assistant',
        placement: 'start' as const,
        variant: 'borderless' as const,
        className: 'ai-assistant-bubble-reply',
        content: <AssistantAgentTurn entry={entry} props={props} />,
      };
    }
    const user = entry.message.role === 'user';
    return {
      key: entry.key,
      role: entry.message.role,
      placement: user ? ('end' as const) : ('start' as const),
      variant: 'borderless' as const,
      className: user ? 'ai-assistant-bubble-user' : 'ai-assistant-bubble-reply',
      content: (
        <AssistantMessage
          message={entry.message}
          layout={props.layout}
          historyDisabled={props.historyDisabled}
          onHistory={!user && props.onHistory ? (mode) => props.onHistory?.(entry.message, mode) : undefined}
        />
      ),
    };
  }) as BubbleItems;
}
