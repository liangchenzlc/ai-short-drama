import { Bubble } from '@ant-design/x';
import { AssistantMessage, AssistantReply } from '@host/features/assistant/messages/AssistantMessage';
import {
  AssistantTraceBlock,
  ReadActivityGroup,
} from '@host/features/assistant/messages/AssistantTraceBlock';
import { CreativeResult } from '@host/features/assistant/messages/creativeResult';
import { ReasoningBlock } from '@host/features/assistant/messages/ReasoningBlock';
import { buildTimeline } from '@host/features/assistant/messages/agent-timeline';
import {
  activityStatus,
  formatDuration,
  groupProcessBlocks,
  isProductOutcome,
  isResultTool,
  traceTitle,
} from '@host/features/assistant/messages/trace-presentation';
import { isAgentRunActive } from '@host/features/assistant/runtime/agent-navigation';
import type { BubbleItems, TimelineProps } from '@host/types/assistant/messages/AgentTimeline';
import type { AssistantTurnPart, TimelineEntry } from '@host/types/assistant/messages/agent-timeline';
import type { AssistantTraceBlock as Block } from '@host/types/assistant/trace';
import { ChevronRight } from 'lucide-react';
import { memo, useEffect, useState } from 'react';

function isCreativeCardBlock(block: Block, layout?: 'standard') {
  return (
    layout === 'standard' &&
    block.status === 'succeeded' &&
    (block.tool_name === 'runtime__propose_subjects' ||
      block.result_refs?.some((ref) => Boolean(ref.text_change)))
  );
}

function consolidateOutcomeBlocks(blocks: readonly Block[]) {
  const deduped: { block: Block; count: number }[] = [];
  const indexByKey = new Map<string, number>();
  for (const block of blocks) {
    const key = `${block.tool_name ?? ''}:${block.target?.kind ?? ''}:${block.target?.id ?? block.target?.display_name ?? block.block_id}`;
    const existingIndex = indexByKey.get(key);
    if (existingIndex !== undefined) {
      deduped[existingIndex] = { block, count: deduped[existingIndex].count + 1 };
    } else {
      indexByKey.set(key, deduped.length);
      deduped.push({ block, count: 1 });
    }
  }
  return deduped;
}

function parseUtcTimestamp(value: string): number {
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  return Date.parse(normalized);
}

function useElapsedMs(active: boolean, startedAt?: string) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active || !startedAt) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active, startedAt]);
  if (!active || !startedAt) return 0;
  const start = parseUtcTimestamp(startedAt);
  return Number.isFinite(start) ? Math.max(0, now - start) : 0;
}

