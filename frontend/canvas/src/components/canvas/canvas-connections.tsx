import { subscribeCanvasNodeDragPreview, type CanvasNodeDragPreview } from "@/lib/canvas/canvas-live-viewport";
import { intersects, wireBounds, wireCurvature, type CanvasSpatialBounds } from "@/lib/canvas/canvas-spatial-index";
import React, { useCallback, useSyncExternalStore } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import type { createEdgeHover } from "@/lib/canvas/edgeHover";
import { canvasThemes } from "@/lib/canvas-theme";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";
import { STORYBOARD_HEADER_HEIGHT, STORYBOARD_ROW_HEIGHT, storyboardTableHeight } from "@/lib/canvas/canvas-storyboard-layout";
import { batchReferenceHandleY } from "@/lib/canvas/canvas-batch-table";
import type { CanvasConnection, CanvasNodeData, ConnectionHandle, Position } from "@/types/canvas";

type Geometry = ReturnType<typeof canvasConnectionPath>;

export const ConnectionPath = React.memo(function ConnectionPath({
    connection,
    from,
    to,
    fromScrollTop = 0,
    toScrollTop = 0,
    active, groupRef, geometryRef,
    simplified = false, hover, animate = true, onSelect, onContextMenu,
}: {
    groupRef?: React.RefObject<SVGGElement | null>; geometryRef?: React.RefObject<Geometry>;
    connection: CanvasConnection; from: CanvasNodeData; to: CanvasNodeData;
    fromScrollTop?: number; toScrollTop?: number; active: boolean; simplified?: boolean; animate?: boolean;
    hover?: ReturnType<typeof createEdgeHover>;
    onSelect: (id: string) => void;
    onContextMenu?: (event: ReactMouseEvent<SVGPathElement>, id: string) => void;
}) {
    const theme = canvasThemes[useActiveTheme()];
    const id = connection.id;
    const subscribe = useCallback((notify: () => void) => !simplified && hover ? hover.subscribe(id, notify) : () => {}, [hover, id, simplified]);
    const hovered = useSyncExternalStore(subscribe, () => hover?.isHovered(id) ?? false, () => false);
    const { pathD, startX, startY, endX, endY } = geometryRef?.current ?? canvasConnectionPath(connection, from, to, fromScrollTop, toScrollTop);
    const emphasized = !simplified && (active || hovered);
    const dense = id.startsWith("libtv-dense-");
    return (
        <g ref={groupRef} data-canvas-connection-id={id} fill="none" strokeLinecap="round" pointerEvents="none">
            {emphasized && <path d={pathD} stroke={theme.node.text} strokeWidth="7" strokeOpacity="0.12" vectorEffect="non-scaling-stroke" />}
            <path d={pathD} stroke={emphasized ? theme.node.text : theme.node.muted} strokeWidth={dense ? 0.75 : emphasized ? 2.5 : 1.5} strokeOpacity={emphasized ? 0.95 : dense ? 0.2 : 0.62} vectorEffect="non-scaling-stroke" />
            {emphasized && <><circle cx={startX} cy={startY} r="3" fill={theme.node.text}/><circle cx={endX} cy={endY} r="3" fill={theme.node.text}/></>}
            {!simplified && animate && to.metadata?.status === "loading" && <path className="canvas-connection-flow" d={pathD} stroke={theme.node.text} strokeWidth="2" strokeDasharray="6 32" vectorEffect="non-scaling-stroke" />}
            {!simplified && hover && <path data-connection-id={id} data-connection-active={active} d={pathD} stroke="transparent" strokeWidth="16" vectorEffect="non-scaling-stroke" pointerEvents="stroke" cursor="pointer"
                onMouseEnter={() => hover.enter(id)} onMouseLeave={() => hover.leave(id)}
                onClick={event => { event.stopPropagation(); onSelect(id); }}
                onContextMenu={event => { event.preventDefault(); event.stopPropagation(); onContextMenu?.(event, id); }} />}
        </g>
    );
});

