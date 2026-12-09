import { assistantReplyText } from '@host/features/assistant/messages/agent-timeline';
import { CopyButton } from '@host/features/assistant/messages/copyButton';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import type { AgentMessage } from '@host/types/assistant/engine';
import { Button } from 'antd';
import { Clock3, FileText, History, Music2, Video } from 'lucide-react';
import { isValidElement, memo, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const interruptionLabels = {
  stopped: '已停止',
  failed: '回复因执行失败未写完',
  server_interrupted: '服务中断，回复未写完',
};

function extractCodeBlock(children: ReactNode): { language: string; code: string } | null {
  if (!isValidElement<{ className?: string; children?: ReactNode }>(children)) return null;
  const className = children.props.className ?? '';
  const match = /language-([\w-]+)/.exec(className);
  const raw = children.props.children;
  const code = Array.isArray(raw) ? raw.join('') : typeof raw === 'string' ? raw : '';
  return { language: match?.[1] ?? '', code: code.replace(/\n$/, '') };
}

export function AssistantLocalMessage({
  message,
  retry,
  dismiss,
}: {
  message: { text: string; error?: string };
  retry?: () => void;
  dismiss?: () => void;
}) {
  return (
    <div className="assistantUserWrap">
      <article
        className="ai-assistant-user"
        data-assistant-local-message={message.error ? 'failed' : 'pending'}
      >
        <span className="ai-assistant-local-text">{message.text}</span>
        {message.error ? (
          <div className="ai-assistant-local-error">
            <span role="alert">{message.error}</span>
            {retry && (
              <Button type="text" size="small" onClick={retry}>
                重试
              </Button>
            )}
            {dismiss && (
              <Button type="text" size="small" onClick={dismiss}>
                收回
              </Button>
            )}
          </div>
        ) : (
          <span className="ai-assistant-local-indicator" title="尚未确认送达">
            <Clock3 size={12} aria-hidden="true" />
            <span className="sr-only">尚未确认送达</span>
          </span>
        )}
      </article>
    </div>
  );
}

/** 沿用安全 Markdown 默认值，不开启原始 HTML，并支持代码块语言头与一键复制。 */
export const AssistantReply = memo(function AssistantReply({ text }: { text: string }) {
  const safeText = assistantReplyText(text);
  return (
    <div className="ai-assistant-reply">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
          a: ({ href, children }) =>
            /^https?:\/\//i.test(href ?? '') ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <a href={href}>{children}</a>
            ),
          pre: ({ children }) => {
            const parsed = extractCodeBlock(children);
            if (!parsed) return <pre>{children}</pre>;
            return (
              <div className="assistantCodeBlock">
                <div className="assistantCodeHeader">
                  <span>{parsed.language || 'text'}</span>
                  <CopyButton text={parsed.code} label="复制代码" />
                </div>
                <pre>{children}</pre>
              </div>
            );
          },
        }}
      >
        {safeText}
      </ReactMarkdown>
    </div>
  );
});

export function hasDiscussionHistory(message: AgentMessage) {
  return (
    message.role === 'assistant' &&
    /^\d+$/.test(message.row_version ?? '1') &&
    BigInt(message.row_version ?? '1') > 1n
  );
}

