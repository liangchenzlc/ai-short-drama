import { useEffect, useMemo, useState } from "react";

import { CanvasNodeContextMenu } from "@/components/canvas/canvas-context-menu";
import { batchDownloadCanvasMediaNodes, buildBatchDownloadFilename, collectDownloadableMediaNodes, type CanvasBatchDownloadItem } from "@/lib/canvas/canvasBatchDownload";
import { canvasThemes } from "@/lib/canvas-theme";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";
import { CanvasNodeType, type CanvasNodeData, type CanvasNodeTypeId, type CanvasWorkspaceMode, type ContextMenuState, type Position } from "@/types/canvas";
import { CanvasUploadStatusToast, type CanvasUploadStatus } from "./canvas-project-feedback";

type CanvasAssetCategory = NonNullable<NonNullable<CanvasNodeData["metadata"]>["assetCategory"]>;

type CanvasProjectContextMenuProps = {
    menu: ContextMenuState | null;
    node: CanvasNodeData | null;
    nodes: CanvasNodeData[];
    selectedNodeIds: Iterable<string>;
    workspaceMode: CanvasWorkspaceMode;
    canUndo: boolean;
    canRedo: boolean;
    canPaste: boolean;
    selectedCount: number;
    screenToCanvas: (clientX: number, clientY: number) => Position;
    onClose: () => void;
    onAddNode: (type: CanvasNodeTypeId, position: Position) => void;
    onAddFolder: (position: Position) => void;
    onChooseStyle: () => void;
    onBatchUpscale?: (ids: string[]) => void;
    onOpenDirector: (position?: Position) => void;
    onUpload: (nodeId: string | undefined, position: Position) => void;
    onOpenAssets: (position: Position) => void;
    onOpenProjectCharacters: (position: Position) => void;
    onOpenGenerationHistory: (position: Position) => void;
    onUndo: () => void;
    onRedo: () => void;
    onPaste: (position: Position) => void;
    onCopyNode: (nodeId: string) => void;
    onCreateGenerationCopy: (nodeId: string) => void;
    onDuplicate: (nodeId: string) => void;
    onDeleteNode: (nodeId: string) => void;
    onDeleteConnection: (connectionId: string) => void;
    onSaveAsset: (node: CanvasNodeData) => void;
    onViewMedia: (node: CanvasNodeData) => void;
    onEditText: (node: CanvasNodeData) => void;
    onOpenDrawing: (node: CanvasNodeData) => void;
    onGenerateImage: (node: CanvasNodeData) => void;
    onCopyContent: (node: CanvasNodeData | null) => void;
    onCopyMediaUrl: (node: CanvasNodeData | null) => void;
    onUploadToArkPrivateAsset: (node: CanvasNodeData) => void;
    onSetAssetCategory: (nodeId: string, category: CanvasAssetCategory) => void;
    onToggleGroupLock?: (id: string) => void;
    onGroup?: (dissolve?: boolean, id?: string) => void;
    onToggleFrame: (node: CanvasNodeData) => void;
    onSpreadSelection: () => void;
    onCopySelection: () => void;
    onDeleteSelection: () => void;
};

