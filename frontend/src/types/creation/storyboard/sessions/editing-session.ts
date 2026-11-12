import type { ShotRead } from '@host/types/creation/storyboard/shots';
export type ShotDraftValue = Pick<ShotRead, 'title' | 'shot_size' | 'script' | 'details' | 'duration_ms'>;
export type Resource = { shot: ShotRead };
