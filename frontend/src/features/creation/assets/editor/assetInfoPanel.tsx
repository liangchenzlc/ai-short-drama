import type { AssetKind } from '@host/types/creation/assets/management';
import { SubjectInfo } from '@host/features/creation/shared/subjects/subjectInfo';
import { Button, Tooltip } from 'antd';
import { PanelRightClose, PanelRightOpen, Shapes } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import './assetResult.css';

type AssetInfoValue = {
  kind: AssetKind;
  name: string;
  description: string;
  profile: Record<string, string>;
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

export function AssetInfoPanel({ asset }: {
  asset?: AssetInfoValue;
}) {
  const contentId = useId();
  const [collapsed, setCollapsed] = useState(() => window.innerWidth < 1440);
  useEffect(() => {
    const media = window.matchMedia('(min-width: 1440px)');
    const change = () => setCollapsed(!media.matches);
    media.addEventListener('change', change);
    return () => media.removeEventListener('change', change);
  }, []);
  const metadata = asset ? metadataFields[asset.kind].filter((field) => asset.profile[field.key]?.trim())
    .map((field) => ({ label: field.label,
      value: field.key === 'age' && /^\d+$/.test(asset.profile.age) ? `${asset.profile.age} 岁` : asset.profile[field.key] })) : [];
  const sections = asset ? [
    { label: '一句话设定', value: asset.profile.summary },
    ...descriptionFields[asset.kind].map((field) => ({ label: field.label, value: asset.profile[field.key] })),
    { label: '描述', value: asset.description },
  ].filter((field) => field.value?.trim()) : [];
  const hasDetails = !!asset && (metadata.length > 0 || sections.length > 0);
  const collapseLabel = collapsed ? '展开资产资料' : '收起资产资料';
  return (
    <aside className={'assetInfoPanel' + (collapsed ? ' isCollapsed' : '')} aria-label="资产资料">
      <header className="assetInfoHeader">
        {!collapsed && <h3>{hasDetails ? `${kindLabels[asset.kind]}详情` : '主体资料'}</h3>}
        <Tooltip title={collapseLabel} placement="left">
          <Button type="text" aria-label={collapseLabel} aria-expanded={!collapsed} aria-controls={contentId}
            icon={collapsed ? <PanelRightOpen size={17} /> : <PanelRightClose size={17} />}
            onClick={() => setCollapsed((value) => !value)} />
        </Tooltip>
      </header>
      <div className="assetInfoContent" id={contentId} hidden={collapsed}>
        {hasDetails ? <SubjectInfo name={asset.name} metadata={metadata} sections={sections} /> :
          <div className="assetInfoEmpty"><Shapes size={28} strokeWidth={1.4} aria-hidden="true" /><span>未绑定主体</span></div>}
      </div>
    </aside>
  );
}
