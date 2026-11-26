import { AssistantSkillPicker } from '@host/features/assistant/skills/AssistantSkillPicker';
import type { TaskExecutionTarget } from '@host/types/assistant/api';
import type { AssistantSkillChoice } from '@host/types/assistant/skills/AssistantSkillPicker';
import { Button, Popover } from 'antd';
import { Clapperboard } from 'lucide-react';
import { useRef, useState } from 'react';

export function DirectorPicker({ target, value, onChange, disabled }: {
  target?: TaskExecutionTarget;
  value?: AssistantSkillChoice;
  onChange: (value?: AssistantSkillChoice) => void;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  if (!target || (target.mode === 'standard' && !target.episode_id)) return null;
  const close = () => {
    setOpen(false);
    requestAnimationFrame(() => trigger.current?.focus());
  };
  const choose = (choice?: AssistantSkillChoice) => { onChange(choice); close(); };
  return <Popover trigger="click" placement="top" open={open} onOpenChange={setOpen} destroyOnHidden
    classNames={{ root: `assistant-skill-popover${target.mode === 'standard' ? ' standard-assistant-popover standard-creation-popup' : ''}` }}
    content={<div onKeyDown={event => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      close();
    }}>
      <AssistantSkillPicker single selected={value ? [value] : []} mode={target.mode}
        disabled={disabled} onChange={items => choose(items[0])} />
      {value && <Button block size="small" type="text" onClick={() => choose()}>退出导演模式</Button>}
    </div>}>
    <Button ref={trigger} type="text" size="small" icon={<Clapperboard size={15} />}
      aria-expanded={open} aria-label={value ? `导演：${value.name}` : '选择导演'} disabled={disabled || undefined}>
      {value?.name ?? '导演'}
    </Button>
  </Popover>;
}
