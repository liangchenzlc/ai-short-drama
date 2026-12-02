import { ProjectAssetsPanel } from '@host/features/creation/assets/list/ProjectAssetsPanel';
import { projectFilesPath } from '@host/shared/navigation/paths';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button } from 'antd';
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
      toolbar={<Button href={projectFilesPath(projectId)} target="_blank" rel="noopener noreferrer">项目文件</Button>}
      readOnly={readOnly}
      registerBarrier={registerBarrier}
    />
  );
}
