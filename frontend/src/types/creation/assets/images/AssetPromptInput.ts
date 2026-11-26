import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';

import type { AssetKind } from '@host/types/creation/assets/management';

export type AssetPromptPreset = { id: string; kind: AssetKind; label: string; token: string };

export type Props = {
  id?: string;
  ariaLabel?: string;
  value: string;
  references: AssetPromptReference[];
  disabled?: boolean;
  maxLength?: number;
  presetKind?: AssetKind;
  presetTarget?: HTMLElement | null;
  onChange: (value: string) => void;
};

export type Mention = { start: number; end: number; query: string };

export type Selection = { start: number; end: number };

export type Position = {
  left: number;
  top: number;
  width: number;
  maxHeight: number;
  above: boolean;
};
