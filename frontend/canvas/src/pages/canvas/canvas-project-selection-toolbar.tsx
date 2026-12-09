import { MoreHorizontal } from "lucide-react";
import { Popover } from "antd";
import type { RefObject } from "react";

import { CanvasSelectionToolbar } from "@/components/canvas/canvas-workspace-overlays";
import { FloatingDock } from "@/components/ui/aceternity/floating-dock";
import { canvasThemes } from "@/lib/canvas-theme";
import { canvasDockStyle } from "@/lib/canvas/canvas-aceternity-style";
import { defaultToolbarPrefs, readToolbarPrefs, resolveToolbarEntries, type ToolContext, type ToolbarHandlers } from "@/lib/canvas/tool-registry";
import type { CanvasAlignmentMode } from "@/lib/canvas/canvas-layout";
import { useCanvasThemeStore } from "@/stores/canvas/use-canvas-theme-store";

type CanvasProjectSelectionToolbarProps = {
    anchorRef: RefObject<HTMLDivElement | null>;
    containerRef: RefObject<HTMLDivElement | null>;
    count: number;
    selectedNodeTypes: ToolContext["selectedNodeTypes"];
    onGroup: () => void;
    onCreateConnected: () => void;
    selectedVideoCount: number;
    mergingVideos: boolean;
    onAlign: (mode: CanvasAlignmentMode) => void;
    onArrange: (mode: "row" | "column" | "grid" | "flow") => void;
    onCreateStoryboard: () => void;
    onCreateReferenceGroup: () => void;
    onBatchConnect: () => void;
    onMergeVideos: () => void;
    onAskAssistant: () => void;
};

export function CanvasProjectSelectionToolbar({ anchorRef, containerRef, count, selectedNodeTypes, onGroup, onCreateConnected, selectedVideoCount, mergingVideos, onAlign, onArrange, onCreateStoryboard, onCreateReferenceGroup, onBatchConnect, onMergeVideos, onAskAssistant }: CanvasProjectSelectionToolbarProps) {
    const theme = canvasThemes[useCanvasThemeStore((state) => state.theme)];

    const handlers = {
        onGroup, onCreateConnected, onAlign, onArrange, onCreateStoryboard, onCreateReferenceGroup, onBatchConnect, onMergeVideos, onAskAssistant,
    } as Partial<ToolbarHandlers> as ToolbarHandlers;

    const ctx: ToolContext = {
        selectedCount: count,
        selectedNodeTypes,
        selectedVideoCount,
        canvasTool: "move",
        workspaceMode: "professional",
        canUndo: false,
        canRedo: false,
        extractingVideoFrames: false,
        extractingAudio: false,
        trimmingVideo: false,
        mergingVideos,
        addPanelOpen: false,
        appearancePanelOpen: false,
        settingsPanelOpen: false,
        handlers,
    };

    const prefs = readToolbarPrefs("selection") ?? defaultToolbarPrefs("selection");
    const items = resolveToolbarEntries("selection", ctx, prefs);

    const connect = items.filter(item => item.id === "selection-batch-connect" || item.id === "selection-create-connected");
    const other = items.filter(item => !connect.includes(item) && item.kind !== "separator");
    const visible = [...other.slice(0, 6), ...connect];
    const more = other.slice(6);
    return (
        <CanvasSelectionToolbar anchorRef={anchorRef} containerRef={containerRef} count={count}>
            <div className="canvasSelectionDock" style={canvasDockStyle(theme)}>
                <FloatingDock items={visible} embedded size="compact" ariaLabel="多选节点布局工具" />
                {more.length > 0 && <Popover trigger="click" content={<FloatingDock items={more} embedded size="compact" ariaLabel="更多选区操作"/>}><button type="button" aria-label="更多选区操作" title="更多"><MoreHorizontal size={16} strokeWidth={1.5}/></button></Popover>}
            </div>
        </CanvasSelectionToolbar>
    );
}
