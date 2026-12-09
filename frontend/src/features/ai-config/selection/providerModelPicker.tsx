import { BusyButton } from '@host/shared/ui/busyButton';
import { ProviderModelMenu, type ProviderModelOption } from '@host/features/ai-config/selection/providerModelMenu';
import { Popover, Tooltip } from 'antd';
import { ChevronDown } from 'lucide-react';
import { useRef, useState } from 'react';

export function ProviderModelPicker({ items, value, onChange, label, placeholder, loading, disabled, clear, compact, quiet, className }: {
  items: ProviderModelOption[];
  value?: string;
  onChange: (id: string | undefined) => void;
  label: string;
  placeholder: string;
  loading?: boolean;
  disabled?: boolean;
  clear?: boolean;
  compact?: boolean;
  quiet?: boolean;
  className?: string;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [last, setLast] = useState(false);
  const selected = items.find(item => item.value === value);
  function close() { setOpen(false); trigger.current?.focus({ preventScroll: true }); }
  // Ant Design ignores pointer opens when the overlay is absent.
  return <Popover trigger="click" placement="bottomLeft" arrow={false} open={open && !disabled}
    classNames={{ root: 'providerModelPopover' }} fresh onOpenChange={next => { setLast(false); setOpen(next); }}
    content={<>{open && !disabled && <ProviderModelMenu items={items} value={value} label={label} clear={clear} focusLast={last}
      empty={loading ? '正在加载模型…' : '暂无可选模型'} onClose={close} onChoose={id => { onChange(id); close(); }} />}</>}>
    <BusyButton ref={trigger} type={quiet ? 'text' : 'default'} size={compact ? 'small' : 'middle'}
      className={`providerModelControl${quiet ? ' providerModelQuiet' : ''}${className ? ` ${className}` : ''}`}
      data-placeholder={!selected || undefined} disabled={disabled} loading={loading}
      aria-label={label} aria-haspopup="menu" aria-expanded={open && !disabled}
      onKeyDown={event => {
        if (['ArrowDown', 'ArrowUp'].includes(event.key)) { event.preventDefault(); setLast(event.key === 'ArrowUp'); setOpen(true); }
        if (event.key === 'Escape' && open) { event.stopPropagation(); close(); }
      }}><Tooltip title={selected && [selected.label, selected.detail].filter(Boolean).join(' · ')}><span>{selected?.label ?? placeholder}</span></Tooltip><ChevronDown size={14} aria-hidden="true" /></BusyButton>
  </Popover>;
}
