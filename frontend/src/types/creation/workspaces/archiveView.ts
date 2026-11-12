import type { ReactNode } from 'react';
import type { Page } from '@host/types/projects/management';

export interface ArchiveActions {
  onRestoreWorkspace: (workspaceId: string) => Promise<void>;
}

export interface ArchivePreviewProps {
  projectId: string;
  workspaceId: string;
}

export interface ArchiveRecordsProps<T extends { id: string }> {
  load: (offset: number, signal: AbortSignal) => Promise<Page<T>>;
  children: (value: T) => ReactNode;
}

export interface ArchiveResourceProps<T> {
  load: (signal: AbortSignal) => Promise<T>;
  children: (value: T) => ReactNode;
}
