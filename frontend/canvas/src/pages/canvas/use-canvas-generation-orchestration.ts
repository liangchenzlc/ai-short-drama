import { useCallback, useEffect, useRef, type Dispatch, type SetStateAction } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { nanoid } from "nanoid";

import { persistCanvasDocument } from "@/services/local-workspace-repository";
import { cancelGenerationTask, createGenerationTask, resumeGenerationTask, type GenerationTask } from "@/services/api/task-center";
import type { CanvasUpscaleSettings } from "@/lib/canvas/canvasTopaz";
import { createCanvasNode } from "@/lib/canvas/canvas-project-domain";
import { captureUserScope, userScopeMatches } from "@/lib/user-scope-guard";
import { ensureCanvasNodeAsset } from "@/services/project-asset-sync";
import type { Skill } from "@/services/api/skills";
import { useAssetStore, type Asset } from "@/stores/use-asset-store";
import { useCanvasStore } from "@/stores/canvas/use-canvas-store";
import { useEffectiveConfig } from "@/stores/use-config-store";
import { CanvasNodeType, type CanvasConnection, type CanvasNodeData, type CanvasVideoFinalResolution, type Position } from "@/types/canvas";

import {
    createImageNodeFromTextSource,
    createInsertingHistoryGate,
    rebaseInsertedCanvasNode,
    reconcileImageBatchRootNodes,
    runImageBatchChildRetry,
    runOwnedCanvasHistoryInsert,
    selectRetryableImageBatchChildren,
} from "./canvas-generation-orchestration";
import { readOwnedCanvasNodes, useCanvasOwnerLifetime } from "./canvas-owner-epoch";
import { useCanvasBatchTable } from "./use-canvas-batch-table";
import { useCanvasGeneration } from "./use-canvas-generation";
import { useCanvasGenerationBatches } from "./use-canvas-generation-batches";
import { useCanvasGenerationExecutor } from "./use-canvas-generation-executor";
import { useCanvasGenerationRetry } from "./use-canvas-generation-retry";
import { useCanvasStoryboard } from "./use-canvas-storyboard";

