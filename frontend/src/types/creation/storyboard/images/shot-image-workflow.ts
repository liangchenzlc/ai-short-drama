import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { ShotRead } from '@host/types/creation/storyboard/shots';

export interface ImageCapabilities {
  known: boolean;
  reference_images: boolean;
  parameters?: string[];
  image_input?: AiModelCapabilitiesDto['image_input'];
}

export interface PreparedShot {
  shot: ShotRead;
  release: () => void;
  isCurrent: () => boolean;
}

export interface ShotReferenceSummary {
  linkedCount: number;
  referenceMediaIds: string[];
  unreadyAssetIds: string[];
  missingAssetIds: string[];
}
