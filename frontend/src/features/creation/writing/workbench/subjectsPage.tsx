import { confirmAction } from '@host/shared/ui/confirm';
import type { DemoChange, DemoRun, DemoSubject, DemoSubjectKind, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { Button, Empty } from 'antd';
import { ChevronRight, MapPin, Package, Plus, Sparkles } from 'lucide-react';
import { useRef, useState } from 'react';
import { SubjectDetails } from './subjectDetails';
import { SubjectDialog } from './subjectDialog';
import { createGeneratedSubjects, normalizeSubjectName, subjectFieldValue, subjectKinds, subjectSchema } from './subjectModel';
import './subjects.css';

export function SubjectsPage({ demo, onChange, run, busy, onStop }: {
  demo: WritingDemo;
  onChange: DemoChange;
  run: DemoRun;
  busy: boolean;
  onStop: () => void;
}) {
  const [kind, setKind] = useState<DemoSubjectKind>(() => subjectKinds.find((id) => demo.subjects.some((item) => item.kind === id && !item.archived)) ?? 'character');
  const [selected, setSelected] = useState<string | null>(null);
  const [editor, setEditor] = useState<{ subject: DemoSubject | null } | null>(null);
  const [notice, setNotice] = useState('');
  const canvas = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const collection = demo.subjects.filter((subject) => subject.kind === kind && !subject.archived);
  const subject = collection.find((item) => item.id === selected);
  const mentioned = subject ? demo.episodes.filter((episode) => !!subject.name && episode.script.includes(subject.name)).length : 0;

  function selectKind(next: DemoSubjectKind) {
    setKind(next);
    setSelected(null);
  }

  function save(next: DemoSubject, replaceMentions: boolean) {
    const original = editor?.subject;
    onChange((previous) => ({ ...previous,
      subjects: original ? previous.subjects.map((item) => item.id === next.id ? next : item) : [...previous.subjects, next],
      episodes: replaceMentions && original ? previous.episodes.map((episode) => ({ ...episode,
        script: episode.script.split(original.name).join(next.name) })) : previous.episodes,
    }));
    setEditor(null);
    setSelected(next.id);
  }

  function openDuplicate(existing: DemoSubject) {
    if (existing.archived) onChange((previous) => ({ ...previous, subjects: previous.subjects.map((item) => item.id === existing.id ? { ...item, archived: false } : item) }));
    setEditor(null);
    setSelected(existing.id);
  }

  async function remove(archive: boolean) {
    if (!subject) return;
    const accepted = await confirmAction(archive ? `归档「${subject.name}」后，新生成中不可选择，历史内容保留。`
      : `删除「${subject.name}」后无法恢复。`, { title: archive ? '归档主体' : '删除主体', confirmText: archive ? '归档' : '删除', danger: true });
    if (!accepted) return;
    onChange((previous) => ({ ...previous, subjects: archive
      ? previous.subjects.map((item) => item.id === subject.id ? { ...item, archived: true } : item)
      : previous.subjects.filter((item) => item.id !== subject.id) }));
    setSelected(null);
  }

  function generate() {
    const examples = createGeneratedSubjects();
    const archived = demo.subjects.filter((item) => item.archived && examples.some((example) => example.kind === item.kind && normalizeSubjectName(example.name) === normalizeSubjectName(item.name)));
    setNotice(archived.length ? `「${archived.map((item) => item.name).join('、')}」已归档，可新建同名主体时恢复原记录。` : '');
    const pending = examples.filter((example) => !demo.subjects.some((item) => item.kind === example.kind && normalizeSubjectName(item.name) === normalizeSubjectName(example.name)));
    run(pending.map((example) => (previous) => ({ ...previous, subjects: [...previous.subjects, example] })));
  }

  return <div className="writingDocument writingSubjects">
    <header className="writingPageHeader"><h1>主体设定</h1>
      <Button icon={<Plus size={15} aria-hidden="true" />} disabled={busy} onClick={() => setEditor({ subject: null })}>新建主体</Button>
      {busy ? <Button onClick={onStop}>停止</Button> : <Button type="primary" icon={<Sparkles size={14} aria-hidden="true" />} onClick={generate}>AI 生成</Button>}
    </header>
    {notice && <div className="writingConfirm" role="status"><span>{notice}</span><button type="button" onClick={() => setNotice('')}>关闭</button></div>}
    <div className="writingSubjectToolbar"><div className="writingSubjectTabs" role="tablist" aria-label="主体分类">{subjectKinds.map((id) => <button key={id} type="button"
      role="tab" aria-selected={kind === id} aria-controls="writingSubjectCards" id={`writingSubjectTab-${id}`} tabIndex={kind === id ? 0 : -1} className={kind === id ? 'isSelected' : ''}
      onClick={() => selectKind(id)} onKeyDown={(event) => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        let index = (subjectKinds.indexOf(id) + (event.key === 'ArrowRight' ? 1 : -1) + subjectKinds.length) % subjectKinds.length;
        if (event.key === 'Home') index = 0;
        if (event.key === 'End') index = subjectKinds.length - 1;
        const next = subjectKinds[index];
        selectKind(next);
        document.getElementById(`writingSubjectTab-${next}`)?.focus();
      }}>
      {subjectSchema[id].label}<span>{demo.subjects.filter((item) => item.kind === id && !item.archived).length}</span></button>)}</div></div>
    <div ref={canvas} className="writingSubjectsBody">
      <div className="writingSubjectGridScroll" id="writingSubjectCards" role="tabpanel" aria-labelledby={`writingSubjectTab-${kind}`}>
        {collection.length ? <div className="writingSubjectGrid">{collection.map((item) => <button type="button" key={item.id} aria-label={item.name}
          aria-pressed={subject?.id === item.id} className={`writingSubjectCard${subject?.id === item.id ? ' isSelected' : ''}`}
          onClick={(event) => { opener.current = event.currentTarget; setSelected(item.id); }}>
          <div className="writingSubjectCardTop"><div className="writingSubjectAvatar" aria-hidden="true">
            {kind === 'character' && <span>{item.name.trim().slice(0, 1)}</span>}
            {kind === 'scene' && <MapPin size={28} strokeWidth={1.4} />}{kind === 'prop' && <Package size={28} strokeWidth={1.4} />}
          </div><div className="writingSubjectCardIdentity"><span className="writingSubjectRole">{item.fields.role || subjectSchema[kind].label}</span>
            <strong>{item.name}</strong><span className="writingSubjectCardMeta">{subjectSchema[kind].fields.filter((field) => field.key !== 'role')
              .map((field) => subjectFieldValue(field.key, item.fields[field.key])).filter(Boolean).join(' · ')}</span>
          </div><ChevronRight size={15} aria-hidden="true" /></div>
          <p>{item.fields.summary || '尚未填写一句话设定'}</p>
        </button>)}</div> : <div className="writingSubjectEmpty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`还没有${subjectSchema[kind].label}`} /></div>}
      </div>
      {subject && <SubjectDetails subject={subject} canvas={canvas} mentions={mentioned}
        onClose={() => { setSelected(null); opener.current?.focus({ preventScroll: true }); }}
        onEdit={() => setEditor({ subject })} onRemove={(archive) => void remove(archive)} />}
    </div>
    {editor && <SubjectDialog kind={kind} subject={editor.subject} subjects={demo.subjects} mentions={editor.subject ? mentioned : 0}
      onSave={save} onClose={() => setEditor(null)} onDuplicate={openDuplicate} />}
  </div>;
}
