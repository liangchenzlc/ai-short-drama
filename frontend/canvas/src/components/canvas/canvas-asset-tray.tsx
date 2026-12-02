import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { CircleUserRound, Crosshair, FileText, FolderOpen, ImageIcon, Images, Info, Music2, PanelLeftClose, Plus, Search, X } from "lucide-react";

import { FloatingDock, type FloatingDockEntry } from "@/components/ui/aceternity/floating-dock";
import { useCanvasAssetLibrary } from "./use-canvas-asset-library";
import { CachedResourceImage } from "@/components/cached-resource-image";
import { CanvasAssetDetailDrawer, type CanvasAssetDetailTarget } from "@/components/canvas/canvasAssetDetailDrawer";
import { useResourceVideoPlayback } from "@/hooks/use-resource-video-playback";
import { useCanvasOverlayLayer } from "@/components/canvas/canvas-overlay-layer";
import { aceternityMotion } from "@/lib/aceternity-motion";
import { canvasDockStyle } from "@/lib/canvas/canvas-aceternity-style";
import { canvasThemes } from "@/lib/canvas-theme";
import { captureUserScope } from "@/lib/user-scope-guard";
import { cn } from "@/lib/utils";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";
import type { Asset } from "@/stores/use-asset-store";
import { CanvasNodeType, type CanvasNodeData } from "@/types/canvas";

export const CANVAS_IMAGE_ASSET_DND_TYPE = "application/x-infinite-canvas-image-asset";
export type CanvasTrayAsset = Extract<Asset, { kind: "image" | "video" | "audio" | "text" }>;

type TrayTab = "library" | "canvas";

const TRAY_DEFAULT_HEIGHT = 520;
const TRAY_MIN_HEIGHT = 400;
const TRAY_BOTTOM_SAFE_SPACE = 82;

type ResizeSession = {
    pointerId: number;
    startY: number;
    startHeight: number;
    nextHeight: number;
    frameId: number | null;
};

function getMaxTrayHeight() {
    if (typeof window === "undefined") return 520;
    return Math.max(360, window.innerHeight - TRAY_BOTTOM_SAFE_SPACE);
}

function clampTrayHeight(height: number) {
    const maxHeight = getMaxTrayHeight();
    const minHeight = Math.min(TRAY_MIN_HEIGHT, maxHeight);
    return Math.min(Math.max(height, minHeight), maxHeight);
}

type CanvasAssetTrayProps = {
    assetImages: Asset[];
    canvasImages: CanvasNodeData[];
    showLibrary?: boolean;
    projectFilesHref?: string;
    activeNodeId?: string | null;
    onInsertAssetImage: (asset: CanvasTrayAsset) => void;
    onFocusCanvasImage: (nodeId: string) => void;
    libtvReadonlyDense?: boolean;
};

