import { canvasMediaFileExtension, sanitizeDownloadFileName } from "@/lib/canvas/canvas-media-download";
import { ownedResourceIdFromMediaRef, resourceFileUrl } from "@/services/api/resources";
import { downloadOwnedOrBrowserMedia } from "@/services/desktop-media-save";
import { CanvasNodeType, type CanvasNodeData } from "@/types/canvas";

type BatchDownloadOptions = {
    delayMs?: number;
    download?: typeof downloadOwnedOrBrowserMedia;
};

export type CanvasBatchDownloadItem = { node: CanvasNodeData; fileName: string };

export function collectDownloadableMediaNodes(nodes: CanvasNodeData[], selectedIds: Iterable<string>) {
    const selected = new Set(selectedIds);
    const sorted = nodes.filter((node) => {
        if (!selected.has(node.id) || ![CanvasNodeType.Image, CanvasNodeType.Video, CanvasNodeType.Audio].includes(node.type as CanvasNodeType)) return false;
        return Boolean(ownedResourceIdFromMediaRef(node.metadata?.storageKey, node.metadata?.content) || node.metadata?.content?.trim());
    }).sort((left, right) => left.position.y - right.position.y);
    const rows: CanvasNodeData[][] = [];
    for (const node of sorted) {
        const row = rows[rows.length - 1];
        if (!row || node.position.y - row[0].position.y > 48) rows.push([node]);
        else row.push(node);
    }
    return rows.flatMap((row) => row.sort((left, right) => left.position.x - right.position.x || left.position.y - right.position.y || (left.id < right.id ? -1 : left.id > right.id ? 1 : 0)));
}

export function buildBatchDownloadFilename(node: CanvasNodeData, index: number, total: number) {
    const extension = canvasMediaFileExtension(node);
    const fallback = node.type === CanvasNodeType.Video ? "视频" : node.type === CanvasNodeType.Audio ? "音频" : "图片";
    const title = sanitizeDownloadFileName(node.title || "", fallback);
    const suffix = `.${extension}`;
    const stem = title.toLowerCase().endsWith(suffix) ? title.slice(0, -suffix.length) : title;
    return `${String(index + 1).padStart(Math.max(2, String(total).length), "0")}_${stem}.${extension}`;
}

export async function batchDownloadCanvasMediaNodes(items: CanvasBatchDownloadItem[], options: BatchDownloadOptions = {}) {
    const result = { initiated: 0, failed: 0, cancelled: 0, failedItems: [] as CanvasBatchDownloadItem[] };
    const download = options.download ?? downloadOwnedOrBrowserMedia;
    for (let index = 0; index < items.length; index++) {
        const { node, fileName } = items[index];
        const resourceId = ownedResourceIdFromMediaRef(node.metadata?.storageKey, node.metadata?.content);
        try {
            const status = await download({
                fileName,
                resourceId: resourceId || undefined,
                browserUrl: resourceId ? resourceFileUrl(resourceId) : node.metadata?.content,
            });
            if (status === "cancelled") result.cancelled++;
            else result.initiated++;
        } catch {
            result.failed++;
            result.failedItems.push(items[index]);
        }
        if (index < items.length - 1 && (options.delayMs ?? 120) > 0) {
            await new Promise((resolve) => setTimeout(resolve, options.delayMs ?? 120));
        }
    }
    return result;
}
