import { ApiError } from '@host/api/http';
import { projectError, projectsApi } from '@host/api/projects/management';
import { useRemotePage } from '@host/features/generations/tasks/useRemotePage';
import { Dialog } from '@host/shared/ui/Dialog';
import type { RecycledProject } from '@host/types/projects/management';
import { Alert, Button, Empty, Pagination, Skeleton } from 'antd';
import { useEffect, useRef, useState } from 'react';

const pageSize = 20;
const archiveDate = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });

type ProjectRecycleDialogProps = { onClose: () => void; onRestored: () => void };

export function ProjectRecycleDialog({ onClose, onRestored }: ProjectRecycleDialogProps) {
  const [offset, setOffset] = useState(0);
  const { data, error, loading, refresh } = useRemotePage(offset, projectsApi.recycleBin);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ message: string; refreshRequired: boolean } | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const body = useRef<HTMLDivElement>(null);
  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  useEffect(() => {
    if (data && !data.items.length && offset && data.total <= offset) {
      setOffset(Math.max(0, Math.ceil(data.total / pageSize) - 1) * pageSize);
    }
  }, [data, offset]);

  async function restore(project: RecycledProject) {
    if (restoring) return;
    setRestoring(project.id);
    setFailure(null);
    setAnnouncement('');
    try {
      await projectsApi.restore(project);
      setAnnouncement(`已恢复「${project.name}」`);
      body.current?.focus({ preventScroll: true });
      refresh();
      onRestored();
    } catch (cause) {
      const refreshRequired = cause instanceof ApiError && (cause.status === 404 || cause.status === 409);
      setFailure({
        message: refreshRequired ? '项目状态已变化，请刷新回收站后核对。' : projectError(cause),
        refreshRequired,
      });
    } finally {
      setRestoring(null);
    }
  }

  return (
    <Dialog title="项目回收站" className="projectRecycleDialog" canClose={!restoring} onClose={onClose}>
      <div ref={body} className="projectRecycleBody" tabIndex={-1}>
        <p className="projectRecycleStatus" role="status">{announcement}</p>
        {(error || failure) && (
          <Alert
            type={failure?.refreshRequired ? 'warning' : 'error'}
            showIcon
            message={error || failure?.message}
            action={
              (error || failure?.refreshRequired) && (
                <Button onClick={() => { setFailure(null); refresh(); onRestored(); }}>刷新回收站</Button>
              )
            }
          />
        )}
        {loading ? (
          <div role="status" aria-label="正在加载项目回收站"><Skeleton title={false} paragraph={{ rows: 2 }} active /></div>
        ) : !error && (items.length ? (
          <ul className="projectRecycleList">
            {items.map((project) => (
              <li key={project.id}>
                <div className="projectRecycleInfo">
                  <strong title={project.name}>{project.name}</strong>
                  <div>
                    <span>{project.workspace_mode === 'standard' ? '创作模式' : '无限画布'}</span>
                    <time dateTime={project.archived_at}>{archiveDate.format(new Date(project.archived_at))}</time>
                  </div>
                </div>
                <Button
                  aria-label={`恢复 ${project.name}`}
                  disabled={Boolean(failure?.refreshRequired || (restoring && restoring !== project.id))}
                  loading={restoring === project.id}
                  onClick={() => void restore(project)}
                >
                  恢复
                </Button>
              </li>
            ))}
          </ul>
        ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="回收站为空" />)}
        <Pagination
          current={offset / pageSize + 1}
          pageSize={pageSize}
          total={total}
          disabled={loading || !!restoring}
          hideOnSinglePage
          showSizeChanger={false}
          onChange={(page) => setOffset((page - 1) * pageSize)}
        />
      </div>
    </Dialog>
  );
}
