import { useCanvasVideoSlot } from "@/hooks/useCanvasVideoSlot";
import { isPlainMediaCard } from "@/lib/canvas/mediaNodeRender";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent, type ReactNode, type RefObject } from "react";
import { TriangleAlert, Link2 } from "lucide-react";

import { createEdgeHover } from "@/lib/canvas/edgeHover";
import { ConnectionPath, DraggingConnectionPath, canvasConnectionPath } from "@/components/canvas/canvas-connections";
import type { CanvasSpatialBounds } from "@/lib/canvas/canvas-spatial-index";
import { CanvasFrameNode } from "@/components/canvas/canvas-frame-node";
import { CanvasNode } from "@/components/canvas/canvas-node";
import type { CanvasVideoCropRect } from "@/components/canvas/canvas-video-crop-dialog";
import type { CanvasImageCropRect } from "@/components/canvas/canvas-node-crop-dialog";
import type { CanvasImageMaskEditPayload } from "@/components/canvas/canvas-node-mask-edit-dialog";
import type { AiConfig } from "@/stores/use-config-store";
import type { CanvasConnectionApproach } from "@/lib/canvas/canvas-connection-tilt";
import type { CanvasBatchConnectionPreview } from "@/lib/canvas/canvas-batch-connection";
import { sortCanvasNodesByStackOrder, type CanvasNodeStackOrder } from "@/lib/canvas/canvas-node-stack-order";
import type { CanvasResourceReference } from "@/lib/canvas/canvas-resource-references";
import { frameAncestors, isFrameNode } from "@/lib/canvas/canvas-frame";
import type { CanvasDisplayConnection, CanvasFolderStyle, CanvasFolderTheme, CanvasNodeData, ConnectionHandle, Position, SelectionBox } from "@/types/canvas";

type DragPreview = { x: number; y: number; nodeIds: Set<string> } | null;
type NodeBounds = { left: number; top: number; width: number; height: number; count: number } | null;

