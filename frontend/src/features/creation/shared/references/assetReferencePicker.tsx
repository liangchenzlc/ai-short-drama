import { assetReferenceImage } from '@host/features/creation/assets/images/asset-prompt-references';
import { Dialog } from '@host/shared/ui/Dialog';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetRead } from '@host/types/creation/assets/management';
import { Select } from 'antd';

const labels = { character: '角色', scene: '场景', prop: '道具' } as const;

export function AssetReferencePicker({ assets, attached, onSelect, onClose }: {
  assets: AssetRead[];
  attached: readonly string[];
  onSelect: (image: AssetPromptReference) => void;
  onClose: () => void;
}) {
  const available = new Map(assets.flatMap((asset) => {
    const image = assetReferenceImage(asset);
    return image && !attached.includes(image.media_id) ? [[asset.id, { kind: asset.kind, image }] as const] : [];
  }));
  const options = (Object.keys(labels) as (keyof typeof labels)[]).map((kind) => ({
    label: labels[kind],
    options: [...available].filter(([, item]) => item.kind === kind)
      .map(([id, { image }]) => ({ value: id, label: image.name })),
  })).filter((group) => group.options.length);
  return <Dialog title="选择作品素材" className="standard-creation-dialog" onClose={onClose}>
    <div className="media-picker-body">
      <Select autoFocus defaultOpen showSearch optionFilterProp="label" aria-label="搜索主体或形态"
        placeholder="搜索主体或形态" notFoundContent="没有可添加的素材主图"
        style={{ width: '100%' }} options={options} onSelect={(id: string) => {
          const choice = available.get(id);
          if (choice) onSelect(choice.image);
        }} />
    </div>
  </Dialog>;
}
