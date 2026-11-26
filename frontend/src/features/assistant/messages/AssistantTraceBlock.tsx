import { ReasoningBlock } from '@host/features/assistant/messages/ReasoningBlock';
import { activityStatus, activityTool, generationSubmitTool, generationWaitTool, imagePrimaryTool, imageResultRefs, isSavedWorkspaceRead, traceChildren, traceStatus, traceTitle } from '@host/features/assistant/messages/trace-presentation';
import type { TraceBlockProps } from '@host/types/assistant/messages/trace';
import type { AssistantTraceBlock as Block } from '@host/types/assistant/trace';
import { ToolTraceVisibility as Visibility } from '@host/types/assistant/trace';
import { BookOpen, Clock3, GitBranch, Terminal, Wrench } from 'lucide-react';
import { useEffect, useState } from 'react';

function messageError(block?: Block, operation?: TraceBlockProps['operation']) {
  const error = operation?.error ?? block?.error;
  if (error?.code === 'invalid_tool_arguments') return '这一步的内容格式有误，没有保存。';
  return error && typeof error.message === 'string' ? error.message : '';
}

function titleFor(block?: Block, operation?: TraceBlockProps['operation']) {
  if (block) return traceTitle(block);
  const action = operation?.action || operation?.label || '执行创作操作';
  const target = operation?.target;
  return target?.kind === 'command' ? action : target ? `${action}《${target.display_name}》` : action;
}

function ActivityIcon({ kind }: { kind: string }) {
  const common = { size: 16, 'aria-hidden': true as const };
  if (kind === 'skill') return <BookOpen {...common} />;
  if (kind === 'sandbox') return <Terminal {...common} />;
  if (kind === 'subtask') return <GitBranch {...common} />;
  if (kind === 'wait') return <Clock3 {...common} />;
  return <Wrench {...common} />;
}

export function WorkbenchReadSummary({ count }: { count: number }) {
  return <span className="assistant-trace-row">
    <ActivityIcon kind="tool" />
    <span className="assistant-trace-title">读取工作台内容 · {count} 次</span>
  </span>;
}

function imageSummary(images: readonly Record<string, unknown>[]) {
  const count = images.reduce((total, ref) => total + Number(ref.generated_count), 0);
  if (!count) return '';
  const adopted = images.filter(ref => ref.adopted === true || ref.status === 'adopted').length;
  return `已保存 ${count} 张图片${adopted === images.length ? '，已设为主图' : adopted ? `，${adopted} 组已设为主图` : '，未设为主图'}`;
}

function Activity(props: TraceBlockProps & { blocks?: readonly Block[] }) {
  const block = props.block;
  const operation = props.operation;
  const status = activityStatus(block, operation);
  const id = block?.block_id ?? operation?.id ?? '';
  const kind = block?.kind ?? 'tool';
  const expansionId = `sandbox:${block?.run_id ?? operation?.run_id}:${id}`;
  const isRunning = status === 'running';
  const [shown, setShown] = useState(!isRunning);
  useEffect(() => {
    if (!isRunning) {
      setShown(true);
      return;
    }
    setShown(false);
    const timer = setTimeout(() => setShown(true), 200);
    return () => clearTimeout(timer);
  }, [id, isRunning]);

  if (!shown || (block && block.kind !== 'reasoning' && block.trace_visibility === Visibility.HIDDEN))
    return null;
  const title = titleFor(block, operation);
  const tool = activityTool(block, operation);
  const imageResults = tool === generationWaitTool || tool === generationSubmitTool ? imageResultRefs(block, operation) : [];
  const images = imageSummary(imageResults);
  const inReview = imageResults.some(ref => ref.status === 'needs_review');
  const incomplete = imageResults.some(ref => ['partial', 'failed', 'cancelled'].includes(String(ref.status)));
  const reconciling = tool === generationSubmitTool && ['reconciling', 'unknown'].includes(status);
  const summary = [
    images || block?.summary || operation?.summary,
    reconciling || inReview ? '请查看原生成任务，无需重新提交。' : '',
  ].filter(Boolean).join(' ');
  let receiptStatus = traceStatus(status);
  if (inReview) receiptStatus = '结果待核实';
  else if (incomplete)
    receiptStatus = images ? '部分完成' : '未完成';
  else if (tool === generationSubmitTool && status === 'succeeded' && !images) receiptStatus = '已提交';
  else if (tool === imagePrimaryTool && status === 'succeeded') receiptStatus = '已设为主图';
  const error = ['failed', 'conflict'].includes(status) ? messageError(block, operation) : '';
  const children = block?.kind === 'subtask' ? traceChildren(block, props.blocks ?? []) : [];
  const reads = children.filter(child => isSavedWorkspaceRead(child));
  const logs = block?.kind === 'sandbox'
    ? ['stdout', 'stderr'].flatMap((name) => {
        const channel = block.channels[name];
        return channel?.preview ? [{ name, channel }] : [];
      })
    : [];
  const imageReceipt = tool === generationWaitTool && imageResults.length > 0;
  const showSavedOnly = imageReceipt && status === 'succeeded' && !inReview && !incomplete && !!images;
  const row = (
    <>
      <span className="assistant-trace-row">
        <ActivityIcon kind={kind} />
        {!imageReceipt && <span className="assistant-trace-title">{title}</span>}
        {!showSavedOnly && <span className="assistant-trace-status" data-status={status} aria-live="polite">
          {receiptStatus}
        </span>}
        {summary ? <span className="assistant-trace-summary" role={showSavedOnly ? 'status' : undefined}>{summary}</span> : null}
      </span>
      {error && <span className="assistant-trace-error">{error}</span>}
    </>
  );
  const childRows = children.length ? (
    <div className="assistant-subtask-children" aria-label="子任务轨迹">
      {reads.length > 1 && <WorkbenchReadSummary count={reads.length} />}
      {children.filter(child => reads.length < 2 || !isSavedWorkspaceRead(child)).map((child) => (
        <AssistantTraceBlock
          key={child.block_id}
          block={child}
          blocks={props.blocks ?? []}
          conversationId={props.conversationId}
          autoExpandReasoning={props.autoExpandReasoning}
          expandedItems={props.expandedItems}
          onExpandedChange={props.onExpandedChange}
        />
      ))}
    </div>
  ) : null;
  return logs.length ? (
    <details className="assistant-trace-block assistant-sandbox-activity" data-status={status}
      open={props.expandedItems.has(expansionId)}
      onToggle={event => props.onExpandedChange([expansionId], event.currentTarget.open)}>
      <summary>{row}</summary>
      <div className="assistant-sandbox-details">
        {logs.map(({ name, channel }) => (
          <pre className="assistant-trace-log" key={name} tabIndex={0} aria-label={name === 'stderr' ? '错误输出' : '执行输出'}>
            {channel.preview}{channel.truncated ? '\n内容较长，已截取' : ''}
          </pre>
        ))}
        {childRows}
      </div>
    </details>
  ) : <div className="assistant-trace-block" data-status={status}>{row}{childRows}</div>;
}

export function AssistantTraceBlock(props: TraceBlockProps & { blocks?: readonly Block[] }) {
  if (props.block?.kind === 'reasoning') return <ReasoningBlock block={props.block} autoExpand={props.autoExpandReasoning} />;
  return <Activity {...props} />;
}
