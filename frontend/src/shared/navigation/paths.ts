import type { CreationStage } from '@host/types/shared/navigation/paths';
export const creationStages: readonly CreationStage[] = ['source', 'assets', 'storyboard'];
export const settingsPath = '/settings';
export const skillsPath = `${settingsPath}/skills`;
export const accountPath = '/account';
export const projectPath = (projectId: string, stage?: CreationStage) =>
  `/projects/${encodeURIComponent(projectId)}${stage ? `/${stage}` : ''}`;
export const projectFilesPath = (projectId: string) =>
  `/media-library/all?project_id=${encodeURIComponent(projectId)}&uploads_only=1`;
export function creationSourcePath(projectId: string, workspaceId: string, stage: CreationStage, selection: Record<string, string> = {}) {
  const query = new URLSearchParams({ workspace: workspaceId, ...selection });
  return `${projectPath(projectId, stage)}?${query}`;
}
