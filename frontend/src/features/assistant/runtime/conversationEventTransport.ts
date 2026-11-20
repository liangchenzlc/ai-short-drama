import { http } from '@host/api/http';
import { parseAgentEvent, sseControl, takeSseFrames } from '@host/features/assistant/runtime/agent-events';
import type { AgentEvent } from '@host/types/assistant/engine';

type Listener = {
  cursor: number;
  event: (event: AgentEvent) => void;
  state?: (state: 'connecting' | 'live' | 'reconnecting', message: string) => void;
  reconcile?: () => void;
  resync: () => void;
  accessEnded: () => void;
};
type Channel = {
  accountId: string;
  conversationId: string;
  cursor: number;
  listeners: Set<Listener>;
  controller: AbortController | null;
  timer?: ReturnType<typeof setTimeout>;
  state: 'connecting' | 'live' | 'reconnecting';
};
const channels = new Map<string, Channel>();

/** Chat and workbench retain one network connection with independent consumer cursors. */
export function subscribeConversationEvents(accountId: string, conversationId: string, cursor: number, callbacks: Omit<Listener, 'cursor'>) {
  const key = `${accountId}:${conversationId}`;
  let channel = channels.get(key);
  const listener: Listener = { ...callbacks, cursor };
  if (!channel) {
    channel = { accountId, conversationId, cursor, listeners: new Set(), controller: null, state: 'connecting' };
    channels.set(key, channel);
  }
  channel.listeners.add(listener);
  listener.state?.(channel.state, '');
  if (!channel.controller || channel.controller.signal.aborted || cursor < channel.cursor) restart(channel);
  const retained = channel;
  return {
    seek(next: number) { listener.cursor = next; restart(retained); },
    resume() { if (!retained.controller || retained.controller.signal.aborted) restart(retained); },
    release() {
      retained.listeners.delete(listener);
      if (retained.listeners.size) return;
      retained.controller?.abort(); clearTimeout(retained.timer); channels.delete(key);
    },
  };
}

function restart(channel: Channel) {
  channel.controller?.abort(); clearTimeout(channel.timer);
  if (!channel.listeners.size) return;
  channel.cursor = Math.min(...[...channel.listeners].map(listener => listener.cursor));
  const controller = new AbortController();
  channel.controller = controller;
  void connect(channel, controller, 0);
}

async function connect(channel: Channel, controller: AbortController, attempt: number): Promise<void> {
  if (controller.signal.aborted || !channel.listeners.size) return;
  channel.state = attempt ? 'reconnecting' : 'connecting';
  channel.listeners.forEach(listener => listener.state?.(channel.state, ''));
  const base = String(http.defaults.baseURL ?? '/api/v1').replace(/\/$/, '');
  const request = new AbortController();
  const abortRequest = () => request.abort();
  controller.signal.addEventListener('abort', abortRequest, { once: true });
  try {
    const response = await fetch(`${base}/assistant/global/conversations/${encodeURIComponent(channel.conversationId)}/events?cursor=${channel.cursor}`, {
      signal: request.signal, credentials: 'include', headers: { Accept: 'text/event-stream' },
    });
    if (controller.signal.aborted) return;
    if ([401, 403, 404].includes(response.status)) {
      if (response.status === 401) window.dispatchEvent(new Event('session-expired'));
      channel.listeners.forEach(listener => listener.accessEnded());
      controller.abort(); return;
    }
    if (response.status === 409) { resync(channel, controller); return; }
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
    channel.state = 'live';
    channel.listeners.forEach(listener => { listener.state?.('live', ''); if (attempt) listener.reconcile?.(); });
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = '';
    while (!controller.signal.aborted) {
      const idleTimer = setTimeout(abortRequest, 45_000);
      const chunk = await reader.read().finally(() => clearTimeout(idleTimer));
      buffer += decoder.decode(chunk.value, { stream: !chunk.done });
      const frames = takeSseFrames(buffer); buffer = frames.rest;
      for (const frame of frames.frames) {
        const control = sseControl(frame);
        if (control === 'access-ended') { channel.listeners.forEach(listener => listener.accessEnded()); controller.abort(); return; }
        if (control === 'resync') { resync(channel, controller); return; }
        if (control === 'retry') throw new Error('服务端暂时无法推送');
        const event = parseAgentEvent(frame);
        if (!event || event.seq <= channel.cursor) continue;
        if (event.seq !== channel.cursor + 1) { resync(channel, controller); return; }
        channel.cursor = event.seq;
        for (const listener of [...channel.listeners]) {
          if (event.seq <= listener.cursor) continue;
          listener.cursor = event.seq; listener.event(event);
        }
      }
      if (chunk.done) break;
    }
  } catch (cause) {
    if (controller.signal.aborted) return;
    const message = cause instanceof Error ? cause.message : '网络异常';
    channel.listeners.forEach(listener => listener.state?.('reconnecting', `对话连接暂不可用，正在按已读位置重试（${message}）。`));
  } finally {
    controller.signal.removeEventListener('abort', abortRequest);
    request.abort();
  }
  if (controller.signal.aborted) return;
  channel.state = 'reconnecting';
  channel.listeners.forEach(listener => { listener.state?.('reconnecting', '对话连接已断开，正在重新连接。'); listener.reconcile?.(); });
  channel.timer = setTimeout(() => void connect(channel, controller, attempt + 1), Math.min(10_000, 1500 * (attempt + 1)));
}

function resync(channel: Channel, controller: AbortController) {
  controller.abort();
  channel.listeners.forEach(listener => listener.resync());
}
