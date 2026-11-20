import type { AssistantOperation } from '@host/types/assistant/api';
import type { AgentMessage, AgentRun } from '@host/types/assistant/engine';
import { ToolTraceVisibility, type AssistantTraceBlock } from '@host/types/assistant/trace';
import type { StreamingTextPart } from '@host/types/assistant/runtime/agent-events';
import type { AssistantTurnPart, TimelineEntry } from '@host/types/assistant/messages/agent-timeline';

const FINISHED_RUNS = new Set(['succeeded', 'failed', 'cancelled']);

export function assistantReplyText(text: string) {
  return text.replace(
    /`?\b(?:run|task|operation|artifact|model_call|execution_scope|tool_call|node|subject|project|episode|workspace)_id`?\s*[:=：]\s*[`"']?(?:\d{16,20}\b|[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b)[`"']?/gi,
    '（内部编号已省略）',
  );
}

function orderedParts(parts: AssistantTurnPart[]) {
  return parts
    .map((part, index) => ({ part, index }))
    .sort((left, right) => {
      if (left.part.seq === null) return right.part.seq === null ? left.index - right.index : 1;
      if (right.part.seq === null) return -1;
      return left.part.seq - right.part.seq || left.index - right.index;
    })
    .map(({ part }) => part);
}

function addMessagePart(bucket: AssistantTurnPart[], message: AgentMessage) {
  const textParts = message.text_parts ?? [];
  bucket.push({
    kind: 'text',
    key: `message:${message.id}`,
    seq: textParts[0]?.event_seq ?? message.event_seq ?? null,
    text: message.content,
    message,
  });
}

/** Build one assistant turn from the same conversation event sequence used by SSE. */
export function buildTimeline(
  messages: readonly AgentMessage[],
  operations: readonly AssistantOperation[],
  traceBlocks: readonly AssistantTraceBlock[] = [],
  runs: readonly AgentRun[] = [],
  streamingParts: readonly StreamingTextPart[] = [],
  streamingRunId?: string,
): TimelineEntry[] {
  const buckets = new Map<string, AssistantTurnPart[]>();
  const runById = new Map(runs.map((run) => [run.id, run]));
  const operationById = new Map(operations.map((operation) => [operation.id, operation]));
  const tracedOperations = new Set(
    traceBlocks.flatMap((block) => (block.operation_id ? [block.operation_id] : [])),
  );
  const entries: TimelineEntry[] = [];
  const bucketFor = (runId: string) => {
    const existing = buckets.get(runId);
    if (existing) return existing;
    const bucket: AssistantTurnPart[] = [];
    buckets.set(runId, bucket);
    return bucket;
  };

  for (const message of messages) {
    if (message.role !== 'user' && message.role !== 'assistant') continue;
    if (message.role === 'user') {
      entries.push({
        kind: 'message',
        key: `message:${message.id}`,
        seq: message.event_seq ?? null,
        message,
      });
    } else if (message.run_id) {
      addMessagePart(bucketFor(message.run_id), message);
    } else {
      entries.push({
        kind: 'message',
        key: `message:${message.id}`,
        seq: message.event_seq ?? null,
        message,
      });
    }
  }

  for (const block of traceBlocks) {
    if (block.parent_call_id !== null) continue;
    const operation = block.operation_id ? operationById.get(block.operation_id) : undefined;
    if (block.kind === 'reasoning' || block.trace_visibility !== ToolTraceVisibility.HIDDEN) {
      bucketFor(block.run_id).push({
        kind: 'activity',
        key: `activity:${block.operation_id ?? block.block_id}`,
        seq: block.started_seq,
        block,
        operation,
      });
    }
  }

  for (const operation of operations) {
    if (tracedOperations.has(operation.id) || operation.trace_visibility === ToolTraceVisibility.HIDDEN)
      continue;
    bucketFor(operation.run_id).push({
      kind: 'activity',
      key: `activity:${operation.id}`,
      seq: operation.event_seq ?? null,
      operation,
    });
  }

  if (streamingRunId && streamingParts.length) {
    const bucket = bucketFor(streamingRunId);
    const persistedTurns = new Set(bucket.flatMap((part) =>
      part.kind === 'text' ? (part.message?.text_parts ?? []).map((text) => text.turn_id) : []));
    for (const part of streamingParts) {
      if (!persistedTurns.has(part.turn)) {
        bucket.push({
          kind: 'text',
          key: `stream:${streamingRunId}:${part.turn}`,
          seq: part.seq,
          text: part.text,
        });
      }
    }
  }

  for (const run of runs) {
    if (!FINISHED_RUNS.has(run.status)) bucketFor(run.id);
  }

  const userBoundaries = entries.flatMap((entry) => entry.kind === 'message' && entry.message.role === 'user' && entry.seq !== null
    ? [{ seq: entry.seq, id: entry.message.id }] : []).sort((a, b) => a.seq - b.seq);
  const segmentAt = (seq: number | null) => seq === null ? userBoundaries.length : userBoundaries.filter((boundary) => boundary.seq < seq).length;
  for (const [runId, bucket] of buckets) {
    const parts = orderedParts(bucket);
    const status = runById.get(runId)?.status ?? null;
    if (!parts.length && status && FINISHED_RUNS.has(status)) continue;
    // 用户插话是同一 Run 的显示分界；trace 本身身份及子 scope 仍由原块维护。
    const segments = new Map<number, AssistantTurnPart[]>();
    for (const part of parts) {
      const index = segmentAt(part.seq);
      if (!segments.has(index)) segments.set(index, []);
      segments.get(index)!.push(part);
    }
    if (!segments.size) segments.set(userBoundaries.length, []);
    const lastSegment = Math.max(...segments.keys());
    for (const [segment, parts] of segments) entries.push({
      kind: 'assistant_turn',
      key: `turn:${runId}:${segment ? `user:${userBoundaries[segment - 1].id}` : 'start'}`,
      seq: parts.find((part) => part.seq !== null)?.seq ?? null,
      run_id: runId,
      status: segment === lastSegment ? status : null,
      parts,
    });
  }

  return entries
    .map((entry, index) => ({ entry, index }))
    .sort((left, right) => {
      if (left.entry.seq === null) return right.entry.seq === null ? left.index - right.index : 1;
      if (right.entry.seq === null) return -1;
      return left.entry.seq - right.entry.seq || left.index - right.index;
    })
    .map(({ entry }) => entry);
}
