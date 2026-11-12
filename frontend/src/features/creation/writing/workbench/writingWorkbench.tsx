import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import type { ArchiveActions } from '@host/types/creation/workspaces/archiveView';
import type { WritingWorkspace } from './useWritingWorkspace';
import { Button, Drawer, Dropdown, Spin } from 'antd';
import { ArrowDown, ArrowUp, BookOpenText, ChevronDown, ChevronLeft, ChevronRight, FileText, GripVertical, ListTree, Plus, Settings2, Shapes, X } from 'lucide-react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useSearchParams } from 'react-router-dom';
import { OutlinePage } from './outlinePage';
import { ScriptEditor } from './scriptEditor';
import { ScriptList } from './scriptList';
import { SetupPage } from './setupPage';
import { ArchiveDialog } from './archiveDialog';
import { SubjectsPage } from './subjectsPage';
import { SynopsisPage } from './synopsisPage';
import './writingDemo.css';

type WritingPage = 'synopsis' | 'outline' | 'subjects' | 'script';
const pages: WritingPage[] = ['synopsis', 'outline', 'subjects', 'script'];

export function WritingWorkbench({ workspace, registerBarrier, onRestoreWorkspace }: ArchiveActions & { workspace: WritingWorkspace; registerBarrier?: (barrier: NavigationBarrier | null) => void }) {
  const [parameters, setParameters] = useSearchParams();
  const [editing, setEditing] = useState(false), [drawer, setDrawer] = useState(false), [collapsed, setCollapsed] = useState(false);
  const [header, setHeader] = useState<HTMLElement | null>(null);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const navigation = useRef(0), generationBarrier = useRef<NavigationBarrier | null>(null);
  const latest = useRef(workspace); latest.current = workspace;
  const requested = parameters.get('writing') as WritingPage | null;
  const page = requested && pages.includes(requested) ? requested : 'synopsis';
  const settings = workspace.settings.getSnapshot().value, story = workspace.story.getSnapshot().value;
  const selectedEpisode = workspace.episodes.find((episode) => episode.id === parameters.get('episode'));
  const episodeId = selectedEpisode?.id;
  const showingScriptList = page === 'script' && !selectedEpisode;
  const saveLabel = { loading: '读取中', saved: '已保存', saving: '保存中', unsaved: '未保存', conflict: '版本冲突', error: '保存失败' }[workspace.status];
  useLayoutEffect(() => { const target = document.getElementById('writingHeader'); setHeader((previous) => previous === target ? previous : target); });
  useEffect(() => {
    registerBarrier?.({ hasUnsettled: () => latest.current.hasUnsettled() || !!generationBarrier.current?.hasUnsettled(), hasMemoryOnlyChanges: () => latest.current.hasMemoryOnlyChanges(), flush: async () => (await latest.current.flush()) && ((await generationBarrier.current?.flush()) ?? true) });
    return () => registerBarrier?.(null);
  }, [registerBarrier]);
  async function navigate(next: WritingPage, id?: string) {
    const sequence = ++navigation.current;
    if (!(await workspace.flush()) || (generationBarrier.current?.hasUnsettled() && !(await generationBarrier.current.flush())) || sequence !== navigation.current) return false;
    setParameters(() => { const copy = new URLSearchParams(window.location.search); copy.set('writing', next); if (id) copy.set('episode', id); else if (next === 'script') copy.delete('episode'); return copy; });
    return true;
  }
  async function selectEpisode(id?: string) {
    const sequence = ++navigation.current;
    if (!(await workspace.flush()) || (generationBarrier.current?.hasUnsettled() && !(await generationBarrier.current.flush())) || sequence !== navigation.current) return false;
    setParameters(() => { const copy = new URLSearchParams(window.location.search); if (id) copy.set('episode', id); else copy.delete('episode'); return copy; });
    return true;
  }
  async function addEpisode(open = false) {
    const created = await workspace.createEpisode();
    if (created && open) await navigate('script', created.id);
  }
  async function returnFromSettings() { if (await workspace.flush()) setEditing(false); }
  const items = [
    { id: 'synopsis' as const, label: '故事梗概', icon: BookOpenText, filled: !!story?.synopsis.trim() },
    { id: 'outline' as const, label: settings?.format === 'series' ? '剧本大纲' : '故事大纲', icon: ListTree, filled: !!story?.global_outline.trim() || workspace.episodes.some((item) => item.has_outline) },
    { id: 'subjects' as const, label: '主体设定', icon: Shapes, filled: workspace.subjects.some((item) => !item.archived) },
    { id: 'script' as const, label: '剧本正文', icon: FileText, filled: workspace.episodes.some((item) => item.has_script) },
  ];
  const headerControls = <div className="writingHeaderControls">
    {!editing && <><Button type="text" className="writingSettingsButton" icon={<Settings2 size={15} />} onClick={async () => { if (await workspace.flush()) setEditing(true); }}>作品设置</Button>
      {workspace.episodes.length > 0 && <Dropdown trigger={['click']} menu={{ selectedKeys: [episodeId ?? 'all'], items: [{ key: 'all', label: '全部剧集' }, { type: 'divider' as const }, ...workspace.episodes.map((episode) => ({ key: episode.id, label: `第 ${String(episode.position).padStart(2, '0')} 集${episode.title ? ` · ${episode.title}` : ''}` })), { type: 'divider' as const }, { key: 'manage', label: '管理剧集' }], onClick: ({ key }) => { if (key === 'manage') { setDrawer(true); return; } void selectEpisode(key === 'all' ? undefined : key); }, style: { maxHeight: 360, overflowY: 'auto' } }}><button type="button" className="writingEpisodePicker" aria-label="切换当前集">{selectedEpisode ? `第 ${String(selectedEpisode.position).padStart(2, '0')} 集${selectedEpisode.title ? ` · ${selectedEpisode.title}` : ''}` : '全部剧集'}<ChevronDown size={13} /></button></Dropdown>}
    </>}
    <span className="writingHeaderSave" role="status">{saveLabel}</span><WritingSyncReview workspace={workspace} />
  </div>;
  if (!settings || !story) return <div role="status" className="studio-empty">{workspace.message || <Spin />}</div>;
  return <>
    {header && createPortal(headerControls, header)}
    {workspace.message && <div className="writingConfirm" role="alert">{workspace.message}</div>}
    {editing ? <SetupPage settings={settings} editing saving={workspace.settings.getSnapshot().busy} onChange={(next) => workspace.editSettings(next)}
      onSave={() => workspace.settings.flush()} onArchives={() => setArchiveOpen(true)}
      onSubmit={async (targets) => { if (targets.length || !(await workspace.settings.flush())) return false; setEditing(false); return true; }}
      onCancel={() => void returnFromSettings()} /> : <div className={`writingWorkbench${collapsed ? ' isNavCollapsed' : ''}`}>
      <nav className="writingNav" aria-label="剧本创作"><div className="writingNavTitle"><span>剧本创作</span><button type="button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? '展开功能列表' : '收起功能列表'}>{collapsed ? <ChevronRight size={16} aria-hidden="true" /> : <ChevronLeft size={16} aria-hidden="true" />}</button></div>
        {items.map(({ id, label, icon: PageIcon, filled }) => <button key={id} type="button" title={label} className={`writingNavItem${page === id ? ' isCurrent' : ''}`} aria-current={page === id ? 'page' : undefined} onClick={() => void navigate(id)}><PageIcon size={16} aria-hidden="true" /><span>{label}</span>{filled && <i />}</button>)}</nav>
      <div className="writingWorkbenchMain">
        {page === 'synopsis' && <SynopsisPage workspace={workspace} onNext={() => void navigate('outline')} />}
        {page === 'outline' && <OutlinePage workspace={workspace} onOpen={(id) => void navigate('script', id)} onAdd={() => void addEpisode()} onManage={() => setDrawer(true)} />}
        {page === 'subjects' && <SubjectsPage workspace={workspace} />}
        {showingScriptList && <ScriptList episodes={workspace.episodes} onOpen={(id) => void navigate('script', id)} onAdd={() => void addEpisode(true)} busy={workspace.busy} />}
        {page === 'script' && !showingScriptList && <ScriptEditor key={episodeId} workspace={workspace} episodeId={episodeId!} onBack={() => void selectEpisode()} registerBarrier={(barrier) => { generationBarrier.current = barrier; }} />}
      </div>
    </div>}
    {archiveOpen && <ArchiveDialog projectId={workspace.projectId} onRestoreWorkspace={onRestoreWorkspace} onClose={() => setArchiveOpen(false)} />}
    <EpisodeDrawer open={drawer} workspace={workspace} current={episodeId} onClose={async () => { if (await workspace.flush()) setDrawer(false); }} onAdd={() => void addEpisode()} onSelect={async (id) => { if (await selectEpisode(id)) setDrawer(false); }} />
  </>;
}

