import { WritingWorkbench } from '@host/features/creation/writing/workbench/writingWorkbench';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import './index.css';
export function SourceStage({
  projectId,
  accountId,
  registerBarrier,
}: {
  projectId: string;
  accountId?: string;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
}) {
  return (
    <WritingWorkbench
      projectId={projectId}
      accountId={accountId}
      registerBarrier={registerBarrier}
    />
  );
}
