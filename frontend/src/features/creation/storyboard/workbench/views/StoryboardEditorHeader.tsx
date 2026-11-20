import type { StoryboardEditorHeaderProps } from '@host/types/creation/storyboard/workbench/views';

import { Input } from 'antd';

export function StoryboardEditorHeader({ selectedShot, children, disabled, onTitleChange }: StoryboardEditorHeaderProps) {
  return (
    <header className="storyboardViewHeader">
      <h2>{selectedShot ? `分镜 ${String(selectedShot.position).padStart(2, '0')}` : '分镜'}</h2>
      {selectedShot && <Input className="shotTitleInput" aria-label="镜头名称" placeholder="镜头名称"
        value={selectedShot.title ?? ''} disabled={disabled} onChange={(event) => onTitleChange(event.target.value)} />}
      {children}
    </header>
  );
}
