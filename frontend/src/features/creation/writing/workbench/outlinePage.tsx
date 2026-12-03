import type { WritingWorkspace } from './useWritingWorkspace';
import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import { Button, Tabs } from 'antd';
import { ChevronDown, ListPlus } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

export function OutlinePage({ workspace, onAdd, onManage, onFocus }: {
  workspace: WritingWorkspace; onAdd: () => void; onManage: () => void; onFocus?: (location?: string) => void;
}) {
  const [tab, setTab] = useState('global');
  useEffect(() => { onFocus?.('global'); return () => onFocus?.(); }, [onFocus]);
  const story = workspace.story.getSnapshot().value, settings = workspace.settings;
  if (!story || !settings) return null;
  const series = workspace.multipleEpisodes;
  const globalOutline = <div className="writingDocumentScroll writingGlobalOutline"><textarea className="writingSingleOutlineInput" aria-label={series ? '全局大纲' : '故事大纲'} value={story.global_outline} placeholder={series ? '写下全局大纲' : '写下故事大纲'} onChange={(event) => workspace.editStory({ global_outline: event.target.value })} /></div>;
  return <div className={`writingDocument writingOutline${series ? '' : ' writingSingleOutline'}`}>
    <header className="writingPageHeader"><h1>{series ? '剧本大纲' : '故事大纲'}</h1></header>
    {series ? <Tabs className="writingOutlineTabs" activeKey={tab} onChange={value => { setTab(value); onFocus?.(value); }} items={[
      { key: 'global', label: '全局大纲', children: globalOutline },
      { key: 'episodes', label: '分集大纲', children: <EpisodeOutlineList workspace={workspace} onAdd={onAdd} onManage={onManage} onFocus={onFocus} /> },
    ]} /> : globalOutline}
  </div>;
}

function EpisodeOutlineList({ workspace, onAdd, onManage, onFocus }: {
  workspace: WritingWorkspace; onAdd: () => void; onManage: () => void; onFocus?: (location: string) => void;
}) {
  const dragged = useRef<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  function move(id: string, to: number) {
    const ids = workspace.episodes.map((item) => item.id), from = ids.indexOf(id);
    if (from === to) return;
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    void workspace.reorderEpisodes(ids);
  }
  const planned = workspace.settings?.planned_episode_count;
  return <div className="writingDocumentScroll"><div className="writingEpisodeOutlineContent">
    <div className="writingEpisodeOutlineToolbar"><span>{workspace.episodes.length} 集{planned ? ` / 计划 ${planned} 集` : ''}</span><div><Button icon={<ListPlus size={15} aria-hidden="true" />} onClick={onAdd} disabled={workspace.busy}>手动添加</Button><Button type="text" onClick={onManage}>管理剧集</Button></div></div>
    {workspace.episodes.length ? <div className="writingEpisodeOutlineList">{workspace.episodes.map((episode, index) => {
      const open = expanded.has(episode.id), number = String(episode.position).padStart(2, '0');
      return <section key={episode.id} className={`writingEpisodeOutline${open ? '' : ' isCollapsed'}`} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); if (dragged.current) move(dragged.current, index); dragged.current = null; }}>
        <EpisodeOutlineEditor workspace={workspace} episode={episode} open={open} number={number} onFocus={() => onFocus?.(episode.id)}
          onDragStart={() => { dragged.current = episode.id; }} onDragEnd={() => { dragged.current = null; }}
          onToggle={() => { if (open) onFocus?.('episodes'); setExpanded((previous) => { const next = new Set(previous); if (open) next.delete(episode.id); else next.add(episode.id); return next; }); }} />
      </section>;
    })}</div> : <div className="writingEmpty"><ListPlus size={25} aria-hidden="true" /><p>还没有分集</p><Button onClick={onAdd}>手动添加</Button></div>}
  </div></div>;
}

function EpisodeOutlineEditor({ workspace, episode, open, number, onToggle, onDragStart, onDragEnd, onFocus }: {
  workspace: WritingWorkspace; episode: EpisodeSummary; open: boolean; number: string;
  onToggle: () => void; onDragStart: () => void; onDragEnd: () => void; onFocus: () => void;
}) {
  const session = workspace.episodeSession(episode.id), state = session.getSnapshot();
  useEffect(() => { if (open && !state.loaded) void session.load(); }, [session, open, state.loaded]);
  return <>
    <div className="writingEpisodeOutlineHead"><h2><span className="writingEpisodeOutlineNumber" draggable={!workspace.busy} title="拖动排序" onDragStart={onDragStart} onDragEnd={onDragEnd}>第 {number} 集：</span>
      <input aria-label={`第 ${number} 集标题`} className="writingEpisodeOutlineTitle" placeholder="未命名" value={state.value?.title ?? episode.title} readOnly={!state.loaded}
        onFocus={() => { onFocus(); if (!state.loaded) void session.load(); }} onChange={(event) => workspace.editEpisode(episode.id, { title: event.target.value })} /></h2>
      <div className="writingEpisodeOutlineActions"><Button type="text" className="writingEpisodeOutlineToggle" icon={<ChevronDown size={15} aria-hidden="true" />} aria-expanded={open}
        aria-controls={`writingEpisodeOutline-${episode.id}`} aria-label={`${open ? '收起' : '展开'}第 ${number} 集大纲`} title={open ? '收起' : '展开'} onClick={onToggle} /></div>
    </div>
    <div id={`writingEpisodeOutline-${episode.id}`} className="writingEpisodeOutlineBody" aria-hidden={!open} inert={!open}><div>{open && (state.value
      ? <textarea aria-label={`第 ${number} 集分集大纲`} rows={3} value={state.value.outline} placeholder="写下本集大纲" onFocus={onFocus} onChange={(event) => workspace.editEpisode(episode.id, { outline: event.target.value })} />
      : <span role="status">{state.message || '正在读取本集大纲…'}</span>)}</div></div>
  </>;
}
