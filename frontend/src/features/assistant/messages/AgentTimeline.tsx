import { Bubble } from '@ant-design/x';
import { AssistantMessage, AssistantReply } from '@host/features/assistant/messages/AssistantMessage';
import { CreativeResult } from '@host/features/assistant/messages/creativeResult';
import { AssistantTraceBlock, WorkbenchReadSummary } from '@host/features/assistant/messages/AssistantTraceBlock';
import { buildTimeline } from '@host/features/assistant/messages/agent-timeline';
import { activityStatus, isProductOutcome, isResultTool, isSavedWorkspaceRead } from '@host/features/assistant/messages/trace-presentation';
import { isAgentRunActive } from '@host/features/assistant/runtime/agent-navigation';
import type { BubbleItems, TimelineProps } from '@host/types/assistant/messages/AgentTimeline';
import type { AssistantTurnPart, TimelineEntry } from '@host/types/assistant/messages/agent-timeline';
import { ChevronRight } from 'lucide-react';
import { memo, useCallback, useRef, useState } from 'react';

function visibleOutcome(part: AssistantTurnPart) {
  if (part.kind === 'text') return part.message?.interrupted || part.message?.kind === 'notice';
  return isProductOutcome(part.block, part.operation);
}

function renderPart(
  part: AssistantTurnPart,
  props: TimelineProps,
  blocks: NonNullable<TimelineProps['traceBlocks']>,
  autoExpandReasoning?: boolean,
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
  if (props.layout === 'standard' && part.operation?.outcome === 'succeeded' &&
    (part.operation.tool_name === 'runtime__propose_subjects' || part.operation.result_refs?.some(ref => ref.creative_change)))
    return <CreativeResult operation={part.operation} readOnly={props.readOnly} />;
  return (
    <AssistantTraceBlock
      key={part.key}
      block={part.block}
      operation={part.operation}
      blocks={blocks}
      conversationId={props.conversationId ?? ''}
      autoExpandReasoning={autoExpandReasoning}
      expandedItems={props.expandedItems}
      onExpandedChange={props.onExpandedChange}
    />
  );
}

