import type { AgentSkillResource } from '@host/types/assistant/engine';

export type SkillModeChoice = 'general' | 'standard' | 'infinite_canvas';

export interface SkillFileNode {
  key: string;
  title: string;
  isLeaf: boolean;
  children?: SkillFileNode[];
}

export type SkillResourceItem = Pick<AgentSkillResource, 'path' | 'kind'> & {
  content: string | null;
  origin_version?: string;
  checksum_sha256?: string;
  encoding?: 'utf-8' | 'base64';
};

export interface SkillPackageChanges {
  added: string[];
  changed: string[];
  removed: string[];
  unchanged: boolean;
}
