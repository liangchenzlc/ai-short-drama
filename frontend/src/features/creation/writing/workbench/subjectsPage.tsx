import { useSearchParams } from 'react-router-dom';
import { confirmAction } from '@host/shared/ui/confirm';
import type { SubjectKind, SubjectRead, SubjectValues } from '@host/types/creation/subjects/subjects';
import { subjectsApi } from '@host/api/creation/subjects/subjects';
import type { WritingWorkspace } from './useWritingWorkspace';
import { Button, Empty } from 'antd';
import { ChevronRight, MapPin, Package, Plus } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { SubjectDetails } from './subjectDetails';
import { SubjectDialog } from './subjectDialog';
import { subjectFieldValue, subjectKinds, subjectSchema } from './subjectModel';
import './subjects.css';

export function SubjectsPage({ workspace }: { workspace: WritingWorkspace }) {
  const [parameters, setParameters] = useSearchParams();
  const requestedSubject = parameters.get('subject');
  const busy = workspace.busy;
  const [showArchived, setShowArchived] = useState(false);
  const [kind, setKind] = useState<SubjectKind>(() => subjectKinds.find((id) => workspace.subjects.some((item) => item.kind === id && !item.archived)) ?? 'character');
  const [selected, setSelected] = useState<string | null>(null);
  const [editor, setEditor] = useState<{ subject: SubjectRead | null } | null>(null);
  const [notice, setNotice] = useState('');
  const canvas = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const collection = workspace.subjects.filter((subject) => subject.kind === kind && subject.archived === showArchived);
  const subject = collection.find((item) => item.id === selected);
  useEffect(() => {
    if (!requestedSubject) return;
    const found = workspace.subjects.find(item => item.id === requestedSubject);
    if (found) { setKind(found.kind); setShowArchived(found.archived); setSelected(found.id); }
    else if (workspace.loaded) setNotice('来源主体当前不可用。');
  }, [requestedSubject, workspace.subjects, workspace.loaded]);
  function selectSubject(id: string | null, assistant = false) {
    setSelected(id);
    setParameters(previous => {
      const next = new URLSearchParams(previous);
      if (id) next.set('subject', id); else next.delete('subject');
      if (assistant) next.set('assistant', 'open');
      return next;
    }, { replace: true });
  }
  const [mentioned, setMentioned] = useState(0);
  useEffect(() => { let active = true; setMentioned(0); if (subject) void subjectsApi.usage(workspace.projectId, workspace.workspaceId, subject.id).then((usage) => { if (active) setMentioned(usage.script_match_episode_count); }).catch((cause) => { if (active) setNotice(cause.message); }); return () => { active = false; }; }, [subject?.id, subject?.row_version, workspace.projectId, workspace.workspaceId]);

  function selectKind(next: SubjectKind) {
    setKind(next);
    selectSubject(null);
  }

  async function save(next: SubjectValues, key: string, assistant: boolean) {
    const original = editor?.subject;
    const created = original ? null : await workspace.createSubject({ kind, name: next.name, summary: next.summary, description: next.description, profile: next.profile }, key);
    const accepted = original ? await workspace.saveSubject(original, next) : !!created;
    if (!accepted) return false;
    setEditor(null); selectSubject(original?.id ?? created!.id, assistant); return true;
  }
  async function openDuplicate(existing: SubjectRead) {
    if (existing.archived && !(await workspace.saveSubject(existing, { name: existing.name, summary: existing.summary, description: existing.description, profile: existing.profile, archived: false }))) return;
    setShowArchived(false); setEditor(null); selectSubject(existing.id);
  }
  async function archive() {
    if (!subject) return;
    if (!subject.archived && !await confirmAction(`归档「${subject.name}」后，资料与历史内容保留，可随时恢复。`, { title: '归档主体', confirmText: '归档' })) return;
    if (await workspace.saveSubject(subject, { name: subject.name, summary: subject.summary, description: subject.description, profile: subject.profile, archived: !subject.archived })) selectSubject(null);
  }

  return <div className="writingDocument writingSubjects">
    <header className="writingPageHeader"><h1>主体设定</h1>
      <Button icon={<Plus size={15} aria-hidden="true" />} disabled={busy} onClick={() => setEditor({ subject: null })}>新建主体</Button>
    </header>
    {notice && <div className="writingConfirm" role="status"><span>{notice}</span><button type="button" onClick={() => setNotice('')}>关闭</button></div>}
    <div className="writingSubjectToolbar"><Button type="text" onClick={() => { setShowArchived(!showArchived); selectSubject(null); }}>{showArchived ? '返回主体' : '已归档'}</Button><div className="writingSubjectTabs" role="tablist" aria-label="主体分类">{subjectKinds.map((id) => <button key={id} type="button"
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
      {subjectSchema[id].label}<span>{workspace.subjects.filter((item) => item.kind === id && !item.archived).length}</span></button>)}</div></div>
    <div ref={canvas} className="writingSubjectsBody">
      <div className="writingSubjectGridScroll" id="writingSubjectCards" role="tabpanel" aria-labelledby={`writingSubjectTab-${kind}`}>
        {collection.length ? <div className="writingSubjectGrid">{collection.map((item) => <button type="button" key={item.id} aria-label={item.name}
          aria-pressed={subject?.id === item.id} className={`writingSubjectCard${subject?.id === item.id ? ' isSelected' : ''}`}
          onClick={(event) => { opener.current = event.currentTarget; selectSubject(item.id); }}>
          <div className="writingSubjectCardTop"><div className="writingSubjectAvatar" aria-hidden="true">
            {kind === 'character' && <span>{item.name.trim().slice(0, 1)}</span>}
            {kind === 'scene' && <MapPin size={28} strokeWidth={1.4} />}{kind === 'prop' && <Package size={28} strokeWidth={1.4} />}
          </div><div className="writingSubjectCardIdentity"><span className="writingSubjectRole">{item.profile.role || subjectSchema[kind].label}</span>
            <strong>{item.name}</strong><span className="writingSubjectCardMeta">{subjectSchema[kind].fields.filter((field) => field.key !== 'role')
              .map((field) => subjectFieldValue(field.key, item.profile[field.key])).filter(Boolean).join(' · ')}</span>
          </div><ChevronRight size={15} aria-hidden="true" /></div>
          <p>{item.summary || '尚未填写一句话设定'}</p>
        </button>)}</div> : <div className="writingSubjectEmpty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`还没有${subjectSchema[kind].label}`} /></div>}
      </div>
      {subject && <SubjectDetails subject={subject} canvas={canvas} mentions={mentioned}
        onClose={() => { selectSubject(null); opener.current?.focus({ preventScroll: true }); }}
        onEdit={() => setEditor({ subject })} onRemove={() => void archive()} />}
    </div>
    {editor && <SubjectDialog kind={kind} subject={editor.subject} subjects={workspace.subjects} mentions={editor.subject ? mentioned : 0}
      onSave={save} onClose={() => setEditor(null)} onDuplicate={(item) => void openDuplicate(item)}
      onAssistant={editor.subject && !editor.subject.archived ? () => {
        setEditor(null); selectSubject(editor.subject!.id, true);
      } : undefined} />}
  </div>;
}
