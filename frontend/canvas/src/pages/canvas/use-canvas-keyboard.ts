import { useEffect, type Dispatch, type SetStateAction } from "react";

import type { CanvasNodeData, ContextMenuState } from "@/types/canvas";

type UseCanvasKeyboardOptions = {
    enabled?: boolean;
    readOnly: boolean;
    nodesRef: { current: CanvasNodeData[] };
    selectedNodeIdsRef: { current: Set<string> };
    selectedConnectionId: string | null;
    setSelectedNodeIds: Dispatch<SetStateAction<Set<string>>>;
    setSelectedConnectionId: Dispatch<SetStateAction<string | null>>;
    setContextMenu: Dispatch<SetStateAction<ContextMenuState | null>>;
    setShortcutRequestNonce: Dispatch<SetStateAction<number>>;
    setInfoNodeId: Dispatch<SetStateAction<string | null>>;
    setCropNodeId: Dispatch<SetStateAction<string | null>>;
    setMaskEditNodeId: Dispatch<SetStateAction<string | null>>;
    setAnnotationNodeId: Dispatch<SetStateAction<string | null>>;
    saveCanvasProject: () => unknown;
    zoomToActualSize: () => void;
    fitCanvasContent: () => void;
    fitCanvasSelection: () => void;
    undoCanvas: () => void;
    redoCanvas: () => void;
    cancelSelectionBox: () => void;
    copySelectedNodes: () => void;
    pasteCopiedNodes: () => boolean;
    restoreCopiedNodesFromText: (value: string) => boolean;
    shouldPreferCopiedNodes: () => boolean;
    pasteSystemClipboard: (position?: undefined, clipboardEvent?: ClipboardEvent | null) => Promise<boolean> | boolean;
    deleteNodes: (ids: Set<string>) => void;
    deleteConnection: (connectionId: string) => void;
    deselectCanvas: () => void;
    zoomCanvasIn: () => void;
    zoomCanvasOut: () => void;
    autoArrangeCanvasNodes: () => void;
    focusMode: boolean;
    exitFocusMode: () => void;
    toggleFocusMode: () => void;
    onOpenSearch: () => void;
    onToggleAssistant?: () => void;
    editGroup: (dissolve?: boolean) => void;
    onOpenCommands: () => void;
    onOpenEditor: (node: CanvasNodeData) => void;
    keyboardConnect: (key: string, nodeId: string, side?: string, railHandleId?: string) => boolean;
    beginBatchConnection: () => void;
};

type TextSelectionLike = {
    isCollapsed: boolean;
    rangeCount: number;
    toString(): string;
};

export function hasCanvasTextSelection(selection: TextSelectionLike | null | undefined) {
    return Boolean(selection && !selection.isCollapsed && selection.rangeCount > 0 && selection.toString());
}

function isCanvasTextInput(target: EventTarget | null) {
    return target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement || (target instanceof Element && Boolean(target.closest("[contenteditable='true'], [contenteditable='false'][role='textbox']")));
}

