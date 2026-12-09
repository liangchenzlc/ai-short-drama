import { Button, Modal, Tooltip } from 'antd';
import { useState } from 'react';
import { BatchActionBar } from '@host/shared/ui/batchActionBar';

export function AssetBatchControls({ count, progress, onDownload, onClear }: { count: number; progress: number | null; onDownload: () => void; onClear: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const busy = progress !== null;
  return <>
    <BatchActionBar selectedCount={count} actions={<>
      <Button disabled={busy} onClick={onDownload}>{busy ? '下载 ' + progress + '/' + count : '下载'}</Button>
      <Button disabled={busy} onClick={() => setConfirm(true)}>删除</Button>
      <Tooltip title="当前资产库不支持将原资产关联到其他项目"><span tabIndex={0}><Button disabled>移入项目</Button></span></Tooltip>
      <Button disabled={busy} onClick={onClear}>取消选择</Button>
    </>} />
    <Modal open={confirm && count > 0} onCancel={() => setConfirm(false)} title={'彻底删除 ' + count + ' 个资产，此操作不可恢复'} okText="彻底删除" cancelText="取消" okButtonProps={{danger: true, disabled: true}}>
      当前资产库未提供彻底删除接口，未删除任何资产。
    </Modal>
  </>;
}
