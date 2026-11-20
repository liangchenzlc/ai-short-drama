import type { Asset } from "@/stores/use-asset-store";
import type { BackendGenerationResult } from "@/services/api/generation-task";
import type { GenerationTask } from "@/services/api/task-center";

export function canvasAssetGenerationSource(asset: Asset) {
    const { kind, id, data, metadata } = asset;
    if (kind !== "image" && kind !== "video" && kind !== "audio") return null;
    const { taskId, outputIndex } = metadata || {};
    if (typeof taskId !== "string" || typeof outputIndex !== "number" || !data.storageKey) return null;
    return { kind, assetId: id, taskId, outputIndex, storageKey: data.storageKey };
}

export function canvasAssetGenerationInfo(source: NonNullable<ReturnType<typeof canvasAssetGenerationSource>>, task: GenerationTask) {
    const { kind, taskId, outputIndex, assetId, storageKey } = source;
    if (task.id !== taskId || !task.resultJson || !task.outputs?.some((output) =>
        output.outputIndex === outputIndex && output.mediaType === kind && output.materializedAssetId === assetId
    )) return null;

    const result: BackendGenerationResult = JSON.parse(task.resultJson);
    const media = kind === "image" ? result.images : kind === "video" ? result.videos : [result.audio];
    if (!media?.some((output) => output?.outputIndex === outputIndex && output.storageKey === storageKey)) return null;

    const size = task.inputJson ? JSON.parse(task.inputJson).config?.size : undefined;
    return { prompt: task.prompt, model: task.model, ratio: kind !== "audio" && size && size !== "auto" ? String(size) : undefined };
}