export function CanvasAssetTray({ assetImages, canvasImages, showLibrary = true, projectFilesHref, activeNodeId, onInsertAssetImage, onFocusCanvasImage, libtvReadonlyDense = false }: CanvasAssetTrayProps) {
    const library = useCanvasAssetLibrary(showLibrary);
    const theme = canvasThemes[useActiveTheme()];
    const reducedMotion = useReducedMotion();
    const { bringToFront, zIndex } = useCanvasOverlayLayer("asset-tray", "var(--z-panel)");
    const rootRef = useRef<HTMLDivElement>(null);
    const [open, setOpen] = useState(false);
    const [detail, setDetail] = useState<CanvasAssetDetailTarget | null>(null);
    const [tab, setTab] = useState<TrayTab>(() => showLibrary ? "library" : "canvas");
    const [keyword, setKeyword] = useState("");
    const [trayHeight, setTrayHeight] = useState(() => clampTrayHeight(TRAY_DEFAULT_HEIGHT));
    const panelRef = useRef<HTMLElement>(null);
    const resizeRef = useRef<ResizeSession | null>(null);
    const resizeCleanupRef = useRef<(() => void) | null>(null);
    const resizeHandleRef = useRef<{ element: HTMLButtonElement; pointerId: number } | null>(null);
    const query = keyword.trim().toLowerCase();
    const filteredAssets = useMemo(() => assetImages.filter((asset): asset is CanvasTrayAsset => ["image", "video", "audio", "text"].includes(asset.kind) && asset.status !== "archived" && (!query || [asset.title, ...(asset.tags || []), asset.kind === "text" ? asset.data.content : ""].join(" ").toLowerCase().includes(query))), [assetImages, query]);
    const filteredNodes = useMemo(() => canvasImages.filter((node) => {
        if (!(Array<string>(CanvasNodeType.Image, CanvasNodeType.Video, CanvasNodeType.Audio, CanvasNodeType.Text)).includes(node.type)) return false;
        if (!query) return true;
        // Generated nodes can expose their useful search text through workflowTitle
        // or prompt even when the compact card title is only “S01/S02”.
        return [canvasImageTitle(node), node.metadata?.workflowTitle || "", node.metadata?.prompt || ""].join(" ").toLowerCase().includes(query);
    }), [canvasImages, query]);
    const safeTrayHeight = clampTrayHeight(trayHeight);

    const motionEnabled = !reducedMotion;

    const startAssetDrag = (event: DragEvent<HTMLElement>, asset: CanvasTrayAsset) => {
        event.dataTransfer.effectAllowed = "copy";
        event.dataTransfer.setData(CANVAS_IMAGE_ASSET_DND_TYPE, asset.id);
        event.dataTransfer.setData("text/plain", asset.title);
    };

    const paintResize = useCallback(() => {
        const session = resizeRef.current;
        if (!session || session.frameId !== null) return;
        session.frameId = window.requestAnimationFrame(() => {
            session.frameId = null;
            if (resizeRef.current !== session || !panelRef.current) return;
            panelRef.current.style.height = String(session.nextHeight) + "px";
        });
    }, []);

    const stopResize = useCallback(() => {
        const session = resizeRef.current;
        if (!session) return;
        resizeCleanupRef.current?.();
        resizeCleanupRef.current = null;
        if (session.frameId !== null) {
            window.cancelAnimationFrame(session.frameId);
            session.frameId = null;
        }
        const finalHeight = session.nextHeight;
        if (panelRef.current) {
            panelRef.current.style.height = String(finalHeight) + "px";
            panelRef.current.classList.remove("is-resizing");
        }
        const handle = resizeHandleRef.current;
        if (handle?.element.hasPointerCapture(handle.pointerId)) handle.element.releasePointerCapture(handle.pointerId);
        resizeHandleRef.current = null;
        resizeRef.current = null;
        setTrayHeight(finalHeight);
    }, []);

    const startResize = useCallback((event: ReactPointerEvent<HTMLButtonElement>) => {
        event.preventDefault();
        event.stopPropagation();
        stopResize();
        const session: ResizeSession = { pointerId: event.pointerId, startY: event.clientY, startHeight: safeTrayHeight, nextHeight: safeTrayHeight, frameId: null };
        const updateHeight = (moveEvent: PointerEvent) => {
            if (moveEvent.pointerId !== session.pointerId) return;
            session.nextHeight = clampTrayHeight(session.startHeight + session.startY - moveEvent.clientY);
            paintResize();
        };
        const finish = (endEvent: PointerEvent) => {
            if (endEvent.pointerId === session.pointerId) stopResize();
        };
        resizeRef.current = session;
        resizeHandleRef.current = { element: event.currentTarget, pointerId: event.pointerId };
        panelRef.current?.classList.add("is-resizing");
        event.currentTarget.setPointerCapture(event.pointerId);
        window.addEventListener("pointermove", updateHeight);
        window.addEventListener("pointerup", finish);
        window.addEventListener("pointercancel", finish);
        resizeCleanupRef.current = () => {
            window.removeEventListener("pointermove", updateHeight);
            window.removeEventListener("pointerup", finish);
            window.removeEventListener("pointercancel", finish);
        };
    }, [paintResize, safeTrayHeight, stopResize]);

    useEffect(() => () => {
        resizeCleanupRef.current?.();
        const session = resizeRef.current;
        if (session && session.frameId !== null) window.cancelAnimationFrame(session.frameId);
        resizeRef.current = null;
    }, []);

    useEffect(() => {
        const syncHeight = () => setTrayHeight((height) => clampTrayHeight(height));
        window.addEventListener("resize", syncHeight);
        return () => window.removeEventListener("resize", syncHeight);
    }, []);

    useEffect(() => {
        if (!showLibrary && tab === "library") setTab("canvas");
    }, [showLibrary, tab]);

    useEffect(() => {
        if (!open) return;
        const closeOnEscape = (event: KeyboardEvent) => {
            if (event.key === "Escape") setOpen(false);
        };
        document.addEventListener("keydown", closeOnEscape);
        return () => {
            document.removeEventListener("keydown", closeOnEscape);
        };
    }, [open]);

    const dockItems: FloatingDockEntry[] = [
        {
            id: "asset-tray-toggle",
            label: open ? "收起素材空间" : `打开素材空间，共 ${(showLibrary ? assetImages.length : 0) + canvasImages.length} 项`,
            displayLabel: libtvReadonlyDense ? "" : "资产管理",
            icon: libtvReadonlyDense ? <CircleUserRound /> : <span className="relative"><Images /><span className="absolute -right-1.5 -top-1.5 min-w-3 rounded-full px-0.5 text-center text-[var(--fs-nano)] font-bold leading-3" style={{ background: theme.accent.primary, color: theme.accent.onPrimary }}>{(showLibrary ? assetImages.length : 0) + canvasImages.length}</span></span>,
            active: open,
            onClick: () => {
                bringToFront();
                if (!open && showLibrary) library.reload();
                setOpen((value) => !value);
            },
        },
    ];

    return (
        <div ref={rootRef} data-canvas-no-zoom className="relative w-max shrink-0" style={{ zIndex }} onPointerDownCapture={bringToFront} onFocusCapture={bringToFront} onPointerDown={(event) => event.stopPropagation()} onMouseDown={(event) => event.stopPropagation()} onWheel={(event) => event.stopPropagation()}>
            <AnimatePresence>
                {open ? (
                    <motion.aside
                        initial={{ opacity: 0, y: 20, scale: 0.92, rotateX: 5 }}
                        animate={{ opacity: 1, y: 0, scale: 1, rotateX: 0 }}
                        exit={{ opacity: 0, y: 14, scale: 0.95, rotateX: 3 }}
                        transition={aceternityMotion.spring.panel}
                        ref={panelRef}
                        data-canvas-asset-tray
                        className="canvas-asset-tray-panel aceternity-floating-panel absolute bottom-[var(--canvas-dock-popover-offset)] left-0 flex w-[min(88vw,312px)] origin-bottom-left flex-col overflow-hidden rounded-[var(--r-2xl)] p-2.5 backdrop-blur-2xl"
                        style={{ background: theme.spatial.elevated, color: theme.node.text, height: safeTrayHeight, minHeight: Math.min(TRAY_MIN_HEIGHT, getMaxTrayHeight()), maxHeight: "calc(100vh - 6rem)", boxShadow: `0 32px 100px ${theme.spatial.shadow}` }}
                    >
                        <button type="button" className="canvas-asset-tray-resize-handle absolute left-1/2 top-1 z-10 flex h-5 w-28 -translate-x-1/2 items-center justify-center rounded-full opacity-35 transition-opacity hover:opacity-75" onPointerDown={startResize} aria-label="从顶部调整素材托盘高度" title="拖动调整高度">
                            <span className="h-1 w-12 rounded-full bg-current" />
                        </button>

                        <div className="flex items-center justify-between gap-2 px-1 pb-2.5 pt-1.5">
                            <div className="flex min-w-0 items-center gap-2">
                                <span className="grid size-8 shrink-0 place-items-center rounded-[var(--dock-item-radius)]" style={{ background: theme.spatial.surface, color: theme.accent.primary }}>
                                    <FolderOpen className="size-3.5" />
                                </span>
                                {projectFilesHref && (
                                    <a href={projectFilesHref} target="_blank" rel="noopener noreferrer" className="rounded-sm text-xs font-medium hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2" style={{ color: theme.node.text }}>
                                        项目文件
                                    </a>
                                )}
                            </div>
                            <motion.button type="button" whileHover={motionEnabled ? { rotate: -5, scale: 1.05 } : undefined} whileTap={motionEnabled ? { scale: 0.92 } : undefined} className="grid size-7 shrink-0 place-items-center rounded-full outline-none focus-visible:ring-2" style={{ background: theme.spatial.surface, color: theme.node.muted }} onClick={() => setOpen(false)} aria-label="收起素材空间">
                                <PanelLeftClose className="size-3" />
                            </motion.button>
                        </div>

                        <div className={cn("relative grid gap-1 rounded-[var(--r-lg)] p-0.5", showLibrary ? "grid-cols-2" : "grid-cols-1")} style={{ background: theme.spatial.surface }}>
                            {showLibrary ? <TrayTabButton active={tab === "library"} label={`素材库 ${assetImages.length}`} theme={theme} onClick={() => setTab("library")} /> : null}
                            <TrayTabButton active={tab === "canvas"} label={`当前画布 ${canvasImages.length}`} theme={theme} onClick={() => setTab("canvas")} />
                        </div>

                        <label className="mt-2 flex h-8 items-center gap-1.5 rounded-[11px] px-2.5 focus-within:ring-2" style={{ background: theme.spatial.surface }}>
                            <Search className="size-3.5 shrink-0" style={{ color: theme.node.muted }} />
                            <input type="search" value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder="搜索素材..." className="min-w-0 flex-1 bg-transparent text-[var(--fs-tiny)] outline-none placeholder:opacity-55" aria-label="搜索素材" />
                            {keyword ? <button type="button" className="grid size-6 shrink-0 place-items-center rounded-full opacity-55 hover:opacity-100" onClick={() => setKeyword("")} aria-label="清空搜索"><X className="size-3" /></button> : null}
                        </label>

                        <div className="thin-scrollbar mt-2.5 min-h-0 flex-1 overflow-y-auto pr-1">
                            {showLibrary && tab === "library" ? (
                                library.loading ? <TrayEmpty text="正在读取素材…" theme={theme} /> : library.error ? (
                                    <div className="grid min-h-[200px] place-content-center gap-2 text-center" role="alert">
                                        <span className="text-xs" style={{ color: theme.node.muted }}>{library.error}</span>
                                        <button type="button" className="rounded-[var(--r-lg)] px-2 py-1 text-xs" style={{ background: theme.node.panel, color: theme.node.text }} onClick={library.reload}>重新读取素材</button>
                                    </div>
                                ) : filteredAssets.length ? (
                                    <div className="space-y-1.5">
                                        {filteredAssets.map((asset) => (
                                            <div key={asset.id} className="flex items-center gap-1">
                                                <AssetTrayRow title={asset.title} projectId={asset.projectId} mediaKind={asset.kind} imageUrl={asset.kind === "image" ? asset.coverUrl || asset.data.dataUrl : asset.kind === "video" || asset.kind === "audio" ? asset.data.url : asset.data.content} storageKey={asset.kind === "text" ? undefined : asset.data.storageKey} draggable motionEnabled={motionEnabled} onDragStart={(event) => startAssetDrag(event, asset)} onClick={() => onInsertAssetImage(asset)} icon={<Plus className="size-3.5" />} />
                                                <button type="button" className="grid size-7 shrink-0 place-items-center rounded-md opacity-65 hover:opacity-100" aria-label={`查看素材详情：${asset.title}`} title="素材详情" onClick={() => setDetail({ asset, scope: captureUserScope() })}><Info className="size-4" /></button>
                                            </div>
                                        ))}
                                    </div>
                                ) : (
                                    <TrayEmpty text="没有匹配的素材" theme={theme} />
                                )
                            ) : filteredNodes.length ? (
                                <div className="space-y-1.5">
                        {filteredNodes.map((node) => (
                            <AssetTrayRow key={node.id} title={canvasImageTitle(node)} mediaKind={node.type} imageUrl={node.metadata?.content || node.metadata?.previewContent || ""} storageKey={node.metadata?.storageKey} active={activeNodeId === node.id} motionEnabled={motionEnabled} onClick={() => onFocusCanvasImage(node.id)} icon={<Crosshair className="size-3.5" />} />
                                    ))}
                                </div>
                            ) : (
                                <TrayEmpty text="当前画布没有匹配素材" theme={theme} />
                            )}
                        </div>

                    </motion.aside>
                ) : null}
            </AnimatePresence>

            <FloatingDock
                items={dockItems}
                className="canvas-floating-dock canvas-asset-tray-dock"
                style={{
                    ...canvasDockStyle(theme),
                    width: 92,
                    minWidth: 92,
                    flex: "0 0 auto",
                    background: "transparent", borderColor: "transparent", boxShadow: "none",
                }}
                ariaLabel="素材空间"
                showLabels={!libtvReadonlyDense}
                embedded={!libtvReadonlyDense}
            />
            <CanvasAssetDetailDrawer target={detail} onClose={() => setDetail(null)} />
        </div>
    );
}

