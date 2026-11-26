import { Bubble } from '@ant-design/x';
import { errorMessage } from '@host/api/http';
import { AssistantMentionTextarea } from '@host/features/assistant/composer/AssistantMentionTextarea';
import { useAssistantModels } from '@host/features/assistant/composer/useAssistantModels';
import { DirectorPicker } from '@host/features/assistant/plan/directorPicker';
import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
import type { TaskExecutionTarget } from '@host/types/assistant/api';
import { AssistantLocalMessage } from '@host/features/assistant/messages/AssistantMessage';
import { AssistantWelcome } from '@host/features/assistant/messages/AssistantWelcome';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { AssistantMentionReference } from '@host/types/assistant/api';
import { Button, Select } from 'antd';
import { useState } from 'react';
/** 尚未建立会话时的首屏：直接可输入，发送后才创建会话。 */
export function AssistantStart({
  projectId,
  layout,
  readOnly,
  submitting,
  onOpenModelSettings,
  references,
  onStart,
  executionTarget,
}: {
  projectId: string;
  layout?: 'standard';
  readOnly: boolean;
  submitting: boolean;
  onOpenModelSettings: () => void;
  references?: readonly AssistantMentionReference[];
  executionTarget?: TaskExecutionTarget;
  onStart: (text: string, modelId: string, references: readonly AssistantMentionReference[], director?: AssistantSkillChoice) => Promise<void>;
}) {
  const [draft, setDraft] = useState('');
  const [director, setDirector] = useState<AssistantSkillChoice>();
  const [selected, setSelected] = useState<AssistantMentionReference[]>([]);
  const [localMessage, setLocalMessage] = useState<{ text: string; error?: string } | null>(null);
  const { models, modelId, setModelId, modelsLoading, modelsError, setModelRevision } = useAssistantModels();
  const ready = !!modelId && !modelsLoading;
  async function submit() {
    const text = draft.trim();
    if (!text || !modelId || readOnly || submitting) return;
    setLocalMessage({ text });
    try {
      await onStart(text, modelId, selected.filter((item) => text.includes(`@${item.name}`)), director);
    } catch (cause) {
      setLocalMessage({ text, error: errorMessage(cause) });
    }
  }
  const openSettings = modelsError || (!modelsLoading && !models.length);
  return (
    <div className="ai-assistant-runtime">
      <div className="ai-assistant-log" aria-label="助手消息">
        {localMessage ? <Bubble.List className="ai-assistant-bubbles" items={[{
          key: 'local-send', role: 'user', placement: 'end', variant: 'borderless',
          className: 'ai-assistant-bubble-user',
          content: <AssistantLocalMessage message={localMessage}
            retry={localMessage.text === draft.trim() ? () => void submit() : undefined}
            dismiss={() => setLocalMessage(null)} />,
        }]} /> : <AssistantWelcome readOnly={readOnly} onPick={setDraft} />}
      </div>
      <footer className="ai-assistant-composer">
        {openSettings ? (
          <StudioFeedback
            scope="chat"
            type={modelsError ? 'error' : 'warning'}
            quiet={!modelsError}
            persistent
            title="助手模型"
            message={modelsError || '请先添加并启用文本模型。'}
            noticeKey="assistant-model:new"
            actions={
              <>
                <Button size="small" onClick={onOpenModelSettings}>
                  模型配置
                </Button>
                <Button size="small" onClick={() => setModelRevision((value) => value + 1)}>
                  重新读取
                </Button>
              </>
            }
          />
        ) : null}
        <div className="ai-assistant-input">
          <AssistantMentionTextarea
            layout={layout}
            projectId={projectId}
            value={submitting && localMessage?.text === draft.trim() ? '' : draft}
            disabled={readOnly || submitting}
            onChange={setDraft}
            onSubmit={submit}
            references={references}
            highlights={selected.map((item) => `@${item.name}`)}
            onReference={async (item) => {
              setSelected((previous) => [...previous.filter((old) => old.kind !== item.kind || old.id !== item.id), item]);
              return true;
            }}
            toolControl={<DirectorPicker target={executionTarget} value={director} onChange={setDirector} disabled={readOnly || submitting} />}
            modelControl={
              <Select
                className="ai-assistant-model"
                classNames={{
                  popup: { root: 'standard-assistant-select-popup standard-creation-popup' },
                }}
                variant="borderless"
                size="small"
                aria-label="助手模型"
                value={modelId}
                loading={modelsLoading}
                disabled={modelsLoading || readOnly}
                placeholder="选择模型"
                options={models.map((item) => ({ value: item.id, label: item.name }))}
                onChange={setModelId}
              />
            }
            action={{
              generating: false,
              stopping: false,
              submitting,
              disabled: readOnly || submitting || !ready || !draft.trim(),
              onStop: () => {},
            }}
          />
        </div>
      </footer>
    </div>
  );
}