type CanvasProjectWorldLayersProps = {
    readOnly: boolean;
    groupRun: ReturnType<typeof import('./useGroupRun').useGroupRun>;
    emptyReferenceHint: string;
    candidates: Map<string, {left: string; right: string}>;
    rejection: {fromNodeId: string; toNodeId: string; reason: string} | null;
    missingReferenceIds: Set<string>;
    containerRef: RefObject<HTMLDivElement | null>;
    projectId: string;
    viewportScale: number;
    connectionLayerBounds: { left: number; top: number; width: number; height: number };
    displayConnections: CanvasDisplayConnection[];
    selectedConnectionId: string | null;
    relatedConnectionIds: Set<string>;
    scriptScrollTopById: Record<string, number>;
    connectingParams: ConnectionHandle | null;
    mouseWorld: Position;
    connectionTargetNodeId: string | null;
    connectionApproach: CanvasConnectionApproach;
    nodeById: Map<string, CanvasNodeData>;
    visibleNodes: CanvasNodeData[];
    nodeStackOrder: CanvasNodeStackOrder;
    frameChildrenById: Map<string, CanvasNodeData[]>;
    linkedFolderPreviewNodesById: Map<string, CanvasNodeData[]>;
    dragPreview: DragPreview;
    selectedNodeIds: Set<string>;
    frameDropTargetId: string | null;
    relatedNodeIds: Set<string>;
    activeNodeId: string | null;
    selectionBox: SelectionBox | null;
    batchChildCountById: Map<string, number>;
    collapsingBatchIds: Set<string>;
    openingBatchIds: Set<string>;
    batchMotionById: Map<string, { x: number; y: number; index: number }>;
    showImageInfo: boolean;
    reduceMediaEffects: boolean;
    edgeViewport: CanvasSpatialBounds;
    mentionReferencesByNodeId: Map<string, CanvasResourceReference[]>;
    mediaEffectsDisabledNodeId?: string | null;
    selectedNodeBounds: NodeBounds;
    batchSourceNodeIds: string[];
    batchConnectionPreview: CanvasBatchConnectionPreview | null;
    selectionBoundsElementRef: RefObject<HTMLDivElement | null>;
    renderCanvasNodeContent: (node: CanvasNodeData) => ReactNode;
    onConnectionSelect: (connectionId: string) => void;
    onConnectionContextMenu: (event: ReactMouseEvent<SVGPathElement>, connectionId: string) => void;
    onNodeMouseDown: (event: ReactMouseEvent, nodeId: string) => void;
    onNodeHoverStart: (nodeId: string) => void;
    onNodeHoverEnd: (nodeId: string) => void;
    onConnectStart: (event: ReactPointerEvent, nodeId: string, handleType: "source" | "target", handleId?: string, anchorRatio?: number) => void;
    onNodeResize: (nodeId: string, width: number, height: number, position?: Position) => void;
    onToggleFrame: (nodeId: string) => void;
    onFolderStyleChange: (nodeId: string, style: CanvasFolderStyle) => void;
    onFolderThemeChange: (nodeId: string, theme: CanvasFolderTheme) => void;
    onNodeTitleChange: (nodeId: string, title: string) => void;
    onNodeContextMenu: (event: ReactMouseEvent, nodeId: string) => void;
    onNodeContentChange: (nodeId: string, content: string) => void;
    onToggleBatch: (nodeId: string) => void;
    onSetBatchPrimary: (node: CanvasNodeData) => void;
    onRetry: (node: CanvasNodeData) => void;
    onReloadResource: (node: CanvasNodeData) => void;
    onOpenTaskDetails: (node: CanvasNodeData) => void;
    onCancelTask?: (node: CanvasNodeData) => void;
    onOpenVersions: (node: CanvasNodeData) => void;
    onViewImage: (node: CanvasNodeData) => void;
    onReplaceMedia: (node: CanvasNodeData) => void;
    onOpenTextEditor: (node: CanvasNodeData) => void;
    onOpenDrawing: (node: CanvasNodeData) => void;
    onStartBatchConnection: (event: ReactPointerEvent, sourceNodeIds: string[]) => void;
    imageCropNodeId?: string | null;
    onCancelImageCrop?: () => void;
    onConfirmImageCrop?: (node: CanvasNodeData, crop: CanvasImageCropRect) => void | Promise<void>;
    annotationNodeId?: string | null;
    onCancelAnnotation?: () => void;
    onConfirmAnnotation?: (node: CanvasNodeData, dataUrl: string) => void | Promise<void>;
    maskEditNodeId?: string | null;
    maskEditConfig?: AiConfig;
    onCancelMaskEdit?: () => void;
    onConfirmMaskEdit?: (node: CanvasNodeData, payload: CanvasImageMaskEditPayload) => void | Promise<void>;
    videoCropNodeId?: string | null;
    onCancelVideoCrop?: () => void;
    onConfirmVideoCrop?: (node: CanvasNodeData, crop: CanvasVideoCropRect, sourceDimensions: { width: number; height: number }) => void | Promise<void>;
};

const EMPTY_RESOURCE_REFERENCES: CanvasResourceReference[] = [];
const EMPTY_CANVAS_NODES: CanvasNodeData[] = [];

