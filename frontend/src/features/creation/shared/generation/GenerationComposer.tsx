import { BusyButton } from '@host/shared/ui/busyButton';
import { Icon } from '@host/shared/ui/Icon';
import { Button, Input, Popover, Tooltip } from 'antd';
import { CircleHelp, Square } from 'lucide-react';
import { useId, type ReactNode, type Ref } from 'react';
export function GenerationComposer({
  prompt,
  onPrompt,
  model,
  parameters,
  sendDisabled,
  sendTitle,
  busy,
  onSend,
  stop,
  purpose = 'image',
  label,
  disabled = false,
  maxLength = 4000,
  feedbackRef,
  promptInput,
  blocker,
  sendLabel,
  header,
}: {
  prompt: string;
  onPrompt: (value: string) => void;
  model: ReactNode;
  parameters?: ReactNode;
  sendDisabled: boolean;
  sendTitle?: string;
  busy: boolean;
  onSend: () => void;
  stop?: { onClick: () => void; disabled: boolean };
  purpose?: 'image' | 'video' | 'novel';
  label?: string;
  disabled?: boolean;
  maxLength?: number;
  feedbackRef?: Ref<HTMLDivElement>;
  promptInput?: (id: string) => ReactNode;
  blocker?: { message: string; actions?: ReactNode };
  sendLabel?: string;
  header?: ReactNode;
}) {
  const id = useId();
  const text = label ?? (purpose === 'novel' ? '创作要求' : purpose === 'video' ? '视频提示词' : '画面要求');
  const sendAriaLabel = purpose === 'novel' ? '生成剧本' : purpose === 'video' ? '生成视频' : '生成图片';
  const actionDisabled = stop ? stop.disabled : sendDisabled;
  const actionTitle = stop && !stop.disabled ? '停止生成，保留已完成结果' : sendTitle;
  return (
    <div className={`generation-inputs generation-inputs-${purpose}`}>
      <label htmlFor={id} className={`generation-composer-label${purpose !== 'novel' ? ' visually-hidden' : ''}`}>
        {text}
      </label>
      <div className={`generation-composer generation-composer-${purpose}`}>
        {header}
        {promptInput ? (
          promptInput(id)
        ) : (
          <Input.TextArea
            id={id}
            aria-label={text}
            value={prompt}
            onChange={(event) => onPrompt(event.target.value)}
            disabled={disabled}
            maxLength={maxLength}
            placeholder={
              purpose === 'novel'
                ? '描述你对本集剧本的期望，例如：保留主线、压缩支线，每集结尾留悬念……'
                : '描述本次生成要求'
            }
          />
        )}
        <div className="generation-composer-footer">
          <div className="generation-composer-model">{model}</div>
          <div className="generation-composer-parameters">{parameters}</div>
          {blocker && (
            <Popover
              trigger={['click']}
              placement="topRight"
              content={
                <div className="generation-blocker" role="status">
                  <p>{blocker.message}</p>
                  {blocker.actions}
                </div>
              }
            >
              <Button
                type="text"
                size="small"
                aria-label={`生成受阻：${blocker.message}`}
                title={blocker.message}
                icon={<CircleHelp size={16} />}
              />
            </Popover>
          )}
          <Tooltip title={actionTitle}>
            <span
              className="generation-composer-send-anchor"
              tabIndex={actionDisabled && actionTitle ? 0 : undefined}
              aria-label={actionDisabled ? actionTitle : undefined}
            >
              <BusyButton
                type="primary"
                shape={sendLabel ? undefined : 'circle'}
                className="generation-composer-send"
                aria-label={stop ? '停止生成' : sendAriaLabel}
                aria-busy={busy && (!stop || actionDisabled) ? true : undefined}
                loading={busy && !stop}
                disabled={actionDisabled}
                icon={stop ? (
                  <span className="generationStopIcon" aria-hidden="true">
                    <Square size={14} fill="currentColor" strokeWidth={1.5} />
                  </span>
                ) : <Icon name="arrow" size={16} style={{ transform: 'rotate(-90deg)' }} />}
                onClick={stop?.onClick ?? onSend}
              >{stop && sendLabel ? '停止生成' : sendLabel}</BusyButton>
            </span>
          </Tooltip>
        </div>
      </div>
      {feedbackRef && <div ref={feedbackRef} className="generation-composer-feedback" />}
    </div>
  );
}
