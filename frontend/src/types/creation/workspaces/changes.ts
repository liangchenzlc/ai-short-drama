import type { CreationPurpose } from '@host/types/creation/drafts/requests';

export type WorkbenchResourceKind = 'project_name' | 'workspace_settings' | 'story' | 'episode' | 'subject' | 'asset' | 'shot' | 'generation_settings';
export type WorkbenchChangeWire = {
  account_id: string; project_id: string; workspace_id: string; episode_id?: string;
  source: { kind: 'operation' | 'request' | 'generation'; id: string; version?: string };
  resources: { kind: WorkbenchResourceKind; id: string; action: 'created' | 'updated' | 'deleted' | 'reordered'; row_version?: string; settings_version?: string; episode_id?: string; target?: { kind: 'asset' | 'shot'; id: string; purpose: CreationPurpose } }[];
  collections: { kind: 'episodes' | 'subjects' | 'assets' | 'shots'; episode_id?: string; version?: string }[];
  generations?: { generation_id: string; target_kind: 'asset' | 'shot'; target_id: string }[];
};
export type WorkbenchChange = {
  accountId: string; projectId: string; workspaceId: string; episodeId?: string;
  source: WorkbenchChangeWire['source'];
  resources: { kind: WorkbenchResourceKind; id: string; action: 'created' | 'updated' | 'deleted' | 'reordered'; rowVersion?: string; settingsVersion?: string; episodeId?: string; target?: WorkbenchChangeWire['resources'][number]['target'] }[];
  collections: { kind: 'episodes' | 'subjects' | 'assets' | 'shots'; episodeId?: string; version?: string }[];
  generations: { generationId: string; targetKind: 'asset' | 'shot'; targetId: string }[];
};
