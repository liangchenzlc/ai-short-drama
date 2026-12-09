import { BusyButton } from '@host/shared/ui/busyButton';
import { Sender } from '@ant-design/x';
import { ComposerAttachmentsContext } from '@host/features/assistant/attachments/agent-composer-context';
import { AssistantPromptInput, PromptTokenProvider } from '@host/features/assistant/composer/AssistantPromptField';
import { browseSkillKey, ComposerSuggestions, composerTokenAt, handleSuggestionKey, skillKey, skillSuggestions } from '@host/features/assistant/skills/composerSuggestions';
import { useSkillCandidates } from '@host/features/assistant/skills/useSkillCandidates';
import type { AssistantMentionReference } from '@host/types/assistant/api';
import type { MentionReference } from '@host/types/assistant/composer/AssistantMentionTextarea';
import type { AgentSkill } from '@host/types/assistant/engine';
import { Button, Popover, type GetRef } from 'antd';
import { ArrowUp, Square } from 'lucide-react';
import { useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react';
export function AssistantMentionTextarea({
  value,
  placeholder = '写下创作想法，@ 引用素材，/ 选择 Skill',
  disabled,
  references = [],
  highlights = [],
  onChange,
  onSubmit,
  onReference,
  onSkill,
  onBrowseSkills,
  skillMode,
  modelControl,
  toolControl,
  action,
  layout,
}: {
  value: string;
  placeholder?: string;
  disabled: boolean;
  onChange: (value: string) => void;
  references?: readonly AssistantMentionReference[];
  highlights?: readonly string[];
  onSubmit: () => void;
  onReference: (reference: AssistantMentionReference) => Promise<boolean>;
  onSkill: (skill: AgentSkill) => boolean;
  onBrowseSkills: () => void;
  skillMode?: 'standard' | 'infinite_canvas';
  modelControl: ReactNode;
  toolControl: ReactNode;
  action: {
    generating: boolean;
    stopping: boolean;
    submitting: boolean;
    disabled: boolean;
    onStop: () => void;
    canStop?: boolean;
  };
  layout?: 'standard';
}) {
  const [mention, setMention] = useState<ReturnType<typeof composerTokenAt>>(null);
  const { items: availableSkills, loading, error } = useSkillCandidates(mention?.query ?? '', skillMode, mention?.kind === 'skill');
  const [adding, setAdding] = useState(false);
  const input = useRef<GetRef<typeof Sender>>(null);
  const composing = useRef(false);
  const selecting = useRef(false);
  const restoreFocus = useRef(false);
  const mentionHelpId = useId();
  const attachments = useContext(ComposerAttachmentsContext);
  const current = useRef({ value, mention });
  current.current = { value, mention };
  const query = mention?.query.toLowerCase() ?? '';
  const seen = new Set<string>();
  const subjects: MentionReference[] = mention?.kind !== 'subject' ? [] : references.filter(item => {
    const key = `${item.kind}:${item.id}`;
    if (seen.has(key) || !item.name.toLowerCase().includes(query)) return false;
    seen.add(key);
    return true;
  });
  const items = !mention ? [] : mention.kind === 'skill'
      ? skillSuggestions(availableSkills)
      : [
          ...attachments
            .filter((item) => item.name.toLowerCase().includes(query))
            .map((item) => ({
              value: `attachment:${item.id}`,
              label: item.name,
              icon:
                item.kind === 'image' && item.url ? (
                  <img className="ai-assistant-mention-thumb" src={item.url} alt="" loading="lazy" decoding="async" />
                ) : undefined,
              extra: '附件',
            })),
          ...subjects.map((item) => ({
            value: `${item.kind}:${item.id}`,
            label: item.name,
            icon: item.thumbnail ? (
              <img className="ai-assistant-mention-thumb" src={item.thumbnail} alt="" loading="lazy" decoding="async" />
            ) : undefined,
            extra: item.kind === 'asset' ? '素材' : item.kind === 'shot' ? '分镜' : '节点',
          })),
        ];
  useEffect(() => {
    if (!adding && restoreFocus.current) {
      restoreFocus.current = false;
      input.current?.focus();
    }
  }, [adding]);
  function change(text: string, caret: number) {
    onChange(text);
    setMention(composerTokenAt(text, caret));
  }
  function placeCaret(position: number) {
    requestAnimationFrame(() => {
      input.current?.focus();
      input.current?.nativeElement.querySelector('textarea')?.setSelectionRange(position, position);
    });
  }
  function selectSkill(key: string) {
    if (disabled || adding || !mention) return;
    if (key === browseSkillKey) {
      onChange(value.slice(0, mention.start) + value.slice(mention.end));
      setMention(null);
      onBrowseSkills();
      return;
    }
    const skill = availableSkills.find((item) => skillKey(item) === key);
    if (!skill || !onSkill(skill)) return;
    // 选中的方法以 /名称 留在正文里，并由高亮层标出；顶栏不再单列标签。
    const inserted = `/${skill.name} `;
    const caret = mention.start + inserted.length;
    onChange(value.slice(0, mention.start) + inserted + value.slice(mention.end));
    setMention(null);
    placeCaret(caret);
  }
  function selectAttachment(key: string) {
    if (disabled || adding || !mention) return;
    const item = attachments.find((candidate) => `attachment:${candidate.id}` === key);
    if (!item) return;
    // 已添加的素材只写一个可读引用；它本身已在 attachment_ids 里，不重复建附件。
    const inserted = `@${item.name} `;
    const caret = mention.start + inserted.length;
    onChange(value.slice(0, mention.start) + inserted + value.slice(mention.end));
    setMention(null);
    placeCaret(caret);
  }
  async function select(item: AssistantMentionReference) {
    if (selecting.current || disabled || !mention) return;
    const captured = mention;
    const original = value;
    selecting.current = true;
    restoreFocus.current = true;
    setAdding(true);
    try {
      if (!(await onReference(item))) return;
      if (current.current.value === original && current.current.mention === captured) {
        const inserted = `@${item.name} `;
        onChange(original.slice(0, captured.start) + inserted + original.slice(captured.end));
        setMention(null);
        placeCaret(captured.start + inserted.length);
      }
    } finally {
      selecting.current = false;
      setAdding(false);
    }
  }
  const suggestionOpen = !!mention && !loading && !error && !!items.length && !disabled && !adding;
  const mentionStatus =
    mention && (loading || error || !items.length) ? (
      <div
        className="ai-assistant-mention-status"
        onKeyDown={(event) => {
          if (layout === 'standard' && event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            setMention(null);
            input.current?.focus();
          }
        }}
      >
        <span role={error ? 'alert' : 'status'}>
          {loading
            ? mention.kind === 'skill'
              ? '正在查找方法…'
              : '正在读取素材…'
            : error || (mention.kind === 'skill' ? '没有匹配的可用方法' : '没有匹配的项目素材')}
        </span>
        <Button type="text" size="small" onClick={() => setMention(null)}>
          关闭引用列表
        </Button>
      </div>
    ) : null;
  const content = (
    <div
      className="ai-assistant-mention-input"
      onCompositionStartCapture={() => {
        composing.current = true;
      }}
      onCompositionEndCapture={() => {
        composing.current = false;
      }}
    >
      <span id={mentionHelpId} className="sr-only" role="status">
        {suggestionOpen
          ? `找到 ${items.length} 项${mention?.kind === 'skill' ? '方法选项' : '引用'}。使用上下方向键选择，Enter 添加，Escape 关闭。`
          : '输入 @ 引用素材，输入 / 选择 Skill。Enter 发送，Shift + Enter 换行。'}
      </span>
      {layout !== 'standard' && mentionStatus}
      <PromptTokenProvider tokens={[...highlights, ...attachments.map((item) => `@${item.name}`)]}>
        <ComposerSuggestions
          open={suggestionOpen}
          rootClassName={layout === 'standard' ? 'standard-assistant-suggestions' : undefined}
          items={items}
          onOpenChange={(open) => {
            if (!open && !selecting.current) setMention(null);
          }}
          onSelect={(key) => {
            if (mention?.kind === 'skill') selectSkill(key);
            else if (key.startsWith('attachment:')) selectAttachment(key);
            else {
              const item = subjects.find((item) => `${item.kind}:${item.id}` === key);
              if (item) void select(item);
            }
          }}
        >
          {({ onKeyDown }) => (
            <Sender
              ref={input}
              className="ai-assistant-sender"
              components={{ input: AssistantPromptInput }}
              autoSize={{ minRows: 3, maxRows: 8 }}
              value={value}
              disabled={disabled || adding}
              loading={action.generating}
              actions={false}
              footer={() => (
                <div className="ai-assistant-sender-footer">
                  {toolControl}
                  {modelControl}
                  {action.generating && value.trim() ? (
                    <Button
                      size="small"
                      className="ai-assistant-interject"
                      aria-label="发送补充要求"
                      disabled={adding || !!mention || action.submitting}
                      title="补充要求将在当前步骤结束后生效"
                      onClick={onSubmit}
                    >
                      补充要求
                    </Button>
                  ) : null}
                  <BusyButton
                    type="primary"
                    className="ai-assistant-send"
                    aria-label={action.generating ? '停止当前回复' : '发送'}
                    aria-busy={action.submitting || action.stopping}
                    loading={action.stopping}
                    disabled={action.disabled || (action.generating ? action.canStop === false : adding || !!mention)}
                    title={action.generating
                      ? '停止当前回复 · 已提交的生成会继续保存'
                      : 'Enter 发送 · Shift + Enter 换行'}
                    onClick={action.generating ? action.onStop : onSubmit}
                    icon={action.generating ? <Square size={14} fill="currentColor" /> : <ArrowUp size={16} />}
                  />
                </div>
              )}
              submitType={false}
              aria-expanded={suggestionOpen}
              aria-haspopup="menu"
              aria-describedby={mentionHelpId}
              placeholder={placeholder}
              onChange={(text, event) => change(text, event?.currentTarget.selectionStart ?? text.length)}
              onSubmit={() => { if (!mention && !adding) onSubmit(); }}
              onKeyDown={(event) => {
                if (composing.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
                if (mention && handleSuggestionKey(event, suggestionOpen, onKeyDown, () => setMention(null))) return;
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  if (!mention && !adding) onSubmit();
                }
              }}
            />
          )}
        </ComposerSuggestions>
      </PromptTokenProvider>
    </div>
  );
  return layout === 'standard' ? (
    <Popover
      trigger={[]}
      open={!!mentionStatus && !disabled && !adding}
      content={mentionStatus}
      placement="topLeft"
      classNames={{
        root: 'standard-assistant-popover standard-creation-popup',
      }}
    >
      {content}
    </Popover>
  ) : (
    content
  );
}
