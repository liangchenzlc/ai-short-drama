import { subjectsApi } from '@host/api/creation/subjects/subjects';
import { errorMessage } from '@host/api/http';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { SubjectRead } from '@host/types/creation/subjects/subjects';
import type { AssetKind, AssetScope } from '@host/types/creation/assets/management';
import { SubjectInfo } from '@host/features/creation/shared/subjects/subjectInfo';
import { subjectFieldValue, subjectSchema } from '@host/features/creation/writing/workbench/subjectModel';
import { Select } from 'antd';
import { Shapes } from 'lucide-react';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import './assetResult.css';

type AssetInfoValue = {
  kind: AssetKind;
  subject: SubjectRead | null;
};

export function AssetInfoPanel({ asset, scope, disabled = false, pickerOpen, onPickerOpenChange, onBind }: {
  asset?: AssetInfoValue;
  scope?: AssetScope;
  disabled?: boolean;
  pickerOpen: boolean;
  onPickerOpenChange: (open: boolean) => void;
  onBind?: (subjectId: string | null) => void;
}) {
  const select = useRef<ComponentRef<typeof Select>>(null);
  const [subjects, setSubjects] = useState<SubjectRead[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const subject = asset?.subject ?? null;
  const kind = asset?.kind;
  const projectId = scope?.projectId;
  const workspaceId = scope?.workspaceId;
  useEffect(() => {
    if (!pickerOpen || !projectId || !workspaceId || !kind) return;
    select.current?.focus();
    let closed = false;
    setLoading(true); setError('');
    void (async () => {
      try {
        const items: SubjectRead[] = [];
        let total = 0;
        do {
          const page = await subjectsApi.list(projectId, workspaceId, { kind, archived: false, offset: items.length, limit: 100 });
          if (closed) return;
          items.push(...page.items); total = page.total;
          if (!page.items.length) break;
        } while (items.length < total);
        setSubjects(items);
      } catch (cause) { if (!closed) setError(errorMessage(cause)); }
      finally { if (!closed) setLoading(false); }
    })();
    return () => { closed = true; };
  }, [projectId, workspaceId, kind, pickerOpen]);
  const metadata = asset && subject ? subjectSchema[asset.kind].fields.filter((field) => subject.profile[field.key]?.trim())
    .map((field) => ({ label: field.label, value: subjectFieldValue(field.key, subject.profile[field.key]) })) : [];
  const sections = asset && subject ? [
    { label: '一句话设定', value: subject.summary },
    { label: '描述', value: subject.description },
  ].filter((field) => field.value?.trim()) : [];
  return (
    <aside className="assetInfoPanel" aria-label="资产资料">
      <header className="workbenchInfoHeader"><h3>主体资料</h3></header>
      <div className="assetInfoContent">
        {scope && onBind && <Select ref={select} className="assetSubjectSelect" aria-label={subject ? '更换绑定主体' : '选择绑定主体'}
          placeholder="选择主体" value={subject?.id} allowClear disabled={disabled} loading={loading}
          showSearch optionFilterProp="label" open={pickerOpen && !disabled} onOpenChange={onPickerOpenChange}
          options={[...(subject && !subjects.some((item) => item.id === subject.id) ? [{ value: subject.id, label: subject.name, disabled: subject.archived }] : []),
            ...subjects.map((item) => ({ value: item.id, label: item.name }))]}
          onChange={(id: string | undefined) => onBind(id ?? null)} />}
        {error && <StudioFeedback type="error" message={error} />}
        {subject ? <SubjectInfo name={subject.name} metadata={metadata} sections={sections} /> :
          <div className="assetInfoEmpty"><Shapes size={24} strokeWidth={1.5} aria-hidden="true" /><span>未绑定主体</span></div>}
      </div>
    </aside>
  );
}
