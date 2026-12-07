import { isAgentRunActive } from '@host/features/assistant/runtime/agent-navigation';
import type { AssistantTask } from '@host/types/assistant/api';
import type { AgentRun } from '@host/types/assistant/engine';
import { Button } from 'antd';
import { Check, ChevronDown, Circle, LoaderCircle, Minus, Pause, X } from 'lucide-react';
import { useId, useState } from 'react';
import './assistantPlanCard.css';

type AssistantPlanCardProps = {
  task: AssistantTask;
  run: AgentRun | null;
};

const stepIcons = {
  pending: Circle,
  in_progress: LoaderCircle,
  interrupted: Pause,
  done: Check,
  failed: X,
  skipped: Minus,
};
const stepLabels = {
  pending: '待执行',
  in_progress: '执行中',
  interrupted: '已中断',
  done: '已完成',
  failed: '失败',
  skipped: '已跳过',
};

export function AssistantPlanCard({ task, run }: AssistantPlanCardProps) {
  const [closed, setClosed] = useState(false);
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const stepsId = useId();
  const terminal = run ? !isAgentRunActive(run.status)
    : ['succeeded', 'stopped', 'paused_error', 'paused_budget'].includes(task.status);
  const expanded = manualExpanded ?? !terminal;
  const steps = task.plan.steps;
  const done = steps.filter((step) => step.status === 'done').length;
  if (closed || !steps.length) return null;

  return <section className="assistantPlanCard" aria-label="任务计划" data-task-id={task.id}>
    <header className="planTop">
      <button className="planHeader" type="button" aria-expanded={expanded} aria-controls={stepsId}
        onClick={() => setManualExpanded(!expanded)}>
        <span className="planTitle">任务计划</span>
        <span className="planCount" aria-label={`已完成 ${done} 步，共 ${steps.length} 步`}>{done}/{steps.length}</span>
        <ChevronDown className="planChevron" size={14} aria-hidden="true" />
      </button>
      <Button type="text" size="small" aria-label="关闭任务计划" title="隐藏任务计划，不影响运行"
        icon={<X size={14} aria-hidden="true" />} onClick={() => setClosed(true)} />
    </header>
    <div className="planProgress" aria-hidden="true">
      <span style={{ transform: `scaleX(${done / steps.length})` }} />
    </div>
    <div className="planDisclosure" data-expanded={expanded} aria-hidden={!expanded} inert={!expanded}>
      <div className="planClip">
        <ol className="planSteps" id={stepsId} tabIndex={expanded ? 0 : -1} aria-label="计划步骤">
          {steps.map((step, index) => {
            const displayStatus = terminal && step.status === 'in_progress' ? 'interrupted' : step.status;
            const Icon = stepIcons[displayStatus];
            return <li key={index} className="planStep" data-status={displayStatus}
              aria-current={displayStatus === 'in_progress' ? 'step' : undefined}>
              <Icon className="planStepIcon" size={14} aria-hidden="true" />
              <span className="sr-only">{stepLabels[displayStatus]}：</span>
              <span>{step.title}</span>
            </li>;
          })}
        </ol>
      </div>
    </div>
  </section>;
}
