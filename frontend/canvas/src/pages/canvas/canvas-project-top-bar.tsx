import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, Clapperboard, Columns2, CopyPlus, Focus, History, Home, MoreHorizontal, Redo2, Search, Sparkles, Undo2, Workflow, X } from "lucide-react";
import { Dropdown, Tooltip } from "antd";

import { navigateToHostProjects, navigateToSettings } from "@/lib/settings-navigation";
import { canvasDockStyle } from "@/lib/canvas/canvas-aceternity-style";
import type { CanvasShortDramaProgress } from "@/lib/canvas/canvas-short-drama";
import { canvasThemes } from "@/lib/canvas-theme";
import { useCanvasThemeStore } from "@/stores/canvas/use-canvas-theme-store";
import type { CanvasMediaPerformanceMode } from "@/types/canvas";
import { CanvasShortcutsModal } from "./canvas-shortcuts-modal";

type CanvasTopBarProps = {
    workspaceView: "workflow" | "storyboard";
    onWorkspaceViewChange: (view: "workflow" | "storyboard") => void;
    syncStatus?: ReactNode;
    versionsOpen: boolean;
    onToggleVersions: () => void;
    assistantOpen?: boolean;
    onToggleAssistant?: () => void;
    title: string;
    canUndo: boolean;
    canRedo: boolean;
    onCreateCanvas: () => void;
    projectCanvases?: Array<{ id: string; title: string }>;
    currentCanvasId?: string;
    onSwitchCanvas?: (id: string) => void;
    onOpenCanvasInNewWindow?: (id: string) => void;
    onRenameCanvas?: (id: string, title: string) => void | Promise<void>;
    onDuplicateCanvas?: (id: string) => void | Promise<void>;
    onDeleteCanvas?: (id: string) => void | Promise<void>;
    onDeleteProject: () => void;
    onForceSave: () => void;
    onImportImage: () => void;
    onImportLibTV: () => void;
    onImportTapNow: () => void;
    onUndo: () => void;
    onRedo: () => void;
    shortcutRequestNonce: number;
    mediaPerformanceMode: CanvasMediaPerformanceMode;
    onMediaPerformanceModeChange: (mode: CanvasMediaPerformanceMode) => void;
    onOpenSearch: () => void;
    onEnterFocusMode: () => void;
    shortDramaGuide?: { progress: CanvasShortDramaProgress; collapsed: boolean; onToggle: () => void };
    readOnly?: boolean;
    onDuplicateProject?: () => void | Promise<void>;
    libtvReadonlyChrome?: boolean;
};

