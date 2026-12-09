import { BusyButton } from '@host/shared/ui/busyButton';
import { Button, Checkbox, ConfigProvider, type ThemeConfig } from 'antd';
import { Trash2 } from 'lucide-react';
import type { ReactNode } from 'react';
import './batchActionBar.css';

type BatchActionBarProps = {
  totalCount: number;
  selectedCount: number;
  allSelected: boolean;
  indeterminate: boolean;
  busy?: boolean;
  confirmText?: string;
  onToggleAll: (checked: boolean) => void;
  onCancel: () => void;
  onConfirm: () => void;
};

const dangerCheckboxTheme: ThemeConfig = {
  components: {
    Checkbox: {
      colorPrimary: '#dc2626',
      colorPrimaryHover: '#ef4444',
      colorPrimaryBorder: '#f87171',
      colorBgContainer: '#141414',
      colorBorder: '#52525b',
      colorWhite: '#f5f5f5',
    },
  },
};

type FloatingBatchProps = { selectedCount: number; actions: ReactNode };
export function BatchActionBar(props: BatchActionBarProps | FloatingBatchProps) {
  if ('actions' in props) return (
    <div className="batchActionBar floatingBatchBar" role="region" aria-label="资产批量操作" hidden={!props.selectedCount}>
      <span className="batchActionCount" role="status">已选 {props.selectedCount} 项</span>
      <div className="batchActionButtons">{props.actions}</div>
    </div>
  );
  return <DeleteBatchBar {...props} />;
}

function DeleteBatchBar({
  totalCount,
  selectedCount,
  allSelected,
  indeterminate,
  busy = false,
  confirmText = '确认删除',
  onToggleAll,
  onCancel,
  onConfirm,
}: BatchActionBarProps) {
  return (
    <div className="batchActionBar" role="region" aria-label="批量删除操作栏">
      <div className="batchActionSelection">
        <ConfigProvider theme={dangerCheckboxTheme}>
          <Checkbox
            checked={allSelected}
            indeterminate={indeterminate}
            disabled={busy || totalCount === 0}
            onChange={(event) => onToggleAll(event.target.checked)}
          >
            全选当前页
          </Checkbox>
        </ConfigProvider>
        <span className="batchActionCount" role="status">
          已选 {selectedCount} / {totalCount}
        </span>
      </div>
      <div className="batchActionButtons">
        <Button disabled={busy} onClick={onCancel}>
          取消
        </Button>
        <BusyButton
          type="primary"
          danger
          icon={<Trash2 size={14} />}
          loading={busy}
          disabled={selectedCount === 0}
          onClick={onConfirm}
        >
          {selectedCount > 0 ? `${confirmText} (${selectedCount})` : confirmText}
        </BusyButton>
      </div>
    </div>
  );
}
