import type { Field, StorySettingsFieldsValue } from '@host/types/creation/writing/story-settings/StorySettingsEditor';
import { Input } from 'antd';
import { useRef, useState } from 'react';
const fields = [
  { key: 'logline', label: '一句话卖点', limit: 200, rows: 1 },
  { key: 'synopsis', label: '故事梗概', limit: 20000, rows: 5 },
  { key: 'genre', label: '故事类型', limit: 100, rows: 1 },
  { key: 'character_bios', label: '人物小传', limit: 20000, rows: 6 },
] as const;
export function StorySettingsFields({ value, readOnly, onChange }: {
  value: StorySettingsFieldsValue | null;
  readOnly: boolean;
  onChange: (field: Field, text: string) => void;
}) {
  const composing = useRef<Field | null>(null);
  const [composition, setComposition] = useState<{ field: Field; text: string } | null>(null);
  function finish(field: Field, text: string) {
    if (composing.current !== field) return;
    composing.current = null;
    setComposition(null);
    onChange(field, text);
  }
  return <div className="sd-story-settings">
    {fields.map((field) => <label className="sd-story-field" key={field.key}>
      <span>{field.label}</span>
      <Input.TextArea aria-label={field.label}
        value={composition?.field === field.key ? composition.text : (value?.[field.key] ?? '')}
        autoSize={{ minRows: field.rows }} maxLength={field.limit} readOnly={readOnly}
        onCompositionStart={(event) => {
          composing.current = field.key;
          setComposition({ field: field.key, text: event.currentTarget.value });
        }}
        onCompositionEnd={(event) => finish(field.key, event.currentTarget.value)}
        onBlur={(event) => finish(field.key, event.currentTarget.value)}
        onChange={(event) => {
          if (composing.current === field.key) setComposition({ field: field.key, text: event.target.value });
          else onChange(field.key, event.target.value);
        }} />
    </label>)}
  </div>;
}