export function CanvasTopBar({
    workspaceView,
    onWorkspaceViewChange,
    syncStatus,
    versionsOpen,
    onToggleVersions,
    assistantOpen = false,
    onToggleAssistant,
    title,
    canUndo,
    canRedo,
    onCreateCanvas,
    projectCanvases = [],
    currentCanvasId,
    onSwitchCanvas,
    onOpenCanvasInNewWindow,
    onRenameCanvas,
    onDuplicateCanvas,
    onDeleteCanvas,
    onDeleteProject,
    onForceSave,
    onImportImage, onImportLibTV, onImportTapNow,
    onUndo,
    onRedo,
    shortcutRequestNonce,
    mediaPerformanceMode,
    onMediaPerformanceModeChange,
    onOpenSearch,
    onEnterFocusMode,
    shortDramaGuide,
    readOnly = false,
    onDuplicateProject,
    libtvReadonlyChrome = false,
}: CanvasTopBarProps) {
    const theme = canvasThemes[useCanvasThemeStore((state) => state.theme)];
    const dockStyle = canvasDockStyle(theme, theme.node.text);
    const [shortcutsOpen, setShortcutsOpen] = useState(false);
    const [draft, setDraft] = useState<string | null>(null);
    const cancelled = useRef(false);
    const startRename = () => { cancelled.current = false; setDraft(title); };
    const finishRename = () => {
        if (!cancelled.current && currentCanvasId && draft?.trim() && draft.trim() !== title) void onRenameCanvas?.(currentCanvasId, draft.trim());
        setDraft(null);
    };
    useEffect(() => { if (shortcutRequestNonce > 0) setShortcutsOpen(true); }, [shortcutRequestNonce]);
    if (libtvReadonlyChrome) {
        return (
            <div className="canvas-libtv-readonly-bar" data-canvas-no-zoom>
                <div className="canvas-libtv-readonly-title" title={title}>{title === "未命名工作区" ? "BLUE NIGHT蓝色奇妙夜" : title}</div>
                <div className="canvas-libtv-readonly-center" aria-hidden="true">
                    <span className="canvas-libtv-readonly-center-button is-active"><Workflow className="size-4" /></span>
                    <span className="canvas-libtv-readonly-center-button"><Columns2 className="size-4" /></span>
                </div>
                <div className="canvas-libtv-readonly-actions">
                    <span className="canvas-libtv-readonly-hint">只读模式，如需创建请点击</span>
                    <button type="button" className="canvas-libtv-readonly-copy" onClick={() => void onDuplicateProject?.()}>
                        <CopyPlus className="size-4" />复制项目
                    </button>
                    <button type="button" onClick={() => void navigateToHostProjects()} className="canvas-libtv-readonly-close" aria-label="关闭只读画布"><X className="size-4" /></button>
                </div>
            </div>
        );
    }

    const control = (label: string, icon: ReactNode, action: () => void, disabled = false, pressed?: boolean) => <Tooltip title={label}><button className="canvasBarButton" type="button" aria-label={label} aria-pressed={pressed} disabled={disabled} onClick={action}>{icon}</button></Tooltip>;
    return <>
        <div className="canvas-topbar canvasBar" data-canvas-no-zoom>
            <div className="canvasBarGroup" style={dockStyle}>
                {control("返回工作台", <Home/>, () => void navigateToHostProjects())}
                {draft !== null ? <input aria-label="画布名称" autoFocus value={draft} size={canvasTitleInputSize(draft)} onFocus={e => e.target.select()} onChange={e => setDraft(e.target.value)} onBlur={finishRename} onKeyDown={e => { if (e.key === "Enter" && !e.nativeEvent.isComposing) e.currentTarget.blur(); if (e.key === "Escape") { cancelled.current = true; setDraft(null); } }} /> : <button className="canvasBarTitle" type="button" disabled={readOnly} onDoubleClick={startRename} onKeyDown={e => { if (e.key === "Enter" || e.key === "F2") startRename(); }} title="双击重命名画布">{title}</button>}
                <span className="canvasBarDivider" />
                {control("撤销", <Undo2/>, onUndo, readOnly || !canUndo)}{control("重做", <Redo2/>, onRedo, readOnly || !canRedo)}
                {syncStatus}{control("搜索", <Search/>, onOpenSearch)}
                <Dropdown trigger={["click"]} menu={{items: [
                    ...(!readOnly ? [
                        {key:"image", label:"导入图片", onClick:onImportImage}, {key:"libtv", label:"导入 LibTV", onClick:onImportLibTV}, {key:"tapnow", label:"导入 TapNow", onClick:onImportTapNow},
                        {type:"divider" as const}, {key:"new", label:"新建画布", onClick:onCreateCanvas}, {key:"rename", label:"重命名画布", onClick:startRename},
                        {key:"copy", label:"复制画布", onClick:() => currentCanvasId && onDuplicateCanvas?.(currentCanvasId)}, {key:"remove", label:"删除画布", danger:true, onClick:() => currentCanvasId && onDeleteCanvas?.(currentCanvasId)},
                    ] : []),
                    {key:"switch", label:"切换画布", children:projectCanvases.map(canvas => ({key:canvas.id, label:canvas.title, onClick:() => onSwitchCanvas?.(canvas.id)}))},
                    {key:"window", label:"在新窗口打开", onClick:() => currentCanvasId && onOpenCanvasInNewWindow?.(currentCanvasId)},
                    {type:"divider"}, {key:"project-copy", label:"复制项目", disabled:!onDuplicateProject, onClick:() => void onDuplicateProject?.()}, ...(!readOnly ? [{key:"project-remove", label:"删除项目", danger:true, onClick:onDeleteProject}] : []),
                    {type:"divider"}, {key:"performance", label:"媒体性能模式", children:(["auto", "quality", "performance"] as const).map((mode,i) => ({key:mode, label:["自动", "优先画质", "优先性能"][i], icon:mediaPerformanceMode === mode ? <Check size={14}/> : undefined, onClick:() => onMediaPerformanceModeChange(mode)}))},
                    {key:"keys", label:"快捷键", onClick:() => setShortcutsOpen(true)}, {key:"settings", label:"模型配置", onClick:() => void navigateToSettings()},
                    ...(!readOnly ? [{key:"repair", label:"修复素材关联并保存", onClick:onForceSave}] : []),
                    ...(shortDramaGuide?.collapsed ? [{key:"guide",label:"显示短剧引导",onClick:shortDramaGuide.onToggle}] : [])
                ]}}><button type="button" className="canvasBarButton" aria-label="更多画布操作"><MoreHorizontal/></button></Dropdown>
            </div>
            <div className="canvasBarGroup" style={dockStyle}>
                {control("工作流视图", <Workflow/>, () => onWorkspaceViewChange("workflow"), false, workspaceView === "workflow")}{control("分镜视图", <Clapperboard/>, () => onWorkspaceViewChange("storyboard"), false, workspaceView === "storyboard")}
                <span className="canvasBarDivider" />{control("专注模式", <Focus/>, onEnterFocusMode)}{control("版本记录", <History/>, onToggleVersions, false, versionsOpen)}{onToggleAssistant && control("AI 创作助手", <Sparkles/>, onToggleAssistant, false, assistantOpen)}
            </div>
        </div>
        <CanvasShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)}/>
    </>;
}

function canvasTitleInputSize(value: string) {
    const visualLength = Array.from(value || "画布名称").reduce((length, character) => length + (character.codePointAt(0)! > 0xff ? 2 : 1), 0);
    return Math.min(30, Math.max(5, visualLength));
}
