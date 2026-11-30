import { modelCardState } from '@host/features/ai-config/editor/config-model';
import type { AiConfig, ServiceType } from '@host/types/ai-config/editor/config-model';
import { Button, Dropdown, Switch } from 'antd';
import { AudioLines, Ellipsis, Image, Type, Video } from 'lucide-react';

type ModelCardsProps = {
  items: AiConfig[];
  kind: ServiceType;
  busyId: string | null;
  onEdit: (item: AiConfig) => void;
  onAdd: (item: AiConfig) => void;
  onDelete: (item: AiConfig) => void;
  onDefault: (item: AiConfig) => void;
  onTest: (item: AiConfig) => void;
  onEnabled: (item: AiConfig) => void;
};
const icons = { text: Type, image: Image, video: Video, audio: AudioLines };

export function ModelCards({ items, kind, busyId, onEdit, onAdd, onDelete, onDefault, onTest, onEnabled }: ModelCardsProps) {
  const KindIcon = icons[kind];
  const actions = { add: onAdd, test: onTest, default: onDefault, delete: onDelete };
  return <ul className="modelCardGrid" aria-label="模型列表">{items.map(item => {
    const { testUnavailable, status } = modelCardState(item);
    const { display_name: provider, base_url: address } = item.connection;
    return <li className="modelCard" key={item.id} aria-busy={busyId === item.id}>
      <button type="button" className="modelCardTarget" aria-label={`编辑模型：${item.name}`} disabled={!!busyId} onClick={() => onEdit(item)}>
        <span className="modelKindGlyph"><KindIcon aria-hidden="true" size={17} /></span>
        <span className="modelCardIdentity">
          <span className="modelCardTitle"><strong title={item.name}>{item.name}</strong>
            {status && <span className="modelCardStatus" data-default={item.isDefault || undefined}>{status}</span>}
          </span>
          <span className="modelCardDetails" title={[provider, address, item.modelKey].filter(Boolean).join(' · ')}>
            {provider}{item.modelKey !== item.name && ` · ${item.modelKey}`}
          </span>
        </span>
      </button>
      <Switch size="small" checked={item.enabled} aria-label={`启用模型：${item.name}`}
        title={item.isDefault ? '停用后将清除默认设置' : undefined} loading={busyId === item.id} disabled={!!busyId} onChange={() => onEnabled(item)} />
      <Dropdown trigger={['click']} menu={{
        items: [
          { key: 'add', label: '添加同供应商模型' },
          { key: 'test', label: testUnavailable ? '在角色声音中设计并试听' : '测试模型', disabled: !item.enabled || testUnavailable },
          { key: 'default', label: '设为默认', disabled: item.isDefault || !item.enabled || testUnavailable },
          { type: 'divider' },
          { key: 'delete', label: '删除配置', danger: true },
        ],
        onClick: ({ key }) => actions[key as keyof typeof actions](item),
      }}><Button type="text" size="small" className="modelCardMore" aria-label={`更多操作：${item.name}`} icon={<Ellipsis size={18} />} disabled={!!busyId} /></Dropdown>
    </li>;
  })}</ul>;
}