export function useCanvasKeyboard({
    enabled = true,
    readOnly,
    nodesRef,
    selectedNodeIdsRef,
    selectedConnectionId,
    setSelectedNodeIds,
    setSelectedConnectionId,
    setContextMenu,
    setShortcutRequestNonce,
    setInfoNodeId,
    setCropNodeId,
    setMaskEditNodeId,
    setAnnotationNodeId,
    saveCanvasProject,
    zoomToActualSize,
    fitCanvasContent,
    fitCanvasSelection,
    undoCanvas,
    redoCanvas,
    cancelSelectionBox,
    copySelectedNodes,
    pasteCopiedNodes,
    restoreCopiedNodesFromText,
    shouldPreferCopiedNodes,
    pasteSystemClipboard,
    deleteNodes,
    deleteConnection,
    deselectCanvas,
    zoomCanvasIn,
    zoomCanvasOut,
    autoArrangeCanvasNodes,
    focusMode,
    exitFocusMode,
    toggleFocusMode,
    onOpenSearch,
    onToggleAssistant,
    editGroup, onOpenCommands, onOpenEditor, keyboardConnect, beginBatchConnection,
}: UseCanvasKeyboardOptions) {
    useEffect(() => {
        if (!enabled) return;
        const handleKeyDown = (event: KeyboardEvent) => {
            // Runtime guard complements the React `enabled` flag: the workbench
            // owns keyboard input whenever mounted, regardless of stale canvas selection.
            if (document.querySelector('dialog.commandPalette[open]')) return;
            if (document.querySelector("[data-director-workbench='true']")) return;
            const target = event.target instanceof Element ? event.target : null;
            if (document.querySelector(".ant-modal-wrap:not([style*='display: none'])")) return;
            if ((event.key === "Escape" || event.key === "Enter") && (target?.closest("[data-canvas-editor-keys]") || (target === document.body && document.querySelector("[data-canvas-editor-keys]")))) return;
            if (target?.closest(".canvas-node-toolbar, .canvas-node-toolbar-menu")) return;
            const key = event.key.toLowerCase();
            const isModifierShortcut = event.metaKey || event.ctrlKey;
            const isTextEditingTarget = isCanvasTextInput(event.target);

            if (isModifierShortcut && !event.altKey && (key === "+" || key === "=" || event.code === "NumpadAdd")) {
                event.preventDefault();
                if (!isTextEditingTarget) zoomCanvasIn();
                return;
            }
            if (isModifierShortcut && !event.altKey && (key === "-" || key === "_" || event.code === "NumpadSubtract")) {
                event.preventDefault();
                if (!isTextEditingTarget) zoomCanvasOut();
                return;
            }
            if (isModifierShortcut && !event.altKey && (key === "0" || event.code === "Numpad0")) {
                event.preventDefault();
                if (!isTextEditingTarget) fitCanvasContent();
                return;
            }

            if (isModifierShortcut && !event.altKey && key === "s") {
                event.preventDefault();
                event.stopPropagation();
                if (!event.repeat && !readOnly) void saveCanvasProject();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "f") {
                if (target?.closest(".ant-modal-wrap, .ant-dropdown, .ant-popover")) return;
                event.preventDefault();
                event.stopPropagation();
                if (!event.repeat) {
                    if (event.shiftKey) toggleFocusMode();
                    else onOpenSearch();
                }
                return;
            }
            // 助手开合在输入框里也要能用（面板自己的输入框就是输入框）。
            if (isModifierShortcut && !event.altKey && !event.shiftKey && key === "j") {
                if (target?.closest(".ant-modal-wrap, .ant-dropdown, .ant-popover")) return;
                event.preventDefault();
                event.stopPropagation();
                if (!event.repeat) onToggleAssistant?.();
                return;
            }
            if (isTextEditingTarget) return;
            if (!readOnly && isModifierShortcut && !event.altKey && key === 'g') {
                event.preventDefault();
                if (!event.repeat && (event.shiftKey ? selectedNodeIdsRef.current.size === 1 : selectedNodeIdsRef.current.size > 1)) editGroup(event.shiftKey);
                return;
            }
            const rail = target?.closest<HTMLElement>("[data-canvas-connection-rail], [data-row-connection-side]");
            const railNodeId = rail?.closest<HTMLElement>("[data-node-id]")?.dataset.nodeId;
            if (!readOnly && !event.altKey && !isModifierShortcut && railNodeId && keyboardConnect(key, railNodeId, rail?.dataset.canvasConnectionRail ?? rail?.dataset.rowConnectionSide, rail?.dataset.handleId)) { event.preventDefault(); return; }
            const isCanvasControlTarget = Boolean(target?.closest("[data-canvas-no-zoom]"));
            if (isCanvasControlTarget && !(isModifierShortcut && !event.altKey && (key === "c" || key === "v"))) return;
            if (readOnly && (
                event.key === "Delete" || event.key === "Backspace"
                || (isModifierShortcut && !event.altKey && (key === "z" || key === "y" || key === "v"))
                || (event.altKey && !isModifierShortcut && (key === "l" || (event.shiftKey && key === "f")))
            )) {
                event.preventDefault();
                event.stopPropagation();
                return;
            }
            if (!readOnly && !isModifierShortcut && !event.altKey && selectedNodeIdsRef.current.size === 1 && !target?.closest("button, [role=button]")) {
                const id = [...selectedNodeIdsRef.current][0];
                if (keyboardConnect(key, id)) { event.preventDefault(); return; }
                if (key === "enter") { const node = nodesRef.current.find(n => n.id === id); if (node) onOpenEditor(node); event.preventDefault(); return; }
            }
            if (event.altKey && event.shiftKey && !isModifierShortcut && key === "f") {
                if (target?.closest(".ant-modal-wrap, .ant-dropdown, .ant-popover")) return;
                event.preventDefault();
                if (!event.repeat) autoArrangeCanvasNodes();
                return;
            }
            if (event.altKey && !isModifierShortcut && key === "l") {
                event.preventDefault();
                if (!event.repeat && selectedNodeIdsRef.current.size > 1) beginBatchConnection();
                return;
            }
            if (!readOnly && event.key === "/" && !isModifierShortcut && !event.altKey) { event.preventDefault(); onOpenCommands(); return; }
            if (event.key === "?" && !isModifierShortcut && !event.altKey) {
                event.preventDefault();
                setShortcutRequestNonce((value) => value + 1);
                return;
            }
            if (isModifierShortcut && !event.altKey && (key === "1" || key === "2" || key === "3")) {
                event.preventDefault();
                if (key === "1") zoomToActualSize();
                else if (key === "2") fitCanvasContent();
                else fitCanvasSelection();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "z") {
                event.preventDefault();
                if (event.shiftKey) redoCanvas();
                else undoCanvas();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "y") {
                event.preventDefault();
                redoCanvas();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "a") {
                event.preventDefault();
                setSelectedNodeIds(new Set(nodesRef.current.map((node) => node.id)));
                setSelectedConnectionId(null);
                setContextMenu(null);
                cancelSelectionBox();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "c") {
                if (hasCanvasTextSelection(window.getSelection())) return;
                event.preventDefault();
                copySelectedNodes();
                return;
            }
            if (isModifierShortcut && !event.altKey && key === "v") {
                // 有些浏览器/焦点状态不会继续派发 paste 事件；内部节点复制必须有 keydown 兜底。
                if (shouldPreferCopiedNodes()) {
                    event.preventDefault();
                    if (pasteCopiedNodes()) return;
                    void navigator.clipboard?.readText?.().then((text) => {
                        if (restoreCopiedNodesFromText(text)) pasteCopiedNodes();
                    }).catch(() => undefined);
                }
                return;
            }
            if (event.key === "Delete" || event.key === "Backspace") {
                // Backspace has a browser-level history action when it is not
                // consumed. Once the canvas handles deletion, do not let the
                // same key continue to other listeners or navigate away from
                // the project (which can look like the whole canvas vanished).
                event.preventDefault();
                event.stopPropagation();
                // A connection click can leave the connected node selected for
                // paint-order purposes. Treat the explicitly selected edge as
                // the primary target, otherwise Delete unexpectedly removes
                // the node instead of the edge the user just clicked.
                if (selectedConnectionId) deleteConnection(selectedConnectionId);
                else if (selectedNodeIdsRef.current.size) deleteNodes(new Set(selectedNodeIdsRef.current));
                return;
            }
            if (event.key === "Escape") {
                // 沉浸专注：无选中且无弹窗/下拉/右键菜单时，Esc 退出专注；否则保留原有取消选择行为。
                const hasFocusOverlay = Boolean(document.querySelector(".ant-modal-wrap, .ant-dropdown, .ant-select-dropdown, .ant-popover, [data-canvas-context-menu]"));
                if (focusMode && !selectedNodeIdsRef.current.size && !hasFocusOverlay) {
                    event.stopPropagation();
                    exitFocusMode();
                    return;
                }
                deselectCanvas();
                setInfoNodeId(null);
                setCropNodeId(null);
                setMaskEditNodeId(null);
                setAnnotationNodeId(null);
            }
        };

        const handlePaste = (event: ClipboardEvent) => {
            if (isCanvasTextInput(event.target)) return;
            if (readOnly) {
                event.preventDefault();
                return;
            }
            // 节点标记写入失败或仍在写入时避开旧系统图片，其余情况保持系统内容优先。
            event.preventDefault();
            const text = event.clipboardData?.getData("text/plain") || "";
            if (text && restoreCopiedNodesFromText(text) && pasteCopiedNodes()) return;
            if (shouldPreferCopiedNodes() && pasteCopiedNodes()) return;
            void (async () => {
                const handled = await pasteSystemClipboard(undefined, event);
                if (!handled) pasteCopiedNodes();
            })();
        };

        window.addEventListener("keydown", handleKeyDown, true);
        window.addEventListener("paste", handlePaste, true);
        return () => {
            window.removeEventListener("keydown", handleKeyDown, true);
            window.removeEventListener("paste", handlePaste, true);
        };
    }, [enabled, readOnly, editGroup, onOpenCommands, onOpenEditor, keyboardConnect, autoArrangeCanvasNodes, beginBatchConnection, cancelSelectionBox, copySelectedNodes, deleteConnection, deleteNodes, deselectCanvas, exitFocusMode, fitCanvasContent, fitCanvasSelection, focusMode, nodesRef, onOpenSearch, onToggleAssistant, pasteCopiedNodes, pasteSystemClipboard, redoCanvas, restoreCopiedNodesFromText, saveCanvasProject, selectedConnectionId, selectedNodeIdsRef, setAnnotationNodeId, setContextMenu, setCropNodeId, setInfoNodeId, setMaskEditNodeId, setSelectedConnectionId, setSelectedNodeIds, setShortcutRequestNonce, shouldPreferCopiedNodes, toggleFocusMode, undoCanvas, zoomCanvasIn, zoomCanvasOut, zoomToActualSize]);
}
