import { BusyButton } from '@host/shared/ui/busyButton';
import { memoryDirty, memoryUpdatedLabel, memoryValidation } from '@host/features/assistant/settings/memory-manager-state';
import { useMemoryManager } from '@host/features/assistant/settings/useMemoryManager';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { MemoryManagerController, MemoryManagerProps } from '@host/types/assistant/settings/memory';
import { Button, Empty, Input, Pagination, Skeleton, Spin, Tooltip } from 'antd';
import { ArrowLeft, Pencil, Pin, Plus, Search, Trash2 } from 'lucide-react';
import './memory-manager.css';

function MemoryEditor({ state }: { state: MemoryManagerController }) {
  const edit = state.selected!;
  const validation = memoryValidation(edit.value);
  return <div className="memory-manager-editor">
    <Button type="text" className="memory-manager-back" icon={<ArrowLeft size={14} />} onClick={state.back}>返回记忆</Button>
    {edit.issue && <StudioFeedback persistent type="error" noticeKey={`memory-edit-${edit.saved.id}`} message={edit.issue}
      actions={!edit.conflict && <BusyButton loading={state.saving} onClick={() => void state.retry()}>重新核对</BusyButton>} />}
    <label><span>标题</span><Input autoFocus aria-label="记忆标题" maxLength={200} value={edit.value.title}
      onChange={event => state.edit('title', event.target.value)} /></label>
    <label><span>内容</span><Input.TextArea aria-label="记忆内容" maxLength={12000} value={edit.value.content}
      onChange={event => state.edit('content', event.target.value)} /></label>
    <div className="memory-manager-editor-meta"><span>{validation && <span role="alert">{validation}</span>}{state.saving && <span role="status" aria-label="正在同步记忆"><Spin size="small" /></span>}</span><span>{edit.value.content.length} / 12000</span></div>
    {edit.conflict && <section className="memory-manager-conflict" aria-label="核对记忆变更">
      <p>{edit.issue}</p>
      <div><section><strong>我的输入</strong><h3>{edit.value.title}</h3><p>{edit.value.content}</p><Button onClick={() => state.resolve(false)}>保留我的输入</Button></section>
        <section><strong>服务端内容</strong><h3>{edit.conflict.title}</h3><p>{edit.conflict.content}</p><Button onClick={() => state.resolve(true)}>使用服务端内容</Button></section></div>
    </section>}
  </div>;
}

function MemoryCreator({ state }: { state: MemoryManagerController }) {
  const draft = state.creating!;
  const validation = memoryValidation(draft.value);
  return <div className="memory-manager-editor">
    <Button type="text" className="memory-manager-back" icon={<ArrowLeft size={14} />} onClick={state.back}>返回记忆</Button>
    {draft.issue && <StudioFeedback persistent type="error" noticeKey="memory-create-error" message={draft.issue} />}
    <label><span>标题</span><Input autoFocus aria-label="记忆标题" placeholder="例如：画风与分镜偏好" maxLength={200} value={draft.value.title}
      onChange={event => state.editCreate('title', event.target.value)} /></label>
    <label><span>内容</span><Input.TextArea aria-label="记忆内容" placeholder="记录希望助手跨作品长期遵循的偏好或规则" maxLength={12000} value={draft.value.content}
      onChange={event => state.editCreate('content', event.target.value)} /></label>
    <div className="memory-manager-editor-meta">
      <Tooltip title="置顶后每次对话优先注入">
        <Button type="text" size="small" className={draft.pinned ? 'memory-manager-pin-active' : undefined}
          aria-pressed={draft.pinned} icon={<Pin size={14} />} onClick={state.toggleCreatePin}>
          {draft.pinned ? '已置顶' : '置顶'}
        </Button>
      </Tooltip>
      <div className="memory-manager-create-actions">
        <span>{draft.value.content.length} / 12000</span>
        <BusyButton type="primary" loading={state.saving} disabled={!!validation} onClick={() => void state.submitCreate()}>保存</BusyButton>
      </div>
    </div>
  </div>;
}

