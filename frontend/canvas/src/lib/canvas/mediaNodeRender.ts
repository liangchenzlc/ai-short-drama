import type { CanvasNodeData } from "@/types/canvas";

export function isPlainMediaCard(node: CanvasNodeData) {
    return (node.type === "image" || node.type === "video" || node.type === "audio") && !node.metadata?.workflowKind && !node.metadata?.directorSceneId;
}

// Only the detached prompt editor consumes these fields on a plain media card.
export function onlyMediaDraftChanged(previous: CanvasNodeData, next: CanvasNodeData) {
    const a = previous.metadata, b = next.metadata;
    if (!isPlainMediaCard(next) || !a || !b || (a.composerContent === b.composerContent && a.prompt === b.prompt)) return false;
    if (b.status === "error" || b.status === "loading" || b.fileUpload || b.isBatchRoot || b.batchRootId) return false;
    for (const key of Object.keys(previous) as (keyof CanvasNodeData)[]) {
        if (key !== "metadata" && key !== "updatedAt" && previous[key] !== next[key]) return false;
    }
    for (const key of Object.keys(next) as (keyof CanvasNodeData)[]) {
        if (!(key in previous) && key !== "updatedAt") return false;
    }
    for (const key of Object.keys(a) as (keyof typeof a)[]) {
        if (key !== "prompt" && key !== "composerContent" && a[key] !== b[key]) return false;
    }
    return (Object.keys(b) as (keyof typeof b)[]).every(key => key === "prompt" || key === "composerContent" || b[key] === a[key]);
}
