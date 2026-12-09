import { Pencil } from 'lucide-react';
import { useLayoutEffect, useRef, useState } from 'react';

type WorkbenchTitleProps = {
  value: string;
  label: string;
  fallback: string;
  disabled: boolean;
  onCommit: (value: string) => void;
};

export function WorkbenchTitle({ value, label, fallback, disabled, onCommit }: WorkbenchTitleProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const cancel = useRef(false);
  useLayoutEffect(() => {
    if (draft === null && restoreFocus.current) {
      restoreFocus.current = false;
      button.current?.focus({ preventScroll: true });
    }
  }, [draft]);

  return <h2 className="workbenchTitle">
    {draft !== null ? <input className="ant-input" aria-label={label} maxLength={255} autoFocus
      value={draft} onChange={event => setDraft(event.target.value)}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing || event.keyCode === 229 || !['Enter', 'Escape'].includes(event.key)) return;
        event.preventDefault();
        restoreFocus.current = true;
        cancel.current = event.key === 'Escape';
        event.currentTarget.blur();
      }}
      onBlur={event => {
        const next = event.currentTarget.value.trim();
        setDraft(null);
        if (!cancel.current && !disabled && next && next !== value) onCommit(next);
        cancel.current = false;
      }} /> : disabled ? <span title={value}>{value || fallback}</span> :
      <button ref={button} type="button" title={value || fallback} aria-label={`${label}：${value || fallback}`} onClick={() => setDraft(value)}>
        <span>{value || fallback}</span><Pencil size={14} aria-hidden="true" />
      </button>}
  </h2>;
}
