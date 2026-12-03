import { AgentTimeline } from '@host/features/assistant/messages/AgentTimeline';
import { AssistantLoading } from '@host/features/assistant/messages/AssistantLoading';
import { AssistantLocalMessage, hasDiscussionHistory } from '@host/features/assistant/messages/AssistantMessage';
import { AssistantWelcome } from '@host/features/assistant/messages/AssistantWelcome';
import { activityStatus, generationSubmitTool, isProductOutcome } from '@host/features/assistant/messages/trace-presentation';
import type { AssistantTranscriptProps } from '@host/types/assistant/messages/transcript';
import { Button, Skeleton } from 'antd';
import { X } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';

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
  directorHistory,
  isStarting,
  setHistoryRequest,
  onCancelQueued,
  localMessage,
  onRetryMessage,
  onCountDecision,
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
  const waiting = useDelayed(runtime.run?.status !== 'queued' && !!runtime.run?.wait_summary, 8000);
  const stalled = useDelayed(runtime.run?.status === 'queued', 20000);
  const reconnecting = useDelayed(runtime.connection === 'reconnecting' && !runtime.error, 3000);
  const awaitingReply = active && !stopping && runtime.run?.status !== 'waiting_input' &&
    !runtime.streamingParts.some(part => part.text.trim()) && !runtime.messages.some(message =>
      message.role === 'assistant' && message.run_id === runtime.run?.id && message.kind !== 'notice' && message.content.trim());
  const imageWaitLabel = checkingImages ? (submitted ? '正在核对图片设置' : '正在核对图片设置，尚未提交生图') : undefined;
  const replyStatus = awaitingReply ? <AssistantLoading label={imageWaitLabel} />
    : imageWaitLabel && <p className="ai-assistant-meta" role="status">{imageWaitLabel}</p>;
  const lastMessage = runtime.messages.at(-1);
  const countRequest = lastMessage?.role === 'assistant' && lastMessage.references.find(ref => ref.type === 'count_confirmation')?.request_id;
  const lastStream = runtime.streamingParts.at(-1);
  const questionsKey = runtime.pendingQuestions.map(item => `${item.operation_id}:${item.status}`).join(',');
  const transcript = useRef<HTMLDivElement>(null);
  const showBubbles = !runtime.loading && (runtime.messages.length > 0 || active || runtime.traceBlocks.length > 0);
  useEffect(() => {
    const node = transcript.current;
    if (!node) return;
    const observer = new ResizeObserver(() => {
      if (pinned.current) node.scrollTop = node.scrollHeight;
    });
    observer.observe(node);
    const bubbles = node.querySelector('.ai-assistant-bubbles');
    if (bubbles) observer.observe(bubbles);
    return () => observer.disconnect();
  }, [pinned, showBubbles]);
  const queuedActions = new Map<string, ReactNode>();
  const lastUserByTask = new Map(runtime.messages.flatMap(message => message.role === 'user' && message.task_id
    ? [[message.task_id, message.id] as const] : []));
  const unmatchedActions = runtime.queuedRuns.flatMap(run => {
    const goal = runtime.tasks.find(task => task.id === run.task_id)?.goal;
    const label = goal ? `取消排队：${goal}` : '取消排队';
    const action = <Button type="text" size="small" className="assistantQueueCancel"
      disabled={controlsBlocked || !run.task_id} aria-label={label} title={label}
      icon={<X size={14} aria-hidden="true" />} onClick={() => onCancelQueued(run)} />;
    const id = run.task_id && lastUserByTask.get(run.task_id);
    if (!id || queuedActions.has(id)) return [<div key={run.id}>
      <span className="ai-assistant-queue-goal" title={goal}>{goal}</span>{action}
    </div>];
    queuedActions.set(id, action);
    return [];
  });
  const directorMessages = new Map<string, string>();
  if (directorHistory && !runtime.accessEnded) {
    const ids = new Set(runtime.tasks.filter(task => task.director && task.id !== directorHistory.defaultPlanTaskId).map(task => task.id));
    for (const message of runtime.messages) {
      if (message.role === 'user' && message.task_id && ids.delete(message.task_id)) directorMessages.set(message.id, message.task_id);
    }
  }
  const history = setHistoryRequest && runtime.messages.some(hasDiscussionHistory) ? setHistoryRequest : undefined;
  const liveTrace = active ? runtime.traceBlocks : undefined;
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
  }, [localMessage?.text, runtime.messages.length, lastMessage?.id, lastMessage?.event_seq, lastMessage?.row_version, lastStream?.turn, lastStream?.text, liveTrace, resultVersion, checkingImages, runtime.olderLoading, questionsKey, runtime.run?.status, continuing]);
  return (
    <>
      <div
        ref={transcript}
        className="ai-assistant-log"
        aria-label="助手消息"
        tabIndex={isStarting ? undefined : 0}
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
        ) : isStarting || runtime.accessEnded ? (
          <AssistantWelcome accessEnded={runtime.accessEnded} readOnly={readOnly} />
        ) : null}
        {showBubbles ? (
          <AgentTimeline
            messages={runtime.messages} operations={runtime.operations} traceBlocks={runtime.traceBlocks}
            runs={runtime.runs} streamingParts={runtime.streamingParts} currentRun={runtime.run ?? undefined}
            expandedItems={expandedItems} onExpandedChange={onExpandedChange} replyStatus={replyStatus}
            conversationId={conversationId} layout={layout} readOnly={readOnly}
            historyDisabled={!!history && (contextDisabled || runtime.loading || runtime.accessEnded)}
            onHistory={history ? (message, mode) => { if (message.task_id) history({ message, mode }); } : undefined}
            userAction={queuedActions.size ? message => queuedActions.get(message.id) : undefined}
            taskAction={directorMessages.size && directorHistory ? message => {
              const id = directorMessages.get(message.id);
              return id && <Button type="text" size="small" aria-pressed={directorHistory.reviewedDirectorId === id}
                disabled={directorHistory.disabled} onClick={() => directorHistory.onToggle(id)}>查看拍摄计划</Button>;
            } : undefined}
          />
        ) : null}
        {localMessage && <AssistantLocalMessage message={localMessage} retry={onRetryMessage} dismiss={onDismissMessage} />}
        {typeof countRequest === 'string' && !readOnly && !active && <div className="creativeResultRow" aria-label="分集规格确认">
          <Button size="small" type="primary" disabled={!onCountDecision} onClick={() => onCountDecision?.({ request_id: countRequest, choice: 'apply' })}>确认调整</Button>
          <Button size="small" disabled={!onCountDecision} onClick={() => onCountDecision?.({ request_id: countRequest, choice: 'keep' })}>保留现状</Button>
        </div>}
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
          <p className="ai-assistant-meta" role="status">已停止回复。</p>
        )}
        {unmatchedActions.length > 0 && <div className="ai-assistant-queued" aria-label="待处理消息操作">{unmatchedActions}</div>}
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