export const CanvasProjectWorldLayers = memo(function CanvasProjectWorldLayers(props: CanvasProjectWorldLayersProps) {
    const { viewportScale } = props;
    const liveNodes = useRef(props.nodeById);
    useLayoutEffect(() => { liveNodes.current = props.nodeById; }, [props.nodeById]);
    const getLiveNode = useCallback((id: string) => liveNodes.current.get(id), []);
    const [edgeHover] = useState(createEdgeHover);
    const [activeMediaNodeId, setActiveMediaNodeId] = useCanvasVideoSlot();
    useEffect(() => {
        if (activeMediaNodeId && !props.nodeById.has(activeMediaNodeId)) setActiveMediaNodeId(null);
    }, [activeMediaNodeId, props.nodeById, setActiveMediaNodeId]);
    const orderedVisibleNodes = useMemo(() => [
        ...props.visibleNodes.filter(isFrameNode).sort((a,b) => frameAncestors(a, props.nodeById).length - frameAncestors(b, props.nodeById).length),
        ...sortCanvasNodesByStackOrder(props.visibleNodes.filter((node) => !isFrameNode(node)), props.nodeStackOrder),
    ], [props.nodeStackOrder, props.visibleNodes, props.nodeById]);
    const batchPreviews = useMemo(() => new Map(props.visibleNodes.filter((node) => node.metadata?.isBatchRoot).map((node) => [
        node.id,
        (node.metadata?.batchChildIds || []).filter((id) => id !== node.metadata?.primaryImageId)
            .map((id) => props.nodeById.get(id))
            .filter((child): child is CanvasNodeData => Boolean(child && child.metadata?.batchRootId === node.id))
            .slice(0, 5),
    ])), [props.visibleNodes, props.nodeById]);
    const framePreviewNodes = (node: CanvasNodeData) => {
        const assetFolderId = node.metadata?.folder?.assetFolderId;
        if (assetFolderId) return props.linkedFolderPreviewNodesById.get(assetFolderId) || EMPTY_CANVAS_NODES;
        const localChildren = props.frameChildrenById.get(node.id) || EMPTY_CANVAS_NODES;
        if (localChildren.length) return localChildren;
        return EMPTY_CANVAS_NODES;
    };
    const rejected = props.rejection;
    const from = rejected && props.nodeById.get(rejected.fromNodeId), to = rejected && props.nodeById.get(rejected.toNodeId);
    const path = from && to && rejected ? canvasConnectionPath({id: "preview", ...rejected}, from, to) : null;
    return (
        <>
            <svg
                className="absolute overflow-visible"
                viewBox={`${props.connectionLayerBounds.left} ${props.connectionLayerBounds.top} ${props.connectionLayerBounds.width} ${props.connectionLayerBounds.height}`}
                style={{ left: props.connectionLayerBounds.left, top: props.connectionLayerBounds.top, width: props.connectionLayerBounds.width, height: props.connectionLayerBounds.height, pointerEvents: "none", zIndex: 0 }}
            >
                {props.displayConnections.map(({ connection, from, to }) => {
                    const edge = { connection, from, to,
                        fromScrollTop: props.scriptScrollTopById[from.id] || 0, toScrollTop: props.scriptScrollTopById[to.id] || 0,
                        active: props.selectedConnectionId === connection.id || props.relatedConnectionIds.has(connection.id),
                        simplified: viewportScale < 0.28, hover: edgeHover, animate: !props.reduceMediaEffects,
                        onSelect: props.onConnectionSelect, onContextMenu: props.onConnectionContextMenu,
                    };
                    return props.dragPreview && (props.dragPreview.nodeIds.has(from.id) || props.dragPreview.nodeIds.has(to.id))
                        ? <DraggingConnectionPath key={connection.id} {...edge} container={props.containerRef} viewport={props.edgeViewport} />
                        : <ConnectionPath key={connection.id} {...edge} />;
                })}
                {path && <path d={path.pathD} className="canvasRejectedPath" fill="none" vectorEffect="non-scaling-stroke" />}
            </svg>
            {path && rejected && <span className="canvasRejectedReason" role="alert" tabIndex={0} aria-label={rejected.reason} title={rejected.reason} style={{scale: 1 / viewportScale, left: (path.startX + path.endX) / 2, top: (path.startY + path.endY) / 2}}><TriangleAlert size={16} strokeWidth={1.5}/><span role="tooltip">{rejected.reason}</span></span>}

            {orderedVisibleNodes.map((node) =>
                isFrameNode(node) ? (
                    <CanvasFrameNode
                        key={node.id}
                        data={node}
                        readOnly={props.readOnly}
                        dragOffset={props.dragPreview?.nodeIds.has(node.id) ? props.dragPreview : undefined}
                        groupProgress={props.groupRun.progress?.id === node.id ? props.groupRun.progress.value : undefined}
                        onGroupRun={props.groupRun.toggle}
                        childNodes={framePreviewNodes(node)}
                        scale={viewportScale}
                        isSelected={props.selectedNodeIds.has(node.id)}
                        isDropTarget={props.frameDropTargetId === node.id}
                        onMouseDown={props.onNodeMouseDown}
                        onResize={props.onNodeResize}
                        onToggleCollapsed={props.onToggleFrame}
                        onFolderStyleChange={props.onFolderStyleChange}
                        onFolderThemeChange={props.onFolderThemeChange}
                        onTitleChange={props.onNodeTitleChange}
                        onContextMenu={props.onNodeContextMenu}
                    />
                ) : (
                    <CanvasNode
                        getLiveNode={getLiveNode}
                        key={node.id}
                        data={node}
                        readOnly={props.readOnly}
                        dragOffset={props.dragPreview?.nodeIds.has(node.id) ? props.dragPreview : undefined}
                        scale={viewportScale}
                        isSelected={props.selectedNodeIds.has(node.id)}
                        mediaActive={activeMediaNodeId === node.id}
                        onMediaPlayRequest={setActiveMediaNodeId}
                        imageCropActive={props.imageCropNodeId === node.id}
                        onCancelImageCrop={props.imageCropNodeId === node.id ? props.onCancelImageCrop : undefined}
                        onConfirmImageCrop={props.imageCropNodeId === node.id ? props.onConfirmImageCrop : undefined}
                        annotationActive={props.annotationNodeId === node.id}
                        onCancelAnnotation={props.annotationNodeId === node.id ? props.onCancelAnnotation : undefined}
                        onConfirmAnnotation={props.annotationNodeId === node.id ? props.onConfirmAnnotation : undefined}
                        maskEditActive={props.maskEditNodeId === node.id}
                        maskEditConfig={props.maskEditNodeId === node.id ? props.maskEditConfig : undefined}
                        onCancelMaskEdit={props.maskEditNodeId === node.id ? props.onCancelMaskEdit : undefined}
                        onConfirmMaskEdit={props.maskEditNodeId === node.id ? props.onConfirmMaskEdit : undefined}
                        videoCropActive={props.videoCropNodeId === node.id}
                        onCancelVideoCrop={props.videoCropNodeId === node.id ? props.onCancelVideoCrop : undefined}
                        onConfirmVideoCrop={props.videoCropNodeId === node.id ? props.onConfirmVideoCrop : undefined}
                        isRelated={props.relatedNodeIds.has(node.id)}
                        isFocusRelated={props.activeNodeId === node.id}
                        isConnectionTarget={(props.connectionTargetNodeId === node.id && !props.rejection) || props.batchConnectionPreview?.targetNodeId === node.id}
                        connectionApproach={props.connectionApproach?.nodeId === node.id ? props.connectionApproach.point : undefined}
                        candidate={props.candidates.get(node.id)}
                        rejectedSide={props.connectionTargetNodeId === node.id && Boolean(props.rejection)}
                        emptyReferenceHint={props.selectedNodeIds.has(node.id) ? props.emptyReferenceHint : ""}
                        missingReference={props.missingReferenceIds.has(node.id)}
                        forceInputVisible={Boolean(props.batchConnectionPreview)}
                        batchCount={props.batchChildCountById.get(node.id) || 0}
                        batchExpanded={Boolean(node.metadata?.imageBatchExpanded)}
                        batchPreviewNodes={batchPreviews.get(node.id)}
                        batchClosing={Boolean(node.metadata?.batchRootId && props.collapsingBatchIds.has(node.metadata.batchRootId))}
                        batchOpening={props.openingBatchIds.has(node.metadata?.batchRootId || node.id)}
                        batchRecovering={props.collapsingBatchIds.has(node.id)}
                        batchPrimary={Boolean(node.metadata?.batchRootId && props.nodeById.get(node.metadata.batchRootId)?.metadata?.primaryImageId === node.id)}
                        batchMotion={props.batchMotionById.get(node.id)}
                        showImageInfo={props.showImageInfo}
                        reduceMediaEffects={props.reduceMediaEffects || props.mediaEffectsDisabledNodeId === node.id}
                        mentionReferences={node.type === "text" ? props.mentionReferencesByNodeId.get(node.id) || EMPTY_RESOURCE_REFERENCES : EMPTY_RESOURCE_REFERENCES}
                        renderNodeContent={isPlainMediaCard(node) ? undefined : props.renderCanvasNodeContent}
                        drawingProjectId={props.projectId}
                        onMouseDown={props.onNodeMouseDown}
                        onHoverStart={props.onNodeHoverStart}
                        onHoverEnd={props.onNodeHoverEnd}
                        onConnectStart={props.onConnectStart}
                        onResize={props.onNodeResize}
                        onTitleChange={props.onNodeTitleChange}
                        onContentChange={props.onNodeContentChange}
                        onToggleBatch={props.onToggleBatch}
                        onSetBatchPrimary={props.onSetBatchPrimary}
                        onRetry={props.onRetry}
                        onReloadResource={props.onReloadResource}
                        onOpenTaskDetails={props.onOpenTaskDetails}
                        onCancelTask={props.onCancelTask}
                        onOpenVersions={props.onOpenVersions}
                        onViewImage={props.onViewImage}
                        onReplaceMedia={props.onReplaceMedia}
                        onOpenTextEditor={props.onOpenTextEditor}
                        onOpenDrawing={props.onOpenDrawing}
                        onContextMenu={props.onNodeContextMenu}
                    />
                ),
            )}

            {props.groupRun.warnings.size > 0 && props.visibleNodes.filter(node => props.groupRun.warnings.has(node.id)).map(node => <span key={node.id} className="groupNodeWarning" role="status" style={{left: node.position.x, top: node.position.y}}>{props.groupRun.warnings.get(node.id)}</span>)}
            {props.selectedNodeBounds && !props.selectionBox ? (
                <div
                    ref={props.selectionBoundsElementRef}
                    data-canvas-selection-bounds
                    className="pointer-events-none absolute z-[var(--z-panel-floating)] rounded-xl"
                    style={{
                        left: props.selectedNodeBounds.left - 12 / viewportScale,
                        top: props.selectedNodeBounds.top - 12 / viewportScale,
                        width: props.selectedNodeBounds.width + 24 / viewportScale,
                        height: props.selectedNodeBounds.height + 24 / viewportScale,
                    }}
                >
                    {props.batchSourceNodeIds.length > 0 ? (
                        <BatchConnectionHandle
                            scale={viewportScale}
                            count={props.batchSourceNodeIds.length}
                            active={Boolean(props.batchConnectionPreview)}
                            onPointerDown={(event) => props.onStartBatchConnection(event, props.batchSourceNodeIds)}
                        />
                    ) : null}
                </div>
            ) : null}
        </>
    );
});

