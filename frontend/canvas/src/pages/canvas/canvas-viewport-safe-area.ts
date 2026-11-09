import type { CanvasConnection, CanvasNodeData, ViewportTransform } from "@/types/canvas";

export type ConnectedNodeVisibleViewportInput = {
    node: CanvasNodeData;
    sourceNodeId?: string;
    nodes: CanvasNodeData[];
    connections: CanvasConnection[];
    viewport: ViewportTransform;
    canvasWidth: number;
    canvasHeight: number;
};

/**
 * Pan (and only pan/scale) the viewport so a newly connected node stays inside
 * the visible canvas safe area. Node world positions stay unchanged.
 */
export function connectedNodeVisibleViewport(input: ConnectedNodeVisibleViewportInput): ViewportTransform | null {
    if (input.canvasWidth <= 0 || input.canvasHeight <= 0) return null;
    const current = input.viewport;
    const safeLeft = 24;
    const safeRight = Math.max(safeLeft + 1, input.canvasWidth - 24);
    const safeTop = 64;
    const safeBottom = Math.max(safeTop + 1, input.canvasHeight - 72);
    const nodeLeft = current.x + input.node.position.x * current.k;
    const nodeTop = current.y + input.node.position.y * current.k;
    const nodeRight = nodeLeft + input.node.width * current.k;
    const nodeBottom = nodeTop + input.node.height * current.k;
    let dx = 0;
    let dy = 0;
    if (nodeLeft < safeLeft) dx = safeLeft - nodeLeft;
    else if (nodeRight > safeRight) dx = safeRight - nodeRight;
    if (nodeTop < safeTop) dy = safeTop - nodeTop;
    else if (nodeBottom > safeBottom) dy = safeBottom - nodeBottom;
    if (dx === 0 && dy === 0) return null;

    const source = input.nodes.find((candidate) => candidate.id === input.sourceNodeId && candidate.id !== input.node.id)
        || input.nodes
            .filter((candidate) => candidate.id !== input.node.id && candidate.position.x + candidate.width <= input.node.position.x + 180)
            .sort((a, b) => Math.abs((a.position.y + a.height / 2) - (input.node.position.y + input.node.height / 2)) - Math.abs((b.position.y + b.height / 2) - (input.node.position.y + input.node.height / 2)))[0];
    const visibleNodes = source ? [input.node, source] : [input.node];
    const leftWorld = Math.min(...visibleNodes.map((item) => item.position.x));
    const rightWorld = Math.max(...visibleNodes.map((item) => item.position.x + item.width));
    const topWorld = Math.min(...visibleNodes.map((item) => item.position.y));
    const bottomWorld = Math.max(...visibleNodes.map((item) => item.position.y + item.height));
    const worldWidth = Math.max(1, rightWorld - leftWorld);
    const worldHeight = Math.max(1, bottomWorld - topWorld);
    const fitScale = Math.max(0.1, Math.min((safeRight - safeLeft) / worldWidth, (safeBottom - safeTop) / worldHeight));
    const nextScale = Math.min(current.k, fitScale);
    const centerX = (safeLeft + safeRight) / 2;
    const centerY = (safeTop + safeBottom) / 2;
    const next = Math.abs(nextScale - current.k) < 1e-6
        ? { x: current.x + dx, y: current.y + dy, k: current.k }
        : { x: centerX - ((leftWorld + rightWorld) / 2) * nextScale, y: centerY - ((topWorld + bottomWorld) / 2) * nextScale, k: nextScale };
    const nextNodeLeft = next.x + input.node.position.x * next.k;
    const nextNodeTop = next.y + input.node.position.y * next.k;
    const nextNodeRight = nextNodeLeft + input.node.width * next.k;
    const nextNodeBottom = nextNodeTop + input.node.height * next.k;
    if (nextNodeLeft < safeLeft) next.x += safeLeft - nextNodeLeft;
    else if (nextNodeRight > safeRight) next.x += safeRight - nextNodeRight;
    if (nextNodeTop < safeTop) next.y += safeTop - nextNodeTop;
    else if (nextNodeBottom > safeBottom) next.y += safeBottom - nextNodeBottom;
    if (Math.abs(next.x - current.x) < 1 && Math.abs(next.y - current.y) < 1 && Math.abs(next.k - current.k) < 0.01) return null;
    return next;
}
