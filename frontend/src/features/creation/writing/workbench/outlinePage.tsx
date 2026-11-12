import type { WritingWorkspace } from './useWritingWorkspace';
import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import { Button, Tabs } from 'antd';
import { ChevronDown, FileText, ListPlus, Sparkles } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

export function OutlinePage({ workspace, onOpen, onAdd, onManage }: {
  workspace: WritingWorkspace; onOpen: (id: string) => void; onAdd: () => void; onManage: () => void;
}) {
  const [tab, setTab] = useState('global');
  const story = workspace.story.getSnapshot().value, settings = workspace.settings.getSnapshot().value;
  if (!story || !settings) return null;
  const series = settings.format === 'series';
  const globalOutline = <div className="writingDocumentScroll writingGlobalOutline"><textarea className="writingSingleOutlineInput" aria-label={series ? '全局大纲' : '故事大纲'} value={story.global_outline} placeholder={series ? '写下全局大纲' : '写下故事大纲'} onChange={(event) => workspace.editStory({ global_outline: event.target.value })} /></div>;
  return <div className={`writingDocument writingOutline${series ? '' : ' writingSingleOutline'}`}>
    <header className="writingPageHeader"><h1>{series ? '剧本大纲' : '故事大纲'}</h1><Button type="primary" disabled title="大纲 AI 生成暂未接通" icon={<Sparkles size={14} aria-hidden="true" />}>AI 生成</Button></header>
    <Tabs className="writingOutlineTabs" activeKey={tab} onChange={setTab} items={[
      { key: 'global', label: series ? '全局大纲' : '故事大纲', children: globalOutline },
      { key: 'episodes', label: '分集大纲', children: <EpisodeOutlineList workspace={workspace} onOpen={onOpen} onAdd={onAdd} onManage={onManage} /> },
    ]} />
  </div>;
}

function EpisodeOutlineList({ workspace, onOpen, onAdd, onManage }: {
  workspace: WritingWorkspace; onOpen: (id: string) => void; onAdd: () => void; onManage: () => void;
}) {
  const dragged = useRef<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  function move(id: string, to: number) {
    const ids = workspace.episodes.map((item) => item.id), from = ids.indexOf(id);
    if (from === to) return;
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    void workspace.reorderEpisodes(ids);
  }
  const planned = workspace.settings.getSnapshot().value?.planned_episode_count;
  return <div className="writingDocumentScroll"><div className="writingEpisodeOutlineContent">
    <div className="writingEpisodeOutlineToolbar"><span>{workspace.episodes.length} 集{planned ? ` / 计划 ${planned} 集` : ''}</span><div><Button icon={<ListPlus size={15} aria-hidden="true" />} onClick={onAdd} disabled={workspace.busy}>手动添加</Button><Button type="text" onClick={onManage}>管理剧集</Button></div></div>
    {workspace.episodes.length ? <div className="writingEpisodeOutlineList">{workspace.episodes.map((episode, index) => {
      const open = expanded.has(episode.id), number = String(episode.position).padStart(2, '0');
      return <section key={episode.id} className={`writingEpisodeOutline${open ? '' : ' isCollapsed'}`} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); if (dragged.current) move(dragged.current, index); dragged.current = null; }}>
        <div className="writingEpisodeOutlineHead"><h2><span className="writingEpisodeOutlineNumber" draggable={!workspace.busy} title="拖动排序" onDragStart={() => { dragged.current = episode.id; }} onDragEnd={() => { dragged.current = null; }}>第 {number} 集：</span>
          <button type="button" className="writingEpisodeOutlineTitle" onClick={() => setExpanded((previous) => new Set([...previous, episode.id]))}>{episode.title || '未命名'}</button></h2>
          <div className="writingEpisodeOutlineActions"><Button type="text" icon={<FileText size={14} aria-hidden="true" />} onClick={() => onOpen(episode.id)}>正文</Button>
            <Button type="text" disabled icon={<Sparkles size={14} aria-hidden="true" />} title="本集大纲 AI 生成暂未接通" />
            <Button type="text" className="writingEpisodeOutlineToggle" icon={<ChevronDown size={15} aria-hidden="true" />} aria-expanded={open} aria-controls={`writingEpisodeOutline-${episode.id}`} aria-label={`${open ? '收起' : '展开'}第 ${number} 集大纲`} onClick={() => setExpanded((previous) => { const next = new Set(previous); if (open) next.delete(episode.id); else next.add(episode.id); return next; })}>{open ? '收起' : '展开'}</Button></div></div>
        <div id={`writingEpisodeOutline-${episode.id}`} className="writingEpisodeOutlineBody" aria-hidden={!open} inert={!open}><div>{open && <EpisodeOutlineEditor workspace={workspace} episode={episode} />}</div></div>
      </section>;
    })}</div> : <div className="writingEmpty"><ListPlus size={25} aria-hidden="true" /><p>还没有分集</p><Button onClick={onAdd}>手动添加</Button></div>}
  </div></div>;
}

function EpisodeOutlineEditor({ workspace, episode }: { workspace: WritingWorkspace; episode: EpisodeSummary }) {
  const session = workspace.episodeSession(episode.id), state = session.getSnapshot();
  useEffect(() => { void session.load(); }, [session]);
  if (!state.value) return <span role="status">{state.message || '正在读取本集大纲…'}</span>;
  return <><input aria-label={`第 ${String(episode.position).padStart(2, '0')} 集标题`} className="writingInput" placeholder="未命名" value={state.value.title} onChange={(event) => workspace.editEpisode(episode.id, { title: event.target.value })} />
    <textarea aria-label={`第 ${String(episode.position).padStart(2, '0')} 集分集大纲`} rows={3} value={state.value.outline} placeholder="写下本集大纲" onChange={(event) => workspace.editEpisode(episode.id, { outline: event.target.value })} /></>;
}
