import type { AiModelCapabilitiesDto } from '@host/types/ai-config/api';
import type { AssetImageOptions } from '@host/types/creation/assets/images/asset-image-generation';
import type { LibraryAssetRead } from '@host/types/creation/assets/management';
import type { GenerationSummary, ImageGenerationRequest } from '@host/types/generations/api';
export function imageResolutionForModel(resolution: string | null | undefined, caps?: AiModelCapabilitiesDto | null) {
  return resolution && (!caps?.image_input || caps.image_input.resolutions.includes(resolution)) ? resolution : null;
}

export function buildAssetImageRequest(
  asset: Pick<LibraryAssetRead, 'id' | 'row_version'>,
  options: AssetImageOptions,
): ImageGenerationRequest {
  return {
    source: {
      scene: 'asset_image',
      asset_id: asset.id,
      row_version: asset.row_version,
      project_id: options.scope.projectId,
      workspace_id: options.scope.workspaceId,
      draft_id: options.draft.id,
      draft_version: options.draft.draft_version,
    },
    input: {
      prompt: '',
      reference_media_ids: [],
    },
    parameters: {
      count: options.draft.image_settings?.count ?? 1,
    },
  };
}

export function mergeAssetImageTasks(current: GenerationSummary[], incoming: GenerationSummary[]): GenerationSummary[] {
  const merged = new Map(current.map((task) => [task.generation_id, task]));
  for (const task of incoming) merged.set(task.generation_id, task);
  return [...merged.values()].sort((left, right) => {
    const byTime = Date.parse(right.created_at) - Date.parse(left.created_at);
    if (Number.isFinite(byTime) && byTime !== 0) return byTime;
    try {
      const leftId = BigInt(left.generation_id);
      const rightId = BigInt(right.generation_id);
      return rightId > leftId ? 1 : rightId < leftId ? -1 : 0;
    } catch {
      return right.generation_id.localeCompare(left.generation_id);
    }
  });
}

const ACTIVE_STATUSES = new Set(['queued', 'running']);

export function shouldRefreshAssetCandidates(
  previous: Pick<GenerationSummary, 'generation_id' | 'status'>[],
  incoming: Pick<GenerationSummary, 'generation_id' | 'status'>[],
): boolean {
  const before = new Map(previous.map((task) => [task.generation_id, task.status]));
  return incoming.some(
    (task) =>
      !before.has(task.generation_id) ||
      ACTIVE_STATUSES.has(task.status) ||
      (ACTIVE_STATUSES.has(before.get(task.generation_id) ?? '') && !ACTIVE_STATUSES.has(task.status)),
  );
}
export function missingActiveTaskIds(
  previous: Pick<GenerationSummary, 'generation_id' | 'status'>[],
  incoming: Pick<GenerationSummary, 'generation_id'>[],
): string[] {
  const seen = new Set(incoming.map((task) => task.generation_id));
  return previous
    .filter((task) => ACTIVE_STATUSES.has(task.status) && !seen.has(task.generation_id))
    .map((task) => task.generation_id);
}
export function assetImageGenerationBlockReason(
  configId?: string,
): string | null {
  if (!configId) return '请选择可用的生图模型。';
  return null;
}

export function assetPrivateInputBlockReason(
  prompt: string,
  sharedReferences: readonly string[],
  privateReferences: readonly string[],
  acceptsReferences: boolean,
  maxReferences = 16,
): string | null {
  if (prompt.length > 4000) return '画面要求最多 4000 字符。';
  const count = new Set([...sharedReferences, ...privateReferences]).size;
  if (count > maxReferences) return `当前模型最多支持 ${maxReferences} 张参考图。`;
  if (count && !acceptsReferences) return '当前模型不支持参考图片，请选择兼容模型或移除个人参考图片。';
  return null;
}

export function hasAssetImageContent(asset: Pick<LibraryAssetRead, 'name' | 'subject'>): boolean {
  const defaultNames = ['未命名资产', '未命名素材', '未命名形态', '未命名分镜', '未命名镜头'];
  return !!(asset.name.trim() && !defaultNames.includes(asset.name.trim()) ||
    asset.subject && (asset.subject.name.trim() && !defaultNames.includes(asset.subject.name.trim()) ||
      asset.subject.summary?.trim() || asset.subject.description?.trim() ||
      Object.values(asset.subject.profile).some((value) => value?.trim())));
}
