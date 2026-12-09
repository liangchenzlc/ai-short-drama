import { ReasoningBlock } from '@host/features/assistant/messages/ReasoningBlock';
import {
  activityStatus,
  activityTool,
  formatDuration,
  generationSubmitTool,
  generationWaitTool,
  groupProcessBlocks,
  imagePrimaryTool,
  imageResultRefs,
  traceChildren,
  traceStatus,
  traceTargetText,
} from '@host/features/assistant/messages/trace-presentation';
import type { TraceBlockProps } from '@host/types/assistant/messages/trace';
import type { AssistantTraceBlock as Block } from '@host/types/assistant/trace';
import { ToolTraceVisibility as Visibility } from '@host/types/assistant/trace';
import {
  BookOpen,
  Check,
  ChevronRight,
  Clock3,
  FilePenLine,
  FileText,
  FolderOpen,
  GitBranch,
  LoaderCircle,
  Search,
  Terminal,
  Wrench,
  XCircle,
} from 'lucide-react';
import { useState } from 'react';

function messageError(block?: Block, operation?: TraceBlockProps['operation']) {
  const error = block?.error ?? operation?.error;
  if (!error) return '';
  if (typeof error.message === 'string' && error.message.trim()) return error.message.trim();
  if (error.code === 'invalid_tool_arguments') return '参数格式有误，未保存。';
  return '';
}

function StepIcon({ kind, tool, status }: { kind: string; tool: string; status: string }) {
  const common = { size: 14, className: 'traceStepIcon', 'aria-hidden': true as const };
  if (status === 'running') return <LoaderCircle {...common} className="traceStepIcon isSpinning" />;
  if (status === 'failed' || status === 'conflict') return <XCircle {...common} />;
  if (status === 'waiting_input' || status === 'waiting_media' || kind === 'wait') {
    return <Clock3 {...common} />;
  }
  if (kind === 'skill') return <BookOpen {...common} />;
  if (kind === 'subtask') return <GitBranch {...common} />;
  if (tool === 'execute') return <Terminal {...common} />;
  if (tool === 'ls') return <FolderOpen {...common} />;
  if (tool === 'glob' || tool === 'grep') return <Search {...common} />;
  if (tool === 'read_file' || tool.includes('read_')) return <FileText {...common} />;
  if (tool === 'write_file' || tool === 'edit_file' || tool.includes('edit_')) {
    return <FilePenLine {...common} />;
  }
  if (status === 'succeeded') return <Check {...common} />;
  return <Wrench {...common} />;
}