function BatchConnectionHandle({ scale, count, active, onPointerDown }: { scale: number; count: number; active: boolean; onPointerDown: (event: ReactPointerEvent) => void }) {
    const inverseScale = 1 / Math.max(scale, 0.05);
    const buttonStyle: CSSProperties = {
        right: -18 * inverseScale,
        top: "50%",
        width: 30 * inverseScale,
        height: 30 * inverseScale,
        background: active ? "var(--workspace-accent)" : "var(--workspace-surface-strong)",
        borderColor: active ? "var(--workspace-accent)" : "var(--workspace-border)",
        color: active ? "var(--workspace-accent-foreground)" : "var(--foreground)",
    };
    return (
        <button
            type="button"
            data-canvas-no-zoom
            className="pointer-events-auto absolute grid -translate-y-1/2 translate-x-1/2 place-items-center rounded-full border shadow-md studioFeedbackMotion hover:scale-110"
            style={buttonStyle}
            title={`批量连接 ${count} 个节点`}
            aria-label={`批量连接 ${count} 个节点`}
            onPointerDown={onPointerDown}
        >
            <Link2 style={{ width: 14 * inverseScale, height: 14 * inverseScale }} strokeWidth={1.5} />
            <span className="sr-only">连接 {count} 个节点</span>
        </button>
    );
}
