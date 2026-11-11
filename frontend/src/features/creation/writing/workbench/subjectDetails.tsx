import type { DemoSubject } from '@host/types/creation/writing/writingDemo';
import { SubjectInfo } from '@host/features/creation/shared/subjects/subjectInfo';
import { Button, Dropdown } from 'antd';
import { GripHorizontal, MoreHorizontal, Pencil, X } from 'lucide-react';
import { useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { subjectFieldValue, subjectSchema } from './subjectModel';

export function SubjectDetails({ subject, canvas, mentions, onClose, onEdit, onRemove }: {
  subject: DemoSubject;
  canvas: RefObject<HTMLDivElement | null>;
  mentions: number;
  onClose: () => void;
  onEdit: () => void;
  onRemove: (archive: boolean) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const drag = useRef<{ pointerId: number; x: number; y: number; left: number; top: number } | null>(null);
  const [position, setPosition] = useState<{ x: number; y: number } | null>(null);
  const schema = subjectSchema[subject.kind];

  function move(x: number, y: number) {
    const bounds = canvas.current!;
    const element = panel.current!;
    setPosition({ x: Math.max(16, Math.min(bounds.clientWidth - element.offsetWidth - 16, x)),
      y: Math.max(16, Math.min(bounds.clientHeight - element.offsetHeight - 16, y)) });
  }

  function dock() {
    move(canvas.current!.clientWidth - panel.current!.offsetWidth - 16, 16);
  }

  useLayoutEffect(() => {
    dock();
    const observer = new ResizeObserver(() => {
      const element = panel.current!;
      move(element.offsetLeft, element.offsetTop);
    });
    observer.observe(canvas.current!);
    return () => observer.disconnect();
  }, [canvas]);

  return <aside ref={panel} className="writingSubjectDetail" aria-label="主体详情" style={position ? { left: position.x, top: position.y, right: 'auto' } : undefined}
    onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); onClose(); } }}>
    <header className="writingSubjectDetailBar">
      <button type="button" className="writingSubjectDragHandle" aria-label="移动主体详情" title="拖动或使用方向键移动，Home 键复位"
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.currentTarget.focus();
          drag.current = { pointerId: event.pointerId, x: event.clientX, y: event.clientY,
            left: panel.current!.offsetLeft, top: panel.current!.offsetTop };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const start = drag.current;
          if (start?.pointerId === event.pointerId) move(start.left + event.clientX - start.x, start.top + event.clientY - start.y);
        }}
        onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }} onLostPointerCapture={() => { drag.current = null; }}
        onKeyDown={(event) => {
          if (event.key === 'Home') { event.preventDefault(); dock(); return; }
          const offsets: Record<string, [number, number]> = { ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20] };
          const offset = offsets[event.key];
          if (!offset) return;
          event.preventDefault();
          move(panel.current!.offsetLeft + offset[0], panel.current!.offsetTop + offset[1]);
        }}><GripHorizontal size={16} aria-hidden="true" /><span>{schema.label}详情</span></button>
      <Dropdown trigger={['click']} menu={{ items: [
        { key: 'left', label: '向左移动' }, { key: 'right', label: '向右移动' },
        { key: 'up', label: '向上移动' }, { key: 'down', label: '向下移动' }, { key: 'dock', label: '复位到右上角' },
        { type: 'divider' }, { key: 'archive', label: '归档主体' },
        { key: 'delete', label: mentions ? '正文已引用，只能归档' : '删除主体', danger: true, disabled: mentions > 0 },
      ], onClick: ({ key }) => {
        if (key === 'archive' || key === 'delete') { onRemove(key === 'archive'); return; }
        if (key === 'dock') { dock(); return; }
        const offsets: Record<string, [number, number]> = { left: [-80, 0], right: [80, 0], up: [0, -80], down: [0, 80] };
        const [x, y] = offsets[key];
        move(panel.current!.offsetLeft + x, panel.current!.offsetTop + y);
      } }}><button type="button" className="writingSubjectIconButton" aria-label="主体详情更多操作"><MoreHorizontal size={16} aria-hidden="true" /></button></Dropdown>
      <button type="button" className="writingSubjectIconButton" aria-label="关闭主体详情" onClick={onClose}><X size={16} aria-hidden="true" /></button>
    </header>
    <SubjectInfo name={subject.name}
      metadata={schema.fields.map((field) => ({ label: field.label, value: subjectFieldValue(field.key, subject.fields[field.key]) || '未填写' }))}
      sections={[
        { label: '一句话设定', value: subject.fields.summary || '尚未填写一句话设定' },
        { label: '描述', value: subject.fields.description || '尚未填写描述' },
      ]} />
    <footer className="writingSubjectDetailFooter"><span>{mentions > 0 ? `被 ${mentions} 集提及` : ''}</span>
      <Button icon={<Pencil size={14} aria-hidden="true" />} onClick={onEdit}>编辑主体</Button></footer>
  </aside>;
}
