export type TaskSourceTarget = {
      kind: 'project';
      project_id: string;
      workspace_id: string;
      stage: 'source' | 'assets' | 'storyboard' | 'assembly';
      selection: Record<string, string>;
};
