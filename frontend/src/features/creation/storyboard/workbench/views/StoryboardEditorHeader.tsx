import { WorkbenchTitle } from '@host/features/creation/shared/resource-view/workbenchTitle';
import type { StoryboardEditorHeaderProps } from '@host/types/creation/storyboard/workbench/views';

export function StoryboardEditorHeader({ selectedShot, children, back, disabled, onTitleChange }: StoryboardEditorHeaderProps) {
  return <header className="workbenchDetailHeader storyboardDetailHeader">
    {back}
    {selectedShot && <>
      <span className="storyboardSequence">{String(selectedShot.position).padStart(2, '0')}</span>
      <WorkbenchTitle value={selectedShot.title} label="修改镜头名称" fallback="未命名镜头" disabled={disabled} onCommit={onTitleChange} />
    </>}
    {children}
  </header>;
}
