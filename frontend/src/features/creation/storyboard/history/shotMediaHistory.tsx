import { BusyButton } from '@host/shared/ui/busyButton';
import { taskLabel } from '@host/features/generations/presentation/presentation';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { GenerationSummary } from '@host/types/generations/api';
import { Button, Skeleton, Tabs } from 'antd';
import { History, RefreshCw } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import './storyboardHistory.css';

export function ShotMediaHistory({ title, mediaLabel, busy, loading, error, tasks, hasMoreTasks, onMoreTasks,
  onTask, onRefresh, onClose, renderMedia }: {
  title: string;
  mediaLabel: string;
  busy: boolean;
  loading: boolean;
  error: string;
  tasks: GenerationSummary[];
  hasMoreTasks: boolean;
  onMoreTasks: () => Promise<void>;
  onTask: (id: string) => void;
  onRefresh: () => void;
  onClose: () => void;
  renderMedia: (revision: number) => ReactNode;
}) {
  const [revision, setRevision] = useState(0);
  return <Dialog title={title} className="storyboardHistoryDialog standard-creation-dialog" canClose={!busy} onClose={onClose}>
    {error && <StudioFeedback type="error" message={error} />}
    <Tabs className="storyboardHistoryTabs" tabBarExtraContent={<BusyButton type="text" loading={loading} icon={<RefreshCw size={14} />}
      onClick={() => { setRevision((value) => value + 1); onRefresh(); }}>刷新</BusyButton>}
      items={[{ key: 'media', label: mediaLabel, children: renderMedia(revision) }, { key: 'tasks', label: '生成任务', children: <>
        {loading && !tasks.length ? <Skeleton active paragraph={{ rows: 4 }} /> : !tasks.length ? <div className="storyboardHistoryEmpty"><History size={24} strokeWidth={1.5} /><span>暂无生成任务</span></div> :
          tasks.map((task) => <article className="storyboardHistoryTask" key={task.generation_id}>
            <div><strong>{task.config?.name || '生成任务'}</strong><time dateTime={task.created_at}>{new Date(task.created_at).toLocaleString('zh-CN')}</time></div>
            <span className={'shotTaskState is' + task.status}>{taskLabel(task)}</span>
            <Button type="text" title={`任务 ${task.generation_id}`} onClick={() => onTask(task.generation_id)}>查看任务</Button>
            {task.error && <p>{task.error.message}</p>}
          </article>)}
        {hasMoreTasks && <BusyButton className="storyboardHistoryMore" loading={loading} onClick={() => void onMoreTasks()}>加载更多</BusyButton>}
      </> }]} />
    <div className="production-dialog-footer"><Button onClick={onClose} disabled={busy}>关闭</Button></div>
  </Dialog>;
}
