import { BusyButton } from '@host/shared/ui/busyButton';
import { ApiError, isCancelled } from '@host/api/http';
import { projectError, projectsApi } from '@host/api/projects/management';
import { useAuth } from '@host/features/identity/session/AuthSession';
import {
  clearProjectCreation,
  prepareProjectCreation,
  readProjectCreation,
} from '@host/features/projects/creation/project-creation';
import { ProjectList } from '@host/features/projects/list/ProjectList';
import { ProjectRecycleDialog } from '@host/features/projects/list/projectRecycleDialog';
import { projectPath } from '@host/shared/navigation/paths';
import { Dialog } from '@host/shared/ui/Dialog';
import { Icon } from '@host/shared/ui/Icon';
import { StudioFeedback, useStudioMessage } from '@host/shared/ui/StudioFeedback';
import type { RemoteProject, WorkspaceMode } from '@host/types/projects/management';
import { Alert, Button, Input, Pagination, Radio, Skeleton, Tooltip } from 'antd';
import { CircleAlert, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import '../../../features/projects/list/index.css';
export function ProjectsPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [projects, setProjects] = useState<RemoteProject[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  useEffect(() => {
    if (search.trim() === query) return;
    const timer = window.setTimeout(() => {
      setQuery(search.trim());
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [search, query]);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [creating, setCreating] = useState(false);
  const [recycleOpen, setRecycleOpen] = useState(false);
  const recycleButton = useRef<HTMLButtonElement | HTMLAnchorElement>(null);
  const [deleting, setDeleting] = useState<RemoteProject | null>(null);
  const focusRecycleAfterDelete = useRef(false);
  useEffect(() => {
    if (deleting || !focusRecycleAfterDelete.current) return;
    focusRecycleAfterDelete.current = false;
    recycleButton.current?.focus({ preventScroll: true });
  }, [deleting]);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState('');
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>('standard');
  const [invalidName, setInvalidName] = useState(false);
  const [createNotice, setCreateNotice] = useState<{ type: 'error' | 'warning'; message: string } | null>(null);
  function openCreation() {
    setInvalidName(false);
    setCreateNotice(null);
    try {
      const pending = readProjectCreation(sessionStorage, user?.id ?? 'anonymous');
      setName(pending?.body.name ?? '');
      setWorkspaceMode(pending?.body.workspace_mode ?? 'standard');
      if (pending) setCreateNotice({ type: 'warning', message: '上次创建结果尚未确认。保留原内容重试会核对同一次创建，不会重复创建项目。' });
    } catch {
      setName('');
      setWorkspaceMode('standard');
    }
    setCreating(true);
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadError('');
    void projectsApi
      .list(offset, query, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        if (!page.items.length && offset > 0 && page.total <= offset) {
          setOffset(Math.max(0, Math.ceil(page.total / 20) - 1) * 20);
          return;
        }
        setProjects(page.items);
        setTotal(page.total);
      })
      .catch((cause) => {
        if (!isCancelled(cause) && !controller.signal.aborted) setLoadError(projectError(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [offset, query, revision]);
  async function create(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!name.trim()) {
      setInvalidName(true);
      document.getElementById('project-name')?.focus();
      return;
    }
    if (workspaceMode === 'infinite_canvas' && !user) {
      setCreateNotice({ type: 'error', message: '登录后才能创建画布项目。' });
      return;
    }
    setCreateNotice(null);
    setBusy(true);
    try {
      const body = { name: name.trim(), workspace_mode: workspaceMode };
      const attempt = prepareProjectCreation(sessionStorage, user?.id ?? 'anonymous', body, () => crypto.randomUUID());
      const project = await projectsApi.create(body, attempt.key);
      clearProjectCreation(sessionStorage, user?.id ?? 'anonymous', attempt.key);
      navigate(workspaceMode === 'standard' ? `${projectPath(project.projectId, 'source')}?setup=open` : projectPath(project.projectId));
    } catch (cause) {
      setCreateNotice({ type: 'error', message: workspaceMode === 'infinite_canvas'
          ? `${projectError(cause)} 保留原内容重试会核对同一次创建。`
          : projectError(cause, 'create') });
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="projects-home">
      <h1 className="sr-only">项目</h1>
      <div className="project-collection-toolbar">
        <h2>
          {query ? '搜索结果' : '全部项目'}
          {!loading && !loadError && <span className="project-count">{total}</span>}
        </h2>
        <div className="project-collection-controls">
          <span className="project-sort-label">按最近打开排序</span>
          <Input
            className="project-search"
            prefix={<Icon name="search" size={16} />}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            aria-label="搜索项目名称"
            placeholder="搜索项目名称"
            maxLength={120}
            allowClear
            onPressEnter={() => {
              setQuery(search.trim());
              setOffset(0);
            }}
          />
          <Button type="primary" icon={<Icon name="plus" size={16} />} onClick={openCreation}>
            新建项目
          </Button>
          <Tooltip title="项目回收站" trigger={['hover', 'focus']}>
            <Button
              ref={recycleButton}
              type="text"
              aria-label="项目回收站"
              icon={<Trash2 size={16} aria-hidden="true" />}
              onClick={() => setRecycleOpen(true)}
              disabled={!user}
            />
          </Tooltip>
        </div>
      </div>
      {loadError ? (
        <Alert
          type="error"
          showIcon
          message={loadError}
          action={<Button onClick={() => setRevision((v) => v + 1)}>重试</Button>}
        />
      ) : loading ? (
        <div className="project-skeleton" role="status" aria-label="正在加载项目">
          {[0, 1, 2].map((item) => (
            <Skeleton key={item} title paragraph={{ rows: 2 }} />
          ))}
        </div>
      ) : (
        <>
          <ProjectList
            recent={projects}
            filtered={!!query}
            onCreate={openCreation}
            onClear={() => {
              setSearch('');
              setQuery('');
              setOffset(0);
            }}
            onDelete={setDeleting}
          />
          <Pagination
            current={offset / 20 + 1}
            pageSize={20}
            total={total}
            hideOnSinglePage
            showSizeChanger={false}
            onChange={(page) => setOffset((page - 1) * 20)}
          />
        </>
      )}
      {recycleOpen && (
        <ProjectRecycleDialog
          onClose={() => setRecycleOpen(false)}
          onRestored={() => setRevision((value) => value + 1)}
        />
      )}
      {deleting && (
        <ProjectDeleteDialog
          project={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={() => {
            focusRecycleAfterDelete.current = true;
            setDeleting(null);
            setRevision((value) => value + 1);
          }}
        />
      )}
      {creating && (
        <Dialog
          title="新建项目"
          className="project-create-dialog project-start-dialog"
          canClose={!busy}
          onClose={() => setCreating(false)}
        >
          {createNotice && <StudioFeedback {...createNotice} persistent={false} />}
          <form noValidate className="project-create-form" onSubmit={create}>
            <label className="project-name-field" htmlFor="project-name">
              项目名称
              <Input
                id="project-name"
                status={invalidName ? 'error' : undefined}
                aria-invalid={invalidName}
                aria-describedby={invalidName ? 'projectNameError' : undefined}
                autoFocus
                required
                maxLength={120}
                placeholder="例如：雨夜借光"
                value={name}
                disabled={busy}
                onChange={(e) => { setName(e.target.value); setInvalidName(false); }}
              />
              {invalidName && <Tooltip title="请输入项目名称。" trigger={['hover', 'focus']}>
                <span className="projectNameError" tabIndex={0}><CircleAlert size={14} /><span id="projectNameError" role="alert" className="sr-only">请输入项目名称。</span></span>
              </Tooltip>}
            </label>
            <fieldset className="project-mode-field">
              <legend>项目类型</legend>
              <Radio.Group
                className="project-mode-options"
                name="workspace-mode"
                value={workspaceMode}
                disabled={busy}
                onChange={(event) => setWorkspaceMode(event.target.value)}
              >
                <Radio className="project-mode-option" value="standard" aria-label="短剧">
                  <span className="project-mode-copy">
                    <Icon name="film" size={24} />
                    <strong>短剧</strong>
                    <span>剧本、素材、分镜，分步制作。</span>
                  </span>
                </Radio>
                <Radio className="project-mode-option" value="infinite_canvas" aria-label="画布">
                  <span className="project-mode-copy">
                    <Icon name="scene" size={24} />
                    <strong>画布</strong>
                    <span>在主画布自由编排节点与素材。</span>
                  </span>
                </Radio>
              </Radio.Group>
            </fieldset>
            <div className="dialog-actions">
              <Button disabled={busy} onClick={() => setCreating(false)}>
                取消
              </Button>
              <BusyButton loading={busy} type="primary" htmlType="submit">
                创建项目
              </BusyButton>
            </div>
          </form>
        </Dialog>
      )}
    </section>
  );
}

function ProjectDeleteDialog({
  project,
  onClose,
  onDeleted,
}: {
  project: RemoteProject;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const message = useStudioMessage();
  const [target, setTarget] = useState(project);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{
    message: string;
    conflict: boolean;
  } | null>(null);
  async function remove() {
    if (busy || failure?.conflict) return;
    setBusy(true);
    setFailure(null);
    try {
      await projectsApi.remove(target.projectId, target.rowVersion);
      message.success('已移入项目回收站');
      onDeleted();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) {
        onDeleted();
        return;
      }
      const conflict = cause instanceof ApiError && cause.status === 409;
      setFailure({
        conflict,
        message: conflict ? '项目已被其他页面修改，请重新核对后再决定是否删除。' : projectError(cause),
      });
    } finally {
      setBusy(false);
    }
  }
  async function recheck() {
    if (busy) return;
    setBusy(true);
    try {
      setTarget(await projectsApi.get(target.projectId));
      setFailure(null);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) {
        onDeleted();
        return;
      }
      setFailure((previous) => ({
        conflict: previous?.conflict ?? false,
        message: projectError(cause),
      }));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="删除项目" className="studio-confirm-dialog project-delete-dialog" canClose={!busy} onClose={onClose}>
      <div className="studio-confirm-content is-danger">
        <span className="studio-confirm-icon">
          <Icon name="warning" size={24} />
        </span>
        <p>「{target.name}」将移入回收站。</p>
      </div>
      {failure && (
        <StudioFeedback
          type={failure.conflict ? 'warning' : 'error'}
          title="删除项目"
          message={failure.message}
          noticeKey={`project:${target.projectId}:delete`}
          actions={
            <Button disabled={busy} onClick={() => void recheck()}>
              重新核对项目
            </Button>
          }
        />
      )}
      <div className="dialog-actions">
        <Button disabled={busy} autoFocus data-dialog-autofocus onClick={onClose}>
          取消
        </Button>
        {failure?.conflict ? (
          <BusyButton
            key="recheck"
            type="primary"
            aria-label="重新核对项目"
            aria-busy={busy}
            disabled={busy}
            loading={busy}
            onClick={() => void recheck()}
          >
            重新核对项目
          </BusyButton>
        ) : (
          <BusyButton
            key="delete"
            type="primary"
            danger
            aria-label="移入回收站"
            aria-busy={busy}
            disabled={busy}
            loading={busy}
            onClick={() => void remove()}
          >
            移入回收站
          </BusyButton>
        )}
      </div>
    </Dialog>
  );
}
