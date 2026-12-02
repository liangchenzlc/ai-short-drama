import type { DramaSettingsDraft, WorkspaceSettingsValues } from '@host/types/creation/writing/settings';
import { briefAspects, briefStyles } from './briefOptions';

export const dramaOrigins = { idea: '想法', novel: '小说', script: '剧本' } as const;
export const dramaFormats = { single: '单集', series: '多集' } as const;
export const dramaAspects = Object.fromEntries(briefAspects.map(({ id, label }) => [id, label])) as Record<DramaSettingsDraft['aspect_ratio'], string>;
export const dramaStyles = [...briefStyles, ''];
export const defaultDramaSettings: DramaSettingsDraft = {
  origin: null, format: 'single', planned_episode_count: 1, aspect_ratio: '9:16', visual_style: '',
};
export const validSeriesCount = (count: number | null): count is number => count !== null && Number.isInteger(count) && count >= 2 && count <= 100;
export const documentOrigin = (origin: WorkspaceSettingsValues['origin']) => origin === 'novel' || origin === 'script';

export type DramaForm = DramaSettingsDraft & { source_text: string };

export function dramaFormValues(settings: WorkspaceSettingsValues): DramaForm {
  return {
    origin: settings.origin === 'outline' ? null : settings.origin,
    source_text: settings.source_text,
    format: settings.format,
    planned_episode_count: settings.format === 'single' ? 1 : settings.planned_episode_count ?? 24,
    aspect_ratio: settings.aspect_ratio ?? defaultDramaSettings.aspect_ratio,
    visual_style: settings.visual_style,
  };
}
