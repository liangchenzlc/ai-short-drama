import type { ShotRead } from '@host/types/creation/storyboard/shots';
export interface ShotInformationProps {
  shot: ShotRead;
  reloading: boolean;
  hasPrevious: boolean;
  status: string | undefined;
  onDownloadRecovery: () => void;
  onRetry: () => Promise<boolean>;
  onReload: (keepLocal?: boolean) => Promise<void>;
}
