import { BusyButton } from '@host/shared/ui/busyButton';
import { Dialog } from '@host/shared/ui/Dialog';
import type { SubjectKind, SubjectRead, SubjectValues } from '@host/types/creation/subjects/subjects';
import { Button } from 'antd';
import { useRef, useState } from 'react';
import { normalizeSubjectName, subjectSchema } from './subjectModel';

export function SubjectDialog({ kind, subject, subjects, mentions, onSave, onClose, onDuplicate, onAssistant }: {
  kind: SubjectKind; subject: SubjectRead | null; subjects: SubjectRead[]; mentions: number;
  onSave: (next: SubjectValues, createKey: string, assistant: boolean) => Promise<boolean>;
  onClose: () => void; onDuplicate: (existing: SubjectRead) => void; onAssistant?: () => void;
}) {
  const [draft, setDraft] = useState<SubjectValues>(() => subject ? { name: subject.name, summary: subject.summary, description: subject.description, profile: subject.profile, archived: subject.archived } : { name: '', summary: '', description: '', profile: {}, archived: false });
  const [error, setError] = useState(''), [confirm, setConfirm] = useState<'save' | 'assistant' | null>(null), [busy, setBusy] = useState(false);
  const initialDraft = useRef(draft);
  const dirty = initialDraft.current !== draft;
  const createKey = useRef(crypto.randomUUID());
  const nameInput = useRef<HTMLInputElement>(null), schema = subjectSchema[kind];
  const duplicate = subjects.find((item) => item.id !== subject?.id && item.kind === kind && !!normalizeSubjectName(draft.name) && normalizeSubjectName(item.name) === normalizeSubjectName(draft.name));
  async function save(confirmed = false, assistant = false) {
    if (!draft.name.trim()) { setError('请输入名称'); nameInput.current?.focus(); return; }
    if (duplicate) { setError('已有同名主体'); nameInput.current?.focus(); return; }
    if (!confirmed && subject && subject.name !== draft.name.trim() && mentions) { setConfirm(assistant ? 'assistant' : 'save'); return; }
    setBusy(true);
    try { if (!(await onSave({ ...draft, name: draft.name.trim() }, createKey.current, assistant))) setError('保存未成功，输入已保留。请核对同步提示。'); }
    catch (cause) { setError(cause instanceof Error ? cause.message : '保存失败，输入已保留。'); }
    finally { setBusy(false); }
  }
  return <Dialog title={`${subject ? '编辑' : '新建'}${schema.label}`} className="writingDialog writingSubjectDialog" onClose={() => { if (!busy) onClose(); }}>
    <div className="writingSubjectForm"><label className="writingSubjectNameField"><span>{schema.nameLabel}</span><input disabled={busy} ref={nameInput} aria-label="主体名称" aria-invalid={!!error} value={draft.name} maxLength={255} placeholder={schema.nameLabel} onChange={(event) => { setDraft((previous) => ({ ...previous, name: event.target.value })); setError(''); setConfirm(null); }} /></label>
      {error && <div className="writingFieldError" role="alert">{error}{duplicate && <button type="button" onClick={() => onDuplicate(duplicate)}>{duplicate.archived ? '恢复该主体' : '打开该主体'}</button>}</div>}
      <div className="writingSubjectMetaFields">{schema.fields.map((field) => <label key={field.key}><span>{field.label}</span>{field.options ? <select disabled={busy} aria-label={field.label} value={draft.profile[field.key] ?? ''} onChange={(event) => setDraft((previous) => ({ ...previous, profile: { ...previous.profile, [field.key]: event.target.value } }))}><option value="">未选择</option>{field.options.map((option) => <option key={option} value={option}>{option}</option>)}</select> : <input disabled={busy} aria-label={field.label} value={draft.profile[field.key] ?? ''} placeholder={field.placeholder} onChange={(event) => setDraft((previous) => ({ ...previous, profile: { ...previous.profile, [field.key]: event.target.value } }))} />}</label>)}</div>
      <label className="writingSubjectSummaryField"><span>一句话设定</span><textarea disabled={busy} aria-label="一句话设定" rows={2} value={draft.summary} placeholder={schema.summary} onChange={(event) => setDraft((previous) => ({ ...previous, summary: event.target.value }))} /></label>
      <div className="writingSubjectDescriptionField"><label htmlFor="subjectDescription">描述</label><textarea disabled={busy} id="subjectDescription" aria-label="描述" value={draft.description} placeholder={schema.description} onChange={(event) => setDraft((previous) => ({ ...previous, description: event.target.value }))} /></div>
    </div>
    <footer className="writingSubjectDialogFooter">{confirm ? <><span>正文中有 {mentions} 集提及「{subject?.name}」，改名后保留正文原文。</span><Button disabled={busy} onClick={() => setConfirm(null)}>返回</Button><BusyButton type="primary" loading={busy} onClick={() => void save(true, confirm === 'assistant')}>确认改名</BusyButton></> : <>{onAssistant && <Button type="text" disabled={busy} onClick={() => dirty ? void save(false, true) : onAssistant()}>{dirty ? '保存并打开助手' : '在助手中继续'}</Button>}<Button onClick={onClose} disabled={busy}>取消</Button><BusyButton type="primary" loading={busy} onClick={() => void save()}>保存</BusyButton></>}</footer>
  </Dialog>;
}
