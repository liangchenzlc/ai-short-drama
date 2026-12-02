import { scriptCharacterCount } from '@host/features/creation/writing/editor/script-selection';
import { Dialog } from '@host/shared/ui/Dialog';
import { Button, Drawer } from 'antd';
import { useId, useRef, useState, type ReactNode } from 'react';
import './brief.css';

/** 小说、剧本共用同一种载入方式：粘贴或导入文件。 */
export function SourceTextDialog({
  title,
  fieldLabel,
  placeholder,
  value,
  editor, notice, disabled = false,
  onConfirm,
  onClose,
  presentation = 'dialog',
}: {
  title: string;
  fieldLabel: string;
  placeholder: string;
  value: string;
  notice?: ReactNode;
  disabled?: boolean;
  editor?: { text: string; change: (text: string) => void };
  onConfirm: (text: string) => void;
  onClose: () => void;
  presentation?: 'dialog' | 'drawer';
}) {
  const [local, setLocal] = useState(value);
  const text = editor?.text ?? local, setText = editor?.change ?? setLocal;
  const [error, setError] = useState('');
  const inputId = useId();
  const file = useRef<HTMLInputElement>(null);
  const count = scriptCharacterCount(text).toLocaleString();

  async function importFile(selected: File | undefined) {
    if (!selected) return;
    if (!/\.(txt|md|markdown)$/i.test(selected.name)) { setError('请选择 TXT 或 Markdown 文件'); return; }
    if (selected.size > 1024 ** 2) { setError('正文不能超过 1 MiB'); return; }
    let bytes: ArrayBuffer;
    try { bytes = await selected.arrayBuffer(); }
    catch { setError('读取文件失败，请改用粘贴。'); return; }
    for (const encoding of ['utf-8', 'gb18030']) {
      let decoded: string;
      try { decoded = new TextDecoder(encoding, { fatal: true }).decode(bytes); } catch { continue; }
      if (!decoded.trim() || decoded.includes('\0')) { setError('文件须包含有效正文'); return; }
      setText(decoded); setError(''); return;
    }
    setError('原文须使用 UTF-8 或 GB18030 编码');
  }
  function confirmText() {
    if (new TextEncoder().encode(text).length > 1024 ** 2) { setError('正文不能超过 1 MiB（UTF-8）'); return; }
    onConfirm(text);
  }

  const body = <div className="wbDialogBody">{notice}
        <textarea
          id={inputId} disabled={disabled}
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
              accept=".txt,.md,.markdown,text/plain,text/markdown"
              onChange={(event) => {
                void importFile(event.target.files?.[0]);
                event.target.value = '';
              }}
            />
            <Button size="small" disabled={disabled} onClick={() => file.current?.click()}>
              导入文件
            </Button>
          </span>
        </div>
      </div>;
  const footer = <footer className="wbDialogFoot">
        <Button disabled={disabled} onClick={onClose}>取消</Button>
        <Button type="primary" disabled={disabled || !text.trim()} onClick={confirmText}>
          载入
        </Button>
      </footer>;

  if (presentation === 'drawer') return <Drawer title={title} open onClose={disabled ? undefined : onClose} width={720} className="wbSourceDrawer" footer={footer}>
    {body}
  </Drawer>;
  return <Dialog title={title} className="wbNovelDialog" onClose={onClose}>{body}{footer}</Dialog>;
}