export const AssistantMessage = memo(function AssistantMessage({
  message,
  layout,
  onHistory,
  historyDisabled,
  userAction,
}: {
  message: AgentMessage;
  layout?: 'standard';
  onHistory?: (mode: 'edit' | 'regenerate' | 'history') => void;
  historyDisabled?: boolean;
  userAction?: React.ReactNode;
}) {
  const user = message.role === 'user';
  const references =
    message.references?.filter(
      (reference) =>
        !['subject_scope', 'question_answer', 'interrupted_response'].includes(
          String(reference.type),
        ),
    ) ?? [];
  const attachments = references.filter((reference) => reference.type === 'attachment');
  const materials = references.filter((reference) => reference.type === 'subject');
  const others = references.filter(
    (reference) => reference.type !== 'attachment' && reference.type !== 'subject',
  );
  const copyableText = user ? message.content : assistantReplyText(message.content);
  const showHistory = !user && onHistory && hasDiscussionHistory(message);

  if (user) {
    return (
      <div className="assistantUserWrap" data-message-id={message.id}>
        <article className="ai-assistant-user">
          <div className="assistantUserLine">
            <span>{message.content}</span>
            {userAction}
          </div>
          {attachments.length || materials.length ? (
            <div className="ai-assistant-message-attachments" aria-label="消息素材">
              {attachments.map((reference, index) => {
                const name = typeof reference.name === 'string' ? reference.name : '附件';
                const url = typeof reference.url === 'string' ? reference.url : null;
                const preview =
                  typeof reference.text_preview === 'string'
                    ? reference.text_preview.trim().slice(0, 80)
                    : '';
                return (
                  <figure key={`attachment:${String(reference.id ?? index)}`} title={name}>
                    {reference.kind === 'image' && url ? (
                      <span className="ai-assistant-message-thumb">
                        <PreviewImage
                          src={url}
                          alt={name}
                          presentation={layout === 'standard' ? 'standard-creation' : undefined}
                        />
                      </span>
                    ) : reference.kind === 'text' ? (
                      <span className="ai-assistant-message-text">{preview || name}</span>
                    ) : (
                      <span className="ai-assistant-message-icon">
                        {reference.kind === 'video' ? (
                          <Video size={16} aria-hidden="true" />
                        ) : reference.kind === 'audio' ? (
                          <Music2 size={16} aria-hidden="true" />
                        ) : (
                          <FileText size={16} aria-hidden="true" />
                        )}
                      </span>
                    )}
                  </figure>
                );
              })}
              {materials.map((reference, index) => {
                const name = typeof reference.name === 'string' ? reference.name : '素材';
                return (
                  <figure key={`subject:${String(reference.id ?? index)}`} title={name}>
                    <figcaption className="ai-assistant-message-material">
                      <FileText size={13} aria-hidden="true" />
                      <span>{name}</span>
                    </figcaption>
                  </figure>
                );
              })}
            </div>
          ) : null}
        </article>
        {copyableText.trim() ? (
          <div className="assistantUserActions">
            <CopyButton text={copyableText} label="复制消息" />
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <article className="ai-assistant-turn assistantReplyCard" data-message-id={message.id}>
      <AssistantReply text={message.content} />
      {message.interrupted ? (
        <span
          className="ai-assistant-interrupted"
          role="status"
          data-reason={message.interruption_reason ?? undefined}
        >
          {message.interruption_reason ? interruptionLabels[message.interruption_reason] : '回复未写完'}
        </span>
      ) : null}
      {others.length ? (
        <div className="ai-assistant-references" aria-label="消息引用资料">
          {others.map((reference, index) => {
            const name =
              typeof reference.name === 'string'
                ? reference.name
                : reference.type === 'context'
                  ? '作品上下文'
                  : '引用资料';
            const url = typeof reference.url === 'string' ? reference.url : null;
            return (
              <div key={`${String(reference.id ?? index)}:${index}`}>
                {reference.kind === 'image' && url ? (
                  <PreviewImage
                    src={url}
                    alt={name}
                    presentation={layout === 'standard' ? 'standard-creation' : undefined}
                  />
                ) : reference.kind === 'video' && url ? (
                  <video src={url} controls preload="metadata" aria-label={`${name}预览`} />
                ) : reference.kind === 'audio' && url ? (
                  <audio src={url} controls preload="metadata" aria-label={`${name}试听`} />
                ) : null}
                <span>{reference.type === 'skill' ? `Skill：${name}` : name}</span>
                {reference.type === 'source' &&
                (reference.truncated === true ||
                  (Array.isArray(reference.truncated) && reference.truncated.length > 0)) ? (
                  <span>内容较长，已截取</span>
                ) : null}
                {reference.kind === 'text' && typeof reference.text_preview === 'string' ? (
                  <details>
                    <summary>查看文本资料</summary>
                    <p>{reference.text_preview}</p>
                  </details>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : null}
      {copyableText.trim() || showHistory ? (
        <div className="assistantReplyActions">
          {copyableText.trim() ? <CopyButton text={copyableText} label="复制" showLabel /> : null}
          {showHistory ? (
            <Button
              type="text"
              size="small"
              className="assistantReplyActionBtn"
              disabled={historyDisabled}
              aria-label="查看讨论修订记录"
              icon={<History size={13} />}
              onClick={() => onHistory?.('history')}
            >
              修订记录
            </Button>
          ) : null}
        </div>
      ) : null}
    </article>
  );
});
