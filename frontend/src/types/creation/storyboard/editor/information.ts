import type { ShotRead } from '@host/types/creation/storyboard/shots';
export interface ShotInformationProps {
  shot: ShotRead;
  oldSource?: boolean;
  disabled: boolean;
  onChange: (patch: Partial<Pick<ShotRead, 'title' | 'shot_size' | 'duration_ms' | 'script' | 'details'>>) => void;
  reloading: boolean;
  hasPrevious: boolean;
  status: string | undefined;
  onDownloadRecovery: () => void;
  onRetry: () => Promise<boolean>;
  onReload: (keepLocal?: boolean) => Promise<void>;
}
