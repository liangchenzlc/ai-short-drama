import CodeMirror, { Decoration, EditorView, ViewPlugin, keymap, type ViewUpdate } from '@uiw/react-codemirror';
import type { DemoChange, DemoRun, DemoSubject, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { Dialog } from '@host/shared/ui/Dialog';
import { confirmAction } from '@host/shared/ui/confirm';
import { Button, Select } from 'antd';
import { ArrowLeft, Sparkles, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import './script.css';

type RewriteAction = '改写' | '扩写' | '精简' | '加冲突';
type ScriptSelection = { from: number; to: number; left: number; top: number };

export function ScriptEditor({ demo, episodeId, onChange, onAdd, onBack, run, busy, onStop }: {
  demo: WritingDemo;
  episodeId: string | undefined;
  onChange: DemoChange;
  onAdd: () => void;
  onBack: () => void;
  run: DemoRun;
  busy: boolean;
  onStop: () => void;
}) {
  const [generationOpen, setGenerationOpen] = useState(false);
  const [selection, setSelection] = useState<ScriptSelection | null>(null);
  const [rewrite, setRewrite] = useState<RewriteAction | null>(null);
  const [instruction, setInstruction] = useState('');
  const [detail, setDetail] = useState<DemoSubject | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const positions = useRef<Record<string, number>>({});
  const episode = demo.episodes.find((item) => item.id === episodeId);
  const number = Math.max(0, demo.episodes.findIndex((item) => item.id === episodeId)) + 1;
  const content = episode?.script ?? '';
  const words = Array.from(content.replace(/\s/g, '')).length;
  const seconds = Math.round(words / 10);
  const sceneCount = Array.from(content.matchAll(/^\d+-\d+[^\n]*/gm)).length;
  const warning = words > 0 && demo.settings.minutes !== null && Math.abs(seconds - demo.settings.minutes * 60) > demo.settings.minutes * 60 * 0.3;

  const extensions = useMemo(() => [EditorView.lineWrapping, EditorView.contentAttributes.of({ 'aria-label': '剧本正文' }), keymap.of([{
    key: 'Tab', run: (view) => {
      const selection = view.state.selection.main;
      const line = view.state.doc.lineAt(selection.head);
      if (!selection.empty || selection.head !== line.to || !/^\d+-\d+/.test(line.text)) return false;
      view.dispatch({ changes: { from: selection.head, insert: '\t' }, selection: { anchor: selection.head + 1 } });
      return true;
    },
  }]), ViewPlugin.fromClass(class {
    decorations: ReturnType<typeof Decoration.set>;
    constructor(view: EditorView) { this.decorations = decorate(view, demo.subjects); }
    update(update: ViewUpdate) { if (update.docChanged || update.viewportChanged) this.decorations = decorate(update.view, demo.subjects); }
  }, {
    decorations: (plugin) => plugin.decorations,
    eventHandlers: { click: (event) => {
      const target = event.target instanceof HTMLElement ? event.target.closest<HTMLElement>('[data-writing-subject]') : null;
      const subject = demo.subjects.find((item) => item.id === target?.dataset.writingSubject);
      if (subject) setDetail(subject);
      return false;
    } },
  })], [demo.subjects]);

  useEffect(() => { setSelection(null); setRewrite(null); setDetail(null); setGenerationOpen(false); }, [episodeId]);

  function edit(patch: { title?: string; script?: string }) {
    if (!episodeId) return;
    onChange((previous) => ({ ...previous, episodes: previous.episodes.map((item) => item.id === episodeId ? { ...item, ...patch } : item) }));
  }

  function updateSelection(update: ViewUpdate) {
    const range = update.state.selection.main;
    if (range.empty || update.view.composing || busy) { setSelection(null); return; }
    const start = update.view.coordsAtPos(range.from);
    const end = update.view.coordsAtPos(range.to);
    if (!start || !end) return;
    setSelection({ from: range.from, to: range.to, left: Math.max(12, Math.min(start.left, window.innerWidth - 330)),
      top: start.top > 55 ? start.top - 46 : end.bottom + 8 });
  }

  async function openGeneration() {
    if (content.trim() && !await confirmAction(`开始生成后，将覆盖${demo.settings.series ? `第 ${String(number).padStart(2, '0')} 集` : '当前'}正文（${words} 字），且无法恢复。`, {
      title: '重新生成正文', confirmText: '继续', danger: true,
    })) return;
    setGenerationOpen(true);
  }

  function generate() {
    if (!episode) return;
    const text = `${String(number).padStart(2, '0')}-01 夜 内 旧车站\n\n林晚推开门，停在昏暗的灯下。\n\n林晚：这封信，是谁留下的？\n\n远处传来脚步声。她转过身，手里的信微微颤动。`;
    const chunks = text.match(/[\s\S]{1,12}/g) ?? [];
    setGenerationOpen(false);
    run(chunks.map((chunk, index) => (previous) => ({ ...previous, episodes: previous.episodes.map((item) => item.id === episode.id
      ? { ...item, script: index === 0 ? chunk : item.script + chunk } : item) })));
  }

  function applyRewrite() {
    const view = viewRef.current;
    if (!view || !selection || !rewrite) return;
    const original = view.state.doc.sliceString(selection.from, selection.to);
    const suffix = rewrite === '扩写' ? '，周围的一切仿佛也随之安静下来。' : rewrite === '加冲突' ? '，但新的阻碍立刻出现了。' : '';
    const replacement = rewrite === '精简' ? original.slice(0, Math.max(1, Math.ceil(original.length * 0.7)))
      : rewrite === '改写' ? `这一刻，${original}` : original + suffix;
    view.dispatch({ changes: { from: selection.from, to: selection.to, insert: replacement }, selection: { anchor: selection.from, head: selection.from + replacement.length } });
    view.focus();
    setRewrite(null);
    setSelection(null);
    setInstruction('');
  }

  if (!episode) return <div className="writingDocument"><header className="writingPageHeader"><h1>剧本正文</h1></header>
    <div className="writingEmpty writingEmptyDocument"><p>还没有分集</p><Button type="primary" onClick={onAdd}>新增一集</Button></div></div>;

  return <div className="writingDocument writingScript">
    <header className="writingPageHeader">
      {demo.settings.series && <Button type="text" className="writingScriptBack" icon={<ArrowLeft size={15} aria-hidden="true" />} onClick={onBack}>返回列表</Button>}
      <div className="writingScriptHeading">
        {demo.settings.series && <span>第 {String(number).padStart(2, '0')} 集</span>}
        <input aria-label="本集标题" value={episode.title} placeholder="剧本正文" onChange={(event) => edit({ title: event.target.value })} />
      </div>
      {busy ? <Button onClick={onStop}>停止</Button> : <Button type="primary" icon={<Sparkles size={14} />}
        onClick={openGeneration}>{content.trim() ? '重新生成' : '生成本集正文'}</Button>}
    </header>
    <div className="writingScriptArea">
      <CodeMirror key={episode.id} className="writingCodeEditor" value={content} theme="dark" extensions={extensions} editable={!busy}
        aria-label="剧本正文" placeholder="在这里写，或让 AI 按本集纲要起草"
        basicSetup={{ lineNumbers: false, foldGutter: false, highlightActiveLine: false, highlightActiveLineGutter: false }}
        indentWithTab={false} onCreateEditor={(view) => { viewRef.current = view; const scrollTop = positions.current[episode.id] ?? 0;
          view.requestMeasure({ read: () => scrollTop, write: (position) => { view.scrollDOM.scrollTop = position; } }); }}
        onScrollCapture={(event) => { const element = event.target as HTMLElement; if (element.classList.contains('cm-scroller')) positions.current[episode.id] = element.scrollTop; }}
        onChange={(script) => edit({ script })} onUpdate={updateSelection} />
    </div>
    <footer className={`writingScriptFooter${warning ? ' isWarning' : ''}`}>{sceneCount} 场 · {words} 字 · 约 {Math.floor(seconds / 60)}′{String(seconds % 60).padStart(2, '0')}″</footer>
    {generationOpen && <ScriptGenerationDialog target={`${demo.settings.series ? `第 ${String(number).padStart(2, '0')} 集 · ` : ''}${episode.title || '剧本正文'}`}
      onClose={() => setGenerationOpen(false)} onGenerate={generate} />}
    {selection && !rewrite && createPortal(<div className="writingSelectionBar" role="toolbar" aria-label="选区操作"
      style={{ left: selection.left, top: selection.top }} onMouseDown={(event) => event.preventDefault()}>
      {(['改写', '扩写', '精简', '加冲突'] as const).map((action) => <button key={action} type="button" onClick={() => setRewrite(action)}>{action}</button>)}
    </div>, document.body)}
    {selection && rewrite && createPortal(<div className="writingRewritePanel" role="dialog" aria-label={`${rewrite}选区`}
      style={{ left: selection.left, top: Math.max(12, Math.min(selection.top, window.innerHeight - 220)) }}>
      <div><strong>{rewrite}</strong><button type="button" aria-label="关闭" onClick={() => setRewrite(null)}><X size={15} aria-hidden="true" /></button></div>
      <textarea aria-label="改写要求" placeholder="输入补充要求（选填）" value={instruction} onChange={(event) => setInstruction(event.target.value)} />
      <footer><span>演示模型</span><Button type="primary" size="small" onClick={applyRewrite}>应用</Button></footer>
    </div>, document.body)}
    {detail && createPortal(<div className="writingSubjectPopover" role="dialog" aria-label="主体资料"><button type="button" aria-label="关闭" onClick={() => setDetail(null)}><X size={15} aria-hidden="true" /></button>
      <strong>{detail.name}</strong><p>{detail.fields.identity || detail.fields.description || detail.fields.purpose || '暂无描述'}</p></div>, document.body)}
  </div>;
}

function ScriptGenerationDialog({ target, onClose, onGenerate }: { target: string; onClose: () => void; onGenerate: () => void }) {
  return <Dialog title="AI 生成正文" className="writingDialog writingScriptGeneration" onClose={onClose}>
    <div className="writingDialogBody">
      <div className="writingScriptGenerationTarget"><span>生成内容</span><strong>{target}</strong></div>
      <label className="writingDialogField"><span>文本模型</span>
        <Select aria-label="文本模型" value="demo" options={[{ value: 'demo', label: '演示文本模型' }]} /></label>
    </div>
    <footer className="writingDialogFooter"><Button onClick={onClose}>取消</Button><Button type="primary" onClick={onGenerate}>开始生成</Button></footer>
  </Dialog>;
}

function decorate(view: EditorView, subjects: DemoSubject[]) {
  const ranges = [];
  const text = view.state.doc.toString();
  for (const match of text.matchAll(/^\d+-\d+[^\n]*/gm)) ranges.push(Decoration.line({ class: 'writingSceneHeading' }).range(match.index ?? 0));
  for (const subject of subjects.filter((item) => item.name.trim() && !item.archived)) {
    let position = text.indexOf(subject.name);
    while (position >= 0) {
      ranges.push(Decoration.mark({ class: 'writingSubjectMention', attributes: { 'data-writing-subject': subject.id,
        title: [subject.name, subject.fields.identity || subject.fields.description || subject.fields.purpose].filter(Boolean).join(' · ') } }).range(position, position + subject.name.length));
      position = text.indexOf(subject.name, position + subject.name.length);
    }
  }
  return Decoration.set(ranges, true);
}
