import { WritingWorkbench } from '@host/features/creation/writing/workbench/writingWorkbench';
import type { WritingWorkspace } from '@host/features/creation/writing/workbench/useWritingWorkspace';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { ArchiveActions } from '@host/types/creation/workspaces/archiveView';
import type { AssistantMentionReference } from '@host/types/assistant/api';
import './index.css';
export function SourceStage({
  workspace,
  registerBarrier,
  onRestoreWorkspace,
  onSelectedText,
  onOutlineFocus,
}: ArchiveActions & {
  workspace: WritingWorkspace;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
  onSelectedText?: (reference?: AssistantMentionReference) => void;
  onOutlineFocus?: (location?: string) => void;
}) {
  return (
    <WritingWorkbench
      workspace={workspace}
      registerBarrier={registerBarrier}
      onRestoreWorkspace={onRestoreWorkspace}
      onSelectedText={onSelectedText}
      onOutlineFocus={onOutlineFocus}
    />
  );
}
