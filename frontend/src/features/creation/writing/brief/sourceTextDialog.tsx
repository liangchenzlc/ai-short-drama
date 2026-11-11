import { scriptCharacterCount } from '@host/features/creation/writing/editor/script-selection';
import { Dialog } from '@host/shared/ui/Dialog';
import { Button, Drawer } from 'antd';
import { useId, useRef, useState } from 'react';
import './brief.css';

/** 小说原文、已有剧本共用同一种载入方式：粘贴或导入文件。 */
export function SourceTextDialog({
  title,
  fieldLabel,
  placeholder,
  value,
  onConfirm,
  onClose,
  presentation = 'dialog',
}: {
  title: string;
  fieldLabel: string;
  placeholder: string;
  value: string;
  onConfirm: (text: string) => void;
  onClose: () => void;
  presentation?: 'dialog' | 'drawer';
}) {
  const [text, setText] = useState(value);
  const [error, setError] = useState('');
  const inputId = useId();
  const file = useRef<HTMLInputElement>(null);
  const count = scriptCharacterCount(text).toLocaleString();

  async function importFile(selected: File | undefined) {
    if (!selected) return;
    try {
      setText(await selected.text());
      setError('');
    } catch {
      setError('读取文件失败，请改用粘贴。');
    }
  }

  const body = <div className="wbDialogBody">
        <textarea
          id={inputId}
          aria-label={fieldLabel}
          className="wbNovelText"
          value={text}
          spellCheck={false}
          placeholder={placeholder}
          onChange={(event) => setText(event.target.value)}
        />
        <div className="wbDialogMeta">
          <span>{count} 字</span>
          <span className="wbDialogMetaActions">
            {error && <span className="wbDialogError">{error}</span>}
            <input
              ref={file}
              type="file"
              hidden
              accept=".txt,.md,text/plain,text/markdown"
              onChange={(event) => {
                void importFile(event.target.files?.[0]);
                event.target.value = '';
              }}
            />
            <Button size="small" onClick={() => file.current?.click()}>
              导入文件
            </Button>
          </span>
        </div>
      </div>;
  const footer = <footer className="wbDialogFoot">
        <Button onClick={onClose}>取消</Button>
        <Button type="primary" disabled={!text.trim()} onClick={() => onConfirm(text)}>
          载入
        </Button>
      </footer>;

  if (presentation === 'drawer') return <Drawer title={title} open onClose={onClose} width={720} className="wbSourceDrawer" footer={footer}>
    {body}
  </Drawer>;
  return <Dialog title={title} className="wbNovelDialog" onClose={onClose}>{body}{footer}</Dialog>;
}
