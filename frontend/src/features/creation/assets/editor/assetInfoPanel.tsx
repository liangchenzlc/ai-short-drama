import { subjectsApi } from '@host/api/creation/subjects/subjects';
import { errorMessage } from '@host/api/http';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { SubjectRead } from '@host/types/creation/subjects/subjects';
import type { AssetKind, AssetScope } from '@host/types/creation/assets/management';
import { SubjectInfo } from '@host/features/creation/shared/subjects/subjectInfo';
import { Button, Select, Tooltip } from 'antd';
import { PanelRightClose, PanelRightOpen, Shapes } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import './assetResult.css';

type AssetInfoValue = {
  kind: AssetKind;
  subject: SubjectRead | null;
};

const metadataFields: Record<AssetKind, { key: string; label: string }[]> = {
  character: [
    { key: 'gender', label: '性别' }, { key: 'age', label: '年龄' },
    { key: 'identity', label: '职业/身份' }, { key: 'role', label: '角色类型' },
  ],
  scene: [
    { key: 'scene_type', label: '场景类型' }, { key: 'time', label: '时间' },
    { key: 'location', label: '地点/空间' }, { key: 'lighting', label: '光线' },
  ],
  prop: [
    { key: 'prop_type', label: '道具类型' }, { key: 'material', label: '材质' },
    { key: 'color', label: '颜色' }, { key: 'size', label: '尺寸/规格' },
    { key: 'condition', label: '状态' }, { key: 'appearance', label: '外观' },
  ],
};

const descriptionFields: Record<AssetKind, { key: string; label: string }[]> = {
  character: [{ key: 'appearance', label: '外貌' }, { key: 'personality', label: '性格' }, { key: 'relationships', label: '关系' }],
  scene: [{ key: 'environment', label: '环境布置' }, { key: 'atmosphere', label: '氛围' }],
  prop: [{ key: 'purpose', label: '剧情作用' }],
};
const kindLabels = { character: '角色', scene: '场景', prop: '道具' };

export function AssetInfoPanel({ asset, scope, disabled = false, onBind }: {
  asset?: AssetInfoValue;
  scope?: AssetScope;
  disabled?: boolean;
  onBind?: (subjectId: string | null) => void;
}) {
  const contentId = useId();
  const [collapsed, setCollapsed] = useState(() => window.innerWidth < 1440);
  useEffect(() => {
    const media = window.matchMedia('(min-width: 1440px)');
    const change = () => setCollapsed(!media.matches);
    media.addEventListener('change', change);
    return () => media.removeEventListener('change', change);
  }, []);
  const [subjects, setSubjects] = useState<SubjectRead[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const subject = asset?.subject ?? null;
  async function loadSubjects() {
    if (!scope || !asset || loading) return;
    setLoading(true); setError('');
    try {
      const items: SubjectRead[] = [];
      let total = 0;
      do {
        const page = await subjectsApi.list(scope.projectId, scope.workspaceId, { kind: asset.kind, archived: false, offset: items.length, limit: 100 });
        items.push(...page.items); total = page.total;
        if (!page.items.length) break;
      } while (items.length < total);
      setSubjects(items);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }
  const metadata = asset && subject ? metadataFields[asset.kind].filter((field) => subject.profile[field.key]?.trim())
    .map((field) => ({ label: field.label,
      value: field.key === 'age' && /^\d+$/.test(subject.profile.age) ? `${subject.profile.age} 岁` : subject.profile[field.key] })) : [];
  const sections = asset && subject ? [
    { label: '一句话设定', value: subject.summary },
    ...descriptionFields[asset.kind].map((field) => ({ label: field.label, value: subject.profile[field.key] })),
    { label: '描述', value: subject.description },
  ].filter((field) => field.value?.trim()) : [];
  const collapseLabel = collapsed ? '展开资产资料' : '收起资产资料';
  return (
    <aside className={'assetInfoPanel' + (collapsed ? ' isCollapsed' : '')} aria-label="资产资料">
      <header className="assetInfoHeader">
        {!collapsed && <h3>{subject && asset ? `${kindLabels[asset.kind]}详情` : '主体资料'}</h3>}
        <Tooltip title={collapseLabel} placement="left">
          <Button type="text" aria-label={collapseLabel} aria-expanded={!collapsed} aria-controls={contentId}
            icon={collapsed ? <PanelRightOpen size={17} /> : <PanelRightClose size={17} />}
            onClick={() => setCollapsed((value) => !value)} />
        </Tooltip>
      </header>
      <div className="assetInfoContent" id={contentId} hidden={collapsed}>
        {scope && onBind && <Select className="assetSubjectSelect" aria-label={subject ? '更换绑定主体' : '选择绑定主体'}
          placeholder="选择主体" value={subject?.id} allowClear disabled={disabled} loading={loading}
          showSearch optionFilterProp="label" onOpenChange={(open) => { if (open) void loadSubjects(); }}
          options={[...(subject && !subjects.some((item) => item.id === subject.id) ? [{ value: subject.id, label: subject.name, disabled: subject.archived }] : []),
            ...subjects.map((item) => ({ value: item.id, label: item.name }))]}
          onChange={(id: string | undefined) => onBind(id ?? null)} />}
        {error && <StudioFeedback type="error" message={error} />}
        {subject ? <SubjectInfo name={subject.name} metadata={metadata} sections={sections} /> :
          <div className="assetInfoEmpty"><Shapes size={28} strokeWidth={1.4} aria-hidden="true" /><span>未绑定主体</span></div>}
      </div>
    </aside>
  );
}