type UseCanvasGenerationOrchestrationOptions = {
    projectId: string;
    /** 生成任务查询与 live 绑定：短剧关闭时为空。 */
    /** 执行器 / 重试 / 历史插入的素材归属，沿用当前画布项目 id。 */
    projectLoaded: boolean;
    localOnly: boolean;
    addedSkills: Skill[];
    assets: Asset[];
    nodes: CanvasNodeData[];
    connections: CanvasConnection[];
    nodesRef: { current: CanvasNodeData[] };
    connectionsRef: { current: CanvasConnection[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
    setConnections: Dispatch<SetStateAction<CanvasConnection[]>>;
    setSelectedNodeIds: Dispatch<SetStateAction<Set<string>>>;
    setSelectedConnectionId: Dispatch<SetStateAction<string | null>>;
    setDialogNodeId: Dispatch<SetStateAction<string | null>>;
    setGenerationHistoryOpen: Dispatch<SetStateAction<boolean>>;
    getCanvasCenter: () => Position;
    keepConnectedNodeVisible: (node: CanvasNodeData, sourceNodeId: string) => void;
};

export function useCanvasGenerationOrchestration({
    projectId,
    projectLoaded,
    localOnly,
    addedSkills,
    assets,
    nodes,
    connections,
    nodesRef,
    connectionsRef,
    setNodes,
    setConnections,
    setSelectedNodeIds,
    setSelectedConnectionId,
    setDialogNodeId,
    setGenerationHistoryOpen,
    getCanvasCenter,
    keepConnectedNodeVisible,
}: UseCanvasGenerationOrchestrationOptions) {
    const { message, modal } = App.useApp();
    const queryClient = useQueryClient();
    const effectiveConfig = useEffectiveConfig();
    const insertingHistory = useRef(createInsertingHistoryGate());
    const projectIdRef = useRef(projectId);
    projectIdRef.current = projectId;
    const { lifetime } = useCanvasOwnerLifetime(projectId);

    const {
        autoDownloadErrors,
        clearAutoDownloadErrors,
        retryAutoDownload,
        applyGenerationTaskResult,
        bindGenerationTask,
        finishGenerationRequest,
        openNodeTaskDetails,
        retrieveTaskResult,
        retrievingTaskId,
        retrievalFeedback,
        runningNodeId,
        setRunningNodeId,
        setTaskDetail,
        startGenerationRequest,
        taskDetail,
        taskDetailLoading,
        taskDetailError,
        taskDetailLogs,
    } = useCanvasGeneration({
        projectId,

        projectLoaded,
        nodes,
        nodesRef,
        setNodes,
    });

    const handleGenerateNode = useCanvasGenerationExecutor({
        projectId,
            addedSkills,
        assets,
        nodesRef,
        connectionsRef,
        setNodes,
        setConnections,
        setSelectedNodeIds,
        setSelectedConnectionId,
        setDialogNodeId,
        setRunningNodeId,
        startGenerationRequest,
        finishGenerationRequest,
        bindGenerationTask,
        applyGenerationTaskResult,
    });

    const { enqueueGenerationBatch, retryFailedBatchItems, stopRemainingBatchItems } = useCanvasGenerationBatches({
        projectId,
        projectLoaded,
        nodes,
        nodesRef,
        setNodes,
        handleGenerateNode,
    });

    const {
        addReferenceColumn: addBatchReferenceColumn,
        addRow: addBatchRow,
        fillRowsFromConnections,
        generateRows: generateBatchRows,
        moveReferenceCell: moveBatchReferenceCell,
        patchTable: patchBatchTable,
        removeReferenceColumn: removeBatchReferenceColumn,
        removeRow: removeBatchRow,
        reorderReferenceColumns: reorderBatchReferenceColumns,
        syncRowsFromConnections,
        updateRow: updateBatchRow,
    } = useCanvasBatchTable({
        nodesRef,
        connectionsRef,
        setNodes,
        setConnections,
        setSelectedNodeIds,
        enqueueGenerationBatch,
    });

    useEffect(() => {
        if (!projectLoaded) return;
        nodesRef.current.filter((node) => node.type === CanvasNodeType.BatchTable).forEach((node) => {
            syncRowsFromConnections(node.id, true);
        });
    }, [connections, nodesRef, projectLoaded, setNodes, syncRowsFromConnections]);

    const {
        addScriptRow,
        createAndGenerateScriptVideos,
        createScriptActionBoards,
        createScriptImageNodes,
        createScriptVideoNodes,
        generateScriptImages,
        generateScriptRows,
        generateScriptVideos,
        removeScriptRow,
        replaceScriptRows,
        updateScriptRow,
        updateScriptRows,
    } = useCanvasStoryboard({
        projectId,
        addedSkills,
        nodesRef,
        connectionsRef,
        setNodes,
        setConnections,
        setSelectedNodeIds,
        enqueueGenerationBatch,
    });

    const handleRetryNode = useCanvasGenerationRetry({
        projectId,
            addedSkills,
        assets,
        nodesRef,
        connectionsRef,
        setNodes,
        setRunningNodeId,
        startGenerationRequest,
        finishGenerationRequest,
        bindGenerationTask,
        applyGenerationTaskResult,
    });

    const cancelCanvasTask = useCallback(
        (task: GenerationTask) => {
            modal.confirm({
                title: "取消生成任务？",
                content: task.operation === "upscale" ? "取消会停止本地任务；fal 已受理的请求仍可能计费。" : localOnly ? "任务会立即停止本地执行。" : "任务会立即停止本地执行；如果已经提交到上游，系统会继续核对取消结果和积分状态。",
                okText: "取消任务",
                okButtonProps: { danger: true },
                cancelText: "继续等待",
                onOk: async () => {
                    try {
                        const next = await cancelGenerationTask(task.id);
                        const node = nodesRef.current.find((item) => item.metadata?.taskId === task.id);
                        if (node) bindGenerationTask(node.id, next);
                        setTaskDetail((current) => (current?.id === task.id ? next : current));
                        await queryClient.invalidateQueries({ queryKey: ["canvas-active-tasks", projectId] });
                        message.success(next.status === "cancelled" ? "任务已取消" : "已请求取消");
                    } catch (error) {
                        message.error(error instanceof Error ? error.message : "取消任务失败");
                    }
                },
            });
        },
        [bindGenerationTask, localOnly, message, modal, nodesRef, projectId, queryClient, setTaskDetail],
    );

    const resumeDerivedMedia = useCallback(async (task: GenerationTask) => {
        const scope = captureUserScope();
        const owner = lifetime.capture(projectId);
        try {
            const next = await resumeGenerationTask(task.id, scope);
            if (!userScopeMatches(scope) || !lifetime.matches(owner, projectIdRef.current)) return;
            const node = nodesRef.current.find((item) => item.metadata?.taskId === task.id);
            if (node) bindGenerationTask(node.id, next);
            setTaskDetail((current) => current?.id === task.id ? next : current);
            void queryClient.invalidateQueries({ queryKey: ["canvas-active-tasks", projectId] });
        } catch (error) {
            if (userScopeMatches(scope) && lifetime.matches(owner, projectIdRef.current)) {
                message.error(error instanceof Error ? error.message : "无法继续原任务");
            }
        }
    }, [bindGenerationTask, lifetime, message, nodesRef, projectId, queryClient, setTaskDetail]);

    const insertGenerationHistoryTask = useCallback(
        async (task: GenerationTask) => {
            if (!insertingHistory.current.tryEnter()) return;
            const owner = lifetime.capture(projectId);
            try {
                await runOwnedCanvasHistoryInsert({
                    owner,
                    getLiveCanvasId: () => projectIdRef.current,
                    getLiveLifetime: () => lifetime.current(),
                    task,
                    projectId: owner.canvasId,
                                    center: getCanvasCenter(),
                    nodes: nodesRef.current,
                    assets: useAssetStore.getState().assets,
                    readLiveNodes: () => readOwnedCanvasNodes({
                        owner,
                        liveCanvasId: projectIdRef.current,
                        liveLifetime: lifetime.current(),
                        pageNodes: nodesRef.current,
                        storedNodes: useCanvasStore.getState().openProject(owner.canvasId)?.nodes,
                    }),
                    persist: (persisted) => persistCanvasDocument(owner.canvasId, { nodes: persisted }),
                    ensureAsset: (item) => ensureCanvasNodeAsset({ canvasId: owner.canvasId, node: item, source: "canvas-generation", taskId: task.id }),
                    onCommit: (node) => {
                        setNodes((current) => rebaseInsertedCanvasNode(current, node));
                        setSelectedNodeIds(new Set([node.id]));
                        setGenerationHistoryOpen(false);
                        message.success("已从生成历史插入到画布");
                    },
                });
            } finally {
                insertingHistory.current.exit();
            }
        },
        [getCanvasCenter, lifetime, message, nodesRef, projectId, setGenerationHistoryOpen, setNodes, setSelectedNodeIds],
    );

    const reconcileImageBatchRootNode = useCallback(
        (rootId: string) => {
            setNodes((current) => reconcileImageBatchRootNodes(rootId, current));
        },
        [setNodes],
    );

    const retryImageBatchChildren = useCallback(
        (rootId: string, children: CanvasNodeData[]) => {
            const { retryable, blocked } = selectRetryableImageBatchChildren(children);
            if (blocked) message.warning("部分图片需要先处理失败原因，请打开对应节点查看");
            if (!retryable.length) return;
            void runImageBatchChildRetry({
                rootId,
                children: retryable,
                retry: handleRetryNode,
                setNodes,
                reconcile: reconcileImageBatchRootNode,
            });
        },
        [handleRetryNode, message, reconcileImageBatchRootNode, setNodes],
    );

    const generateImageFromTextNode = useCallback(
        (node: CanvasNodeData) => {
            const created = createImageNodeFromTextSource({
                sourceId: node.id,
                prompt: node.metadata?.content || node.metadata?.prompt || "",
                nodes: nodesRef.current,
                connections: connectionsRef.current,
                config: effectiveConfig,
                connectionId: nanoid(),
            });
            if (!created.ok) {
                if (created.reason === "empty-prompt") message.warning("文本节点为空，无法生图");
                return;
            }
            nodesRef.current = created.nextNodes;
            connectionsRef.current = created.nextConnections;
            setNodes(created.nextNodes);
            setConnections(created.nextConnections);
            setSelectedNodeIds(new Set([created.imageNode.id]));
            setSelectedConnectionId(null);
            setDialogNodeId(created.imageNode.id);
        },
        [connectionsRef, effectiveConfig, message, nodesRef, setConnections, setDialogNodeId, setNodes, setSelectedConnectionId, setSelectedNodeIds],
    );

    const generateDerivedMedia = useCallback(async (sources: CanvasNodeData[], options: CanvasUpscaleSettings | { resolution: CanvasVideoFinalResolution }) => {
        const owner = lifetime.capture(projectId);
        const scope = captureUserScope();
        const operation = "resolution" in options ? "draft_to_final" : "upscale";
        const items = sources.flatMap((source) => {
            if (source.type !== CanvasNodeType.Image && source.type !== CanvasNodeType.Video) return [];
            const mode = source.type === CanvasNodeType.Video ? CanvasNodeType.Video : CanvasNodeType.Image;
            const modelId = "resolution" in options ? source.metadata?.videoDraftInfo?.modelId : options.modelIds[mode];
            if (!modelId) return [];
            const suffix = "resolution" in options ? `${options.resolution.toUpperCase()} 成片` : `${options.scale}× 超分`;
            const config = "resolution" in options ? { vquality: options.resolution, videoReturnLastFrame: source.metadata?.videoReturnLastFrame } : {
                scale: options.scale, outputFormat: mode === "image" ? options.imageFormat : "mp4",
            };
            const prompt = "resolution" in options ? source.metadata?.prompt || "样片转成片" : "AI 超分";
            const clientOperationId = nanoid();
            const child = createCanvasNode(mode, { x: source.position.x + source.width + 96, y: source.position.y }, {
                prompt, derivedMediaOperation: operation, status: "loading", taskClientOperationId: clientOperationId,
                ...("resolution" in options ? { vquality: options.resolution } : {}),
            });
            child.title = `${source.title} · ${suffix}`;
            return [{ child, source, request: {
                projectId, type: `canvas_${mode}`, operation, prompt, logicalModelId: modelId,
                input: { mode, prompt, config, metadata: { nodeId: child.id, sourceNodeId: source.id, clientOperationId,
                    ...("resolution" in options ? { videoDraftSourceTaskId: source.metadata?.taskId } : {}),
                } },
            } }];
        });
        if (!items.length) return;
        nodesRef.current = [...nodesRef.current, ...items.map(({ child }) => child)];
        connectionsRef.current = [...connectionsRef.current, ...items.map(({ source, child }) => ({ id: nanoid(), fromNodeId: source.id, toNodeId: child.id }))];
        setNodes(nodesRef.current);
        setConnections(connectionsRef.current);
        setSelectedNodeIds(new Set(items.map(({ child }) => child.id)));
        if (items.length === 1) keepConnectedNodeVisible(items[0].child, items[0].source.id);
        setSelectedConnectionId(null);
        setDialogNodeId(null);
        const isCurrent = () => lifetime.matches(owner, projectIdRef.current) && userScopeMatches(scope);
        for (const { child, request } of items) {
            if (!isCurrent()) return;
            try {
                const task = await createGenerationTask(request, { expectedScope: scope });
                if (isCurrent()) bindGenerationTask(child.id, task);
            } catch (error) {
                if (!isCurrent()) return;
                const errorDetails = error instanceof Error ? error.message : "无法创建派生任务";
                setNodes((current) => current.map((node) => node.id === child.id && !node.metadata?.taskId
                    ? { ...node, metadata: { ...node.metadata, status: "error", taskStatus: undefined, errorDetails } } : node));
                message.error(errorDetails);
            }
        }
    }, [bindGenerationTask, connectionsRef, keepConnectedNodeVisible, lifetime, message, nodesRef, projectId, setConnections, setDialogNodeId, setNodes, setSelectedConnectionId, setSelectedNodeIds]);

    return {
        autoDownloadErrors,
        clearAutoDownloadErrors,
        retryAutoDownload,
        applyGenerationTaskResult,
        bindGenerationTask,
        finishGenerationRequest,
        openNodeTaskDetails,
        retrieveTaskResult,
        retrievingTaskId,
        retrievalFeedback,
        runningNodeId,
        setRunningNodeId,
        setTaskDetail,
        startGenerationRequest,
        taskDetail,
        taskDetailLoading,
        taskDetailError,
        taskDetailLogs,
        handleGenerateNode,
        handleRetryNode,
        generateDerivedMedia,
        cancelCanvasTask,
        resumeDerivedMedia,
        insertGenerationHistoryTask,
        enqueueGenerationBatch,
        retryFailedBatchItems,
        stopRemainingBatchItems,
        addBatchReferenceColumn,
        addBatchRow,
        fillRowsFromConnections,
        generateBatchRows,
        moveBatchReferenceCell,
        patchBatchTable,
        removeBatchReferenceColumn,
        removeBatchRow,
        reorderBatchReferenceColumns,
        syncRowsFromConnections,
        updateBatchRow,
        addScriptRow,
        createAndGenerateScriptVideos,
        createScriptActionBoards,
        createScriptImageNodes,
        createScriptVideoNodes,
        generateScriptImages,
        generateScriptRows,
        generateScriptVideos,
        removeScriptRow,
        replaceScriptRows,
        updateScriptRow,
        updateScriptRows,
        reconcileImageBatchRootNode,
        retryImageBatchChildren,
        generateImageFromTextNode,
    };
}
