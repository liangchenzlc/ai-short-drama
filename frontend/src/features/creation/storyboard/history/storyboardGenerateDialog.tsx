import { generations } from '@host/api/generations/tasks/requests';
import { errorMessage } from '@host/api/http';
import { CreationModelSelect } from '@host/features/ai-config/selection/CreationModelSelect';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { Button, Input, InputNumber } from 'antd';
import { useState } from 'react';
import './storyboardHistory.css';

export function StoryboardGenerateDialog({ projectId, episodeNumber, script, contentVersion, existingCount, model,
  onModel, beforeGenerate, onClose, onSubmitted }: {
  projectId: string;
  episodeNumber: number;
  script: string;
  contentVersion: string;
  existingCount: number;
  model: string;
  onModel: (id: string) => void;
  beforeGenerate: () => Promise<boolean>;
  onClose: () => void;
  onSubmitted: () => void;
}) {
  const [modelId, setModelId] = useState<string>();
  const [duration, setDuration] = useState(4);
  const [instructions, setInstructions] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function generate() {
    if (!modelId || busy || !script.trim()) return;
    setBusy(true);
    setError('');
    try {
      if (!(await beforeGenerate())) return;
      const body = { config_id: modelId, source: { scene: 'script_shots' as const, project_id: projectId,
        episode_number: episodeNumber, script_text: script, content_version: contentVersion },
        storyboard: { average_shot_duration_ms: duration * 1000 }, instructions, parameters: {} };
      const scope = `storyboard-text:${projectId}:${episodeNumber}`;
      const key = await requestAttempt(scope, body, attemptStorage());
      await generations.generateText(body, key);
      clearAttempt(scope, attemptStorage());
      onSubmitted();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  return <Dialog title="从正文生成分镜" className="storyboardGenerateDialog standard-creation-dialog" canClose={!busy} onClose={onClose}>
    {error && <StudioFeedback type="error" message={error} />}
    <div className="storyboardGenerateBody">
      <div className="storyboardGenerateScope"><strong>第 {String(episodeNumber).padStart(2, '0')} 集</strong><span>{script.trim().length} 字正文</span><span>{existingCount} 个已有镜头</span></div>
      <div className="storyboardScriptExcerpt">{script}</div>
      <div className="storyboardGenerateFields"><label><span>模型</span><CreationModelSelect kind="text" label="分镜拆分模型" value={model}
        presentation="standard-creation" disabled={busy} onChange={onModel} onResolvedChange={setModelId} /></label>
        <label><span>平均镜头时长（秒）</span><InputNumber aria-label="平均镜头时长（秒）" min={1} max={10} precision={0} value={duration} disabled={busy} onChange={(value) => setDuration(value ?? 4)} /></label></div>
      <label><span>补充要求</span><Input.TextArea aria-label="分镜拆分补充要求" placeholder="例如：多用近景，保留对白停顿" value={instructions}
        disabled={busy} onChange={(event) => setInstructions(event.target.value)} autoSize={{ minRows: 2, maxRows: 4 }} /></label>
    </div>
    <div className="production-dialog-footer"><span>生成后预览镜头，再选择追加或替换本集。</span><Button disabled={busy} onClick={onClose}>取消</Button>
      <Button type="primary" loading={busy} disabled={!modelId || !script.trim()} onClick={() => void generate()}>生成分镜</Button></div>
  </Dialog>;
}
