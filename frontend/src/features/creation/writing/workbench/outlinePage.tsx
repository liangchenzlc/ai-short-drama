import { Dialog } from '@host/shared/ui/Dialog';
import { confirmAction } from '@host/shared/ui/confirm';
import { createEpisodeOutline, newEpisode } from './writingDemoModel';
import type { DemoChange, DemoEpisode, DemoRun, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { Button, Checkbox, InputNumber, Select, Tabs } from 'antd';
import { ChevronDown, FileText, ListPlus, RotateCw, Sparkles } from 'lucide-react';
import { useRef, useState } from 'react';

type OutlinePageProps = {
  demo: WritingDemo;
  onChange: DemoChange;
  onOpen: (id: string) => void;
  onAdd: () => void;
  onManage: () => void;
  run: DemoRun;
  busy: boolean;
  onStop: () => void;
};
type OutlineTab = 'global' | 'episodes';
type GenerationTarget = OutlineTab | DemoEpisode;

export function OutlinePage({ demo, onChange, onOpen, onAdd, onManage, run, busy, onStop }: OutlinePageProps) {
  const [tab, setTab] = useState<OutlineTab>('global');
  const [generationTarget, setGenerationTarget] = useState<GenerationTarget | null>(null);
  const [count, setCount] = useState(demo.settings.plannedEpisodes ?? 10);
  const [overwrite, setOverwrite] = useState(false);
  const content = [...demo.sections, ...demo.other].filter(Boolean).join('\n\n');
  const emptyEpisodes = demo.episodes.filter((episode) => !episode.summary.trim()).length;
  const batchGeneration = generationTarget === 'episodes';
  const generationTitle = batchGeneration ? 'AI 生成分集大纲' : generationTarget === 'global'
    ? `AI 生成${demo.settings.series ? '全局' : ''}大纲` : 'AI 生成本集大纲';

  async function openGeneration(target: GenerationTarget) {
    const replacingGlobal = target === 'global' && content.trim();
    const replacingEpisode = typeof target === 'object' && target.summary.trim();
    if ((replacingGlobal || replacingEpisode) && !await confirmAction(`开始生成后，将覆盖${replacingGlobal ? '当前' + (demo.settings.series ? '全局' : '故事') : '本集'}大纲，且无法恢复。`, {
      title: '重新生成大纲', confirmText: '继续', danger: true,
    })) return;
    setCount(demo.settings.plannedEpisodes ?? 10);
    setOverwrite(false);
    setGenerationTarget(target);
  }

  function generate() {
    if (generationTarget === 'global') {
      const text = [
        demo.synopsis.trim() || demo.logline.trim() || '一个意外打破主角平静的生活，迫使主角踏上寻找真相的旅程。',
        '主角沿着线索逐步接近真相，却发现自己也身处冲突之中。随着阻碍不断升级，原有的信任受到考验，主角必须承担选择带来的代价。',
        '在最后的对峙中，主角直面一直回避的问题，作出决定。核心冲突随之得到回应，人物也在这段经历中完成了改变。',
      ].join('\n\n');
      const chunks = text.match(/[\s\S]{1,12}/g) ?? [];
      setGenerationTarget(null);
      run(chunks.map((chunk, index) => (previous) => ({ ...previous,
        sections: [index === 0 ? chunk : previous.sections[0] + chunk], other: [],
      })));
      return;
    }
    if (generationTarget && typeof generationTarget === 'object') {
      const id = generationTarget.id;
      setGenerationTarget(null);
      run([(previous) => ({ ...previous, episodes: previous.episodes.map((episode, index) => episode.id === id
        ? { ...episode, summary: createEpisodeOutline(index + 1) } : episode) })]);
      return;
    }
    const total = Math.max(1, Math.min(100, count));
    const targets = overwrite ? demo.episodes.slice(0, total).map((episode) => episode.id) : [];
    const steps = Array.from({ length: total }, (_, index) => {
      const id = crypto.randomUUID();
      return (previous: WritingDemo) => {
        const targetIndex = targets[index] ? previous.episodes.findIndex((episode) => episode.id === targets[index])
          : previous.episodes.findIndex((episode) => !episode.summary.trim());
        const number = targetIndex >= 0 ? targetIndex + 1 : previous.episodes.length + 1;
        const target = targetIndex >= 0 ? previous.episodes[targetIndex] : newEpisode(id);
        const next = { ...target, title: target.title || `第 ${String(number).padStart(2, '0')} 集`, summary: createEpisodeOutline(number) };
        const episodes = [...previous.episodes];
        if (targetIndex >= 0) episodes[targetIndex] = next;
        else episodes.push(next);
        return { ...previous, episodes };
      };
    });
    setGenerationTarget(null);
    run(steps);
  }

  const globalOutline = <div className="writingDocumentScroll writingGlobalOutline">
    <textarea className="writingSingleOutlineInput" aria-label={demo.settings.series ? '全局大纲' : '故事大纲'}
      value={content} placeholder={demo.settings.series ? '写下全局大纲' : '写下故事大纲'} readOnly={busy}
      onChange={(event) => onChange({ ...demo, sections: [event.target.value], other: [] })} />
  </div>;

  return <div className={`writingDocument writingOutline${demo.settings.series ? '' : ' writingSingleOutline'}`}>
    <header className="writingPageHeader"><h1>{demo.settings.series ? '剧本大纲' : '故事大纲'}</h1>
      {busy ? <Button onClick={onStop}>停止</Button>
        : <Button type="primary" icon={<Sparkles size={14} aria-hidden="true" />}
          onClick={() => openGeneration(demo.settings.series ? tab : 'global')}>AI 生成</Button>}
    </header>
    {demo.settings.series ? <Tabs className="writingOutlineTabs" activeKey={tab} onChange={(key) => setTab(key as OutlineTab)}
      items={[
        { key: 'global', label: '全局大纲', children: globalOutline },
        { key: 'episodes', label: '分集大纲', children: <EpisodeOutlineList demo={demo} onChange={onChange}
          onOpen={onOpen} onAdd={onAdd} onManage={onManage} busy={busy} onGenerate={openGeneration} /> },
      ]} /> : globalOutline}
    {generationTarget && <Dialog title={generationTitle} className="writingDialog writingOutlineGeneration" onClose={() => setGenerationTarget(null)}>
      <div className="writingDialogBody"><label className="writingDialogField"><span>文本模型</span>
        <Select aria-label="文本模型" value="demo" options={[{ value: 'demo', label: '演示文本模型' }]} />
      </label>
        {batchGeneration && <>
          <label className="writingDialogField"><span>本次生成</span>
            <InputNumber aria-label="生成集数" min={1} max={100} precision={0} value={count} onChange={(value) => setCount(value ?? 1)} addonAfter="集" />
          </label>
          <Checkbox checked={overwrite} onChange={(event) => setOverwrite(event.target.checked)}>覆盖已有分集大纲</Checkbox>
          <p>{overwrite ? `将覆盖前 ${Math.min(count, demo.episodes.length)} 集的分集大纲，标题与正文保留；其余 ${Math.max(0, count - demo.episodes.length)} 集将新增。`
            : `将填写 ${Math.min(count, emptyEpisodes)} 个空白集并新增 ${Math.max(0, count - emptyEpisodes)} 集，已有分集大纲保留。`}</p>
        </>}
      </div>
      <footer className="writingDialogFooter"><Button onClick={() => setGenerationTarget(null)}>取消</Button>
        <Button type="primary" onClick={generate}>开始生成</Button></footer>
    </Dialog>}
  </div>;
}

function EpisodeOutlineList({ demo, onChange, onOpen, onAdd, onManage, busy, onGenerate }: Omit<OutlinePageProps, 'run' | 'onStop'> & {
  onGenerate: (episode: DemoEpisode) => void;
}) {
  const dragged = useRef<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const mismatchedScenes = demo.episodes.some((episode, index) =>
    Array.from(episode.script.matchAll(/^(\d+)-\d+/gm)).some((match) => Number(match[1]) !== index + 1));

  function moveEpisode(id: string, to: number) {
    onChange((previous) => {
      const episodes = [...previous.episodes];
      const from = episodes.findIndex((episode) => episode.id === id);
      if (from < 0 || from === to) return previous;
      const [episode] = episodes.splice(from, 1);
      episodes.splice(to, 0, episode);
      return { ...previous, episodes };
    });
  }

  function editEpisode(id: string, key: 'title' | 'summary', value: string) {
    onChange((previous) => ({ ...previous, episodes: previous.episodes.map((episode) => episode.id === id ? { ...episode, [key]: value } : episode) }));
  }

  function toggleEpisode(id: string) {
    setCollapsed((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return <div className="writingDocumentScroll"><div className="writingEpisodeOutlineContent">
    <div className="writingEpisodeOutlineToolbar"><span>{demo.episodes.length} 集{demo.settings.plannedEpisodes ? ` / 计划 ${demo.settings.plannedEpisodes} 集` : ''}</span>
      <div><Button icon={<ListPlus size={15} aria-hidden="true" />} onClick={onAdd} disabled={busy}>手动添加</Button><Button type="text" onClick={onManage}>管理剧集</Button></div>
    </div>
    {mismatchedScenes && <div className="writingConfirm" role="status">部分正文的场号与集号不一致，正文内容未自动改写。</div>}
    {demo.episodes.length ? <div className="writingEpisodeOutlineList">{demo.episodes.map((episode, index) => {
      const expanded = !collapsed.has(episode.id);
      const number = String(index + 1).padStart(2, '0');
      const bodyId = `writingEpisodeOutline-${episode.id}`;
      return <section key={episode.id} className={`writingEpisodeOutline${expanded ? '' : ' isCollapsed'}`}
        onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault();
          if (dragged.current) moveEpisode(dragged.current, index); dragged.current = null; }}>
        <div className="writingEpisodeOutlineHead">
          <h2><span className="writingEpisodeOutlineNumber" draggable={!busy} title="拖动排序"
            onDragStart={(event) => { dragged.current = episode.id; event.dataTransfer.setData('text/plain', episode.id); }} onDragEnd={() => { dragged.current = null; }}>
            第 {number} 集：</span>
            <input className="writingEpisodeOutlineTitle" aria-label={`第 ${number} 集标题`} value={episode.title} placeholder="未命名" readOnly={busy}
              onChange={(event) => editEpisode(episode.id, 'title', event.target.value)} />
          </h2>
          <div className="writingEpisodeOutlineActions">
            <Button type="text" icon={<FileText size={14} aria-hidden="true" />} onClick={() => onOpen(episode.id)}>正文</Button>
            <Button type="text" icon={<RotateCw size={14} aria-hidden="true" />} title="AI 生成本集大纲" aria-label={`AI 生成第 ${number} 集大纲`}
              disabled={busy} onClick={() => onGenerate(episode)} />
            <Button type="text" className="writingEpisodeOutlineToggle" icon={<ChevronDown size={15} aria-hidden="true" />}
              aria-expanded={expanded} aria-controls={bodyId} aria-label={`${expanded ? '收起' : '展开'}第 ${number} 集大纲`}
              onClick={() => toggleEpisode(episode.id)}>{expanded ? '收起' : '展开'}</Button>
          </div>
        </div>
        <div id={bodyId} className="writingEpisodeOutlineBody" aria-hidden={!expanded} inert={!expanded}><div>
          <textarea aria-label={`第 ${number} 集分集大纲`} rows={3} value={episode.summary} placeholder="写下本集大纲" readOnly={busy}
            onChange={(event) => editEpisode(episode.id, 'summary', event.target.value)} />
        </div></div>
      </section>;
    })}</div> : <div className="writingEmpty"><ListPlus size={25} aria-hidden="true" /><p>还没有分集</p><Button onClick={onAdd}>手动添加</Button></div>}
  </div></div>;
}
