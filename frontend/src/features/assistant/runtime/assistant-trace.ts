import type { AgentEvent } from '@host/types/assistant/engine';
import type {
  AssistantTraceBlock,
  AssistantTraceDelta,
  AssistantTraceProjection,
} from '@host/types/assistant/trace';

const version = (value: string) => BigInt(value);
const terminal = (block: AssistantTraceBlock) =>
  ['succeeded', 'failed', 'interrupted', 'unknown', 'cancelled'].includes(block.status);
const encoder = new TextEncoder();
const preview = (text: string) =>
  new TextDecoder().decode(encoder.encode(text).subarray(0, 16 * 1024), { stream: true });

function drainTraceDeltas(old: AssistantTraceBlock, pending: AssistantTraceDelta[]): [AssistantTraceBlock, AssistantTraceDelta[]] {
  const block = { ...old, channels: { ...old.channels } };
  const remaining: AssistantTraceDelta[] = [];
  for (const delta of [...pending].sort((a, b) => a.channel.localeCompare(b.channel) || a.offset - b.offset)) {
    const channel = block.channels[delta.channel] ?? { preview: '', offset: 0, total_bytes: 0, truncated: false };
    if (delta.offset < channel.total_bytes) continue;
    if (delta.offset !== channel.total_bytes) { remaining.push(delta); continue; }
    const reasoning = delta.channel === 'reasoning';
    let text = channel.preview;
    if (reasoning) text += delta.delta;
    // 工具日志的前缀一旦截断，后续字符不能填入被截掉的 UTF-8 字符位置。
    else if (!channel.truncated) text = preview(text + delta.delta);
    const total = delta.offset + encoder.encode(delta.delta).byteLength;
    block.channels[delta.channel] = { ...channel, preview: text, total_bytes: total, truncated: !reasoning && total > encoder.encode(text).byteLength };
    if (version(delta.block_version) > version(block.block_version)) block.block_version = delta.block_version;
    block.updated_at = delta.created_at;
  }
  return [block, remaining];
}

function mergeTraceBlock(state: AssistantTraceProjection, block: AssistantTraceBlock) {
  const old = state.traceBlocks[block.block_id];
  if (old && (version(old.block_version) > version(block.block_version) || (terminal(old) && !terminal(block)))) return;
  // 实时思考快照只更新状态，不能覆盖已收到的正文。
  if (block.kind === 'reasoning' && !block.channels.reasoning?.preview) {
    block = { ...block, channels: old?.channels ?? {} };
  }
  const pending = (state.traceDeltas[block.block_id] ?? []).filter(
    delta => !terminal(block) && version(delta.block_version) > version(block.block_version),
  );
  [state.traceBlocks[block.block_id], state.traceDeltas[block.block_id]] = drainTraceDeltas(block, pending);
}

export function mergeTraceBlocks<T extends AssistantTraceProjection>(state: T, items: AssistantTraceBlock[]): T {
  if (!items.length) return state;
  const next = { ...state, traceBlocks: { ...state.traceBlocks }, traceDeltas: { ...state.traceDeltas } };
  for (const block of items) mergeTraceBlock(next, block);
  return next;
}

export function applyTraceEvents<T extends AssistantTraceProjection>(state: T, events: readonly AgentEvent[]): T {
  let next = state;
  function writable() {
    if (next === state) next = { ...state, traceBlocks: { ...state.traceBlocks }, traceDeltas: { ...state.traceDeltas } };
    return next;
  }
  for (const event of events) {
    const p = event.payload;
    if (typeof p.block_id !== 'string' || typeof p.block_version !== 'string' || !/^\d+$/.test(p.block_version)) continue;
    if (event.event_type === 'trace.block') {
      if (p.run_id === event.run_id && typeof p.execution_scope_id === 'string' && typeof p.title === 'string')
        mergeTraceBlock(writable(), p as unknown as AssistantTraceBlock);
      continue;
    }
    const old = next.traceBlocks[p.block_id];
    if (!old || terminal(old) || old.run_id !== event.run_id || old.execution_scope_id !== p.execution_scope_id ||
        typeof p.channel !== 'string' || typeof p.delta !== 'string' || typeof p.offset !== 'number' || p.offset < 0) continue;
    const incoming = p as unknown as AssistantTraceDelta;
    const current = old.channels[incoming.channel];
    if (incoming.offset < (current?.total_bytes ?? 0)) continue;
    // 同一 flush 可更新多个通道；按服务端字节位置去重，版本不由 JS 字符串长度推算。
    const pending = next.traceDeltas[old.block_id] ?? [];
    if (pending.some(delta => delta.channel === incoming.channel && delta.offset === incoming.offset)) continue;
    const [block, remaining] = drainTraceDeltas(old, [...pending, incoming]);
    let bytes = 0;
    writable().traceBlocks[block.block_id] = block;
    next.traceDeltas[block.block_id] = remaining.filter((delta, index) => {
      bytes += encoder.encode(delta.delta).byteLength;
      return index < 128 && bytes <= 16 * 1024;
    });
  }
  return next;
}
