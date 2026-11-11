import { Dialog } from '@host/shared/ui/Dialog';
import type { DemoSubject, DemoSubjectKind } from '@host/types/creation/writing/writingDemo';
import { Button } from 'antd';
import { Sparkles } from 'lucide-react';
import { useRef, useState } from 'react';
import { describeSubject, normalizeSubjectName, subjectSchema } from './subjectModel';

export function SubjectDialog({ kind, subject, subjects, mentions, onSave, onClose, onDuplicate }: {
  kind: DemoSubjectKind;
  subject: DemoSubject | null;
  subjects: DemoSubject[];
  mentions: number;
  onSave: (next: DemoSubject, replaceMentions: boolean) => void;
  onClose: () => void;
  onDuplicate: (existing: DemoSubject) => void;
}) {
  const [draft, setDraft] = useState<DemoSubject>(() => subject ?? { id: crypto.randomUUID(), kind, name: '', fields: {}, archived: false });
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState<'description' | 'rename' | null>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const schema = subjectSchema[kind];
  const duplicate = subjects.find((item) => item.id !== draft.id && item.kind === kind &&
    !!normalizeSubjectName(draft.name) && normalizeSubjectName(item.name) === normalizeSubjectName(draft.name));

  function editField(key: string, value: string) {
    setDraft((previous) => ({ ...previous, fields: { ...previous.fields, [key]: value } }));
  }

  function generateDescription() {
    if (!draft.name.trim()) { setError('请先填写名称'); nameInput.current?.focus(); return; }
    editField('description', describeSubject({ ...draft, name: draft.name.trim() }));
    setConfirm(null);
  }

  function save() {
    if (!draft.name.trim()) { setError('请输入名称'); nameInput.current?.focus(); return; }
    if (duplicate) { setError('已有同名主体'); nameInput.current?.focus(); return; }
    if (subject && subject.name !== draft.name.trim() && mentions) { setConfirm('rename'); return; }
    onSave({ ...draft, name: draft.name.trim() }, false);
  }

  return <Dialog title={`${subject ? '编辑' : '新建'}${schema.label}`} className="writingDialog writingSubjectDialog" onClose={onClose}>
    <div className="writingSubjectForm">
      <label className="writingSubjectNameField"><span>{schema.nameLabel}</span>
        <input ref={nameInput} aria-label="主体名称" aria-invalid={!!error} value={draft.name} placeholder={schema.nameLabel}
          onChange={(event) => { setDraft((previous) => ({ ...previous, name: event.target.value })); setError(''); setConfirm(null); }} />
      </label>
      {error && <div className="writingFieldError" role="alert">{error}{duplicate && <button type="button" onClick={() => onDuplicate(duplicate)}>
        {duplicate.archived ? '恢复该主体' : '打开该主体'}</button>}</div>}
      <div className="writingSubjectMetaFields">{schema.fields.map((field) => <label key={field.key}><span>{field.label}</span>
        {field.options ? <select aria-label={field.label} value={draft.fields[field.key] ?? ''} onChange={(event) => editField(field.key, event.target.value)}>
          <option value="">未选择</option>{field.options.map((option) => <option key={option} value={option}>{option}</option>)}
        </select> : <input aria-label={field.label} value={draft.fields[field.key] ?? ''} placeholder={field.placeholder}
          onChange={(event) => editField(field.key, event.target.value)} />}
      </label>)}</div>
      <label className="writingSubjectSummaryField"><span>一句话设定</span><textarea aria-label="一句话设定" rows={2}
        value={draft.fields.summary ?? ''} placeholder={schema.summary} onChange={(event) => editField('summary', event.target.value)} /></label>
      <div className="writingSubjectDescriptionField"><div className="writingSubjectDescriptionHead"><label htmlFor="subjectDescription">描述</label>
        <Button type="text" size="small" icon={<Sparkles size={14} aria-hidden="true" />}
          onClick={() => draft.fields.description?.trim() ? setConfirm('description') : generateDescription()}>AI 生成描述</Button></div>
        {confirm === 'description' && <div className="writingSubjectInlineConfirm" role="alert"><span>将替换当前描述，其他内容保留。</span>
          <button type="button" onClick={() => setConfirm(null)}>取消</button><button type="button" onClick={generateDescription}>继续生成</button></div>}
        <textarea id="subjectDescription" aria-label="描述" value={draft.fields.description ?? ''} placeholder={schema.description}
          onChange={(event) => editField('description', event.target.value)} />
      </div>
    </div>
    <footer className="writingSubjectDialogFooter">
      {confirm === 'rename' ? <><span>正文中有 {mentions} 集提及「{subject?.name}」，是否同步替换？</span>
        <Button onClick={() => setConfirm(null)}>返回</Button>
        <Button onClick={() => onSave({ ...draft, name: draft.name.trim() }, false)}>保留原文</Button>
        <Button type="primary" onClick={() => onSave({ ...draft, name: draft.name.trim() }, true)}>一并替换</Button></> :
        <><Button onClick={onClose}>取消</Button><Button type="primary" onClick={save}>保存</Button></>}
    </footer>
  </Dialog>;
}