// Only adjacency-index candidates subscribe during a drag. Geometry stays off React's hot path;
// crossing the viewport boundary is the only move that mounts or unmounts SVG.
export function DraggingConnectionPath({ container, viewport, ...props }: React.ComponentProps<typeof ConnectionPath> & {
    container: React.RefObject<HTMLDivElement | null>; viewport: CanvasSpatialBounds;
}) {
    const { connection, from, to, fromScrollTop, toScrollTop } = props;
    const group = React.useRef<SVGGElement>(null);
    const initial = canvasConnectionPath(connection, from, to, fromScrollTop, toScrollTop);
    const geometry = React.useRef(initial);
    const inView = (p: Geometry) => intersects(viewport, wireBounds(p.startX, p.startY, p.endX, p.endY));
    const [visible, setVisible] = React.useState(() => inView(initial));
    const wasVisible = React.useRef(visible);
    React.useLayoutEffect(() => {
        if (!container.current) return;
        const move = (preview: CanvasNodeDragPreview | null) => {
            const shifted = (node: CanvasNodeData) => preview?.nodeIds.has(node.id) ? { ...node, position: { x: node.position.x + preview.x, y: node.position.y + preview.y } } : node;
            const p = canvasConnectionPath(connection, shifted(from), shifted(to), fromScrollTop, toScrollTop);
            geometry.current = p;
            const next = intersects(viewport, wireBounds(p.startX, p.startY, p.endX, p.endY));
            if (next !== wasVisible.current) { wasVisible.current = next; setVisible(next); }
            if (!next || !group.current) return;
            group.current.querySelectorAll("path").forEach(path => path.setAttribute("d", p.pathD));
            const dots = group.current.querySelectorAll("circle");
            dots[0]?.setAttribute("cx", String(p.startX)); dots[0]?.setAttribute("cy", String(p.startY));
            dots[1]?.setAttribute("cx", String(p.endX)); dots[1]?.setAttribute("cy", String(p.endY));
        };
        return subscribeCanvasNodeDragPreview(container.current, move);
    }, [connection, container, from, fromScrollTop, to, toScrollTop, viewport]);
    return visible ? <ConnectionPath {...props} groupRef={group} geometryRef={geometry} /> : null;
}

export function canvasConnectionPath(connection: CanvasConnection, from: CanvasNodeData, to: CanvasNodeData, fromScrollTop = 0, toScrollTop = 0) {
    if (connection.pathD) return { pathD: connection.pathD, startX: from.position.x + from.width, startY: from.position.y + from.height / 2, endX: to.position.x, endY: to.position.y + to.height / 2 };
    const startX = from.position.x + from.width;
    const startY = connectionHandleY(from, connection.fromHandleId, fromScrollTop);
    const endX = to.position.x;
    const endY = connectionHandleY(to, connection.toHandleId, toScrollTop);
    const curvature = wireCurvature(startX, endX);
    return { pathD: `M ${startX} ${startY} C ${startX + curvature} ${startY}, ${endX - curvature} ${endY}, ${endX} ${endY}`, startX, startY, endX, endY };
}

export function activeConnectionPath(node: CanvasNodeData | undefined, handle: ConnectionHandle, mouseWorld: Position, target?: CanvasNodeData, nodeScrollTop = 0) {
    if (!node) return "";
    const startX = handle.handleType === "source" ? node.position.x + node.width : mouseWorld.x;
    const startY = handle.handleType === "source" ? connectionHandleY(node, handle.handleId, nodeScrollTop) : mouseWorld.y;
    const endX = handle.handleType === "source" ? mouseWorld.x : node.position.x;
    const endY = handle.handleType === "source" ? mouseWorld.y : connectionHandleY(node, handle.handleId, nodeScrollTop);
    const snappedStartX = handle.handleType === "target" && target ? target.position.x + target.width : startX;
    const snappedStartY = handle.handleType === "target" && target ? connectionHandleY(target) : startY;
    const snappedEndX = handle.handleType === "source" && target ? target.position.x : endX;
    const snappedEndY = handle.handleType === "source" && target ? connectionHandleY(target) : endY;
    const distance = Math.abs(snappedEndX - snappedStartX);
    return `M ${snappedStartX} ${snappedStartY} C ${snappedStartX + distance * 0.5} ${snappedStartY}, ${snappedEndX - distance * 0.5} ${snappedEndY}, ${snappedEndX} ${snappedEndY}`;
}

/**
 * 连线在节点上的接入 Y。
 *
 * 单端口的一侧（左右各一个出入口，除分镜脚本外都是）**永远取边的正中**：
 * 之前按鼠标落点比例取 Y，多条线接同一个端口就会沿着边散开，视觉上像节点有很多端口。
 * 真正的多端口只存在于分镜脚本的 `row:` 句柄；普通节点始终连接到边缘
 * 垂直中心，避免同一个节点因鼠标落点产生漂移的“伪端口”。
 */
export function connectionHandleY(node: CanvasNodeData, handleId?: string, scrollTop = 0) {
    const batchY = batchReferenceHandleY(node, handleId);
    if (batchY !== undefined) return batchY;
    if (handleId === "storyboard:context") return node.position.y + node.height - (node.metadata?.storyboardComposerHeight || 104) / 2;
    if (!handleId?.startsWith("row:")) return node.position.y + node.height / 2;
    const rowId = handleId.slice(4);
    const index = (node.metadata?.storyboard?.rows || []).findIndex((row) => row.id === rowId);
    if (index < 0) return node.position.y + node.height / 2;
    const tableHeight = storyboardTableHeight(node.height, node.metadata?.storyboardComposerHeight);
    const localY = Math.min(Math.max(index * STORYBOARD_ROW_HEIGHT + STORYBOARD_ROW_HEIGHT / 2 - scrollTop, 4), tableHeight - 4);
    return node.position.y + STORYBOARD_HEADER_HEIGHT + localY;
}
