import { BusyButton } from '@host/shared/ui/busyButton';
import { StoryboardResultPreview } from '@host/features/creation/storyboard/history/StoryboardResultPreview';
import { taskLabel } from '@host/features/generations/presentation/presentation';
import { Dialog } from '@host/shared/ui/Dialog';
import { LazyLoadMore } from '@host/shared/ui/LazyLoadMore';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { StoryboardHistoryProps } from '@host/types/creation/storyboard/history/views';
import { Button, Skeleton } from 'antd';
import { ArrowLeft, Clapperboard, RefreshCw } from 'lucide-react';
import './storyboardHistory.css';

export function StoryboardHistory({ projectId, busy, candidate, setCandidate, readOnly, loading, loadError, hasPage,
  message, setMessage, applyResult, tasksLoading, tasks, tasksError, setTaskRevision, tasksLoaded, setTaskDetailId,
  tasksTotal, loadMoreTasks, setActionsOrigin, setHistoryOpen }: StoryboardHistoryProps) {
  function close() { setActionsOrigin(null); setHistoryOpen(false); setCandidate(null); }
  return <Dialog title="分镜拆分记录" className="storyboardHistoryDialog storyboardSplitHistory standard-creation-dialog" canClose={!busy} onClose={close}>
    {tasksError && <StudioFeedback type="error" message={tasksError} action={<Button onClick={() => setTaskRevision((value) => value + 1)}>重新读取</Button>} />}
    {candidate ? <>
      <div className="storyboardHistoryToolbar"><Button type="text" icon={<ArrowLeft size={14} />} onClick={() => setCandidate(null)}>返回记录</Button></div>
      <StoryboardResultPreview key={candidate.generation_id} projectId={projectId} generationId={candidate.generation_id}
        busy={busy} disabled={readOnly || loading || !!loadError || !hasPage} error={message} onApply={(mode) => void applyResult(mode)} />
    </> : <>
      <div className="storyboardHistoryToolbar"><span>{tasksTotal} 条记录</span><BusyButton type="text" loading={tasksLoading}
        icon={<RefreshCw size={14} />} onClick={() => setTaskRevision((value) => value + 1)}>刷新</BusyButton></div>
      <div className="storyboardHistoryScroll">
        {tasksLoading && !tasks.length && <Skeleton active paragraph={{ rows: 5 }} />}
        {tasksLoaded && !tasksLoading && !tasksError && !tasks.length && <div className="storyboardHistoryEmpty"><Clapperboard size={24} strokeWidth={1.5} /><span>暂无拆分记录</span></div>}
        {tasks.map((task) => <article className="storyboardHistoryTask" key={task.generation_id}>
          <div><strong>{task.config?.name || '正文拆分'}</strong><time dateTime={task.created_at}>{new Date(task.created_at).toLocaleString('zh-CN')}</time></div>
          <span className={'shotTaskState is' + task.status}>{taskLabel(task)}</span>
          <Button type="text" onClick={() => {
            if (task.status === 'succeeded') { setMessage(''); setCandidate(task); }
            else setTaskDetailId(task.generation_id);
          }}>{task.status === 'succeeded' ? '查看分镜' : '查看任务'}</Button>
          {task.error && <p>{task.error.message}</p>}
        </article>)}
        <LazyLoadMore hasMore={tasks.length < tasksTotal} loading={tasksLoading} error={tasksError} onLoad={() => void loadMoreTasks()} />
      </div>
    </>}
    <div className="production-dialog-footer"><Button disabled={busy} onClick={close}>关闭</Button></div>
  </Dialog>;
}
