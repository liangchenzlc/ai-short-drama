import { BusyButton } from '@host/shared/ui/busyButton';
import CodeMirror, { Decoration, EditorView, ViewPlugin, keymap, type ViewUpdate } from '@uiw/react-codemirror';
import type { SubjectRead } from '@host/types/creation/subjects/subjects';
import type { AssistantMentionReference } from '@host/types/assistant/api';
import type { WritingWorkspace } from './useWritingWorkspace';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { useWritingGeneration } from '@host/features/creation/writing/rewrite/useWritingGeneration';
import { codePointSelection, writingRewriteRequest } from '@host/features/creation/writing/rewrite/writing-requests';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
import { Button } from 'antd';
import { ArrowLeft, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import './script.css';

type RewriteAction = '改写' | '扩写' | '精简' | '加冲突';
type ScriptSelection = { from: number; to: number; left: number; top: number };

export function ScriptEditor({ workspace, episodeId, onBack, registerBarrier, onSelectedText }: {
  workspace: WritingWorkspace; episodeId: string; onBack: () => void; registerBarrier?: (barrier: NavigationBarrier | null) => void;
  onSelectedText?: (reference?: AssistantMentionReference) => void;
}) {
  const session = workspace.episodeSession(episodeId), state = session.getSnapshot();
  const generation = useWritingGeneration({ projectId: workspace.projectId, workspaceId: workspace.workspaceId, episodeId, accountId: workspace.accountId }, session, registerBarrier);
  const busy = generation.busy || generation.submitting;
  const [model, setModel] = useState(''), [resolvedModel, setResolvedModel] = useState<string | undefined>(undefined);
  const [selection, setSelection] = useState<ScriptSelection | null>(null);
  const [rewrite, setRewrite] = useState<RewriteAction | null>(null);
  const [instruction, setInstruction] = useState('');
  const [detail, setDetail] = useState<SubjectRead | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const positions = useRef<Record<string, number>>({});
  const episode = state.value;
  const series = workspace.multipleEpisodes;
  const number = workspace.episodes.find((item) => item.id === episodeId)?.position ?? 1;
  const content = episode?.script ?? '';
  const words = Array.from(content.replace(/\s/g, '')).length;
  const seconds = Math.round(words / 10);
  const sceneCount = Array.from(content.matchAll(/^\d+-\d+[^\n]*/gm)).length;
  const duration = workspace.settings?.target_episode_duration_seconds;
  const warning = words > 0 && !!duration && Math.abs(seconds - duration) > duration * 0.3;
  useEffect(() => { void session.load(); }, [session]);
  useEffect(() => () => onSelectedText?.(), [onSelectedText, episodeId]);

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
    constructor(view: EditorView) { this.decorations = decorate(view, workspace.subjects); }
    update(update: ViewUpdate) { if (update.docChanged || update.viewportChanged) this.decorations = decorate(update.view, workspace.subjects); }
  }, {
    decorations: (plugin) => plugin.decorations,
    eventHandlers: { click: (event) => {
      const target = event.target instanceof HTMLElement ? event.target.closest<HTMLElement>('[data-writing-subject]') : null;
      const subject = workspace.subjects.find((item) => item.id === target?.dataset.writingSubject);
      if (subject) setDetail(subject);
      return false;
    } },
  })], [workspace.subjects]);

  useEffect(() => { setSelection(null); setRewrite(null); setDetail(null); }, [episodeId]);

  function edit(patch: { title?: string; script?: string }) { workspace.editEpisode(episodeId, patch); }

  function updateSelection(update: ViewUpdate) {
    const range = update.state.selection.main;
    if (onSelectedText && (update.selectionSet || update.docChanged)) {
      const text = update.state.doc.sliceString(range.from, range.to);
      if (range.empty || update.view.composing || !episode || !text.trim()) onSelectedText();
      else {
        const source = update.state.doc.toString();
        const span = codePointSelection({ source, start: range.from, end: range.to, text, top: 0, left: 0 });
        onSelectedText({ kind: 'episode', id: episodeId, episode_id: episodeId, workspace_id: workspace.workspaceId,
          revision: episode.row_version, field: 'script', name: `第 ${number} 集 · 选中正文`,
          selection: { start: span.start, end: span.end, text } });
      }
    }
    if (range.empty || update.view.composing || busy) { setSelection(null); return; }
    const start = update.view.coordsAtPos(range.from);
    const end = update.view.coordsAtPos(range.to);
    if (!start || !end) return;
    const next = { from: range.from, to: range.to, left: Math.max(12, Math.min(start.left, window.innerWidth - 330)),
      top: start.top > 55 ? start.top - 46 : end.bottom + 8 };
    setSelection((previous) => previous?.from === next.from && previous.to === next.to && previous.left === next.left && previous.top === next.top ? previous : next);
  }

  async function applyRewrite() {
    const view = viewRef.current;
    if (!view || !selection || !rewrite || !episode) return;
    const captured = { source: view.state.doc.toString(), start: selection.from, end: selection.to, text: view.state.doc.sliceString(selection.from, selection.to), top: selection.top, left: selection.left };
    const accepted = await generation.submit(() => writingRewriteRequest({ projectId: workspace.projectId, workspaceId: workspace.workspaceId }, session.getSnapshot().value!, captured, `${rewrite}选中文字。${instruction.trim()}`, resolvedModel ?? ''));
    if (accepted) { setRewrite(null); setSelection(null); setInstruction(''); }
  }

  if (!episode) return <div className="writingDocument"><header className="writingPageHeader"><h1>剧本正文</h1></header><div className="writingEmpty" role="status">{state.message || '正在读取本集正文…'}</div></div>;

  return <div className="writingDocument writingScript">
    <header className="writingPageHeader">
      {series && <Button type="text" className="writingScriptBack" icon={<ArrowLeft size={16} aria-hidden="true" />} onClick={onBack}>返回列表</Button>}
      <div className="writingScriptHeading">
        {series && <span>第 {String(number).padStart(2, '0')} 集</span>}
        <input aria-label={series ? '本集标题' : '剧本标题'} value={episode.title} placeholder="剧本正文" onChange={(event) => edit({ title: event.target.value })} />
      </div>
      {generation.busy && <Button onClick={() => void generation.stop()}>停止</Button>}
    </header>
    <div className="writingScriptArea">
      <CodeMirror key={episode.id} className="writingCodeEditor" value={content} theme="dark" extensions={extensions} editable={!busy && !state.recoveryBlocked}
        aria-label="剧本正文" placeholder="写下剧本正文"
        basicSetup={{ lineNumbers: false, foldGutter: false, highlightActiveLine: false, highlightActiveLineGutter: false }}
        indentWithTab={false} onCreateEditor={(view) => { viewRef.current = view; const scrollTop = positions.current[episode.id] ?? 0;
          view.requestMeasure({ read: () => scrollTop, write: (position) => { view.scrollDOM.scrollTop = position; } }); }}
        onScrollCapture={(event) => { const element = event.target as HTMLElement; if (element.classList.contains('cm-scroller')) positions.current[episode.id] = element.scrollTop; }}
        onChange={(script) => edit({ script })} onUpdate={updateSelection} />
    </div>
    <footer className={`writingScriptFooter${warning ? ' isWarning' : ''}`}>{sceneCount} 场 · {words} 字 · 约 {Math.floor(seconds / 60)}′{String(seconds % 60).padStart(2, '0')}″</footer>
    {generation.error && <div className="writingConfirm" role="alert"><span>{generation.error}</span>{generation.uncertain && <><Button size="small" onClick={() => void generation.resolve()}>核对原任务</Button><Button size="small" onClick={() => void generation.resolve(true)}>按原请求重试</Button></>}{(generation.uncertain || generation.blocked) && <Button size="small" onClick={generation.downloadRecovery}>下载原记录</Button>}{generation.blocked && <><Button size="small" onClick={generation.rereadRecovery}>重读原记录</Button><Button size="small" onClick={() => void generation.clearBlocked()}>清理损坏记录</Button></>}</div>}
    {selection && !rewrite && createPortal(<div className="writingSelectionBar" role="toolbar" aria-label="选区操作"
      style={{ left: selection.left, top: selection.top }} onMouseDown={(event) => event.preventDefault()}>
      {(['改写', '扩写', '精简', '加冲突'] as const).map((action) => <button key={action} type="button" onClick={() => setRewrite(action)}>{action}</button>)}
    </div>, document.body)}
    {selection && rewrite && createPortal(<div className="writingRewritePanel" role="dialog" aria-label={`${rewrite}选区`}
      style={{ left: selection.left, top: Math.max(12, Math.min(selection.top, window.innerHeight - 220)) }}>
      <div><strong>{rewrite}</strong><button type="button" aria-label="关闭" onClick={() => setRewrite(null)}><X size={16} aria-hidden="true" /></button></div>
      <textarea aria-label="改写要求" placeholder="输入补充要求（选填）" value={instruction} onChange={(event) => setInstruction(event.target.value)} />
      <footer><CreationModelSelect kind="text" value={model} onChange={setModel} onResolvedChange={setResolvedModel} disabled={busy} label="选区改写" /><BusyButton type="primary" size="small" loading={generation.submitting} disabled={busy || generation.uncertain || generation.blocked || !resolvedModel} onClick={() => void applyRewrite()}>改写</BusyButton></footer>
    </div>, document.body)}
    {detail && createPortal(<div className="writingSubjectPopover" role="dialog" aria-label="主体资料"><button type="button" aria-label="关闭" onClick={() => setDetail(null)}><X size={16} aria-hidden="true" /></button>
      <strong>{detail.name}</strong><p>{detail.profile.identity || detail.description || detail.profile.purpose || '暂无描述'}</p></div>, document.body)}
  </div>;
}

function decorate(view: EditorView, subjects: SubjectRead[]) {
  const ranges = [];
  const text = view.state.doc.toString();
  for (const match of text.matchAll(/^\d+-\d+[^\n]*/gm)) ranges.push(Decoration.line({ class: 'writingSceneHeading' }).range(match.index ?? 0));
  for (const subject of subjects.filter((item) => item.name.trim() && !item.archived)) {
    let position = text.indexOf(subject.name);
    while (position >= 0) {
      ranges.push(Decoration.mark({ class: 'writingSubjectMention', attributes: { 'data-writing-subject': subject.id,
        title: [subject.name, subject.profile.identity || subject.description || subject.profile.purpose].filter(Boolean).join(' · ') } }).range(position, position + subject.name.length));
      position = text.indexOf(subject.name, position + subject.name.length);
    }
  }
  return Decoration.set(ranges, true);
}