export function ReadActivityGroup({
  items,
  blocks,
  conversationId,
  expandedItems,
  onExpandedChange,
}: {
  items: readonly Block[];
  blocks: readonly Block[];
  conversationId: string;
  expandedItems: ReadonlySet<string>;
  onExpandedChange: (ids: readonly string[], expanded: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const totalMs = items.reduce((sum, item) => sum + (item.duration_ms ?? 0), 0);
  const duration = totalMs > 0 ? formatDuration(totalMs) : '';

  return (
    <div className="traceReadGroup" data-expanded={open}>
      <button
        type="button"
        className="traceStepRow isExpandable"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <FileText size={14} className="traceStepIcon" aria-hidden="true" />
        <span className="traceStepAction">查看工作区</span>
        <span className="traceStepTarget">{items.length} 项内容</span>
        {duration ? <span className="traceDuration">{duration}</span> : null}
        <ChevronRight className="traceChevron" size={14} aria-hidden="true" />
      </button>
      <div className="traceDisclosure" data-expanded={open} aria-hidden={!open}>
        <div className="traceDisclosureClip">
          <div className="traceNestedList">
            {items.map((item) => (
              <AssistantTraceBlock
                key={item.block_id}
                block={item}
                blocks={blocks}
                conversationId={conversationId}
                expandedItems={expandedItems}
                onExpandedChange={onExpandedChange}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function WorkbenchReadSummary({ count }: { count: number }) {
  return (
    <span className="traceStepRow">
      <FileText size={14} className="traceStepIcon" aria-hidden="true" />
      <span className="traceStepAction">查看工作区</span>
      <span className="traceStepTarget">{count} 项内容</span>
    </span>
  );
}

function imageSummary(images: readonly Record<string, unknown>[]) {
  const count = images.reduce((total, ref) => total + Number(ref.generated_count), 0);
  if (!count) return '';
  const adopted = images.filter((ref) => ref.adopted === true || ref.status === 'adopted').length;
  return `已保存 ${count} 张图片${adopted === images.length ? '，已设为主图' : adopted ? `，${adopted} 组已设为主图` : ''}`;
}

function Activity(props: TraceBlockProps & { blocks?: readonly Block[] }) {
  const block = props.block;
  const operation = props.operation;
  const status = activityStatus(block, operation);
  const id = block?.block_id ?? operation?.id ?? '';
  const kind = block?.kind ?? 'tool';
  const tool = activityTool(block, operation);
  const expansionId = `trace:${block?.run_id ?? operation?.run_id}:${id}`;
  const isOpen = props.expandedItems.has(expansionId);

  if (block && block.kind !== 'reasoning' && block.trace_visibility === Visibility.HIDDEN) {
    return null;
  }

  const action = block?.action || operation?.action || operation?.label || '执行操作';
  const target = block ? traceTargetText(block) : (operation?.target?.display_name ?? '');
  const imageResults =
    tool === generationWaitTool || tool === generationSubmitTool
      ? imageResultRefs(block, operation)
      : [];
  const images = imageSummary(imageResults);
  const inReview = imageResults.some((ref) => ref.status === 'needs_review');
  const incomplete = imageResults.some((ref) =>
    ['partial', 'failed', 'cancelled'].includes(String(ref.status)),
  );
  const reconciling = tool === generationSubmitTool && ['reconciling', 'unknown'].includes(status);
  const summary = [
    images || block?.summary || operation?.summary,
    reconciling || inReview ? '结果核实中' : '',
  ]
    .filter(Boolean)
    .join(' · ');

  let badge = '';
  if (inReview) badge = '待核实';
  else if (incomplete) badge = images ? '部分完成' : '未完成';
  else if (tool === generationSubmitTool && status === 'succeeded' && !images) badge = '已提交';
  else if (tool === imagePrimaryTool && status === 'succeeded') badge = '已设主图';
  else if (status !== 'succeeded' && status !== 'running') badge = traceStatus(status);

  const error = ['failed', 'conflict'].includes(status) ? messageError(block, operation) : '';
  const children = block?.kind === 'subtask' ? traceChildren(block, props.blocks ?? []) : [];
  const groupedChildren = children.length ? groupProcessBlocks(children) : [];
  const duration = status !== 'running' ? formatDuration(block?.duration_ms) : '';

  const logs = block
    ? (block.kind === 'sandbox'
        ? ['stdout', 'stderr']
        : error
          ? ['output', 'input']
          : []
      ).flatMap((name) => {
        const channel = block.channels[name];
        return channel?.preview ? [{ name, channel }] : [];
      })
    : [];

  const expandable = logs.length > 0 || groupedChildren.length > 0;
  const imageReceipt = tool === generationWaitTool && imageResults.length > 0;

  const rowInner = (
    <>
      <StepIcon kind={kind} tool={tool} status={status} />
      {!imageReceipt ? <span className="traceStepAction">{action}</span> : null}
      {!imageReceipt && target ? <span className="traceStepTarget">{target}</span> : null}
      {summary ? <span className="traceStepSummary">{summary}</span> : null}
      {children.length > 0 ? <span className="traceStepCount">{children.length} 步</span> : null}
      {badge ? (
        <span className="traceStepBadge" data-status={status}>
          {badge}
        </span>
      ) : null}
      {duration ? <span className="traceDuration">{duration}</span> : null}
      {expandable ? <ChevronRight className="traceChevron" size={14} aria-hidden="true" /> : null}
    </>
  );

  return (
    <div className="traceStep" data-status={status} data-expanded={isOpen}>
      {expandable ? (
        <button
          type="button"
          className="traceStepRow isExpandable"
          aria-expanded={isOpen}
          onClick={() => props.onExpandedChange([expansionId], !isOpen)}
        >
          {rowInner}
        </button>
      ) : (
        <div className="traceStepRow">{rowInner}</div>
      )}
      {error ? <p className="traceStepError">{error}</p> : null}
      {expandable ? (
        <div className="traceDisclosure" data-expanded={isOpen} aria-hidden={!isOpen}>
          <div className="traceDisclosureClip">
            <div className="traceStepDetails">
              {logs.map(({ name, channel }) => (
                <pre
                  className="traceLogPre"
                  key={name}
                  tabIndex={isOpen ? 0 : -1}
                  aria-label={name === 'stderr' ? '错误输出' : name === 'input' ? '调用参数' : '执行输出'}
                >
                  {channel.preview}
                  {channel.truncated ? '\n（内容较长，已截取）' : ''}
                </pre>
              ))}
              {groupedChildren.length > 0 ? (
                <div className="traceNestedList" aria-label="子任务轨迹">
                  {groupedChildren.map((group) =>
                    group.kind === 'reasoningGroup' ? (
                      <ReasoningBlock key={group.key} items={group.items} />
                    ) : group.kind === 'readGroup' ? (
                      <ReadActivityGroup
                        key={group.key}
                        items={group.items}
                        blocks={props.blocks ?? []}
                        conversationId={props.conversationId}
                        expandedItems={props.expandedItems}
                        onExpandedChange={props.onExpandedChange}
                      />
                    ) : (
                      <AssistantTraceBlock
                        key={group.key}
                        block={group.block}
                        blocks={props.blocks ?? []}
                        conversationId={props.conversationId}
                        expandedItems={props.expandedItems}
                        onExpandedChange={props.onExpandedChange}
                      />
                    ),
                  )}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function AssistantTraceBlock(props: TraceBlockProps & { blocks?: readonly Block[] }) {
  if (props.block?.kind === 'reasoning') {
    return <ReasoningBlock block={props.block} autoExpand={props.autoExpandReasoning} />;
  }
  return <Activity {...props} />;
}