function AssistantAgentTurn({
  entry,
  props,
  replyStatus,
}: {
  entry: Extract<TimelineEntry, { kind: 'assistant_turn' }>;
  props: TimelineProps;
  replyStatus?: React.ReactNode;
}) {
  const [collapsedDuringReply, setCollapsedDuringReply] = useState(false);
  const replying = entry.run_id === props.currentRun?.id && isAgentRunActive(entry.status);
  const allBlocks = props.traceBlocks ?? [];

  const activityParts = entry.parts.filter(
    (part): part is Extract<AssistantTurnPart, { kind: 'activity' }> & { block: Block } =>
      part.kind === 'activity' && Boolean(part.block),
  );
  const lastToolIndex = entry.parts.reduce(
    (last, part, index) =>
      part.kind === 'activity' && part.block?.kind !== 'reasoning' ? index : last,
    -1,
  );
  const beforeReply = entry.parts.slice(0, lastToolIndex + 1);
  const lastWrite =
    entry.status === 'succeeded'
      ? [...beforeReply]
          .reverse()
          .find((part) => part.kind === 'activity' && part.block && isResultTool(part.block))
      : undefined;
  const blocked =
    lastWrite?.kind === 'activity' &&
    lastWrite.block &&
    ['failed', 'conflict'].includes(activityStatus(lastWrite.block))
      ? lastWrite.block
      : undefined;

  const outcomeBlocks = activityParts
    .map((part) => part.block)
    .filter((block) => block === blocked || isProductOutcome(block));
  const outcomeIds = new Set(outcomeBlocks.map((block) => block.block_id));

  const creativeBlocks = outcomeBlocks.filter((block) => isCreativeCardBlock(block, props.layout));
  const otherOutcomes = consolidateOutcomeBlocks(
    outcomeBlocks.filter((block) => !isCreativeCardBlock(block, props.layout)),
  );

  // Keep outcome steps inside the expandable trace too only when failed/blocked or alongside process steps;
  // show all execution steps chronologically inside the trace timeline.
  const processBlocks = activityParts
    .map((part) => part.block)
    .filter((block) => block.kind === 'reasoning' || !outcomeIds.has(block.block_id) || block === blocked);
  const groupedProcess = groupProcessBlocks(processBlocks);

  const toolSteps = processBlocks.filter((block) => block.kind !== 'reasoning');
  const failedCount = toolSteps.filter((block) =>
    ['failed', 'conflict'].includes(block.status),
  ).length;
  const activeStep = replying
    ? [...processBlocks].reverse().find((block) => block.status === 'running')
    : undefined;

  const waitingInput = replying && entry.status === 'waiting_input';
  const waitingMedia = replying && entry.status === 'waiting_generation';
  const liveTicking = replying && !waitingInput;

  const firstStartedAt = processBlocks[0]?.started_at;
  const liveElapsed = useElapsedMs(liveTicking, firstStartedAt);
  const summedDurationMs = processBlocks.reduce((sum, block) => sum + (block.duration_ms ?? 0), 0);
  const totalDurationMs = liveTicking ? liveElapsed : summedDurationMs;
  const durationText = formatDuration(totalDurationMs);

  const replyParts = entry.parts.slice(lastToolIndex + 1).filter(
    (part): part is Extract<AssistantTurnPart, { kind: 'text' }> =>
      part.kind === 'text' && Boolean(part.message || part.text.trim()),
  );
  const earlyNotices = beforeReply.filter(
    (part): part is Extract<AssistantTurnPart, { kind: 'text' }> =>
      part.kind === 'text' &&
      Boolean(part.message?.interrupted || part.message?.kind === 'notice'),
  );

  const toggleId = `process:${entry.run_id}:${entry.key}`;
  const expanded = replying ? !collapsedDuringReply : props.expandedItems.has(toggleId);

  const stepCount = toolSteps.length;
  const headerLabel = waitingInput
    ? '等待你的回答'
    : waitingMedia
      ? '等待生成结果'
      : replying
        ? activeStep
          ? activeStep.kind === 'reasoning'
            ? '思考中'
            : traceTitle(activeStep)
          : '正在执行'
        : stepCount > 0
          ? `已完成 ${stepCount} 步`
          : '思考过程';
  const headerMeta = [
    replying && stepCount > 0 ? `${stepCount} 步` : '',
    !replying && failedCount > 0 ? `含 ${failedCount} 项未完成` : '',
    durationText,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <article className="ai-assistant-turn ai-assistant-agent-turn" data-run-id={entry.run_id}>
      {groupedProcess.length > 0 ? (
        <section
          className={`traceSection${replying ? ' isRunning' : ''}`}
          aria-label="执行轨迹"
          data-expanded={expanded}
        >
          <button
            type="button"
            className="traceSummaryButton"
            aria-expanded={expanded}
            onClick={() =>
              replying
                ? setCollapsedDuringReply(expanded)
                : props.onExpandedChange([toggleId], !expanded)
            }
          >
            {replying ? (
              <span className="traceLiveDot" aria-hidden="true" />
            ) : (
              <ChevronRight className="traceChevron" size={14} aria-hidden="true" />
            )}
            <span className="traceSummaryTitle">{headerLabel}</span>
            {headerMeta ? <span className="traceSummaryMeta">{headerMeta}</span> : null}
            {replying ? <ChevronRight className="traceChevron" size={14} aria-hidden="true" /> : null}
          </button>
          <div className="traceDisclosure" data-expanded={expanded} aria-hidden={!expanded}>
            <div className="traceDisclosureClip">
              <div className="traceRail" role="list">
                {groupedProcess.map((group) => (
                  <div key={group.key} role="listitem">
                    {group.kind === 'reasoningGroup' ? (
                      <ReasoningBlock
                        items={group.items}
                        autoExpand={replying && group === groupedProcess.at(-1)}
                      />
                    ) : group.kind === 'readGroup' ? (
                      <ReadActivityGroup
                        items={group.items}
                        blocks={allBlocks}
                        conversationId={props.conversationId ?? ''}
                        expandedItems={props.expandedItems}
                        onExpandedChange={props.onExpandedChange}
                      />
                    ) : (
                      <AssistantTraceBlock
                        block={group.block}
                        blocks={allBlocks}
                        conversationId={props.conversationId ?? ''}
                        expandedItems={props.expandedItems}
                        onExpandedChange={props.onExpandedChange}
                      />
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
      ) : null}

      {creativeBlocks.length > 0 ? (
        <CreativeResult blocks={creativeBlocks} readOnly={props.readOnly} />
      ) : null}

      {otherOutcomes.length > 0 ? (
        <div className="traceOutcomeList">
          {otherOutcomes.map(({ block, count }) => (
            <div className="traceOutcomeItem" key={block.block_id}>
              <AssistantTraceBlock
                block={
                  count > 1
                    ? {
                        ...block,
                        summary: [block.summary, `共 ${count} 次`].filter(Boolean).join(' · '),
                      }
                    : block
                }
                blocks={allBlocks}
                conversationId={props.conversationId ?? ''}
                expandedItems={props.expandedItems}
                onExpandedChange={props.onExpandedChange}
              />
            </div>
          ))}
        </div>
      ) : null}

      {earlyNotices.map((part) => (
        <div key={part.key}>
          <AssistantMessage
            message={part.message!}
            layout={props.layout}
            historyDisabled={props.historyDisabled}
            onHistory={props.onHistory ? (mode) => props.onHistory?.(part.message!, mode) : undefined}
          />
        </div>
      ))}

      {replyParts.map((part) => (
        <div className="assistant-reply-part" key={part.key}>
          {part.message ? (
            <AssistantMessage
              message={part.message}
              layout={props.layout}
              historyDisabled={props.historyDisabled}
              onHistory={
                props.onHistory ? (mode) => props.onHistory?.(part.message!, mode) : undefined
              }
            />
          ) : (
            <div className="ai-assistant-streaming">
              <AssistantReply text={part.text} />
            </div>
          )}
        </div>
      ))}

      {replyStatus}
    </article>
  );
}

export const AgentTimeline = memo(function AgentTimeline(props: TimelineProps) {
  return (
    <Bubble.List className="ai-assistant-bubbles" autoScroll={false} items={timelineBubbles(props)} />
  );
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
      const replyStatus =
        entry.run_id === props.currentRun?.id && entry.status ? props.replyStatus : undefined;
      if (!entry.parts.length && !replyStatus) return [];
      return [
        {
          key: entry.key,
          role: 'assistant',
          placement: 'start',
          variant: 'borderless',
          className: 'ai-assistant-bubble-reply',
          content: <AssistantAgentTurn entry={entry} props={props} replyStatus={replyStatus} />,
        },
      ];
    }
    const user = entry.message.role === 'user';
    return [
      {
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
            onHistory={
              !user && props.onHistory
                ? (mode) => props.onHistory?.(entry.message, mode)
                : undefined
            }
          />
        ),
      },
    ];
  });
}
