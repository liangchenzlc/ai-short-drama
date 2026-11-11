import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { DemoGenerationTarget, DemoPage, DemoSettings, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { Button, Drawer, Dropdown } from 'antd';
import { ArrowDown, ArrowUp, BookOpenText, ChevronDown, ChevronLeft, ChevronRight, FileText, GripVertical, ListTree, Plus, Settings2, Shapes, X } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useSearchParams } from 'react-router-dom';
import { OutlinePage } from './outlinePage';
import { ScriptEditor } from './scriptEditor';
import { ScriptList } from './scriptList';
import { SetupPage } from './setupPage';
import { SubjectsPage } from './subjectsPage';
import { SynopsisPage } from './synopsisPage';
import { appendEpisode, createSetupGeneration } from './writingDemoModel';
import { useWritingDemo } from './useWritingDemo';
import './writingDemo.css';

const pages: DemoPage[] = ['synopsis', 'outline', 'subjects', 'script'];

export function WritingWorkbench({ projectId, accountId, registerBarrier }: {
  projectId: string;
  accountId?: string;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
}) {
  const barrierRef = useRef(registerBarrier);
  barrierRef.current = registerBarrier;
  const registerChild = useCallback((barrier: NavigationBarrier | null) => barrierRef.current?.(barrier), []);
  const { demo, change, flush, status } = useWritingDemo(projectId, accountId, registerChild);
  const [parameters, setParameters] = useSearchParams();
  const [settings, setSettings] = useState<DemoSettings>(demo.settings);
  const [editing, setEditing] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [header, setHeader] = useState<HTMLElement | null>(null);
  const generationTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requested = parameters.get('writingDemo') as DemoPage | null;
  const page = requested && pages.includes(requested) ? requested : 'synopsis';
  const selectedEpisode = demo.episodes.find((episode) => episode.id === parameters.get('demoEpisode'));
  const episodeId = selectedEpisode?.id ?? (demo.settings.series ? undefined : demo.episodes[0]?.id);
  const showingScriptList = page === 'script' && demo.settings.series && !selectedEpisode;
  const currentEpisode = demo.episodes.findIndex((episode) => episode.id === episodeId);
  const saveLabel = status === 'dirty' ? '未保存' : status === 'failed' ? '本机保存失败' : '已保存至本机';
  useLayoutEffect(() => {
    const target = document.getElementById('writingDemoHeader');
    setHeader((previous) => previous === target ? previous : target);
  });

  function navigate(next: DemoPage, id?: string) {
    if (!flush()) return;
    setParameters((previous) => {
      const copy = new URLSearchParams(previous);
      copy.set('writingDemo', next);
      if (id) copy.set('demoEpisode', id);
      return copy;
    });
  }

  function selectEpisode(id?: string) {
    if (!flush()) return;
    setParameters((previous) => {
      const copy = new URLSearchParams(previous);
      if (id) copy.set('demoEpisode', id);
      else copy.delete('demoEpisode');
      return copy;
    });
  }

  function addEpisode(open = false) {
    const id = crypto.randomUUID();
    change((previous) => appendEpisode(previous, id));
    setParameters((previous) => { const copy = new URLSearchParams(previous); copy.set('demoEpisode', id);
      if (open) copy.set('writingDemo', 'script'); return copy; }, { replace: true });
  }

  function stop() {
    if (generationTimer.current) clearTimeout(generationTimer.current);
    generationTimer.current = null;
    setBusy(false);
  }

  function run(steps: ((previous: WritingDemo) => WritingDemo)[]) {
    if (busy || !steps.length) return;
    setBusy(true);
    let index = 0;
    const advance = () => {
      change(steps[index]);
      index += 1;
      if (index < steps.length) generationTimer.current = setTimeout(advance, 90);
      else { generationTimer.current = null; setBusy(false); }
    };
    generationTimer.current = setTimeout(advance, 90);
  }

  useEffect(() => () => { if (generationTimer.current) clearTimeout(generationTimer.current); }, []);

  function saveSettings(targets: DemoGenerationTarget[]) {
    stop();
    const next = createSetupGeneration(settings, targets);
    change(next);
    setEditing(false);
    setParameters((previous) => { const copy = new URLSearchParams(previous); copy.set('writingDemo', 'synopsis'); copy.delete('demoEpisode'); return copy; }, { replace: true });
  }

  const heading = demo.settings.series ? '剧本大纲' : '故事大纲';
  const items = [
    { id: 'synopsis' as const, label: '故事梗概', icon: BookOpenText, filled: !!demo.synopsis.trim() },
    { id: 'outline' as const, label: heading, icon: ListTree, filled: [...demo.sections, ...demo.other].some((item) => !!item.trim()) || (demo.settings.series && demo.episodes.some((item) => !!item.summary.trim())) },
    { id: 'subjects' as const, label: '主体设定', icon: Shapes, filled: demo.subjects.some((item) => !!item.name.trim() && !item.archived) },
    { id: 'script' as const, label: '剧本正文', icon: FileText, filled: demo.episodes.some((item) => !!item.script.trim()) },
  ];

  const headerControls = <div className="writingHeaderControls">
    {demo.ready && !editing && <>
      <Button type="text" className="writingSettingsButton" icon={<Settings2 size={15} />} onClick={() => { if (flush()) { setSettings(demo.settings); setEditing(true); } }}>作品设置</Button>
      {demo.settings.series && demo.episodes.length > 0 && <Dropdown trigger={['click']} menu={{
        selectedKeys: [episodeId ?? 'all'],
        items: [{ key: 'all', label: '全部剧集' }, { type: 'divider' as const }, ...demo.episodes.map((episode, index) => ({ key: episode.id,
          label: `第 ${String(index + 1).padStart(2, '0')} 集${episode.title ? ` · ${episode.title}` : ''}` })),
          { type: 'divider' as const }, { key: 'manage', label: '管理剧集' }],
        onClick: ({ key }) => {
          if (key === 'manage') { setDrawer(true); return; }
          selectEpisode(key === 'all' ? undefined : key);
        },
        style: { maxHeight: 360, overflowY: 'auto' },
      }}><button type="button" className="writingEpisodePicker" aria-label="切换当前集">
        {selectedEpisode ? `第 ${String(currentEpisode + 1).padStart(2, '0')} 集${selectedEpisode.title ? ` · ${selectedEpisode.title}` : ''}` : '全部剧集'}<ChevronDown size={13} />
      </button></Dropdown>}
    </>}
    <span className="writingDemoTag" title="写作内容仅保存在本机，AI 生成和改写均为模拟结果">本机演示 · AI 模拟</span>
    {demo.ready && (page !== 'script' || showingScriptList) && <span className="writingHeaderSave" role="status">{saveLabel}
      {status === 'failed' && <button type="button" onClick={flush}>重试</button>}</span>}
  </div>;

  return <>
    {header && createPortal(headerControls, header)}
    {!demo.ready || editing ? <SetupPage settings={settings} editing={demo.ready} onChange={setSettings}
      onSubmit={saveSettings} onCancel={() => { setSettings(demo.settings); setEditing(false); }} /> :
      <div className={`writingWorkbench${collapsed ? ' isNavCollapsed' : ''}`}>
        <nav className="writingNav" aria-label="剧本创作">
          <div className="writingNavTitle"><span>剧本创作</span><button type="button" onClick={() => setCollapsed(!collapsed)} aria-label={collapsed ? '展开功能列表' : '收起功能列表'}>{collapsed ? <ChevronRight size={16} aria-hidden="true" /> : <ChevronLeft size={16} aria-hidden="true" />}</button></div>
          {items.map(({ id, label, icon: PageIcon, filled }) => <button key={id} type="button" title={label}
            className={`writingNavItem${page === id ? ' isCurrent' : ''}`} aria-current={page === id ? 'page' : undefined}
            onClick={() => navigate(id)}><PageIcon size={16} aria-hidden="true" /><span>{label}</span>{filled && <i />}</button>)}
        </nav>
        <div className="writingWorkbenchMain">
          {page === 'synopsis' && <SynopsisPage demo={demo} onChange={change} onNext={() => navigate('outline')}
            run={run} busy={busy} onStop={stop} />}
          {page === 'outline' && <OutlinePage demo={demo} onChange={change} onOpen={(id) => navigate('script', id)} onAdd={() => addEpisode()}
            onManage={() => setDrawer(true)} run={run} busy={busy} onStop={stop} />}
          {page === 'subjects' && <SubjectsPage demo={demo} onChange={change} run={run} busy={busy} onStop={stop} />}
          {showingScriptList && <ScriptList episodes={demo.episodes} onOpen={(id) => navigate('script', id)} onAdd={() => addEpisode(true)} busy={busy} />}
          {page === 'script' && !showingScriptList && <ScriptEditor demo={demo} episodeId={episodeId} onChange={change} onAdd={() => addEpisode(true)}
            onBack={() => selectEpisode()} run={run} busy={busy} onStop={stop} />}
        </div>
      </div>}
    <EpisodeDrawer open={drawer} demo={demo} current={episodeId} onClose={() => setDrawer(false)} onChange={change}
      onAdd={() => addEpisode()} onSelect={selectEpisode} />
  </>;
}

