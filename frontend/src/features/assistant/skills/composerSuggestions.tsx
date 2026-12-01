import { Suggestion } from '@ant-design/x';
import type { AgentSkill } from '@host/types/assistant/engine';
import type { ComponentProps, KeyboardEvent } from 'react';
import { skillGroups } from './useSkillCandidates';
import './skillSuggestions.css';

export const browseSkillKey = 'skill:browse';
export const skillKey = (item: AgentSkill) => `skill:${item.id}:${item.content_version}`;

export function composerTokenAt(text: string, caret: number, inlineAt = false) {
  const before = text.slice(0, caret);
  const match = /(?:^|\s)([@/])([^\s@/]*)$/.exec(before) ?? (inlineAt ? /(@)([^\s@/]*)$/.exec(before) : null);
  return match ? { kind: match[1] === '/' ? 'skill' as const : 'subject' as const,
    start: caret - match[2].length - 1, end: caret, query: match[2] } : null;
}

export function skillSuggestions(items: AgentSkill[]) {
  return [
    ...skillGroups(items).flatMap((group) => group.items.map((item, index) => ({
      value: skillKey(item), label: skillLabel(item.name, item.description, index === 0 ? group.name : undefined),
    }))),
    { value: browseSkillKey, label: skillLabel('浏览全部 Skill') },
  ];
}

function skillLabel(name: string, description?: string, group?: string) {
  return <span className="ai-assistant-skill-option">
    {group && <span className="assistant-skill-group-name">{group}</span>}
    <span className="ai-assistant-skill-option-name">{name}</span>
    {description && <span className="ai-assistant-skill-option-desc">{description}</span>}
  </span>;
}

export function ComposerSuggestions({ rootClassName, ...props }: ComponentProps<typeof Suggestion>) {
  return <Suggestion block rootClassName={['ai-assistant-suggestions', rootClassName].filter(Boolean).join(' ')} {...props} />;
}

export function handleSuggestionKey(event: KeyboardEvent, open: boolean, onKeyDown: (event: KeyboardEvent) => void, close: () => void) {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close();
    return true;
  }
  if (open && ['ArrowDown', 'ArrowUp', 'Enter'].includes(event.key) && !event.shiftKey) {
    event.preventDefault();
    onKeyDown(event);
    return true;
  }
  return false;
}
