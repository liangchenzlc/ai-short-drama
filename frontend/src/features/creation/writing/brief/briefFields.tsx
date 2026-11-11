import type { ReactNode } from 'react';

export function FieldRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="wbField">
      <span className="wbFieldLabel">{label}</span>
      <div className="wbFieldBody">{children}</div>
    </div>
  );
}

/** 多选标签。到达上限后继续点选会顶掉最早的一项，避免卡死在选不满的状态。 */
export function ChipRow({
  options,
  value,
  max,
  readOnly,
  onChange,
}: {
  options: string[];
  value: string[];
  max?: number;
  readOnly?: boolean;
  onChange: (next: string[]) => void;
}) {
  function toggle(option: string) {
    if (readOnly) return;
    if (value.includes(option)) {
      onChange(value.filter((item) => item !== option));
      return;
    }
    if (max && value.length >= max) onChange([...value.slice(value.length - max + 1), option]);
    else onChange([...value, option]);
  }
  return (
    <div className="wbChips" role="group">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          className={`wbChip${value.includes(option) ? ' isOn' : ''}`}
          aria-pressed={value.includes(option)}
          disabled={readOnly}
          onClick={() => toggle(option)}
        >
          {option}
        </button>
      ))}
    </div>
  );
}

export function ChoiceRow<T extends string>({
  options,
  value,
  readOnly,
  size = 'normal',
  onChange,
}: {
  options: readonly { id: T; label: string }[];
  value: T;
  readOnly?: boolean;
  size?: 'normal' | 'large';
  onChange: (next: T) => void;
}) {
  return (
    <div className={`wbChoices${size === 'large' ? ' isLarge' : ''}`} role="radiogroup">
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          role="radio"
          aria-checked={value === option.id}
          className={`wbChoice${value === option.id ? ' isOn' : ''}`}
          disabled={readOnly}
          onClick={() => onChange(option.id)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
