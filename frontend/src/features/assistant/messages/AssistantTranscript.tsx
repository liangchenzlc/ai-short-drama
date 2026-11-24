import { Bubble } from '@ant-design/x';
import { timelineBubbles } from '@host/features/assistant/messages/AgentTimeline';
import { AssistantLoading } from '@host/features/assistant/messages/AssistantLoading';
import { AssistantLocalMessage } from '@host/features/assistant/messages/AssistantMessage';
import { AssistantWelcome } from '@host/features/assistant/messages/AssistantWelcome';
import { activityStatus, generationSubmitTool, isProductOutcome } from '@host/features/assistant/messages/trace-presentation';
import type { AssistantTranscriptProps } from '@host/types/assistant/messages/transcript';
import { Button, Skeleton } from 'antd';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

/** 过程状态默认静默；只有持续到阈值才占用一行，避免短动作反复闪现。 */
function useDelayed(active: boolean, delay: number) {
  const [elapsed, setElapsed] = useState(false);
  useEffect(() => {
    if (!active) {
      setElapsed(false);
      return;
    }
    const timer = setTimeout(() => setElapsed(true), delay);
    return () => clearTimeout(timer);
  }, [active, delay]);
  return active && elapsed;
}

export function AssistantTranscript({
  conversationId,
  pinned,
  runtime,
  layout,
  active,
  stopping,
  contextDisabled,
  readOnly,
  controlsBlocked,
  setDraft,
  setHistoryRequest,
  onCancelQueued,
  localMessage,
  onRetryMessage,
  onDismissMessage,
}: AssistantTranscriptProps) {
  const [expandedItems, setExpandedItems] = useState<ReadonlySet<string>>(() => new Set());
  useEffect(() => setExpandedItems(new Set()), [conversationId, runtime.accessEnded]);
  const onExpandedChange = useCallback((ids: readonly string[], expanded: boolean) => {
    setExpandedItems(old => {
      if (ids.every(id => old.has(id) === expanded)) return old;
      const next = new Set(old);
      for (const id of ids) {
        if (expanded) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }, []);
  const [newContent, setNewContent] = useState(false);
  const running = !stopping && runtime.run?.status === 'running';
  const operationsById = useMemo(() => new Map(runtime.operations.map(operation => [operation.id, operation])), [runtime.operations]);
  const resultVersion = useMemo(() => runtime.operations.filter(operation => isProductOutcome(undefined, operation))
    .map(operation => `${operation.id}:${operation.state_version}`).join(','), [runtime.operations]);
  const checkingImages = useDelayed(running && runtime.traceBlocks.some(block =>
    block.run_id === runtime.run?.id && block.target.kind === 'image_generation_settings' &&
    activityStatus(block, operationsById.get(block.operation_id ?? '')) === 'running',
  ), 8000);
  const submitted = checkingImages && runtime.operations.some(operation =>
    operation.run_id === runtime.run?.id && operation.tool_name === generationSubmitTool,
  );
  const continuing = useDelayed(!!(running && (runtime.run?.recovery_states?.length ?? 0) > 0), 8000);
  const waiting = useDelayed(!!runtime.run?.wait_summary, 8000);
  const stalled = useDelayed(runtime.run?.status === 'queued', 20000);
  const reconnecting = useDelayed(runtime.connection === 'reconnecting' && !runtime.error, 3000);
  const lastMessage = runtime.messages.at(-1);
  const lastStream = runtime.streamingParts.at(-1);
  const questionsKey = runtime.pendingQuestions.map(item => `${item.operation_id}:${item.status}`).join(',');
  const transcript = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = transcript.current;
    if (!node) return;
    const observer = new ResizeObserver(() => {
      if (pinned.current) node.scrollTop = node.scrollHeight;
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [pinned]);
  const prepend = useRef<{ height: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const node = transcript.current;
    if (!node) return;
    if (prepend.current) {
      if (runtime.olderLoading) return;
      node.scrollTop = prepend.current.top + node.scrollHeight - prepend.current.height;
      prepend.current = null;
    } else if (pinned.current) node.scrollTop = node.scrollHeight;
    else setNewContent(true);
  }, [localMessage?.text, runtime.messages.length, lastMessage?.id, lastMessage?.event_seq, lastMessage?.row_version, lastStream?.turn, lastStream?.text, resultVersion, checkingImages, runtime.olderLoading, questionsKey, runtime.run?.status, continuing]);
  return (
    <>
      <div
        ref={transcript}
        className="ai-assistant-log"
        aria-label="助手消息"
        tabIndex={0}
        onScroll={(event) => {
          const node = event.currentTarget;
          pinned.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
          if (pinned.current) setNewContent(false);
        }}
      >
        {runtime.messages.length < runtime.total || runtime.hasMoreTasks || runtime.hasMoreTrace ? (
          <Button
            size="small"
            loading={runtime.olderLoading}
            onClick={() => {
              const node = transcript.current;
              if (node)
                prepend.current = {
                  height: node.scrollHeight,
                  top: node.scrollTop,
                };
              if (runtime.messages.length < runtime.total) void runtime.older();
              else if (runtime.hasMoreTrace) void runtime.olderTrace();
              else void runtime.olderTasks();
            }}
          >
            载入更早
          </Button>
        ) : null}
        {runtime.loading && !localMessage ? (
          <Skeleton active title={false} paragraph={{ rows: 5 }} />
        ) : !runtime.messages.length && !localMessage && !active && !runtime.traceBlocks.length ? (
          <AssistantWelcome accessEnded={runtime.accessEnded} readOnly={readOnly} onPick={setDraft} />
        ) : null}
        {(localMessage || (!runtime.loading && (runtime.messages.length > 0 || active || runtime.traceBlocks.length > 0))) ? (
          <Bubble.List
            className="ai-assistant-bubbles"
            autoScroll={false}
            items={[
              ...timelineBubbles({
                messages: runtime.messages,
                expandedItems,
                onExpandedChange,
                operations: runtime.operations,
                traceBlocks: runtime.traceBlocks,
                runs: runtime.runs,
                streamingParts: runtime.streamingParts,
                streamingRunId: runtime.run?.id,
                conversationId,
                layout,
                historyDisabled: contextDisabled || runtime.loading || runtime.accessEnded,
                onHistory:
                  setHistoryRequest
                    ? (message, mode) => {
                        if (message.task_id) setHistoryRequest({ message, mode });
                      }
                    : undefined,
              }),
              ...(localMessage ? [{
                key: 'local-send', role: 'user', placement: 'end' as const, variant: 'borderless' as const,
                className: 'ai-assistant-bubble-user',
                content: <AssistantLocalMessage message={localMessage} retry={onRetryMessage} dismiss={onDismissMessage} />,
              }] : []),
            ]}
          />
        ) : null}
        {active && runtime.run?.status !== 'waiting_input' && (checkingImages || !runtime.streamingParts.length) && (
          <AssistantLoading label={checkingImages ? (submitted ? '正在核对图片设置' : '正在核对图片设置，尚未提交生图') : undefined} />
        )}
        {!stopping && running && runtime.run?.connection_retries?.map((retry) => (
          <div className="ai-assistant-meta" role="status" key={retry.model_call_id}>
            连接超时，正在重试 {retry.retry_no}/{retry.max_retries}
          </div>
        ))}
        {continuing && runtime.run?.recovery_states.map((state) => (
          <div className="ai-assistant-meta" role="status" key={state.scope_id}>
            {state.kind === 'output_continuation' ? '正在继续生成' : '正在整理上下文'}
          </div>
        ))}
        {waiting && !checkingImages && runtime.run?.wait_summary ? (
          <p className="ai-assistant-meta" role="status">{runtime.run.wait_summary.message}</p>
        ) : null}
        {reconnecting && (
          <div className="ai-assistant-connection">
            <AssistantLoading label="正在恢复连接" />
            <Button type="text" size="small" onClick={() => runtime.reconnect()}>
              重新连接
            </Button>
          </div>
        )}
        {stalled && runtime.connection === 'live' && (
          <div className="ai-assistant-connection ai-assistant-stalled" role="status">
            <span>消息已提交，但迟迟未被调度。请确认后端调度进程正在运行。</span>
            <Button size="small" onClick={() => runtime.reconnect()}>
              重新连接
            </Button>
          </div>
        )}
        {runtime.run?.status === 'cancelled' && runtime.run.error?.code === 'agent_stopped' &&
          !runtime.messages.some((message) => message.run_id === runtime.run?.id && message.interrupted) && (
          <p className="ai-assistant-meta" role="status">已停止。已提交的生成仍会保存结果。</p>
        )}
        {runtime.queuedRuns.length > 0 && (
          <div className="ai-assistant-queued" aria-label="排队中的请求">
            {runtime.queuedRuns.map((run) => {
              const goal = runtime.tasks.find((task) => task.id === run.task_id)?.goal;
              return <div key={run.id}>
                <span className="ai-assistant-queue-goal" title={goal}>{goal}</span>
                <Button type="text" size="small" disabled={controlsBlocked || !run.task_id}
                  aria-label={goal ? `取消排队：${goal}` : '取消排队'} onClick={() => onCancelQueued(run)}>
                  取消排队
                </Button>
              </div>;
            })}
          </div>
        )}
      </div>
      {newContent ? (
        <Button
          className="ai-assistant-new-content"
          size="small"
          onClick={() => {
            if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
            pinned.current = true;
            setNewContent(false);
          }}
        >
          查看最新消息
        </Button>
      ) : null}
    </>
  );
}
