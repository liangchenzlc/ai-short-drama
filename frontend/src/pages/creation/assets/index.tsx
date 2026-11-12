import { ProjectAssetsPanel } from '@host/features/creation/assets/list/ProjectAssetsPanel';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import './index.css';

export function AssetsStage({
  readOnly,
  projectId,
  workspaceId,
  registerBarrier,
  refreshToken = 0,
}: {
  readOnly: boolean;
  projectId: string;
  workspaceId: string;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  refreshToken?: number;
}) {
  return (
    <ProjectAssetsPanel
      variant="standard"
      scope={{ kind: 'project', projectId, workspaceId }}
      title="素材"
      readOnly={readOnly}
      refreshToken={refreshToken}
      registerBarrier={registerBarrier}
    />
  );
}
