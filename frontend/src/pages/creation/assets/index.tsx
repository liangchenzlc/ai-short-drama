import { ProjectAssetsPanel } from '@host/features/creation/assets/list/ProjectAssetsPanel';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import './index.css';

export function AssetsStage({
  readOnly,
  projectId,
  workspaceId,
  registerBarrier,
}: {
  readOnly: boolean;
  projectId: string;
  workspaceId: string;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
}) {
  return (
    <ProjectAssetsPanel
      variant="standard"
      scope={{ kind: 'project', projectId, workspaceId }}
      title="素材"
      readOnly={readOnly}
      registerBarrier={registerBarrier}
    />
  );
}