export function WritingSyncReview({ workspace }: { workspace: WritingWorkspace }) {
  const sessions = workspace.sessions().filter((session) => ['error', 'conflict'].includes(session.getSnapshot().status) || session.getSnapshot().recoveryBlocked || session.hasPrevious());
  if (!sessions.length) return null;
  function download(raw: string) { const url = URL.createObjectURL(new Blob([raw], { type: 'application/json;charset=utf-8' })); const link = document.createElement('a'); link.href = url; link.download = `writing-${workspace.workspaceId}-recovery.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 0); }
  return <details className="standard-writing-review"><summary>内容同步核对</summary>{sessions.map((session, index) => {
    const state = session.getSnapshot();
    const needsReview = ['error', 'conflict'].includes(state.status) || state.recoveryBlocked;
    if (!needsReview) return <div key={index}><Button size="small" onClick={() => download(session.exportRecovered()!)}>下载上次本机备份</Button></div>;
    return <div key={index}><p>{state.message}</p><Button size="small" onClick={() => download(JSON.stringify({ workspace_id: workspace.workspaceId, current: state.value, recovery: session.exportRecovered() }, null, 2))}>下载当前内容</Button>
      {state.status !== 'conflict' && <Button size="small" onClick={() => void session.retry()}>重试同步</Button>}
      <Button size="small" onClick={() => void session.reload(true).catch((cause) => workspace.setMessage(cause.message))}>保留本机内容继续编辑</Button>
      <Button size="small" onClick={() => void session.reload().catch((cause) => workspace.setMessage(cause.message))}>使用服务端版本</Button></div>;
  })}</details>;
}

function EpisodeDrawer({ open, workspace, current, onClose, onAdd, onSelect }: { open: boolean; workspace: WritingWorkspace; current?: string; onClose: () => void; onAdd: () => void; onSelect: (id: string) => void }) {
  const [removing, setRemoving] = useState<string | null>(null), drag = useRef<string | null>(null);
  function move(id: string, to: number) { const ids = workspace.episodes.map((item) => item.id), from = ids.indexOf(id); if (from === to) return; ids.splice(to, 0, ids.splice(from, 1)[0]); void workspace.reorderEpisodes(ids); }
  return <Drawer title="管理剧集" open={open} onClose={onClose} width={420} className="writingEpisodeDrawer" footer={<Button disabled={workspace.busy} icon={<Plus size={15} aria-hidden="true" />} onClick={onAdd}>新增一集</Button>}>
    {!workspace.episodes.length && <p className="writingDrawerEmpty">还没有分集</p>}
    <div className="writingDrawerList">{workspace.episodes.map((episode, index) => <div className={`writingDrawerEpisode${current === episode.id ? ' isCurrent' : ''}`} key={episode.id} draggable={!workspace.busy} onDragStart={() => { drag.current = episode.id; }} onDragOver={(event) => event.preventDefault()} onDrop={() => { if (drag.current) move(drag.current, index); drag.current = null; }}>
      <div className="writingDrawerRow"><span className="writingDragHandle" aria-hidden="true"><GripVertical size={15} /></span><button type="button" className="writingDrawerNumber" onClick={() => onSelect(episode.id)}>{String(episode.position).padStart(2, '0')}</button><EpisodeTitle workspace={workspace} episode={episode} />
        <button type="button" aria-label="上移" disabled={workspace.busy || index === 0} onClick={() => move(episode.id, index - 1)}><ArrowUp size={14} aria-hidden="true" /></button><button type="button" aria-label="下移" disabled={workspace.busy || index === workspace.episodes.length - 1} onClick={() => move(episode.id, index + 1)}><ArrowDown size={14} aria-hidden="true" /></button><button type="button" aria-label="删除本集" onClick={() => setRemoving(episode.id)}><X size={14} aria-hidden="true" /></button></div>
      {removing === episode.id && <div className="writingDrawerConfirm">将移除本集大纲、正文和镜头，主体与资产保留。<div><button type="button" onClick={() => setRemoving(null)}>取消</button><button type="button" onClick={async () => { if (await workspace.removeEpisode(episode.id)) setRemoving(null); }}>删除</button></div></div>}
    </div>)}</div>
  </Drawer>;
}

function EpisodeTitle({ workspace, episode }: { workspace: WritingWorkspace; episode: EpisodeSummary }) {
  const session = workspace.episodeSession(episode.id), state = session.getSnapshot();
  return <input aria-label={`管理第 ${String(episode.position).padStart(2, '0')} 集标题`} value={state.value?.title ?? episode.title} placeholder="未命名" readOnly={!state.loaded} onFocus={() => { if (!state.loaded) void session.load(); }} onChange={(event) => workspace.editEpisode(episode.id, { title: event.target.value })} />;
}