function EpisodeDrawer({ open, demo, current, onClose, onChange, onAdd, onSelect }: {
  open: boolean;
  demo: WritingDemo;
  current?: string;
  onClose: () => void;
  onChange: (next: WritingDemo | ((previous: WritingDemo) => WritingDemo)) => void;
  onAdd: () => void;
  onSelect: (id: string) => void;
}) {
  const [removing, setRemoving] = useState<string | null>(null);
  const drag = useRef<string | null>(null);

  function move(id: string, to: number) {
    onChange((previous) => {
      const episodes = [...previous.episodes];
      const from = episodes.findIndex((episode) => episode.id === id);
      if (from < 0 || to < 0 || to >= episodes.length) return previous;
      const [item] = episodes.splice(from, 1);
      episodes.splice(to, 0, item);
      return { ...previous, episodes };
    });
  }

  return <Drawer title="管理剧集" open={open} onClose={onClose} width={420} className="writingEpisodeDrawer"
    footer={<Button icon={<Plus size={15} aria-hidden="true" />} onClick={onAdd}>新增一集</Button>}>
    {!demo.episodes.length && <p className="writingDrawerEmpty">还没有分集</p>}
    <div className="writingDrawerList">{demo.episodes.map((episode, index) => <div className={`writingDrawerEpisode${current === episode.id ? ' isCurrent' : ''}`}
      key={episode.id} draggable onDragStart={() => { drag.current = episode.id; }} onDragOver={(event) => event.preventDefault()}
      onDrop={() => { if (drag.current) move(drag.current, index); drag.current = null; }}>
      <div className="writingDrawerRow"><span className="writingDragHandle" aria-hidden="true"><GripVertical size={15} /></span><button type="button" className="writingDrawerNumber"
        onClick={() => { onSelect(episode.id); onClose(); }}>{String(index + 1).padStart(2, '0')}</button>
        <input aria-label={`管理第 ${String(index + 1).padStart(2, '0')} 集标题`} value={episode.title} placeholder="未命名"
          onChange={(event) => onChange((previous) => ({ ...previous, episodes: previous.episodes.map((item) => item.id === episode.id
            ? { ...item, title: event.target.value } : item) }))} />
        <button type="button" aria-label="上移" disabled={index === 0} onClick={() => move(episode.id, index - 1)}><ArrowUp size={14} aria-hidden="true" /></button>
        <button type="button" aria-label="下移" disabled={index === demo.episodes.length - 1} onClick={() => move(episode.id, index + 1)}><ArrowDown size={14} aria-hidden="true" /></button>
        <button type="button" aria-label="删除本集" onClick={() => setRemoving(episode.id)}><X size={14} aria-hidden="true" /></button></div>
      {removing === episode.id && <div className="writingDrawerConfirm">将移除本集纲要和正文，主体保留。
        <div><button type="button" onClick={() => setRemoving(null)}>取消</button><button type="button" onClick={() => {
          onChange((previous) => ({ ...previous, episodes: previous.episodes.filter((item) => item.id !== episode.id) })); setRemoving(null);
        }}>删除</button></div></div>}
    </div>)}</div>
  </Drawer>;
}