export function CanvasProjectContextMenu({ menu, node, screenToCanvas, ...props }: CanvasProjectContextMenuProps) {
    const theme = canvasThemes[useActiveTheme()];
    const [downloadStatus, setDownloadStatus] = useState<{ status: CanvasUploadStatus; failedItems: CanvasBatchDownloadItem[]; busy: boolean } | null>(null);
    const downloadableNodes = useMemo(
        () => menu && props.selectedCount > 1 ? collectDownloadableMediaNodes(props.nodes, props.selectedNodeIds) : [],
        [menu, props.nodes, props.selectedCount, props.selectedNodeIds],
    );
    useEffect(() => {
        if (!downloadStatus?.status.done || downloadStatus.failedItems.length) return;
        const timer = window.setTimeout(() => setDownloadStatus(null), downloadStatus.status.error ? 5000 : 3000);
        return () => window.clearTimeout(timer);
    }, [downloadStatus]);
    const runBatchDownload = async (items: CanvasBatchDownloadItem[]) => {
        setDownloadStatus({
            status: { id: Date.now(), title: "批量下载", detail: "正在发起下载", step: 0, total: items.length },
            failedItems: [], busy: true,
        });
        const { initiated, failed, cancelled, failedItems } = await batchDownloadCanvasMediaNodes(items);
        setDownloadStatus({
            status: {
                id: Date.now(), title: failed ? "部分素材下载失败" : cancelled ? "部分素材未发起下载" : "批量下载",
                detail: `已发起 ${initiated} 个素材下载${failed ? `，失败 ${failed} 个` : ""}${cancelled ? `，取消 ${cancelled} 个` : ""}`,
                step: items.length, total: items.length, done: true, error: Boolean(failed || cancelled),
            },
            failedItems, busy: false,
        });
    };
    const downloadFeedback = downloadStatus ? (
        <CanvasUploadStatusToast status={downloadStatus.status} theme={theme} wrapDetail>
            {downloadStatus.failedItems.length ? (
                <div className="mt-3">
                    <ul aria-label="下载失败的素材" className="thin-scrollbar max-h-40 space-y-1 overflow-y-auto text-xs" style={{ color: theme.node.muted }}>
                        {downloadStatus.failedItems.map((item) => <li key={item.node.id} className="break-all">{item.fileName}</li>)}
                    </ul>
                    <div className="mt-3 flex gap-2">
                        <button type="button" className="rounded-lg px-3 py-1.5 text-xs font-medium" style={{ background: theme.toolbar.itemHover, color: theme.node.text }} onClick={() => void runBatchDownload(downloadStatus.failedItems)}>重试失败项</button>
                        <button type="button" className="rounded-lg px-3 py-1.5 text-xs" style={{ color: theme.node.muted }} onClick={() => setDownloadStatus(null)}>关闭</button>
                    </div>
                </div>
            ) : null}
        </CanvasUploadStatusToast>
    ) : null;
    if (!menu) return downloadFeedback;
    const upscaleNodes = props.onBatchUpscale ? downloadableNodes.filter((node) =>
        (node.type === CanvasNodeType.Image || node.type === CanvasNodeType.Video) && node.metadata?.storageKey?.startsWith("resource:")) : [];
    const menuPosition = () => menu.type === "canvas" ? menu.position : screenToCanvas(menu.x, menu.y);
    const downloadSelection = () => {
        void runBatchDownload(downloadableNodes.map((item, index) => ({ node: item, fileName: buildBatchDownloadFilename(item, index, downloadableNodes.length) })));
    };
    return (
        <>
        <CanvasNodeContextMenu
            menu={menu}
            node={node}
            workspaceMode={props.workspaceMode}
            canUndo={props.canUndo}
            canRedo={props.canRedo}
            canPaste={props.canPaste}
            onToggleGroupLock={props.onToggleGroupLock}
            onGroup={props.onGroup}
            selectedCount={props.selectedCount}
            downloadableSelectionCount={downloadableNodes.length}
            upscaleSelectionCount={upscaleNodes.length}
            onBatchUpscale={props.onBatchUpscale && (() => props.onBatchUpscale?.(upscaleNodes.map((node) => node.id)))}
            onClose={props.onClose}
            onAddNode={(type) => {
                if (menu.type === "canvas") props.onAddNode(type, menu.position);
            }}
            onAddFolder={() => {
                if (menu.type === "canvas") props.onAddFolder(menu.position);
            }}
            onChooseStyle={props.onChooseStyle}
            onOpenDirector={props.onOpenDirector}
            onUpload={() => props.onUpload(menu.type === "node" ? menu.nodeId : undefined, menuPosition())}
            onOpenAssets={() => props.onOpenAssets(menuPosition())}
            onOpenProjectCharacters={() => props.onOpenProjectCharacters(menuPosition())}
            onOpenGenerationHistory={() => props.onOpenGenerationHistory(menuPosition())}
            onUndo={props.onUndo}
            onRedo={props.onRedo}
            onPaste={() => props.onPaste(menuPosition())}
            onCopyNode={() => {
                if (menu.type === "node") props.onCopyNode(menu.nodeId);
            }}
            onCreateGenerationCopy={() => {
                if (menu.type === "node") props.onCreateGenerationCopy(menu.nodeId);
            }}
            onDuplicate={() => {
                if (menu.type === "node") props.onDuplicate(menu.nodeId);
            }}
            onDelete={() => {
                if (menu.type === "node") props.onDeleteNode(menu.nodeId);
                else if (menu.type === "connection") props.onDeleteConnection(menu.connectionId);
            }}
            onSaveAsset={() => {
                if (node) props.onSaveAsset(node);
            }}
            onViewMedia={() => {
                if (node) props.onViewMedia(node);
            }}
            onEditText={() => {
                if (node) props.onEditText(node);
            }}
            onOpenDrawing={() => {
                if (node) props.onOpenDrawing(node);
            }}
            onGenerateImage={() => {
                if (node) props.onGenerateImage(node);
            }}
            onCopyContent={() => props.onCopyContent(node)}
            onCopyMediaUrl={() => props.onCopyMediaUrl(node)}
            onUploadToArkPrivateAsset={() => {
                if (node?.type === CanvasNodeType.Image) props.onUploadToArkPrivateAsset(node);
            }}
            onSetAssetCategory={(category) => {
                if (menu.type === "node") props.onSetAssetCategory(menu.nodeId, category);
            }}
            onToggleFrame={() => {
                if (node?.type === CanvasNodeType.Frame) props.onToggleFrame(node);
            }}
            onSpreadSelection={props.onSpreadSelection}
            onCopySelection={props.onCopySelection}
            onDeleteSelection={props.onDeleteSelection}
            onBatchDownloadSelection={downloadStatus?.busy ? undefined : downloadSelection}
        />
        {downloadFeedback}
        </>
    );
}
