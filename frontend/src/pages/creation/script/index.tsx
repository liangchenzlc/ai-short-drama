import { WritingWorkbench } from '@host/features/creation/writing/workbench/writingWorkbench';
import type { WritingWorkspace } from '@host/features/creation/writing/workbench/useWritingWorkspace';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { ArchiveActions } from '@host/types/creation/workspaces/archiveView';
import './index.css';
export function SourceStage({
  workspace,
  registerBarrier,
  onRestoreWorkspace,
}: ArchiveActions & {
  workspace: WritingWorkspace;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
}) {
  return (
    <WritingWorkbench
      workspace={workspace}
      registerBarrier={registerBarrier}
      onRestoreWorkspace={onRestoreWorkspace}
    />
  );
}
