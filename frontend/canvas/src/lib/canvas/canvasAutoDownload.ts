import { mediaFileExtension, sanitizeDownloadFileName } from "@/lib/canvas/canvas-media-download";
import { userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import type { GenerationTask } from "@/services/api/task-center";

type DownloadOutput = { outputIndex: number; storageKey: string; fileName: string };
export type ConfirmedCanvasOutput = { outputIndex: number; storageKey: string; mimeType?: string };
export type CanvasAutoDownloadClaim = { start: () => void; release: () => Promise<void> };
export type CanvasAutoDownloadFailure = { taskId: string; outputIndex?: number; storageKey?: string; fileName?: string; message?: string };
type AutoDownloadOptions = {
    title: string;
    scope: CapturedUserScope;
    eligible: boolean;
    confirmedOutputs?: ConfirmedCanvasOutput[];
    enabled: () => boolean;
    isCurrent: () => boolean;
    claim: (scope: string, taskId: string, outputIndex: number) => Promise<CanvasAutoDownloadClaim | undefined>;
    prepare: (storageKey: string) => Promise<void>;
    download: (output: DownloadOutput) => Promise<unknown>;
    onError: (error: unknown, failure: CanvasAutoDownloadFailure) => void;
};

export function createCanvasAutoDownloadTracker() {
    const pending = new Map<string, CapturedUserScope>();
    return {
        track: (taskId: string, scope: CapturedUserScope) => pending.set(taskId, scope),
        includes: (taskId: string, scope: CapturedUserScope) => {
            const started = pending.get(taskId);
            return Boolean(started && userScopeMatches(started, scope));
        },
        forget: (taskId: string, scope: CapturedUserScope) => {
            const started = pending.get(taskId);
            if (started && userScopeMatches(started, scope)) pending.delete(taskId);
        },
    };
}

export async function autoDownloadCanvasTask(task: GenerationTask, options: AutoDownloadOptions) {
    if (!options.eligible || !options.enabled() || !options.isCurrent() || (task.status !== "succeeded" && !task.outputs?.some((output) => output.materializedAssetId))) return;
    let outputs: DownloadOutput[];
    try {
        outputs = canvasDownloadOutputs(task, options.title, options.confirmedOutputs);
        for (const output of options.confirmedOutputs ? [] : task.outputs || []) {
            if (!outputs.some((item) => item.outputIndex === output.outputIndex)) {
                options.onError(new Error("生成的原始素材尚不可用"), { taskId: task.id, outputIndex: output.outputIndex });
            }
        }
    } catch (error) {
        options.onError(error, { taskId: task.id });
        return;
    }
    for (const output of outputs) {
        if (!options.enabled() || !options.isCurrent()) return;
        try {
            await options.prepare(output.storageKey);
            if (!options.enabled() || !options.isCurrent()) return;
            const claim = await options.claim(options.scope.userScope, task.id, output.outputIndex);
            if (!options.enabled() || !options.isCurrent()) {
                await claim?.release();
                return;
            }
            if (claim) {
                claim.start();
                await options.download(output);
            }
        } catch (error) {
            if (options.isCurrent()) options.onError(error, { taskId: task.id, ...output });
        }
    }
}

function canvasDownloadOutputs(task: GenerationTask, title: string, confirmedOutputs?: ConfirmedCanvasOutput[]): DownloadOutput[] {
    const result = confirmedOutputs ? {} : JSON.parse(task.resultJson || "{}") as {
        images?: Array<{ outputIndex: number; storageKey?: string; mimeType?: string }>;
        videos?: Array<{ outputIndex: number; storageKey?: string; mimeType?: string }>;
        audio?: { outputIndex: number; storageKey?: string; mimeType?: string };
    };
    const media = confirmedOutputs || [...(result.images || []), ...(result.videos || []), ...(result.audio ? [result.audio] : [])];
    return (task.outputs || []).flatMap((output) => {
        const item = media.find((candidate) => candidate.outputIndex === output.outputIndex);
        const storageKey = item?.storageKey;
        if (!output.materializedAssetId || !storageKey?.startsWith("resource:") || !storageKey.slice(9)) return [];
        const extension = mediaFileExtension(item?.mimeType) || (output.mediaType === "video" ? "mp4" : output.mediaType === "audio" ? "mp3" : "png");
        const fileName = sanitizeDownloadFileName(`${title || "生成素材"}_${task.id}_${output.outputIndex + 1}.${extension}`);
        return [{ outputIndex: output.outputIndex, storageKey, fileName }];
    });
}

function openCanvasAutoDownloadDatabase() {
    return new Promise<IDBDatabase>((resolve, reject) => {
        const request = indexedDB.open("canvas-auto-download", 1);
        request.onupgradeneeded = () => request.result.createObjectStore("downloads");
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
    });
}

/** IndexedDB 的 add 在同源标签之间按唯一键原子提交。 */
export async function claimCanvasAutoDownload(scope: string, taskId: string, outputIndex: number): Promise<CanvasAutoDownloadClaim | undefined> {
    const database = await openCanvasAutoDownloadDatabase();
    const key = [scope, taskId, outputIndex];
    const attemptId = crypto.randomUUID();
    let claimed: boolean;
    try {
        claimed = await new Promise<boolean>((resolve, reject) => {
            const transaction = database.transaction("downloads", "readwrite");
            const request = transaction.objectStore("downloads").add(attemptId, key);
            let claimed = true;
            request.onerror = (event) => {
                if (request.error?.name === "ConstraintError") {
                    event.preventDefault();
                    event.stopPropagation();
                    claimed = false;
                }
            };
            transaction.oncomplete = () => resolve(claimed);
            transaction.onabort = () => reject(transaction.error);
            transaction.onerror = () => reject(transaction.error);
        });
    } finally {
        database.close();
    }
    if (!claimed) return undefined;
    let started = false;
    let released = false;
    return {
        start: () => { started = true; },
        release: async () => {
            if (started || released) return;
            const database = await openCanvasAutoDownloadDatabase();
            try {
                await new Promise<void>((resolve, reject) => {
                    const transaction = database.transaction("downloads", "readwrite");
                    const store = transaction.objectStore("downloads");
                    const request = store.get(key);
                    request.onsuccess = () => { if (!started && request.result === attemptId) store.delete(key); };
                    transaction.oncomplete = () => resolve();
                    transaction.onabort = () => reject(transaction.error);
                    transaction.onerror = () => reject(transaction.error);
                });
                released = true;
            } finally { database.close(); }
        },
    };
}
