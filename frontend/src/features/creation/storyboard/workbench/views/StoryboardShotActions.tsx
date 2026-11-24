import type { StoryboardShotActionsProps } from '@host/types/creation/storyboard/workbench/views';
import { Button, Dropdown } from 'antd';
import { Ellipsis } from 'lucide-react';

/** 主编辑区和历史列表共用菜单视图，排序事务仍由工作台串行执行。 */
export function StoryboardShotActions({
  readOnly,
  selectedShot,
  total,
  canReorder,
  open,
  selectionDisabled,
  triggerRef,
  onOpenChange,
  onAction,
  mediaLabel, hasMedia, mediaDisabled, onUpload, onWithdraw,
  onAssets,
}: StoryboardShotActionsProps) {
  return !readOnly && selectedShot ? (
    <Dropdown
      trigger={['click']}
      overlayClassName="standard-creation-popup"
      open={open}
      onOpenChange={onOpenChange}
      menu={{
        items: [
          { key: 'upload', label: `上传作品${mediaLabel}`, disabled: mediaDisabled },
          { key: 'withdraw', label: `撤下当前${mediaLabel}`, disabled: mediaDisabled || !hasMedia },
          { type: 'divider' },
          { key: 'assets', label: '关联资产', disabled: mediaDisabled },
          ...(selectedShot
            ? [
              {
                key: 'up',
                label: '上移',
                disabled: !canReorder || selectedShot.position <= 1,
              },
              {
                key: 'down',
                label: '下移',
                disabled: !canReorder || total === null || selectedShot.position >= total,
              },
            ]
            : []),
        ],
        onClick: ({ key }) => {
          onOpenChange(false);
          if (key === 'upload') onUpload();
          else if (key === 'withdraw') onWithdraw();
          else if (key === 'assets') onAssets();
          else onAction(key as 'up' | 'down');
        },
        onKeyDown: (event) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          event.stopPropagation();
          onOpenChange(false);
          requestAnimationFrame(() => triggerRef.current?.focus());
        },
      }}
    >
      <Button
        type="text"
        aria-label={
          selectedShot ? `分镜 ${String(selectedShot.position).padStart(2, '0')} 更多操作` : '分镜列表更多操作'
        }
        title="更多操作"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={selectionDisabled}
        icon={<Ellipsis size={18} />}
        onClick={(event) => {
          if (event.currentTarget instanceof HTMLButtonElement) triggerRef.current = event.currentTarget;
        }}
      />
    </Dropdown>
  ) : null;
}