function AssistantAgentTurn({ entry, props, replyStatus }: {
  entry: Extract<TimelineEntry, { kind: 'assistant_turn' }>;
  props: TimelineProps;
  replyStatus?: React.ReactNode;
}) {
  const [collapsedDuringReply, setCollapsedDuringReply] = useState(false);
  const processButton = useRef<HTMLButtonElement>(null);
  const processDetails = useCallback((node: HTMLDivElement | null) => {
    if (!node) return;
    return () => {
      if (node.contains(document.activeElement)) processButton.current?.focus({ preventScroll: true });
    };
  }, []);
  const replying = entry.run_id === props.currentRun?.id && isAgentRunActive(entry.status);
  const blocks = props.traceBlocks ?? [];
  const lastToolIndex = entry.parts.reduce(
    (last, part, index) => part.kind === 'activity' && part.block?.kind !== 'reasoning' ? index : last,
    -1,
  );
  const beforeReply = entry.parts.slice(0, lastToolIndex + 1);
  const lastWrite = entry.status === 'succeeded'
    ? [...beforeReply].reverse().find(part => part.kind === 'activity' && isResultTool(part.block, part.operation))
    : undefined;
  const blocked = lastWrite?.kind === 'activity' && ['failed', 'conflict'].includes(activityStatus(lastWrite.block, lastWrite.operation))
    ? lastWrite : undefined;
  const showOutcome = (part: AssistantTurnPart) => part === blocked || visibleOutcome(part);
  const receipts = beforeReply.filter(showOutcome);
  const processParts = entry.parts.filter((part, index) => part.kind === 'activity' && part.block?.kind === 'reasoning'
    ? Boolean(part.block.channels.reasoning?.preview)
    : index <= lastToolIndex && !showOutcome(part));
  const latestThinking = replying && entry.status === 'running' ? processParts.filter(
    part => part.kind === 'activity' && part.block?.kind === 'reasoning',
  ).at(-1) : undefined;
  const replyParts = entry.parts.slice(lastToolIndex + 1).filter(part =>
    part.kind === 'text' && (part.message || part.text.trim()));
  // 更早用户尚未载入时段 key 仍会变化；展开选择跟随持久活动，不跟随消息页边界。
  const expansionIds = processParts.map(part => `process:${entry.run_id}:${part.key}`);
  const expanded = replying ? !collapsedDuringReply : expansionIds.some(id => props.expandedItems.has(id));
  const reads = expanded ? processParts.filter(part => part.kind === 'activity' && isSavedWorkspaceRead(part.block, part.operation)) : [];
  const groupedReadKeys = new Set(reads.length > 1 ? reads.map(part => part.key) : []);
  return (
    <article className="ai-assistant-turn ai-assistant-agent-turn" data-run-id={entry.run_id}>
      {processParts.length > 0 ? (
        <section className="assistant-process" aria-label="执行详情">
          <button
            ref={processButton}
            type="button"
            className="assistant-process-summary"
            aria-expanded={expanded}
            onClick={() => replying ? setCollapsedDuringReply(expanded) : props.onExpandedChange(expansionIds, !expanded)}
          >
            <ChevronRight size={14} aria-hidden="true" />
            <span>执行详情</span>
          </button>
          {expanded ? (
            <div className="assistant-process-details" role="list" ref={processDetails}>
              {processParts.map(part => groupedReadKeys.has(part.key)
                ? part === reads[0] && <div key={part.key} role="listitem"><WorkbenchReadSummary count={reads.length} /></div>
                : <div key={part.key} role="listitem">{renderPart(part, props, blocks, part === latestThinking)}</div>)}
            </div>
          ) : null}
        </section>
      ) : null}
      {receipts.map((part) => <div key={part.key}>{renderPart(part, props, blocks)}</div>)}
      {replyParts.map((part) => <div className="assistant-reply-part" key={part.key}>{renderPart(part, props, blocks)}</div>)}
      {replyStatus}
    </article>
  );
}

export const AgentTimeline = memo(function AgentTimeline(props: TimelineProps) {
  return <Bubble.List className="ai-assistant-bubbles" autoScroll={false} items={timelineBubbles(props)} />;
});

function timelineBubbles(props: TimelineProps): BubbleItems {
  const blocks = props.traceBlocks ?? [];
  return buildTimeline(
    props.messages,
    props.operations,
    blocks,
    props.currentRun ? [...(props.runs ?? []), props.currentRun] : props.runs,
    props.streamingParts,
    props.currentRun?.id,
  ).flatMap<BubbleItems[number]>((entry) => {
    if (entry.kind === 'assistant_turn') {
      const replyStatus = entry.run_id === props.currentRun?.id && entry.status ? props.replyStatus : undefined;
      if (!entry.parts.length && !replyStatus) return [];
      return [{
        key: entry.key,
        role: 'assistant',
        placement: 'start',
        variant: 'borderless',
        className: 'ai-assistant-bubble-reply',
        content: <AssistantAgentTurn entry={entry} props={props} replyStatus={replyStatus} />,
      }];
    }
    const user = entry.message.role === 'user';
    return [{
      key: entry.key,
      role: entry.message.role,
      placement: user ? 'end' : 'start',
      variant: 'borderless',
      className: user ? 'ai-assistant-bubble-user' : 'ai-assistant-bubble-reply',
      footer: user ? props.taskAction?.(entry.message) : undefined,
      content: (
        <AssistantMessage
          message={entry.message}
          layout={props.layout}
          historyDisabled={props.historyDisabled}
          userAction={user ? props.userAction?.(entry.message) : undefined}
          onHistory={!user && props.onHistory ? (mode) => props.onHistory?.(entry.message, mode) : undefined}
        />
      ),
    }];
  });
}
