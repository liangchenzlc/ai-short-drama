import { modelCardState } from '@host/features/ai-config/editor/config-model';
import type { AiConfig, ServiceType } from '@host/types/ai-config/editor/config-model';
import { Button, Dropdown } from 'antd';
import { AudioLines, Ellipsis, Image, Type, Video } from 'lucide-react';

type ModelCardsProps = {
  items: AiConfig[];
  kind: ServiceType;
  busyId: string | null;
  onEdit: (item: AiConfig) => void;
  onDelete: (item: AiConfig) => void;
  onDefault: (item: AiConfig) => void;
  onTest: (item: AiConfig) => void;
  onEnabled: (item: AiConfig) => void;
};
const icons = { text: Type, image: Image, video: Video, audio: AudioLines };

export function ModelCards({ items, kind, busyId, onEdit, onDelete, onDefault, onTest, onEnabled }: ModelCardsProps) {
  const groups = new Map<string, AiConfig[]>();
  for (const model of items) {
    const group = groups.get(model.connection.id);
    if (group) group.push(model);
    else groups.set(model.connection.id, [model]);
  }
  const KindIcon = icons[kind];
  return <div className="modelCardGroups">{[...groups].map(([connectionId, models]) => {
    const { base_url: address, display_name: provider } = models[0].connection;
    return <section className="modelCardGroup" key={connectionId} aria-labelledby={`modelGroup-${connectionId}`}>
      <div className="modelGroupHeading"><h3 id={`modelGroup-${connectionId}`}>{provider}</h3>
        <span title={address}>{address || '未设置请求地址'}</span>
      </div>
      <ul className="modelCardGrid">{models.map(item => {
        const { testUnavailable, status } = modelCardState(item);
        const canEnableWithoutKey = item.connection.preset_key === 'custom' && !item.hasApiKey;
        const enableLabel = canEnableWithoutKey ? '不带 API Key 启用' : '启用模型';
        const actions = { test: onTest, default: onDefault, enabled: onEnabled, delete: onDelete };
        return <li className="modelCard" key={item.id} aria-busy={busyId === item.id}>
          <button type="button" className="modelCardTarget" aria-label={`编辑模型：${item.name}`} disabled={!!busyId} onClick={() => onEdit(item)} />
          <span className="modelKindGlyph"><KindIcon aria-hidden="true" size={17} /></span>
          <div className="modelCardIdentity"><strong title={item.name}>{item.name}</strong><span title={item.modelKey}>{item.modelKey}</span></div>
          {status && <span className="modelCardStatus" data-default={item.isDefault || undefined}>{status}</span>}
          <Dropdown trigger={['click']} menu={{
            items: [
              { key: 'test', label: testUnavailable ? '在角色声音中设计并试听' : '测试模型', disabled: !item.enabled || testUnavailable },
              { key: 'default', label: '设为默认', disabled: item.isDefault || !item.enabled || testUnavailable },
              { key: 'enabled', label: item.enabled ? '停用模型' : enableLabel },
              { type: 'divider' },
              { key: 'delete', label: '删除配置', danger: true },
            ],
            onClick: ({ key }) => actions[key as keyof typeof actions](item),
          }}><Button type="text" className="modelCardMore" aria-label={`更多操作：${item.name}`} icon={<Ellipsis size={18} />} disabled={!!busyId} /></Dropdown>
        </li>;
      })}</ul>
    </section>;
  })}</div>;
}