function MemoryList({ state }: { state: MemoryManagerController }) {
  return <>
    <div className="memory-manager-search">
      <Input autoFocus aria-label="搜索记忆" placeholder="搜索记忆" maxLength={120} prefix={<Search size={16} />}
        allowClear value={state.query} onChange={event => state.setQuery(event.target.value)} />
      <Button type="primary" icon={<Plus size={14} />} onClick={state.startCreate}>新建</Button>
    </div>
    <div className="memory-manager-list" aria-busy={state.loading}>
      {state.loading ? <Skeleton active paragraph={{ rows: 6 }} /> : state.listIssue ?
        <div className="memory-manager-empty" role="alert"><p>记忆读取失败</p><p>{state.listIssue}</p><Button onClick={() => void state.read()}>重新读取</Button></div> :
        !state.page.items.length ? <Empty className="memory-manager-empty" image={Empty.PRESENTED_IMAGE_SIMPLE} description={state.query.trim() ? '没有找到匹配的记忆' : '还没有长期记忆'} /> :
          state.page.items.map(item => <article className="memory-manager-item" key={item.id}>
            <div><h3>{item.title}</h3><div className="memory-manager-actions">
              <Tooltip title={item.pinned ? '取消置顶' : '置顶优先注入'}>
                <BusyButton type="text" className={item.pinned ? 'memory-manager-pin-active' : undefined}
                  loading={state.pinningId === item.id}
                  disabled={state.saving || (!!state.pinningId && state.pinningId !== item.id)}
                  aria-label={item.pinned ? `取消置顶：${item.title}` : `置顶记忆：${item.title}`}
                  aria-pressed={item.pinned}
                  icon={<Pin size={16} />} onClick={() => void state.togglePin(item)} />
              </Tooltip>
              <Tooltip title="编辑"><Button type="text" aria-label={`编辑记忆：${item.title}`} icon={<Pencil size={16} />} onClick={() => state.select(item)} /></Tooltip>
              <Tooltip title="删除"><Button type="text" disabled={state.saving} aria-label={`删除记忆：${item.title}`} icon={<Trash2 size={16} />} onClick={() => state.requestDelete(item)} /></Tooltip>
            </div></div><p>{item.content}</p><time dateTime={item.updated_at}>{memoryUpdatedLabel(item.updated_at)}</time>
          </article>)}
    </div>
    <footer className="memory-manager-footer"><span>共 {state.page.total} 条记忆</span>
      <Pagination simple size="small" current={Math.floor(state.offset / state.page.limit) + 1} pageSize={state.page.limit}
        total={state.page.total} hideOnSinglePage showSizeChanger={false} onChange={value => state.setOffset((value - 1) * state.page.limit)} />
    </footer>
  </>;
}

export function MemoryManager({ open, onClose }: MemoryManagerProps) {
  const state = useMemoryManager(open);
  const deleteBlocked = state.selected && memoryDirty(state.selected);
  const title = state.creating ? '新建记忆' : state.selected ? '编辑记忆' : '管理记忆';
  return <>
    <Dialog title={title} open={open} onClose={onClose} className="memory-manager-drawer">
      {state.creating ? <MemoryCreator state={state} /> : state.selected ? <MemoryEditor state={state} /> : <MemoryList state={state} />}
    </Dialog>
    {state.deleting && <Dialog title="删除记忆" open={open} onClose={state.cancelDelete} canClose={!state.deletingBusy} className="memory-delete-dialog">
      {state.deleting.issue && <StudioFeedback persistent type="warning" noticeKey="memory-delete-problem" message={state.deleting.issue} />}
      <p>删除「{state.deleting.item.title}」后，助手将不再使用这条记忆。</p>
      <p className="memory-delete-content">{state.deleting.item.content}</p>
      <div className="dialog-actions"><Button disabled={state.deletingBusy} onClick={state.cancelDelete}>取消</Button>
        <BusyButton danger loading={state.deletingBusy} disabled={!!deleteBlocked} onClick={() => void state.confirmDelete()}>{state.deleting.unknown ? '核对删除结果' : '删除'}</BusyButton></div>
    </Dialog>}
  </>;
}
