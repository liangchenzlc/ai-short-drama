import { BusyButton } from '@host/shared/ui/busyButton';
import { errorMessage } from '@host/api/http';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { Button, Input, InputNumber } from 'antd';
import { useState } from 'react';
import './storyboardHistory.css';

export function StoryboardGenerateDialog({ episodePosition, script, existingCount, model, onModel, onClose, onGenerate, error, blocked }: {
  episodePosition: number;
  script: string;
  existingCount: number;
  model: string;
  onModel: (id: string) => void;
  onClose: () => void;
  onGenerate: (value: { modelId: string; durationMs: number; instructions: string }) => Promise<void>;
  error: string;
  blocked: boolean;
}) {
  const [modelId, setModelId] = useState<string>();
  const [duration, setDuration] = useState(4);
  const [instructions, setInstructions] = useState('');
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  async function generate() {
    if (!modelId || busy || blocked || !script.trim()) return;
    setBusy(true); setFailure('');
    try { await onGenerate({ modelId, durationMs: duration * 1000, instructions }); }
    catch (cause) { setFailure(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  return <Dialog title="从正文生成分镜" className="storyboardGenerateDialog standard-creation-dialog" canClose={!busy} onClose={onClose}>
    {(error || failure) && <StudioFeedback type="error" message={error || failure} />}
    <div className="storyboardGenerateBody">
      <div className="storyboardGenerateScope"><strong>第 {String(episodePosition).padStart(2, '0')} 集</strong><span>{script.trim().length} 字正文</span><span>{existingCount} 个已有镜头</span></div>
      <div className="storyboardScriptExcerpt">{script}</div>
      <div className="storyboardGenerateFields"><label><span>模型</span><CreationModelSelect kind="text" label="分镜拆分模型" value={model}
        presentation="standard-creation" disabled={busy} onChange={onModel} onResolvedChange={setModelId} /></label>
        <label><span>平均镜头时长（秒）</span><InputNumber aria-label="平均镜头时长（秒）" min={1} max={10} precision={0} value={duration} disabled={busy} onChange={(value) => setDuration(value ?? 4)} /></label></div>
      <label><span>补充要求</span><Input.TextArea aria-label="分镜拆分补充要求" placeholder="例如：多用近景，保留对白停顿" value={instructions}
        disabled={busy} onChange={(event) => setInstructions(event.target.value)} autoSize={{ minRows: 2, maxRows: 4 }} /></label>
    </div>
    <div className="production-dialog-footer"><span>生成后预览镜头，再选择追加或替换本集。</span><Button disabled={busy} onClick={onClose}>取消</Button>
      <BusyButton type="primary" loading={busy} disabled={blocked || !modelId || !script.trim()} onClick={() => void generate()}>生成分镜</BusyButton></div>
  </Dialog>;
}
