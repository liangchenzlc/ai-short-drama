import { BusyButton } from '@host/shared/ui/busyButton';
import { workspacesApi } from '@host/api/creation/workspaces/lifecycle';
import { errorMessage } from '@host/api/http';
import { Dialog } from '@host/shared/ui/Dialog';
import type { ArchiveActions } from '@host/types/creation/workspaces/archiveView';
import type { WorkspaceArchiveRead } from '@host/types/creation/workspaces/lifecycle';
import type { Page } from '@host/types/projects/management';
import { Button, Pagination, Spin } from 'antd';
import { useEffect, useState } from 'react';
import { ArchivePreview } from './archivePreview';

const pageSize = 5;

export function ArchiveDialog({ projectId, onRestoreWorkspace, onClose }: ArchiveActions & {
  projectId: string;
  onClose: () => void;
}) {
  const [offset, setOffset] = useState(0), [revision, setRevision] = useState(0);
  const [page, setPage] = useState<Page<WorkspaceArchiveRead> | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [loading, setLoading] = useState(true), [restoring, setRestoring] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    setPage(null); setSelected(null);
    void workspacesApi.list(projectId, offset, pageSize, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setPage(result);
      setSelected((id) => result.items.some((item) => item.id === id) ? id : result.items[0]?.id ?? null);
    }).catch((cause) => { if (!controller.signal.aborted) setError(errorMessage(cause)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [projectId, offset, revision]);

  async function restore() {
    if (!selected || restoring) return;
    setRestoring(true); setError('');
    try { await onRestoreWorkspace(selected); onClose(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : errorMessage(cause)); }
    finally { setRestoring(false); }
  }

  return <Dialog title="归档记录" className="writingArchiveDialog" canClose={!restoring} onClose={onClose}>
    <div className="writingArchiveBody">
      <aside className="writingArchiveList" aria-label="归档时间列表">
        <div className="writingArchiveEntries" aria-busy={loading}>
          {loading ? <div className="writingArchiveEmpty" role="status"><Spin /></div> : page?.items.map((item) =>
            <button type="button" key={item.id} className={item.id === selected ? 'isSelected' : ''} aria-pressed={item.id === selected}
              disabled={restoring} onClick={() => setSelected(item.id)}>
              <time dateTime={item.archived_at!}>{new Date(item.archived_at!).toLocaleString('zh-CN')}</time>
              <span>{item.episode_count} 集 · {item.subject_count} 主体 · {item.asset_count} 资产 · {item.shot_count} 镜头</span>
            </button>)}
          {!loading && page?.total === 0 && <div className="writingArchiveEmpty">暂无归档记录</div>}
        </div>
        {!!page?.total && <Pagination simple size="small" current={offset / pageSize + 1} pageSize={pageSize}
          total={page.total} showSizeChanger={false} disabled={loading || restoring}
          onChange={(number) => setOffset((number - 1) * pageSize)} />}
      </aside>
      <div className="writingArchiveContent">
        {!loading && selected && <ArchivePreview key={selected} projectId={projectId} workspaceId={selected} />}
      </div>
    </div>
    {error && <div className="writingArchiveError" role="alert">{error}
      {!page && <Button size="small" onClick={() => setRevision((value) => value + 1)}>重新读取</Button>}
    </div>}
    <footer className="writingArchiveFooter">
      <span>回溯后，当前工作台也会归档。</span>
      <BusyButton type="primary" loading={restoring} disabled={!selected || loading} onClick={() => void restore()}>回溯</BusyButton>
    </footer>
  </Dialog>;
}
