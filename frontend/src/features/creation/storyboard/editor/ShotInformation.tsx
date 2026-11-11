import { StudioFeedback as Alert } from '@host/shared/ui/StudioFeedback';
import type { ShotInformationProps } from '@host/types/creation/storyboard/editor/information';
import type { ShotSize } from '@host/types/creation/storyboard/shots';
import { Button, Input } from 'antd';

const shotSizeLabels: Record<ShotSize, string> = {
  wide_shot: '远景', full_shot: '全景', medium_shot: '中景',
  close_up: '近景', extreme_close_up: '特写', two_shot: '双人镜头',
};

export function ShotInformation({
  shot,
  reloading,
  hasPrevious,
  status,
  onDownloadRecovery,
  onRetry,
  onReload,
}: ShotInformationProps) {
  const details = shot.details ?? {};
  return (
    <div className="storyboard-shot-information">
      <label className="writing-control">
        <span>镜头名称</span>
        <Input
          aria-label="镜头名称"
          value={shot.title ?? ''}
          readOnly
        />
      </label>
      <div className="storyboardFieldRow">
        <label>景别<Input aria-label="景别" value={shot.shot_size ? shotSizeLabels[shot.shot_size] : ''} readOnly /></label>
        <label>时长（秒）<Input aria-label="时长（秒）" value={shot.duration_ms / 1000} readOnly /></label>
      </div>
      <label><span>分镜脚本</span>
        <Input.TextArea className="shotScriptReadout" aria-label="分镜脚本" value={shot.script} readOnly />
      </label>
      <label><span>机位角度</span><Input.TextArea aria-label="机位角度" value={details.camera_angle ?? ''}
        autoSize={{ minRows: 1, maxRows: 3 }} readOnly /></label>
      <label><span>运镜</span><Input.TextArea aria-label="运镜" value={details.camera_movement ?? ''}
        autoSize={{ minRows: 1, maxRows: 3 }} readOnly /></label>
      {hasPrevious && (
        <Alert type="info" noticeKey={`shot:${shot.id}:recovery`} message="此镜头有可用的本机备份。"
          action={<Button onClick={onDownloadRecovery}>下载本机备份</Button>} />
      )}
      {['error', 'conflict'].includes(status ?? '') && (
        <Alert
          className="storyboard-shot-feedback"
          type="warning"
          message="镜头保存已暂停，输入保留。"
          action={
            <>
              <Button
                onClick={() => {
                  const url = URL.createObjectURL(
                    new Blob([JSON.stringify(shot, null, 2)], {
                      type: 'application/json',
                    }),
                  );
                  const link = document.createElement('a');
                  link.href = url;
                  link.download = `shot-${shot.id}-draft.json`;
                  link.click();
                  URL.revokeObjectURL(url);
                }}
              >
                下载镜头草稿
              </Button>
              {status === 'error' && <Button onClick={() => void onRetry()}>重试保存镜头</Button>}
              {status === 'conflict' && (
                <Button loading={reloading} onClick={() => void onReload(true)}>
                  以当前版本保留本机修改
                </Button>
              )}
              <Button loading={reloading} onClick={() => void onReload()}>
                载入服务端镜头
              </Button>
            </>
          }
        />
      )}
    </div>
  );
}
