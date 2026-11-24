import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { ReactNode, RefObject } from 'react';

export type StoryboardEditorHeaderProps = {
  selectedShot: ShotRead | undefined;
  children: ReactNode;
  back: ReactNode;
  disabled: boolean;
  onTitleChange: (title: string) => void;
};

export type StoryboardShotActionsProps = {
  readOnly: boolean;
  selectedShot: ShotRead | undefined;
  canReorder: boolean;
  total: number | null;
  open: boolean;
  selectionDisabled: boolean;
  triggerRef: RefObject<HTMLButtonElement | null>;
  onOpenChange: (open: boolean) => void;
  onAction: (action: 'up' | 'down') => void;
  mediaLabel: string;
  hasMedia: boolean;
  mediaDisabled: boolean;
  onUpload: () => void;
  onWithdraw: () => void;
  onAssets: () => void;
};
