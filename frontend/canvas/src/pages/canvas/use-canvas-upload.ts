import { useCallback, useEffect, useRef, useState, type ChangeEvent, type Dispatch, type DragEvent, type SetStateAction } from "react";
import { App } from "antd";

import { CANVAS_IMAGE_ASSET_DND_TYPE, type CanvasTrayAsset } from "@/components/canvas/canvas-asset-tray";
import type { InsertAssetPayload } from "@/components/canvas/asset-picker-modal";
import { NODE_DEFAULT_SIZE } from "@/constant/canvas";
import { getDataUrlByteSize, readImageMeta } from "@/lib/image-utils";
import { isLocalRuntimeMode } from "@/lib/runtime-mode";
import { assertUserScope, captureUserScope, isUserScopeAbandonedError, userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { audioMetadata, imageMetadata, videoMetadata } from "@/lib/canvas/canvas-generation-task-sync";
import { createCanvasNode } from "@/lib/canvas/canvas-project-domain";
import { connectDirectorReferenceNodes } from "@/lib/canvas/director/director-reference-assets";
import { mediaResultMetadata } from "@/lib/canvas/canvas-node-semantics";
import { isAudioFile } from "@/lib/canvas/canvas-project-generation";
import { fitNodeSize, VIDEO_NODE_MAX_SIZE } from "@/lib/canvas/canvas-node-size";
import { CANVAS_TEXT_UPLOAD_ACCEPT, CANVAS_UPLOAD_ACCEPT, createFileUploadPlaceholder, readTextUploadFile, uploadNodeType, uploadPercent } from "@/lib/canvas/canvas-file-upload";
import { importResourceFromUrl, resourceFileUrl, resourceIdFromStorageKey } from "@/services/api/resources";
import { http } from "@/services/api/request";
import { uploadMediaFile } from "@/services/file-storage";
import { resolveImageUrl, uploadImage } from "@/services/image-storage";
import { ensureCanvasNodeAsset } from "@/services/project-asset-sync";
import { useAssetStore } from "@/stores/use-asset-store";
import { CanvasNodeType, type CanvasConnection, type CanvasNodeData, type ContextMenuState, type Position } from "@/types/canvas";
import type { TimelineDirectMedia } from "@/types/timeline";
import type { CanvasUploadStatus } from "./canvas-project-feedback";
import { runOwnedCanvasCreatedNodes, useCanvasOwnerLifetime } from "./canvas-owner-epoch";
import { createOwnedCanvasUploadGuard, persistOwnedCanvasUploadNode, shouldSuppressOwnedCanvasCallback } from "./canvas-upload-ownership";

type UseCanvasUploadOptions = {
    canvasId: string;
    readOnly: boolean;
    nodesRef: { current: CanvasNodeData[] };
    connectionsRef: { current: CanvasConnection[] };
    selectedNodeIdsRef: { current: Set<string> };
    getCanvasCenter: () => Position;
    screenToCanvas: (clientX: number, clientY: number) => Position;
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
    setConnections: Dispatch<SetStateAction<CanvasConnection[]>>;
    setSelectedNodeIds: Dispatch<SetStateAction<Set<string>>>;
    setSelectedConnectionId: Dispatch<SetStateAction<string | null>>;
    setContextMenu: Dispatch<SetStateAction<ContextMenuState | null>>;
    setDialogNodeId: Dispatch<SetStateAction<string | null>>;
};

export type StartCanvasUploadStatus = (title: string, detail: string, total?: number) => {
    update: (detail: string, step: number) => void;
    done: (detail?: string) => void;
    fail: (detail?: string) => void;
};

const NODE_STATUS_SUCCESS = "success" as const;
const BATCH_UPLOAD_COLUMNS = 3;
const BATCH_UPLOAD_COLUMN_GAP = 380;
const BATCH_UPLOAD_ROW_GAP = 300;

const CANVAS_BATCH_TABLE_SELECTOR = "[data-canvas-batch-table]";

function isBatchTableDragEvent(event: DragEvent<HTMLElement>) {
    const target = event.target instanceof Element ? event.target : null;
    return Boolean(target?.closest(CANVAS_BATCH_TABLE_SELECTOR));
}

export function useCanvasUpload({
    canvasId,
    readOnly,
    nodesRef,
    connectionsRef,
    selectedNodeIdsRef,
    getCanvasCenter,
    screenToCanvas,
    setNodes,
    setConnections,
    setSelectedNodeIds,
    setSelectedConnectionId,
    setContextMenu,
    setDialogNodeId,
}: UseCanvasUploadOptions) {
    const { message } = App.useApp();
    const canvasIdRef = useRef(canvasId);
    canvasIdRef.current = canvasId;
    const readOnlyRef = useRef(readOnly);
    readOnlyRef.current = readOnly;
    const { lifetime, mountedRef } = useCanvasOwnerLifetime(canvasId);
    const imageInputRef = useRef<HTMLInputElement>(null);
    const uploadTargetRef = useRef<{ nodeId?: string; referenceToNodeId?: string; position?: Position } | null>(null);
    const assetInsertPositionRef = useRef<Position | null>(null);
    const uploadStatusIdRef = useRef(0);
    const statusTimersRef = useRef<Set<number>>(new Set());
    const fileDragDepthRef = useRef(0);
    const [assetPickerOpen, setAssetPickerOpen] = useState(false);
    const [uploadModalOpen, setUploadModalOpen] = useState(false);
    const [pendingUploadFiles, setPendingUploadFiles] = useState<File[]>([]);
    const urlImportRef = useRef<{ input: string; key: string } | null>(null);
    const [uploadStatus, setUploadStatus] = useState<CanvasUploadStatus | null>(null);
    const [fileDropActive, setFileDropActive] = useState(false);
    useEffect(() => { setUploadModalOpen(false); setPendingUploadFiles([]); urlImportRef.current = null; }, [canvasId]);

    useEffect(() => () => {
        statusTimersRef.current.forEach((timer) => window.clearTimeout(timer));
    }, []);

    const startUploadStatus = useCallback<StartCanvasUploadStatus>((title, detail, total = 3) => {
        const id = (uploadStatusIdRef.current += 1);
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            mounted: () => mountedRef.current,
        });
        if (guard.alive()) setUploadStatus({ id, title, detail, step: 1, total });
        const dismiss = (delay: number) => {
            const timer = window.setTimeout(() => {
                statusTimersRef.current.delete(timer);
                if (!guard.alive()) return;
                setUploadStatus((current) => (current?.id === id ? null : current));
            }, delay);
            statusTimersRef.current.add(timer);
        };
        return {
            update: (nextDetail: string, step: number) => {
                if (!guard.alive()) return;
                setUploadStatus((current) => (current?.id === id ? { ...current, detail: nextDetail, step: Math.min(Math.max(step, 1), total) } : current));
            },
            done: (nextDetail = "处理完成") => {
                if (!guard.alive()) return;
                setUploadStatus((current) => (current?.id === id ? { ...current, detail: nextDetail, step: total, done: true } : current));
                dismiss(850);
            },
            fail: (nextDetail = "处理失败") => {
                if (!guard.alive()) return;
                setUploadStatus((current) => (current?.id === id ? { ...current, detail: nextDetail, error: true } : current));
                dismiss(5000);
            },
        };
    }, [canvasId, lifetime, mountedRef]);

    const reportFileError = useCallback((detail: string) => {
        startUploadStatus("无法导入文件", detail, 1).fail(detail);
    }, [startUploadStatus]);

    const selectInsertedNode = useCallback((nodeId: string, dialog: "open" | "close" | "preserve") => {
        setSelectedNodeIds(new Set([nodeId]));
        setSelectedConnectionId(null);
        if (dialog !== "preserve") setDialogNodeId(dialog === "open" ? nodeId : null);
    }, [setDialogNodeId, setSelectedConnectionId, setSelectedNodeIds]);

    const persistMediaNode = useCallback(async (node: CanvasNodeData, expectedScope?: CapturedUserScope, signal?: AbortSignal) => {
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            expectedScope,
            mounted: () => mountedRef.current,
        });
        const result = await persistOwnedCanvasUploadNode({
            owner: guard.owner,
            expectedScope: guard.expectedScope,
            getLiveCanvasId: () => canvasIdRef.current,
            getLiveLifetime: () => lifetime.current(),
            mounted: () => mountedRef.current,
            canvasId,
                    node,
            signal: signal ?? guard.signal,
        }, {
            ensureCanvasNodeAsset,
            setNodes,
            warn: (text) => message.warning(text),
        });
        return result.confirmed;
    }, [canvasId, lifetime, message, mountedRef, setNodes]);

    const persistTimelineMedia = useCallback(async (media: TimelineDirectMedia, expectedScope?: CapturedUserScope, signal?: AbortSignal) => {
        const type = media.kind === "audio" ? CanvasNodeType.Audio : media.kind === "video" ? CanvasNodeType.Video : CanvasNodeType.Image;
        const defaults = NODE_DEFAULT_SIZE[type];
        const node: CanvasNodeData = {
            id: media.id,
            type,
            title: media.title,
            position: { x: 0, y: 0 },
            width: media.width || defaults.width,
            height: media.height || defaults.height,
            metadata: {
                content: media.url || media.dataUrl || media.content || "",
                storageKey: media.storageKey,
                naturalWidth: media.width,
                naturalHeight: media.height,
                durationMs: media.durationMs,
                bytes: media.bytes,
                mimeType: media.mimeType,
            },
        };
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            expectedScope,
            mounted: () => mountedRef.current,
        });
        const result = await persistOwnedCanvasUploadNode({
            owner: guard.owner,
            expectedScope: guard.expectedScope,
            getLiveCanvasId: () => canvasIdRef.current,
            getLiveLifetime: () => lifetime.current(),
            mounted: () => mountedRef.current,
            canvasId,
                    node,
            signal: signal ?? guard.signal,
        }, {
            ensureCanvasNodeAsset,
            setNodes,
        });
        return result.applied ? result.assetId : undefined;
    }, [canvasId, lifetime, mountedRef, setNodes]);

    const activeUploadsRef = useRef(new Set<string>());
    const scriptImportsRef = useRef(new Map<string, symbol>());
    const createFileNode = useCallback(async (file: File, position: Position, replaceId?: string, expectedScope?: CapturedUserScope) => {
        if (readOnlyRef.current) return null;
        const original = replaceId ? nodesRef.current.find((node) => node.id === replaceId) : undefined;
        if (replaceId && (!original || activeUploadsRef.current.has(replaceId))) return null;
        const id = replaceId || `upload-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            expectedScope,
            mounted: () => mountedRef.current,
        });
        activeUploadsRef.current.add(id);
        const progress = startUploadStatus(replaceId ? "替换文件" : "上传文件", "读取文件信息", 3);
        try {
            const placeholder = await createFileUploadPlaceholder(id, file, position);
            if (!guard.alive()) return null;
            const uploadPlaceholder = placeholder.type === CanvasNodeType.Image || placeholder.type === CanvasNodeType.Video || placeholder.type === CanvasNodeType.Audio
                ? { ...placeholder, metadata: mediaResultMetadata("upload", placeholder.metadata) }
                : placeholder;
            setNodes((current) => replaceId ? current.map((item) => item.id === id ? {
                ...item, width: uploadPlaceholder.width, height: uploadPlaceholder.height,
                metadata: mediaResultMetadata("upload", { ...item.metadata, fileUpload: "uploading", fileUploadProgress: undefined, status: undefined, size: undefined, errorDetails: undefined }),
            } : item) : [...current, uploadPlaceholder]);
            selectInsertedNode(id, "close");
            let lastPercent: number | undefined;
            const onProgress = (loaded: number, total: number) => {
                if (!guard.alive()) return;
                const percent = uploadPercent(loaded, total);
                if (percent === undefined || percent === lastPercent) return;
                lastPercent = percent;
                setNodes((current) => current.map((item) => item.id === id ? { ...item, metadata: { ...item.metadata, fileUploadProgress: percent } } : item));
                progress.update(percent === 100 ? "文件已传输，正在保存与处理" : `已上传 ${percent}%`, 2);
            };
            const localRuntime = isLocalRuntimeMode();
            progress.update(localRuntime ? "保存文件到本地资源目录" : "上传文件并同步资源", 2);
            let metadata: CanvasNodeData["metadata"];
            if (placeholder.type === CanvasNodeType.Image) {
                metadata = imageMetadata(await uploadImage(file, onProgress, guard.expectedScope));
            } else if (placeholder.type === CanvasNodeType.Text) {
                const content = await readTextUploadFile(file);
                if (!guard.alive()) return null;
                const uploaded = await uploadMediaFile(file, "file", onProgress, guard.expectedScope);
                metadata = { content, prompt: content, storageKey: uploaded.storageKey, mimeType: uploaded.mimeType || file.type || "text/plain", bytes: uploaded.bytes, status: "success" };
            } else {
                const media = await uploadMediaFile(file, placeholder.type === CanvasNodeType.Video ? "video" : "audio", onProgress, guard.expectedScope);
                metadata = placeholder.type === CanvasNodeType.Video ? videoMetadata(media) : audioMetadata(media);
            }
            if (!guard.alive()) return null;
            progress.update("更新画布节点", 3);
            const currentNode = nodesRef.current.find((item) => item.id === id);
            if (!currentNode) {
                progress.done("上传完成，画布占位已移除");
                return null;
            }
            const node: CanvasNodeData = {
                ...currentNode, type: placeholder.type,
                metadata: mediaResultMetadata("upload", {
                    ...currentNode.metadata, ...metadata,
                    fileUpload: undefined, fileUploadProgress: undefined, errorDetails: undefined,
                    ...(replaceId ? {
                        assetId: undefined, taskId: undefined, freeResize: false,
                        isBatchRoot: undefined, batchRootId: undefined, batchChildIds: undefined,
                        batchFailedCount: undefined, batchUsesReferenceImages: undefined,
                        generationType: undefined, generationResultPlacement: undefined, emotionEdit: undefined,
                        copiedFromNodeId: undefined, versionOfNodeId: undefined,
                        model: undefined, size: undefined, quality: undefined,
                        transparentBackground: undefined, count: undefined, references: undefined,
                        primaryImageId: undefined, imageBatchExpanded: undefined,
                        richText: undefined, composerContent: undefined,
                    } : {}),
                }),
            };
            setNodes((current) => current.map((item) => item.id === id ? { ...item, type: node.type, metadata: node.metadata } : item));
            const persisted = await persistMediaNode(node, guard.expectedScope, guard.signal);
            if (!guard.alive()) return null;
            const browserFallback = Boolean(metadata.storageKey && !resourceIdFromStorageKey(metadata.storageKey));
            // Keep the mode decision from the start of this upload. Runtime
            // hydration can finish while the file is being processed; reading
            // the global mode again here could produce contradictory local and
            // remote messages for one upload.
            const localOnly = browserFallback && localRuntime;
            const remotePending = browserFallback && !localRuntime;
            progress.done(localOnly ? "已保存在本机" : remotePending ? "已保存在本机，等待远端同步" : persisted ? "文件已添加到画布" : "文件已添加，项目资产待重试");
            if (remotePending) message.warning("已保存在本机缓存，资源服务暂不可用；等待远端同步");
            return id;
        } catch (error) {
            if (shouldSuppressOwnedCanvasCallback(error, {
                owner: guard.owner,
                liveCanvasId: canvasIdRef.current,
                expectedScope: guard.expectedScope,
                liveLifetime: lifetime.current(),
                mounted: mountedRef.current,
                signal: guard.signal,
            })) return null;
            const details = error instanceof Error ? error.message : "文件上传失败";
            setNodes((current) => current.map((item) => item.id !== id ? item : original?.metadata?.content ? {
                ...item, width: original.width, height: original.height, metadata: original.metadata,
            } : { ...item, metadata: { ...item.metadata, fileUpload: "error", fileUploadProgress: undefined, errorDetails: details } }));
            progress.fail(details);
            message.error(details);
            return null;
        } finally {
            activeUploadsRef.current.delete(id);
        }
    }, [canvasId, lifetime, message, mountedRef, nodesRef, persistMediaNode, selectInsertedNode, setNodes, startUploadStatus]);

    const createImageAssetNode = useCallback(async (asset: CanvasTrayAsset, position?: Position, expectedScope?: CapturedUserScope) => {
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            expectedScope,
            mounted: () => mountedRef.current,
        });
        try {
            if (asset.kind !== "image") {
                const type = asset.kind === "video" ? CanvasNodeType.Video : asset.kind === "audio" ? CanvasNodeType.Audio : CanvasNodeType.Text;
                const metadata = asset.kind === "text" ? { content: asset.data.content, assetId: asset.id, status: NODE_STATUS_SUCCESS }
                    : mediaResultMetadata("library", { content: asset.data.url, storageKey: asset.data.storageKey, assetId: asset.id, status: NODE_STATUS_SUCCESS, mimeType: asset.data.mimeType, bytes: asset.data.bytes, durationMs: asset.data.durationMs,
                        ...(asset.kind === "video" ? { naturalWidth: asset.data.width, naturalHeight: asset.data.height, hasAudio: asset.data.hasAudio } : {}) });
                const node = { ...createCanvasNode(type, position || getCanvasCenter(), metadata), title: asset.title };
                if (!guard.alive()) return;
                setNodes(current => [...current, node]);
                selectInsertedNode(node.id, "close");
                return;
            }
            let storageKey = asset.data.storageKey;
            let content = storageKey ? await resolveImageUrl(storageKey, asset.data.dataUrl || asset.coverUrl) : asset.data.dataUrl || asset.coverUrl;
            if (!guard.alive()) return;
            if (!content) {
                message.error("素材图片不可用");
                return;
            }
            // Legacy browser assets can still contain data URLs. They are fine
            // for previewing, but the desktop canvas contract rejects inline
            // media so documents stay small and resource cleanup can track
            // references. Promote the bytes before inserting the node.
            if (content.startsWith("data:image/") || !resourceIdFromStorageKey(storageKey || "")) {
                const uploaded = await uploadImage(content, undefined, guard.expectedScope);
                if (!guard.alive()) return;
                content = uploaded.url;
                storageKey = uploaded.storageKey;
            }
            // Canvas persistence intentionally requires an Asset -> Resource
            // pair. Keep that invariant by migrating the legacy library record
            // before the node that references it can be auto-saved.
            if (resourceIdFromStorageKey(storageKey)) {
                await http.put(`/assets/${encodeURIComponent(asset.id)}`, {
                    asset: {
                        ...asset,
                        coverUrl: content,
                        data: { ...asset.data, dataUrl: content, storageKey },
                        updatedAt: new Date().toISOString(),
                    },
                }, { expectedScope: guard.expectedScope, signal: guard.signal });
                if (!guard.alive()) return;
            }
            const size = fitNodeSize(asset.data.width || NODE_DEFAULT_SIZE[CanvasNodeType.Image].width, asset.data.height || NODE_DEFAULT_SIZE[CanvasNodeType.Image].height);
            const center = position || getCanvasCenter();
            const id = `image-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
            const node: CanvasNodeData = {
                id,
                type: CanvasNodeType.Image,
                title: asset.title || "素材图片",
                position: { x: center.x - size.width / 2, y: center.y - size.height / 2 },
                width: size.width,
                height: size.height,
                metadata: mediaResultMetadata("library", {
                    content,
                    storageKey,
                    status: NODE_STATUS_SUCCESS,
                    naturalWidth: asset.data.width,
                    naturalHeight: asset.data.height,
                    bytes: asset.data.bytes || getDataUrlByteSize(content.startsWith("data:") ? content : ""),
                    mimeType: asset.data.mimeType || "image/png",
                    prompt: typeof asset.metadata?.prompt === "string" ? asset.metadata.prompt : asset.title,
                    assetId: asset.id,
                    assetTags: asset.tags || [],
                }),
            };
            setNodes((current) => [...current, node]);
            selectInsertedNode(id, "close");
        } catch (error) {
            if (guard.suppress(error)) return;
            message.error(error instanceof Error ? error.message : "素材图片读取失败");
        }
    }, [canvasId, getCanvasCenter, lifetime, message, mountedRef, selectInsertedNode, setNodes]);

    const createTextNodeFromClipboard = useCallback((text: string, position?: Position) => {
        const trimmed = text.trim();
        if (!trimmed) return false;
        const node = {
            ...createCanvasNode(CanvasNodeType.Text, position || getCanvasCenter(), { content: trimmed, status: NODE_STATUS_SUCCESS }),
            title: trimmed.slice(0, 32) || "剪切板文本",
        };
        setNodes((current) => [...current, node]);
        selectInsertedNode(node.id, "open");
        setContextMenu(null);
        return true;
    }, [getCanvasCenter, selectInsertedNode, setContextMenu, setNodes]);

    const handleUploadRequest = useCallback((nodeId?: string, position?: Position) => {
        if (readOnlyRef.current) return;
        uploadTargetRef.current = { nodeId, position };
        if (!nodeId) {
            setPendingUploadFiles([]);
            setUploadModalOpen(true);
            return;
        }
        const target = nodeId ? nodesRef.current.find((node) => node.id === nodeId) : null;
        if (imageInputRef.current) {
            imageInputRef.current.accept = target?.type === CanvasNodeType.Image
                ? "image/*"
                : target?.type === CanvasNodeType.Video
                  ? "video/*"
                  : target?.type === CanvasNodeType.Audio
                    ? "audio/*,.mp3,.wav"
                    : target?.type === CanvasNodeType.Text || target?.type === CanvasNodeType.Script ? CANVAS_TEXT_UPLOAD_ACCEPT : CANVAS_UPLOAD_ACCEPT;
            imageInputRef.current.multiple = !nodeId;
        }
        imageInputRef.current?.click();
    }, [nodesRef]);

    const handleUploadReferenceRequest = useCallback((targetNodeId: string, position: Position) => {
        uploadTargetRef.current = { referenceToNodeId: targetNodeId, position };
        if (imageInputRef.current) {
            imageInputRef.current.accept = "image/*";
            imageInputRef.current.multiple = true;
        }
        imageInputRef.current?.click();
    }, []);

    const handleUploadFiles = useCallback(async (files: File[]) => {
        if (readOnlyRef.current) return false;
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            mounted: () => mountedRef.current,
        });
        const current = () => guard.alive();
        const uploadTarget = uploadTargetRef.current;
        const supportedFiles = files.filter((file) => uploadTarget?.referenceToNodeId
            ? uploadNodeType(file) === CanvasNodeType.Image
            : Boolean(uploadNodeType(file)));
        if (!supportedFiles.length) {
            message.warning(uploadTarget?.referenceToNodeId ? "请选择图片作为导演台参考素材" : "请选择图片、视频、音频或 DOCX / TXT / Markdown 文档");
            return false;
        }
        const center = uploadTarget?.position || getCanvasCenter();
        const columns = Math.min(BATCH_UPLOAD_COLUMNS, supportedFiles.length);
        const originX = center.x - ((columns - 1) * BATCH_UPLOAD_COLUMN_GAP) / 2;
        const createdIds: string[] = [];
        for (let index = 0; index < supportedFiles.length; index += 1) {
            if (!current()) return false;
            const file = supportedFiles[index];
            const position = {
                x: originX + (index % columns) * BATCH_UPLOAD_COLUMN_GAP,
                y: center.y + Math.floor(index / columns) * BATCH_UPLOAD_ROW_GAP,
            };
            const createdId = await createFileNode(file, position, undefined, guard.expectedScope);
            if (!current()) return false;
            if (createdId) createdIds.push(createdId);
        }
        if (!createdIds.length || !current()) return false;
        let linkedReferenceCount = 0;
        if (uploadTarget?.referenceToNodeId) {
            const linked = connectDirectorReferenceNodes(nodesRef.current, connectionsRef.current, createdIds, uploadTarget.referenceToNodeId, () => `director-reference-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
            linkedReferenceCount = linked.linkedSourceIds.length;
            if (linked.nodes !== nodesRef.current) {
                nodesRef.current = linked.nodes;
                setNodes(linked.nodes);
            }
            if (linked.connections !== connectionsRef.current) {
                connectionsRef.current = linked.connections;
                setConnections(linked.connections);
            }
        }
        if (!current()) return false;
        setSelectedNodeIds(new Set(createdIds));
        setSelectedConnectionId(null);
        setDialogNodeId(null);
        const failedCount = supportedFiles.length - createdIds.length;
        if (uploadTarget?.referenceToNodeId) {
            if (linkedReferenceCount) message.success(`已添加并连接 ${linkedReferenceCount} 张参考图`);
            else message.warning("参考图已上传到画布，但导演节点已不存在；可手动连接素材节点");
        }
        else if (failedCount) message.warning(`已添加 ${createdIds.length} 个文件，${failedCount} 个上传失败`);
        else message.success(`已添加 ${createdIds.length} 个文件到画布`);
        return true;
    }, [canvasId, lifetime, connectionsRef, createFileNode, getCanvasCenter, message, mountedRef, nodesRef, setConnections, setDialogNodeId, setNodes, setSelectedConnectionId, setSelectedNodeIds]);

    // 时间线专用：把本地音视频文件上传为直连媒体（仅时间线作用域，不创建画布节点），返回媒体描述数组。
    const uploadTimelineMedia = useCallback(async (files: File[]): Promise<TimelineDirectMedia[]> => {
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            mounted: () => mountedRef.current,
        });
        const supportedFiles = files.filter((file) => file.type.startsWith("video/") || isAudioFile(file));
        if (!supportedFiles.length) {
            message.warning("请选择视频、MP3 或 WAV 文件");
            return [];
        }
        const created: TimelineDirectMedia[] = [];
        for (const file of supportedFiles) {
            if (!guard.alive()) return [];
            try {
                if (isAudioFile(file)) {
                    const audio = await uploadMediaFile(file, "audio", undefined, guard.expectedScope);
                    if (!guard.alive()) return [];
                    const media: TimelineDirectMedia = {
                        id: `audio-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                        kind: "audio",
                        title: file.name,
                        storageKey: audio.storageKey,
                        url: audio.url,
                        durationMs: audio.durationMs,
                        bytes: audio.bytes,
                        mimeType: audio.mimeType,
                    };
                    media.assetId = await persistTimelineMedia(media, guard.expectedScope, guard.signal);
                    if (!guard.alive()) return [];
                    created.push(media);
                } else {
                    const video = await uploadMediaFile(file, "video", undefined, guard.expectedScope);
                    if (!guard.alive()) return [];
                    const media: TimelineDirectMedia = {
                        id: `video-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                        kind: "video",
                        title: file.name,
                        storageKey: video.storageKey,
                        url: video.url,
                        width: video.width,
                        height: video.height,
                        durationMs: video.durationMs,
                        bytes: video.bytes,
                        mimeType: video.mimeType,
                    };
                    media.assetId = await persistTimelineMedia(media, guard.expectedScope, guard.signal);
                    if (!guard.alive()) return [];
                    created.push(media);
                }
            } catch (error) {
                if (guard.suppress(error)) return [];
                message.error(error instanceof Error ? `素材上传失败：${error.message}` : "素材上传失败");
            }
        }
        if (!guard.alive()) return [];
        if (created.length) message.success(`已上传 ${created.length} 个素材到时间线`);
        return created;
    }, [canvasId, lifetime, message, mountedRef, persistTimelineMedia]);

    // 组装能力闭环：把时间线合成结果（MP4 Blob）上传并创建为新的视频节点放回画布，
    // 复用上传/持久化/选中逻辑，新节点可继续编辑字幕与样式。
    const createVideoNodeFromBlob = useCallback(async (blob: Blob, title: string): Promise<CanvasNodeData | null> => {
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            mounted: () => mountedRef.current,
        });
        const progress = startUploadStatus("合成视频片段", "上传合成结果", 3);
        try {
            const localRuntime = isLocalRuntimeMode();
            progress.update(localRuntime ? "保存合成结果到本地资源目录" : "上传到服务器并同步资源", 2);
            const video = await uploadMediaFile(blob, "video", undefined, guard.expectedScope);
            if (!guard.alive()) return null;
            progress.update("更新画布节点", 3);
            const size = fitNodeSize(video.width || 1280, video.height || 720, VIDEO_NODE_MAX_SIZE.width, VIDEO_NODE_MAX_SIZE.height);
            const center = getCanvasCenter();
            const id = `video-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
            const node = {
                id,
                type: CanvasNodeType.Video,
                title,
                position: { x: center.x - size.width / 2, y: center.y - size.height / 2 },
                width: size.width,
                height: size.height,
                metadata: { ...videoMetadata(video), status: NODE_STATUS_SUCCESS },
            } satisfies CanvasNodeData;
            setNodes((current) => [...current, node]);
            selectInsertedNode(id, "preserve");
            const persisted = await persistMediaNode(node, guard.expectedScope, guard.signal);
            if (!guard.alive()) return null;
            progress.done(persisted ? "已生成新视频片段并加入项目资产" : "已生成新视频片段，项目资产待重试");
            return node;
        } catch (error) {
            if (guard.suppress(error)) return null;
            const details = error instanceof Error ? error.message : "合成视频片段失败";
            progress.fail(details);
            message.error(details);
            return null;
        }
    }, [canvasId, getCanvasCenter, lifetime, message, mountedRef, persistMediaNode, selectInsertedNode, setNodes, startUploadStatus]);

    const replaceNodeMedia = useCallback(async (nodeId: string, file: File, expectedScope?: CapturedUserScope) => {
        if (readOnlyRef.current) return false;
        const currentNode = nodesRef.current.find((node) => node.id === nodeId);
        if (!currentNode || !uploadNodeType(file)) return false;
        if (currentNode.type === CanvasNodeType.Script) {
            if (uploadNodeType(file) !== CanvasNodeType.Text) return false;
            const guard = createOwnedCanvasUploadGuard({ lifetime, canvasId, getLiveCanvasId: () => canvasIdRef.current, expectedScope, mounted: () => mountedRef.current });
            const token = Symbol();
            scriptImportsRef.current.set(nodeId, token);
            const originalComposer = currentNode.metadata?.composerContent;
            const originalPrompt = currentNode.metadata?.prompt;
            try {
                const content = await readTextUploadFile(file);
                if (!content.trim()) throw new Error("文档中没有可导入的文本");
                if (!guard.alive() || readOnlyRef.current) return false;
                const latest = nodesRef.current.find((node) => node.id === nodeId);
                if (!latest) return false;
                if (scriptImportsRef.current.get(nodeId) !== token || latest.metadata?.composerContent !== originalComposer || latest.metadata?.prompt !== originalPrompt) {
                    reportFileError("剧本已更新，未覆盖当前内容");
                    return false;
                }
                setNodes((current) => current.map((node) => node.id === nodeId ? { ...node, metadata: { ...node.metadata, composerContent: content, prompt: content } } : node));
                return true;
            } catch (error) {
                if (guard.alive() && !readOnlyRef.current) reportFileError(error instanceof Error ? error.message : "导入剧本失败，请检查文件");
                return false;
            } finally {
                if (scriptImportsRef.current.get(nodeId) === token) scriptImportsRef.current.delete(nodeId);
            }
        }
        const typedNode = [CanvasNodeType.Image, CanvasNodeType.Video, CanvasNodeType.Audio, CanvasNodeType.Text].includes(currentNode.type as CanvasNodeType);
        if (typedNode && uploadNodeType(file) !== currentNode.type) return false;
        return Boolean(await createFileNode(file, currentNode.position, nodeId, expectedScope));
    }, [canvasId, createFileNode, lifetime, mountedRef, nodesRef, reportFileError, setNodes]);

    const pasteSystemClipboard = useCallback(async (position?: Position, clipboardEvent?: ClipboardEvent | null) => {
        const guard = createOwnedCanvasUploadGuard({
            lifetime,
            canvasId,
            getLiveCanvasId: () => canvasIdRef.current,
            mounted: () => mountedRef.current,
        });
        const isNodeMarker = (value: string) => {
            const trimmed = value.trim();
            return trimmed.startsWith("open-ai-canvas-nodes:") || trimmed.startsWith("open-ai-canvas-nodes-json:");
        };
        const pasteImageFile = async (file: File) => {
            if (!guard.alive()) return false;
            const selected = nodesRef.current.filter((node) => selectedNodeIdsRef.current.has(node.id));
            if (selected.length === 1 && selected[0].type === CanvasNodeType.Image) {
                if (await replaceNodeMedia(selected[0].id, file, guard.expectedScope) && guard.alive()) message.success("已用剪切板图片替换，可撤销恢复");
                return true;
            }
            const inserted = await createFileNode(file, position || getCanvasCenter(), undefined, guard.expectedScope);
            if (inserted && guard.alive()) message.success("已从剪切板添加图片");
            return Boolean(inserted);
        };

        // 1) paste 事件里的图片文件（截图/资源管理器复制）优先。
        const filesFromEvent = clipboardEvent
            ? Array.from(clipboardEvent.clipboardData?.items || [])
                .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
                .map((item) => item.getAsFile())
                .filter((file): file is File => Boolean(file))
            : [];
        if (filesFromEvent.length) return pasteImageFile(filesFromEvent[0]);

        // 2) 若系统文本是节点标记，说明最近一次复制是画布节点，不要再读旧图片。
        const eventText = clipboardEvent?.clipboardData?.getData("text/plain") || "";
        if (isNodeMarker(eventText)) return false;

        // 3) 异步读系统剪贴板：有图片才导入；若文本是节点标记则让位给节点粘贴。
        if (navigator.clipboard?.read) {
            try {
                const items = await navigator.clipboard.read();
                if (!guard.alive()) return false;
                const textItem = items.find((item) => item.types.includes("text/plain"));
                if (textItem) {
                    const textBlob = await textItem.getType("text/plain");
                    const text = await textBlob.text();
                    if (!guard.alive()) return false;
                    if (isNodeMarker(text)) return false;
                }
                const imageItem = items.find((item) => item.types.some((type) => type.startsWith("image/")));
                if (imageItem) {
                    const imageType = imageItem.types.find((type) => type.startsWith("image/"));
                    if (!imageType) return false;
                    const blob = await imageItem.getType(imageType);
                    if (!guard.alive()) return false;
                    return pasteImageFile(new File([blob], "clipboard-image.png", { type: imageType }));
                }
            } catch {
                // 无权限时继续文本分支。
            }
        }

        try {
            const text = eventText || (navigator.clipboard?.readText ? await navigator.clipboard.readText() : "");
            if (!guard.alive()) return false;
            if (isNodeMarker(text)) return false;
            if (createTextNodeFromClipboard(text, position)) {
                message.success("已从剪切板添加文本");
                return true;
            }
        } catch {
            // ignore
        }
        return false;
    }, [canvasId, createFileNode, createTextNodeFromClipboard, getCanvasCenter, lifetime, message, mountedRef, nodesRef, replaceNodeMedia, selectedNodeIdsRef]);

    const handleImageInputChange = useCallback(async (event: ChangeEvent<HTMLInputElement>) => {
        const files = Array.from(event.target.files || []);
        const file = files[0];
        const target = uploadTargetRef.current;
        try {
            if (readOnlyRef.current) return;
            if (!file) return;
            if (!uploadNodeType(file)) {
                reportFileError("请选择 DOCX / TXT / Markdown 文档或支持的媒体文件");
                return;
            }
            if (target?.nodeId) {
                const targetNode = nodesRef.current.find((node) => node.id === target.nodeId);
                const compatible = targetNode && (targetNode.type === uploadNodeType(file)
                    || targetNode.type === CanvasNodeType.Script && uploadNodeType(file) === CanvasNodeType.Text
                    || ![CanvasNodeType.Image, CanvasNodeType.Video, CanvasNodeType.Audio, CanvasNodeType.Text, CanvasNodeType.Script].includes(targetNode.type as CanvasNodeType));
                if (!compatible) {
                    reportFileError(targetNode?.type === CanvasNodeType.Script ? "请选择 DOCX / TXT / Markdown 文档" : "请选择与当前节点相同类型的媒体文件");
                    return;
                }
                await replaceNodeMedia(target.nodeId, file);
                return;
            }
            await handleUploadFiles(files);
        } finally {
            if (uploadTargetRef.current === target) {
                uploadTargetRef.current = null;
                event.target.value = "";
            }
        }
    }, [getCanvasCenter, handleUploadFiles, nodesRef, replaceNodeMedia, reportFileError]);

    const handleDrop = useCallback((event: DragEvent<HTMLDivElement>) => {
        if (readOnlyRef.current) {
            event.preventDefault();
            return;
        }
        if (isBatchTableDragEvent(event)) {
            event.preventDefault();
            fileDragDepthRef.current = 0;
            setFileDropActive(false);
            return;
        }
        event.preventDefault();
        fileDragDepthRef.current = 0;
        setFileDropActive(false);
        const imageAssetId = event.dataTransfer.getData(CANVAS_IMAGE_ASSET_DND_TYPE);
        if (imageAssetId) {
            const asset = useAssetStore.getState().assets.find((item): item is CanvasTrayAsset => ["image", "video", "audio", "text"].includes(item.kind) && item.id === imageAssetId);
            if (!asset) {
                message.warning("素材不存在");
                return;
            }
            void createImageAssetNode(asset, screenToCanvas(event.clientX, event.clientY));
            return;
        }
        const droppedFiles = Array.from(event.dataTransfer.files);
        const files = droppedFiles.filter((item) => uploadNodeType(item));
        if (!files.length) {
            if (droppedFiles.length) reportFileError("请选择图片、视频、音频或 DOCX / TXT / Markdown 文档");
            return;
        }
        const targetElement = event.target instanceof Element ? event.target.closest("[data-node-id]") : null;
        const target = nodesRef.current.find((node) => node.id === targetElement?.getAttribute("data-node-id"));
        if (target?.type === CanvasNodeType.Script && droppedFiles.length > 1) {
            reportFileError("一次只能导入一份剧本文档");
            return;
        }
        if (files.length > 1) {
            uploadTargetRef.current = { position: screenToCanvas(event.clientX, event.clientY) };
            setPendingUploadFiles(files);
            setUploadModalOpen(true);
            return;
        }
        const file = files[0];
        const position = screenToCanvas(event.clientX, event.clientY);
        const compatible = target && (target.type === uploadNodeType(file) || target.type === CanvasNodeType.Script && uploadNodeType(file) === CanvasNodeType.Text);
        if (target && compatible) {
            const expectedScope = captureUserScope();
            void replaceNodeMedia(target.id, file, expectedScope).then((replaced) => {
                if (replaced && userScopeMatches(expectedScope)) message.success(target.type === CanvasNodeType.Script ? "剧本已导入，可撤销恢复" : "媒体已替换，可撤销恢复");
            });
            return;
        }
        void createFileNode(file, position);
    }, [createFileNode, createImageAssetNode, handleUploadFiles, message, nodesRef, replaceNodeMedia, reportFileError, screenToCanvas]);

    const handleFileDragEnter = useCallback((event: DragEvent<HTMLDivElement>) => {
        if (isBatchTableDragEvent(event)) {
            event.preventDefault();
            fileDragDepthRef.current = 0;
            setFileDropActive(false);
            return;
        }
        if (!hasDraggedFiles(event)) return;
        event.preventDefault();
        fileDragDepthRef.current += 1;
        setFileDropActive(true);
    }, []);

    const handleFileDragOver = useCallback((event: DragEvent<HTMLDivElement>) => {
        if (isBatchTableDragEvent(event)) {
            event.preventDefault();
            fileDragDepthRef.current = 0;
            setFileDropActive(false);
            return;
        }
        if (!hasDraggedFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
    }, []);

    const handleFileDragLeave = useCallback((event: DragEvent<HTMLDivElement>) => {
        if (isBatchTableDragEvent(event)) {
            event.preventDefault();
            fileDragDepthRef.current = 0;
            setFileDropActive(false);
            return;
        }
        if (!hasDraggedFiles(event)) return;
        fileDragDepthRef.current = Math.max(0, fileDragDepthRef.current - 1);
        if (fileDragDepthRef.current === 0) setFileDropActive(false);
    }, []);

    const pasteAssistantImage = useCallback((file: File) => {
        const expectedScope = captureUserScope();
        void createFileNode(file, getCanvasCenter(), undefined, expectedScope).then((inserted) => {
            if (inserted && userScopeMatches(expectedScope)) message.success("已从剪切板添加图片");
        });
    }, [createFileNode, getCanvasCenter, message]);

    const openAssetsAtPosition = useCallback((position?: Position) => {
        assetInsertPositionRef.current = position || null;
        setAssetPickerOpen(true);
    }, []);

    const closeAssetPicker = useCallback(() => {
        assetInsertPositionRef.current = null;
        setAssetPickerOpen(false);
    }, []);

    const createAssetPayloadNode = useCallback(async (payload: InsertAssetPayload, center: Position, expectedScope?: CapturedUserScope) => {
        if (payload.kind === "character") {
            const width = 320;
            const height = 260;
            return {
                id: `character-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                type: CanvasNodeType.Text,
                title: payload.title,
                position: { x: center.x - width / 2, y: center.y - height / 2 },
                width,
                height,
                metadata: {
                    workflowKind: "character",
                    characterName: payload.title,
                    characterPrompt: payload.prompt,
                    characterAliases: payload.aliases,
                    characterDefinition: payload.definition,
                    characterCoverUrl: payload.coverUrl,
                    characterVisualStatus: payload.visualStatus,
                    characterVoiceStatus: payload.voiceStatus,
                    characterVoiceName: payload.voiceName,
                    characterVoiceProfile: payload.voiceProfile,
                    characterVoiceInstructions: payload.voiceInstructions,
                    assetId: payload.assetId,
                    status: NODE_STATUS_SUCCESS,
                    fontSize: 14,
                },
            } satisfies CanvasNodeData;
        }
        if (payload.kind === "text") {
            const node = { ...createCanvasNode(CanvasNodeType.Text, center, { content: payload.content, status: NODE_STATUS_SUCCESS, assetId: payload.assetId }), title: payload.content.slice(0, 32) || "Assistant Text" };
            return node;
        }
        if (payload.kind === "audio") {
            const spec = NODE_DEFAULT_SIZE[CanvasNodeType.Audio];
            const id = `audio-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
            return { id, type: CanvasNodeType.Audio, title: payload.title, position: { x: center.x - spec.width / 2, y: center.y - spec.height / 2 }, width: spec.width, height: spec.height, metadata: mediaResultMetadata("library", { content: payload.url, storageKey: payload.storageKey, durationMs: payload.durationMs, bytes: payload.bytes, mimeType: payload.mimeType || "audio/mpeg", assetId: payload.assetId, status: NODE_STATUS_SUCCESS }) } satisfies CanvasNodeData;
        }
        if (payload.kind === "video") {
            const spec = NODE_DEFAULT_SIZE[CanvasNodeType.Video];
            const size = fitNodeSize(payload.width || spec.width, payload.height || spec.height, VIDEO_NODE_MAX_SIZE.width, VIDEO_NODE_MAX_SIZE.height);
            const id = `video-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
            return { id, type: CanvasNodeType.Video, title: payload.title, position: { x: center.x - size.width / 2, y: center.y - size.height / 2 }, width: size.width, height: size.height, metadata: mediaResultMetadata("library", { content: payload.url, storageKey: payload.storageKey, status: NODE_STATUS_SUCCESS, naturalWidth: payload.width, naturalHeight: payload.height, durationMs: payload.durationMs, hasAudio: payload.hasAudio, bytes: payload.bytes, mimeType: payload.mimeType || "video/mp4", assetId: payload.assetId }) } satisfies CanvasNodeData;
        }
        const storedImage = payload.url && !payload.storageKey
            ? { url: payload.url, storageKey: undefined, width: payload.width || 1, height: payload.height || 1, bytes: payload.bytes || 0, mimeType: payload.mimeType || "image/png" }
            : payload.storageKey
                ? { url: payload.dataUrl, storageKey: payload.storageKey, width: payload.width || 1, height: payload.height || 1, bytes: payload.bytes || 0, mimeType: payload.mimeType || "image/png" }
                : await uploadImage(payload.dataUrl, undefined, expectedScope);
        if (expectedScope) assertUserScope(expectedScope);
        const meta = !payload.storageKey && (!payload.width || !payload.height) ? await readImageMeta(storedImage.url) : storedImage;
        if (expectedScope) assertUserScope(expectedScope);
        const size = fitNodeSize(meta.width, meta.height);
        const id = `image-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
        const metadata = storedImage.storageKey
            ? imageMetadata({ ...storedImage, storageKey: storedImage.storageKey, width: meta.width, height: meta.height })
            : { content: storedImage.url, status: NODE_STATUS_SUCCESS, naturalWidth: meta.width, naturalHeight: meta.height, bytes: storedImage.bytes, mimeType: storedImage.mimeType };
        return { id, type: CanvasNodeType.Image, title: payload.title.slice(0, 32) || "Generated Image", position: { x: center.x - size.width / 2, y: center.y - size.height / 2 }, width: size.width, height: size.height, metadata: mediaResultMetadata("library", { ...metadata, prompt: payload.title, assetId: payload.assetId }) } satisfies CanvasNodeData;
    }, []);

    const createAssetPayloadNodes = useCallback(async (payloads: InsertAssetPayload[], origin: Position, expectedScope?: CapturedUserScope) => {
        return Promise.all(payloads.map((payload, index) => createAssetPayloadNode(payload, {
            x: origin.x + (index % BATCH_UPLOAD_COLUMNS) * BATCH_UPLOAD_COLUMN_GAP,
            y: origin.y + Math.floor(index / BATCH_UPLOAD_COLUMNS) * BATCH_UPLOAD_ROW_GAP,
        }, expectedScope)));
    }, [createAssetPayloadNode]);

    const insertAssetPayloads = useCallback(async (payloads: InsertAssetPayload[], origin: Position, successMessage: string, failureMessage: string, expectedScope?: CapturedUserScope): Promise<CanvasNodeData[]> => {
        if (expectedScope) assertUserScope(expectedScope);
        const owner = lifetime.capture(canvasId);
        let created: CanvasNodeData[] = [];
        try {
            const status = await runOwnedCanvasCreatedNodes({
                owner,
                getLiveCanvasId: () => canvasIdRef.current,
                getLiveLifetime: () => lifetime.current(),
                create: async () => {
                    if (expectedScope) assertUserScope(expectedScope);
                    created = await createAssetPayloadNodes(payloads, origin, expectedScope);
                    return created;
                },
                apply: (nodes) => {
                    setNodes((current) => [...current, ...nodes]);
                    setSelectedNodeIds(new Set(nodes.map((node) => node.id)));
                    setSelectedConnectionId(null);
                    setDialogNodeId(null);
                    message.success(successMessage);
                },
            });
            return status === "committed" ? created : [];
        } catch (error) {
            if (!lifetime.matches(owner, canvasIdRef.current) || isUserScopeAbandonedError(error) || (expectedScope && !userScopeMatches(expectedScope))) return [];
            message.error(error instanceof Error ? error.message : failureMessage);
            throw error;
        }
    }, [canvasId, createAssetPayloadNodes, lifetime, message, setDialogNodeId, setNodes, setSelectedConnectionId, setSelectedNodeIds]);

    const handleAssetsInsert = useCallback(async (payloads: InsertAssetPayload[], expectedScope?: CapturedUserScope): Promise<CanvasNodeData[]> => {
        const origin = assetInsertPositionRef.current || getCanvasCenter();
        return insertAssetPayloads(payloads, origin, `已插入 ${payloads.length} 项素材`, "素材插入失败", expectedScope);
    }, [getCanvasCenter, insertAssetPayloads]);

    const handleProjectAssetsInsert = useCallback(async (payloads: InsertAssetPayload[], position?: Position, expectedScope?: CapturedUserScope): Promise<CanvasNodeData[]> => {
        const origin = position || getCanvasCenter();
        return insertAssetPayloads(payloads, origin, `已引入 ${payloads.length} 项项目资产`, "项目资产引入失败", expectedScope);
    }, [getCanvasCenter, insertAssetPayloads]);

    const handleImportUrl = useCallback(async (url: string, kind: "image" | "video" | "audio") => {
        const guard = createOwnedCanvasUploadGuard({ lifetime, canvasId, getLiveCanvasId: () => canvasIdRef.current, mounted: () => mountedRef.current });
        const input = JSON.stringify([canvasId, url, kind, guard.expectedScope]);
        if (urlImportRef.current?.input !== input) urlImportRef.current = { input, key: crypto.randomUUID() };
        const resource = await importResourceFromUrl(url, kind, { hostCanvasKey: canvasId, expectedScope: guard.expectedScope, idempotencyKey: urlImportRef.current.key });
        if (!guard.alive()) return false;
        const media = { url: resourceFileUrl(resource.id), storageKey: `resource:${resource.id}`, title: kind === "image" ? "链接图片" : kind === "video" ? "链接视频" : "链接音频", width: resource.width, height: resource.height, durationMs: resource.durationMs, bytes: resource.size, mimeType: resource.mimeType };
        const payload: InsertAssetPayload = kind === "image" ? { kind, ...media, dataUrl: media.url } : { kind, ...media };
        const result = await insertAssetPayloads([payload], uploadTargetRef.current?.position || getCanvasCenter(), "已导入在线素材", "在线素材导入失败", guard.expectedScope);
        if (!guard.alive() || !result.length) return false;
        urlImportRef.current = null;
        return true;
    }, [canvasId, getCanvasCenter, insertAssetPayloads, lifetime, mountedRef]);

    return {
        assetPickerOpen,
        closeAssetPicker,
        createVideoNodeFromBlob,
        createAssetPayloadNode,
        createAssetPayloadNodes,
        createImageAssetNode,
        fileDropActive,
        handleAssetsInsert,
        handleDrop,
        handleFileDragEnter,
        handleFileDragLeave,
        handleFileDragOver,
        handleImageInputChange,
        handleProjectAssetsInsert,
        handleUploadFiles,
        handleUploadRequest,
        uploadModalOpen,
        pendingUploadFiles,
        closeUploadModal: () => setUploadModalOpen(false),
        handleImportUrl,
        handleUploadReferenceRequest,
        imageInputRef,
        openAssetsAtPosition,
        pasteAssistantImage,
        pasteSystemClipboard,
        replaceNodeMedia,
        createFileNode,
        startUploadStatus,
        uploadStatus,
        uploadTimelineMedia,
    };
}

function hasDraggedFiles(event: DragEvent<HTMLElement>) {
    return Array.from(event.dataTransfer.types).includes("Files");
}

