import { Button, Dropdown, type MenuProps } from 'antd';
import { ChevronDown } from 'lucide-react';
import { useRef, useState, type ReactNode } from 'react';

export function HomeToolMenu({ label, value, icon, options, disabled, onChoose, children, triggerRef }: {
  label: string; value?: string; icon?: ReactNode; options: MenuProps['items']; disabled: boolean;
  onChoose: (key: string) => void; children: ReactNode; triggerRef?: React.RefObject<HTMLButtonElement | null>;
}) {
  const [open, setOpen] = useState(false);
  const ownTrigger = useRef<HTMLButtonElement>(null);
  const trigger = triggerRef ?? ownTrigger;
  function close() { setOpen(false); trigger.current?.focus({ preventScroll: true }); }
  return <Dropdown trigger={['click']} placement="bottomLeft" autoFocus open={open && !disabled} onOpenChange={setOpen}
    menu={{ items: options, selectable: !!value, selectedKeys: value ? [value] : [],
      onClick: ({ key }) => { close(); onChoose(key); }, onKeyDown: (event) => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); }
      } }}>
    <Button ref={trigger} type="text" className="homeTool" disabled={disabled} icon={icon} aria-label={label}
      aria-haspopup="menu" aria-expanded={open && !disabled}>{children}{value && <ChevronDown size={14} aria-hidden />}</Button>
  </Dropdown>;
}