type CanvasTheme = (typeof canvasThemes)[keyof typeof canvasThemes];

function TrayTabButton({ active, label, theme, onClick }: { active: boolean; label: string; theme: CanvasTheme; onClick: () => void }) {
    return (
        <button type="button" className={cn("relative z-10 h-7 rounded-[var(--dock-item-radius)] px-2 text-[var(--fs-tiny)] font-semibold outline-none transition-colors focus-visible:ring-2", active ? "" : "opacity-55 hover:opacity-90")} style={{ color: active ? theme.node.text : theme.node.muted }} onClick={onClick}>
            {active ? <motion.span layoutId="canvas-asset-tray-active-tab" className="absolute inset-0 -z-10 rounded-[var(--dock-item-radius)]" style={{ background: theme.node.panel, boxShadow: `0 6px 16px ${theme.spatial.shadow}` }} transition={aceternityMotion.spring.dock} /> : null}
            {label}
        </button>
    );
}

function AssetTrayRow({ title, projectId, imageUrl, storageKey, mediaKind = "image", icon, active = false, draggable = false, motionEnabled, onClick, onDragStart }: { title: string; projectId?: string | null; imageUrl: string; storageKey?: string; mediaKind?: string; icon: ReactNode; active?: boolean; draggable?: boolean; motionEnabled: boolean; onClick: () => void; onDragStart?: (event: DragEvent<HTMLElement>) => void }) {
    const theme = canvasThemes[useActiveTheme()];
    const subtitle = projectId ? "项目素材" : projectId === null ? "个人素材" : draggable ? "拖入画布或点击插入" : "点击定位到画布";
    return (
        <motion.button
            type="button"
            data-canvas-asset-row
            draggable={draggable}
            whileHover={motionEnabled ? { x: 4, scale: 1.008 } : undefined}
            whileTap={motionEnabled ? { scale: 0.985 } : undefined}
            transition={aceternityMotion.spring.dock}
            className="group grid h-12 w-full grid-cols-[36px_minmax(0,1fr)_24px] items-center gap-1.5 rounded-[var(--r-lg)] px-1.5 text-left outline-none focus-visible:ring-2"
            style={{ background: active ? theme.accent.primarySoft : theme.spatial.surface, color: active ? theme.accent.primary : theme.node.text, boxShadow: active ? `0 6px 18px ${theme.spatial.shadow}` : undefined }}
            onClick={onClick}
            onDragStartCapture={onDragStart}
        >
            <span className="grid size-9 shrink-0 place-items-center overflow-hidden rounded-[var(--dock-item-radius)]" style={{ background: theme.node.fill }}>
                {mediaKind === "text" ? <FileText className="size-4 opacity-55" /> : mediaKind === "audio" ? <Music2 className="size-4 opacity-55" /> : mediaKind === "video" ? <TrayVideoPreview storageKey={storageKey || ""} url={imageUrl} /> : imageUrl || storageKey ? <CachedResourceImage storageKey={storageKey} src={imageUrl} alt="" width={36} height={36} className="size-full object-cover" draggable={false} fallback={<ImageIcon className="size-3.5 opacity-55" />} /> : <ImageIcon className="size-3.5 opacity-55" />}
            </span>
            <span className="min-w-0">
                <span className="block truncate text-[var(--fs-tiny)] font-semibold">{title}</span>
                <span className="mt-0.5 block text-[var(--fs-micro)] opacity-45">{active ? "当前已选择" : subtitle}</span>
            </span>
            <span className="grid size-6 place-items-center rounded-full opacity-45 transition-opacity group-hover:opacity-90" style={{ background: theme.node.panel }}>{icon}</span>
        </motion.button>
    );
}

function TrayVideoPreview({ storageKey, url }: { storageKey: string; url: string }) {
    const playback = useResourceVideoPlayback(storageKey, url);
    if (!playback.url || playback.error) return <ImageIcon className="size-3.5 opacity-55" />;
    return <video src={playback.url} muted playsInline preload="metadata" className="size-full object-cover" onError={() => { if (!playback.requestCompatible()) playback.fail(); }} />;
}

function TrayEmpty({ text, theme }: { text: string; theme: CanvasTheme }) {
    return (
        <div className="grid h-full min-h-[200px] place-items-center rounded-[var(--dock-radius)] text-center" style={{ background: theme.spatial.surface, color: theme.node.muted }}>
            <span><Images className="mx-auto size-5 opacity-35" /><span className="mt-2 block text-xs opacity-55">{text}</span></span>
        </div>
    );
}

function canvasImageTitle(node: CanvasNodeData) {
    if (node.type !== CanvasNodeType.Image) return node.title;
    return node.title || node.metadata?.prompt || "图片节点";
}
