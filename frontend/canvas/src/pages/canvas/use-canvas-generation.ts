import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";

import { generationTaskCanReloadResource, generationTaskInput, generationTaskNodeId } from "@/lib/canvas/canvas-generation-task-sync";
import { autoDownloadCanvasTask, claimCanvasAutoDownload, createCanvasAutoDownloadTracker, type CanvasAutoDownloadFailure, type ConfirmedCanvasOutput } from "@/lib/canvas/canvasAutoDownload";
import { bindBackendCanvasGenerationResult, CanvasGenerationDurableAckError, isCanvasGenerationDurableAckError, type CanvasGenerationBindingStatus } from "@/services/canvas-generation-consumer";
import { captureUserScope, isUserScopeAbandonedError, userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { canvasConfigGenerationState, canvasNodeDisplaysTaskOutput, canvasNodeHasDeliveredTaskResult, canvasRecoveryTaskForNode, canvasRetrievedTaskTarget, canvasTaskCanUpdateNode } from "@/services/host-generation-admission";
import { ensureCanvasNodeAsset, retryCanvasAssetSyncAfterRateLimit } from "@/services/project-asset-sync";
import { listGenerationTasks, queryFailedVideoProviderTask, subscribeGenerationTasks, type GenerationTask } from "@/services/api/task-center";
import { useTaskDetails } from "@/hooks/use-task-details";
import { CanvasNodeType, type CanvasNodeData } from "@/types/canvas";
import { useCanvasStore } from "@/stores/canvas/use-canvas-store";
import { isLocalWorkspaceMode } from "@/services/workspace-mode";
import { isDepthCaptureResultNode } from "@/lib/canvas/canvas-depth-capture";
import { generationTaskMetadata } from "@/lib/canvas/canvas-project-generation";
import { generationFailureMetadata } from "@/lib/generation-error";
import { canvasTaskFailureMetadata } from "./canvas-generation-failure";
import { runGenerationConsumer } from "@/services/generation-consumer-lifecycle";
import { consumeCanvasGenerationContinuation } from "./use-canvas-operation-history";
import { resourceFileUrl, resourceIdFromStorageKey } from "@/services/api/resources";
import { http } from "@/services/api/request";
import { downloadOwnedOrBrowserMedia } from "@/services/desktop-media-save";
import { useConfigStore } from "@/stores/use-config-store";
import { subscribeUserScope } from "@/lib/user-scope";
import { attachNodeEffectKey } from "@/services/generation-task-materializer";

type CanvasGenerationRequest = {
    targetNodeId: string;
    originNodeId: string;
    runningNodeId: string;
    controller: AbortController;
    scope: CapturedUserScope;
};

type ScopedAutoDownloadFailure = CanvasAutoDownloadFailure & { scope: CapturedUserScope };

type UseCanvasGenerationOptions = {
    projectId: string;
    projectLoaded: boolean;
    nodes: CanvasNodeData[];
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
};

const NODE_STATUS_LOADING = "loading" as const;
const NODE_STATUS_SUCCESS = "success" as const;
const NODE_STATUS_ERROR = "error" as const;

export function subscribeCanvasGenerationRecoveryTasks(ids: readonly string[], listener: (task: GenerationTask) => void, subscribe: (ids: readonly string[], listener: (task: GenerationTask) => void) => () => void = subscribeGenerationTasks) {
    return subscribe(Array.from(new Set(ids)), listener);
}

export type CanvasGenerationRecoveryContext = {
    projectId: string;
    controller: AbortController;
    signal: AbortSignal;
    isCurrentProject: () => boolean;
};

export function createCanvasGenerationRecoveryCoordinator() {
    let active:
        | {
              token: symbol;
              controller: AbortController;
          }
        | undefined;
    let transitionTail = Promise.resolve();

    return {
        switchProject(projectId: string, operation: (context: CanvasGenerationRecoveryContext) => Promise<void>) {
            active?.controller.abort();
            const token = Symbol(projectId);
            const controller = new AbortController();
            const previousTail = transitionTail;
            const settled = previousTail.then(async () => {
                if (controller.signal.aborted) throw new DOMException("The operation was aborted", "AbortError");
                await operation({
                    projectId,
                    controller,
                    signal: controller.signal,
                    isCurrentProject: () => active?.token === token && !controller.signal.aborted,
                });
            });
            active = { token, controller };
            transitionTail = settled.then(
                () => undefined,
                () => undefined,
            );
            return settled;
        },
        async abortAndDrain() {
            active?.controller.abort();
            active = undefined;
            await transitionTail;
        },
    };
}

export async function recoverCanvasGenerationTaskNode(input: {
    projectId: string;
    node: CanvasNodeData;
    completed: GenerationTask;
    continuationOnly: boolean;
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
    applyGenerationTaskResult: (nodeId: string, task: GenerationTask) => Promise<void>;
    signal: AbortSignal;
    isCurrentProject?: () => boolean;
    consumeContinuation?: typeof consumeCanvasGenerationContinuation;
}) {
    const isCurrentProject = () => !input.signal.aborted && (input.isCurrentProject?.() ?? true);
    if (!isCurrentProject()) return;
    const consumeContinuation = input.consumeContinuation ?? consumeCanvasGenerationContinuation;
    const recoveryBaseNodes = useCanvasStore.getState().projects.find((project) => project.id === input.projectId)?.nodes ?? input.nodesRef.current;
    try {
        if (input.completed.projectId && input.completed.projectId !== input.projectId) throw new Error("生成任务不属于当前画布");
        if (!isCurrentProject()) return;
        const failed = input.completed.status === "failed" || input.completed.status === "cancelled";
        const delivered = input.completed.outputs?.some((output) => output.materializedAssetId);
        const currentNode = input.nodesRef.current.find((item) => item.id === input.node.id) ?? input.node;
        if (failed && !delivered && !canvasNodeHasDeliveredTaskResult(currentNode, input.completed.id)) {
            throw new Error(input.completed.error || (input.completed.status === "cancelled" ? "任务已取消" : "任务失败"));
        }
        if (!input.continuationOnly && (!failed || delivered)) {
            if (!isCurrentProject()) return;
            await input.applyGenerationTaskResult(input.node.id, input.completed);
        }
        if (failed) return;
        if (!isCurrentProject()) return;
        const continuation = input.nodesRef.current.find((item) => item.id === input.node.id)?.metadata?.agentGenerationContinuation ?? input.node.metadata?.agentGenerationContinuation;
        if (continuation?.status === "pending" && continuation.taskId === input.completed.id) {
            await consumeContinuation(
                input.completed,
                continuation,
                (nextContinuation) => {
                    if (!isCurrentProject()) return;
                    input.setNodes((current) =>
                        current.map((item) =>
                            item.id === input.node.id
                                ? {
                                      ...item,
                                      metadata: {
                                          ...item.metadata,
                                          agentGenerationContinuation: nextContinuation,
                                          ...(nextContinuation.effectKey
                                              ? {
                                                    generationEffectKeys: Array.from(new Set([...(item.metadata?.generationEffectKeys || []), nextContinuation.effectKey])),
                                                }
                                              : {}),
                                      },
                                  }
                                : item,
                        ),
                    );
                },
                { projectId: input.projectId, nodeId: input.node.id, previousNodes: recoveryBaseNodes, nodesRef: input.nodesRef, setNodes: input.setNodes },
                input.signal,
            );
        }
    } catch (error) {
        if (!isCurrentProject() || (error instanceof Error && error.name === "AbortError")) return;
        if (isCanvasGenerationDurableAckError(error)) return;
        const failure = canvasTaskFailureMetadata(input.completed, input.nodesRef.current.find((item) => item.id === input.node.id)?.metadata || input.node.metadata, error);
        input.setNodes((current) =>
            current.map((item) =>
                item.id === input.node.id
                    ? {
                          ...item,
                          metadata: {
                              ...item.metadata,
                              status: input.continuationOnly ? item.metadata?.status : canvasNodeHasDeliveredTaskResult(item, input.completed.id) ? NODE_STATUS_SUCCESS : NODE_STATUS_ERROR,
                              ...(input.continuationOnly ? {} : failure),
                              ...(item.metadata?.agentGenerationContinuation?.status === "pending"
                                  ? {
                                        agentGenerationContinuation: { ...item.metadata.agentGenerationContinuation, status: "failed" as const },
                                    }
                                  : {}),
                          },
                      }
                    : item,
            ),
        );
    }
}

export function useCanvasGeneration({ projectId, projectLoaded, nodes, nodesRef, setNodes }: UseCanvasGenerationOptions) {
    const { message } = App.useApp();
    const queryClient = useQueryClient();
    const generationRequestsRef = useRef(new Map<string, CanvasGenerationRequest>());
    const recoveringTaskIdsRef = useRef(new Set<string>());
    const autoSavedTaskIdsRef = useRef(new Set<string>());
    const autoDownloadTrackerRef = useRef(createCanvasAutoDownloadTracker());
    const consumerControllerRef = useRef(new AbortController());
    const recoveryCoordinatorRef = useRef<ReturnType<typeof createCanvasGenerationRecoveryCoordinator> | null>(null);
    if (!recoveryCoordinatorRef.current) recoveryCoordinatorRef.current = createCanvasGenerationRecoveryCoordinator();
    const [runningNodeId, setRunningNodeId] = useState<string | null>(null);
    const [taskDetail, setTaskDetail] = useState<GenerationTask | null>(null);
    const [autoDownloadErrors, setAutoDownloadErrors] = useState<ScopedAutoDownloadFailure[]>([]);
    const [retrievingTaskId, setRetrievingTaskId] = useState<string | null>(null);
    const [retrievalFeedback, setRetrievalFeedback] = useState<{ taskId: string; text: string } | null>(null);
    const retrievalRef = useRef<object | null>(null);
    const taskDetailQuery = useTaskDetails(taskDetail?.id, projectId);
    const localMode = isLocalWorkspaceMode();

    useEffect(() => {
        setTaskDetail(null);
        setAutoDownloadErrors([]);
        setRetrievalFeedback(null);
    }, [projectId]);
    useEffect(() => subscribeUserScope(() => { setAutoDownloadErrors([]); setRetrievalFeedback(null); }), []);

    const retryAutoDownload = useCallback((failure: ScopedAutoDownloadFailure) => {
        if (!failure.storageKey || !failure.fileName || !userScopeMatches(failure.scope)) return;
        const id = resourceIdFromStorageKey(failure.storageKey);
        void downloadOwnedOrBrowserMedia({ fileName: failure.fileName, resourceId: id, browserUrl: resourceFileUrl(id) })
            .then((result) => {
                if (result !== "cancelled" && userScopeMatches(failure.scope)) setAutoDownloadErrors((current) => current.filter((item) => item !== failure));
            })
            .catch(() => {
                if (userScopeMatches(failure.scope)) setAutoDownloadErrors((current) => current.map((item) => item === failure ? { ...item, message: "未能发起下载，请重试" } : item));
            });
    }, []);

    const startGenerationRequest = useCallback((targetNodeId: string, originNodeId: string, runningId = originNodeId, controller = new AbortController()) => {
        const previous = generationRequestsRef.current.get(targetNodeId);
        if (previous?.controller !== controller) previous?.controller.abort();
        generationRequestsRef.current.set(targetNodeId, { targetNodeId, originNodeId, runningNodeId: runningId, controller, scope: captureUserScope() });
        return controller;
    }, []);

    const finishGenerationRequest = useCallback((targetNodeId: string, controller: AbortController) => {
        const request = generationRequestsRef.current.get(targetNodeId);
        if (request?.controller === controller) generationRequestsRef.current.delete(targetNodeId);
    }, []);

    const openNodeTaskDetails = useCallback(
        async (node: CanvasNodeData) => {
            const taskId = node.metadata?.taskId;
            if (!taskId) return;
            setRetrievalFeedback(null);
            setTaskDetail({
                id: taskId,
                type: "",
                status: (node.metadata?.taskStatus as GenerationTask["status"]) || "running",
                stage: node.metadata?.taskStage,
                progress: node.metadata?.taskProgress,
                delivery: node.metadata?.taskDelivery,
                prompt: node.metadata?.prompt || "",
                attempts: 1,
                createdAt: node.metadata?.taskCreatedAt || new Date().toISOString(),
                updatedAt: node.metadata?.taskUpdatedAt || new Date().toISOString(),
            });
        },
        [],
    );

    const bindGenerationTask = useCallback(
        (targetNodeId: string, task: GenerationTask) => {
            const request = generationRequestsRef.current.get(targetNodeId);
            if (request && userScopeMatches(request.scope)) autoDownloadTrackerRef.current.track(task.id, request.scope);
            setNodes((current) =>
                current.map((node) => {
                    if (node.id !== targetNodeId || !canvasTaskCanUpdateNode(node, task)) return node;
                    const failed = task.status === "failed" || task.status === "cancelled";
                    const hasCompletedContent = Boolean(node.metadata?.content) && (task.status === "succeeded" || canvasNodeHasDeliveredTaskResult(node, task.id));
                    const awaitingEmotionRecovery = Boolean(generationTaskInput(task)?.metadata?.edit === "emotion" && node.metadata?.emotionEdit && node.metadata.resourceReloadAvailable && !canvasNodeHasDeliveredTaskResult(node, task.id));
                    const failure = failed ? canvasTaskFailureMetadata(task, node.metadata) : undefined;
                    return {
                        ...node,
                        metadata: {
                            ...node.metadata,
                            ...generationTaskMetadata(task),
                            status: hasCompletedContent ? NODE_STATUS_SUCCESS : failed || awaitingEmotionRecovery ? NODE_STATUS_ERROR : NODE_STATUS_LOADING,
                            ...(awaitingEmotionRecovery ? {} : failure || { errorDetails: undefined, generationErrorCode: undefined, resourceReloadAvailable: undefined, failedPromptFingerprint: undefined, failedInputFingerprint: undefined }),
                        },
                    };
                }),
            );
        },
        [setNodes],
    );

    const saveGeneratedAsset = useCallback(
        async (node: CanvasNodeData, taskId: string, signal?: AbortSignal) => {
            const result = await retryCanvasAssetSyncAfterRateLimit(() => ensureCanvasNodeAsset({ canvasId: projectId, node, source: "canvas-generation", taskId, signal }), { signal });
            setNodes((current) => current.map((item) => (item.id === node.id ? { ...item, metadata: { ...item.metadata, assetId: result.assetId } } : item)));
        },
        [projectId, queryClient, setNodes],
    );

    const downloadTask = useCallback((task: GenerationTask, scope: CapturedUserScope, title: string, confirmedOutputs?: ConfirmedCanvasOutput[], isOutputCurrent?: () => boolean) => {
        const controller = consumerControllerRef.current;
        const eligible = autoDownloadTrackerRef.current.includes(task.id, scope);
        if (task.status === "succeeded" || task.status === "failed" || task.status === "cancelled") autoDownloadTrackerRef.current.forget(task.id, scope);
        void autoDownloadCanvasTask(task, {
            title,
            scope,
            eligible,
            confirmedOutputs,
            enabled: () => useConfigStore.getState().config.autoDownloadGeneratedMedia === "true",
            isCurrent: () => !controller.signal.aborted && userScopeMatches(scope) && (isOutputCurrent?.() ?? true),
            claim: claimCanvasAutoDownload,
            prepare: async (storageKey) => {
                const id = resourceIdFromStorageKey(storageKey);
                await http.raw({ method: "head", url: `/resources/${encodeURIComponent(id)}/file`, expectedScope: scope, signal: controller.signal, timeout: 0 });
            },
            download: (output) => {
                const id = resourceIdFromStorageKey(output.storageKey);
                return downloadOwnedOrBrowserMedia({ fileName: output.fileName, resourceId: id, browserUrl: resourceFileUrl(id) });
            },
            onError: (_error, failure) => setAutoDownloadErrors((current) => [
                ...current.filter((item) => item.taskId !== failure.taskId || item.outputIndex !== failure.outputIndex),
                { ...failure, scope },
            ]),
        });
    }, []);

    const applyGenerationTaskResult = useCallback(
        async (nodeId: string, task: GenerationTask, onBindingStatus?: (status: CanvasGenerationBindingStatus) => void, verifyExisting = false, explicitRecovery = false) => {
            const capturedScope = captureUserScope();
            if (explicitRecovery) autoDownloadTrackerRef.current.track(task.id, capturedScope);
            const capturedCanvasId = projectId;
            const controller = consumerControllerRef.current;
            const isCurrentCanvas = () => !controller.signal.aborted && userScopeMatches(capturedScope);
            const isEmotion = generationTaskInput(task)?.metadata?.edit === "emotion";
            let confirmedOutput: ConfirmedCanvasOutput | undefined;
            const outputIndex = task.outputs?.find((output) => output.materializedAssetId)?.outputIndex;
            if (task.status !== "succeeded" && outputIndex === undefined) {
                if (generationTaskCanReloadResource(task) && isCurrentCanvas()) {
                    setNodes((current) => current.map((node) => (node.id === nodeId ? { ...node, metadata: { ...node.metadata, resourceReloadAvailable: true } } : node)));
                }
                throw new Error(task.error || (task.status === "cancelled" ? "任务已取消" : "任务失败"));
            }
            try {
                let bindingStatus: CanvasGenerationBindingStatus | undefined;
                confirmedOutput = await bindBackendCanvasGenerationResult({
                    canvasId: capturedCanvasId,
                    nodeId,
                    task,
                    signal: controller.signal,
                    isCurrent: isCurrentCanvas,
                    nodesRef,
                    setNodes,
                    verifyExisting,
                    onBindingStatus: (status) => { bindingStatus = status; onBindingStatus?.(status); },
                });
                if (bindingStatus === "unavailable" && (task.status === "succeeded" || task.status === "failed" || task.status === "cancelled")) {
                    setNodes((current) => current.map((node) => node.id === nodeId ? { ...node, metadata: { ...node.metadata, status: NODE_STATUS_ERROR, errorDetails: "结果已保存到素材库，但没有与节点类型匹配的产物。" } } : node));
                    if (task.status === "succeeded") throw new CanvasGenerationDurableAckError(new Error("结果已保存到素材库，但没有与节点类型匹配的产物。"));
                }
            } catch (error) {
                if (error instanceof Error && error.name === "AbortError") throw error;
                if (isUserScopeAbandonedError(error)) return;
                if (isEmotion && outputIndex !== undefined && isCurrentCanvas()) {
                    const details = `表情合成未完成：${error instanceof Error ? error.message : "保存失败"}。可从原任务重新合成，无需重新生成。`;
                    setNodes((current) => current.map((node) => node.id === nodeId && node.metadata?.taskId === task.id && !canvasNodeHasDeliveredTaskResult(node, task.id)
                        ? { ...node, metadata: { ...node.metadata, ...generationTaskMetadata(task), status: NODE_STATUS_ERROR, errorDetails: details, resourceReloadAvailable: true } }
                        : node));
                    throw new CanvasGenerationDurableAckError(new Error(details));
                }
                throw error instanceof CanvasGenerationDurableAckError ? error : new CanvasGenerationDurableAckError(error);
            } finally {
                const node = nodesRef.current.find((item) => item.id === nodeId);
                const isConfirmedCurrent = () => {
                    const current = nodesRef.current.find((item) => item.id === nodeId);
                    return Boolean(confirmedOutput && current?.metadata?.taskId === task.id && current.metadata.storageKey === confirmedOutput.storageKey
                        && current.metadata.generationEffectKeys?.includes(attachNodeEffectKey(task.id, nodeId, confirmedOutput.outputIndex)));
                };
                downloadTask(task, capturedScope, node?.title || "生成素材", isEmotion ? isConfirmedCurrent() ? [confirmedOutput!] : [] : undefined, isEmotion ? isConfirmedCurrent : undefined);
            }
        },
        [downloadTask, nodesRef, projectId, setNodes],
    );

    const retrieveTaskResult = useCallback(async (task: GenerationTask) => {
        if (retrievalRef.current) return;
        const retrieval = {};
        retrievalRef.current = retrieval;
        const signal = consumerControllerRef.current.signal;
        const scope = captureUserScope();
        const isCurrent = () => !signal.aborted && userScopeMatches(scope);
        setRetrievingTaskId(task.id);
        setRetrievalFeedback(null);
        try {
            const result = await queryFailedVideoProviderTask(task.id, { signal });
            if (!isCurrent()) return;
            await queryClient.cancelQueries({ queryKey: ["task-details", projectId, task.id] });
            if (!isCurrent()) return;
            queryClient.setQueryData(["task-details", projectId, task.id], (current: { task: GenerationTask; logs: unknown[] } | undefined) => ({ task: result.task, logs: current?.logs ?? [] }));
            if (result.recovered) {
                autoDownloadTrackerRef.current.track(task.id, scope);
                const target = canvasRetrievedTaskTarget(nodesRef.current, task.id, generationTaskNodeId(task) || generationTaskNodeId(result.task));
                if (target.status !== "current") {
                    downloadTask(result.task, scope, "生成素材");
                    const text = target.status === "deleted" ? "视频已取回，原节点已删除，结果保留在素材库。" : "视频已取回，原节点已变化或不可用，结果保留在素材库。";
                    setRetrievalFeedback({ taskId: task.id, text });
                    return;
                }
                const node = target.node;
                let bindingStatus: CanvasGenerationBindingStatus | undefined;
                await applyGenerationTaskResult(node.id, result.task, (status) => { bindingStatus = status; }, true);
                if (!isCurrent()) return;
                const currentNode = nodesRef.current.find((item) => item.id === node.id);
                let text = "视频已取回，原节点已变化或未匹配，结果保留在素材库。";
                if (bindingStatus === "deleted" || !currentNode) text = "视频已取回，原节点已删除，结果保留在素材库。";
                else if (bindingStatus === "bound" && canvasNodeDisplaysTaskOutput(currentNode, result.task)) text = "视频已取回并放回画布，未重新生成";
                setRetrievalFeedback({ taskId: task.id, text });
            } else {
                setRetrievalFeedback({ taskId: task.id, text: "原任务仍在处理中，请稍后再取回结果" });
            }
            void queryClient.invalidateQueries({ queryKey: ["task-details", projectId, task.id] });
        } catch (error) {
            if (isCurrent() && !isUserScopeAbandonedError(error)) setRetrievalFeedback({ taskId: task.id, text: error instanceof Error ? error.message : "暂时无法取回结果，请稍后再试" });
        } finally {
            if (retrievalRef.current === retrieval) {
                retrievalRef.current = null;
                setRetrievingTaskId(null);
            }
        }
    }, [applyGenerationTaskResult, downloadTask, nodesRef, projectId, queryClient]);

    const observeSubscribedGenerationTask = useCallback(
        (taskId: string, signal: AbortSignal, onUpdate?: (task: GenerationTask) => void) =>
            new Promise<GenerationTask>((resolve, reject) => {
                let unsubscribe: (() => void) | undefined;
                let settled = false;
                const cleanup = () => {
                    signal.removeEventListener("abort", onAbort);
                    unsubscribe?.();
                };
                const onAbort = () => {
                    if (settled) return;
                    settled = true;
                    cleanup();
                    reject(new DOMException("Aborted", "AbortError"));
                };
                const onTask = (task: GenerationTask) => {
                    if (settled) return;
                    onUpdate?.(task);
                    if (task.status !== "succeeded" && task.status !== "failed" && task.status !== "cancelled") return;
                    settled = true;
                    cleanup();
                    resolve(task);
                };
                if (signal.aborted) return onAbort();
                signal.addEventListener("abort", onAbort, { once: true });
                unsubscribe = subscribeCanvasGenerationRecoveryTasks([taskId], onTask);
                if (settled) unsubscribe();
            }),
        [],
    );

    const recoverInterruptedGenerationTasks = useCallback(
        async (startedProjectId: string, signal: AbortSignal, isCurrentProject: () => boolean) => {
            if (!isCurrentProject()) return;
            const recoverySourceNodes = nodesRef.current.filter((node) => node.type === CanvasNodeType.Config && !node.metadata?.taskId && !node.metadata?.agentGenerationContinuation?.taskId && (node.metadata?.status === NODE_STATUS_LOADING || (node.metadata?.taskClientOperationId && node.metadata.status !== NODE_STATUS_SUCCESS)));
            const recoveryNodes = nodesRef.current.filter((node) => {
                if (isDepthCaptureResultNode(node)) return false;
                const pendingAgentContinuation = node.metadata?.agentGenerationContinuation?.status === "pending";
                if (node.type === CanvasNodeType.Config && !node.metadata?.taskId && !pendingAgentContinuation) return false;
                const aggregateBatchRoot = node.metadata?.isBatchRoot && node.metadata.batchChildIds?.length && !node.metadata.taskId;
                if (aggregateBatchRoot && !pendingAgentContinuation) return false;
                return pendingAgentContinuation || node.metadata?.status === NODE_STATUS_LOADING || node.metadata?.taskStatus === "queued" || node.metadata?.taskStatus === "running" || node.metadata?.errorDetails === "页面刷新后生成已中断，请重新生成。" || Boolean((node.metadata?.taskId || node.metadata?.taskClientOperationId) && node.metadata.status !== NODE_STATUS_SUCCESS);
            });
            const needsDiscovery = recoveryNodes.some((node) => !node.metadata?.taskId && !node.metadata?.agentGenerationContinuation?.taskId);
            let projectTasks: GenerationTask[] = [];
            if (needsDiscovery || recoverySourceNodes.length) {
                const operationIds = Array.from(new Set(recoveryNodes.filter((node) => !node.metadata?.taskId && !node.metadata?.agentGenerationContinuation?.taskId).map((node) => node.metadata?.taskClientOperationId)));
                try {
                    projectTasks = (await Promise.all([
                        ...operationIds.map((clientOperationId) => listGenerationTasks(100, { projectId: startedProjectId, clientOperationId }, undefined, signal)),
                        ...recoverySourceNodes.map((node) => listGenerationTasks(100, { projectId: startedProjectId, sourceNodeId: node.id }, undefined, signal)),
                    ]))
                        .flat().filter((task) => task.projectId === startedProjectId && task.type.startsWith("canvas_"));
                } catch (error) {
                    if (isCurrentProject() && !isUserScopeAbandonedError(error)) message.error({ key: `canvas-task-recovery:${startedProjectId}`, content: "暂时无法确认原生成任务，请稍后重新打开画布恢复。原请求不会重新提交。" });
                    return;
                }
            }
            if (!isCurrentProject()) return;
            const observedTasks = new Map(projectTasks.map((task) => [task.id, task]));
            const settledTaskIds = new Set<string>();
            const updateSourceSummaries = () => {
                if (!isCurrentProject()) return;
                setNodes((current) => isCurrentProject() ? current.map((node) => {
                    const source = recoverySourceNodes.find((item) => item.id === node.id);
                    if (!source || node.metadata?.taskId || node.metadata?.taskClientOperationId !== source.metadata?.taskClientOperationId) return node;
                    const summary = canvasConfigGenerationState(node, startedProjectId, current, [...observedTasks.values()], settledTaskIds);
                    return { ...node, metadata: { ...node.metadata, ...summary, ...(summary.status === NODE_STATUS_SUCCESS ? { generationErrorCode: undefined, failedPromptFingerprint: undefined, failedInputFingerprint: undefined } : {}) } };
                }) : current);
            };
            updateSourceSummaries();
            await Promise.all(
                recoveryNodes.map(async (node) => {
                    const discoveredTask = canvasRecoveryTaskForNode(node, startedProjectId, projectTasks.map((task) => ({ ...task, clientContext: { ...task.clientContext, nodeId: generationTaskNodeId(task) } })));
                    const taskId = node.metadata?.taskId || node.metadata?.agentGenerationContinuation?.taskId || discoveredTask?.id;
                    if (!taskId) {
                        if (!isCurrentProject()) return;
                        setNodes((current) =>
                            isCurrentProject() ? current.map((item) => (item.id === node.id ? { ...item, metadata: { ...item.metadata, status: NODE_STATUS_ERROR, errorDetails: "页面刷新后找不到对应任务，请重新生成。" } } : item)) : current,
                        );
                        return;
                    }
                    if (recoveringTaskIdsRef.current.has(taskId)) return;
                    recoveringTaskIdsRef.current.add(taskId);
                    const continuationOnly = !node.metadata?.taskId && node.metadata?.agentGenerationContinuation?.taskId === taskId && !discoveredTask;
                    if (!continuationOnly && (node.metadata?.status === NODE_STATUS_LOADING || node.metadata?.taskStatus === "queued" || node.metadata?.taskStatus === "running")) {
                        autoDownloadTrackerRef.current.track(taskId, captureUserScope());
                    }
                    try {
                        let pendingDelivery = Promise.resolve();
                        let delivered = "";
                        const completed = await observeSubscribedGenerationTask(taskId, signal, (task) => {
                            if (isCurrentProject()) {
                                observedTasks.set(task.id, task);
                                if (!continuationOnly) bindGenerationTask(node.id, task);
                                updateSourceSummaries();
                                if (!continuationOnly && (task.status === "queued" || task.status === "running")) {
                                    const outputs = task.outputs?.filter((output) => output.materializedAssetId) ?? [];
                                    const signature = outputs.map((output) => `${output.outputIndex}:${output.materializedAssetId}`).join(",");
                                    if (signature && signature !== delivered) {
                                        delivered = signature;
                                        pendingDelivery = pendingDelivery.catch(() => undefined).then(() => applyGenerationTaskResult(node.id, task));
                                        void pendingDelivery.catch(() => undefined);
                                    }
                                }
                            }
                        });
                        await pendingDelivery.catch(() => undefined);
                        if (!isCurrentProject()) return;
                        const currentNode = nodesRef.current.find((item) => item.id === node.id);
                        if (!currentNode || (!continuationOnly && !canvasTaskCanUpdateNode(currentNode, completed))) return;
                        await recoverCanvasGenerationTaskNode({
                            projectId: startedProjectId,
                            node,
                            completed,
                            continuationOnly,
                            nodesRef,
                            setNodes,
                            applyGenerationTaskResult,
                            signal,
                            isCurrentProject,
                        });
                    } catch (error) {
                        if (!isCurrentProject() || (error instanceof Error && error.name === "AbortError")) return;
                        const currentMetadata = nodesRef.current.find((item) => item.id === node.id)?.metadata || node.metadata;
                        const failure = generationFailureMetadata(error, currentMetadata?.prompt || "", currentMetadata?.references || []);
                        if (failure.failedInputFingerprint && currentMetadata?.failedInputFingerprint) {
                            failure.failedInputFingerprint = currentMetadata.failedInputFingerprint;
                            failure.failedPromptFingerprint = currentMetadata.failedPromptFingerprint;
                        }
                        setNodes((current) =>
                            isCurrentProject()
                                ? current.map((item) =>
                                      item.id === node.id
                                          ? {
                                                ...item,
                                                metadata: {
                                                    ...item.metadata,
                                                    status: continuationOnly ? item.metadata?.status : canvasNodeHasDeliveredTaskResult(item, taskId) ? NODE_STATUS_SUCCESS : NODE_STATUS_ERROR,
                                                    ...(continuationOnly ? {} : failure),
                                                    ...(item.metadata?.agentGenerationContinuation?.status === "pending"
                                                        ? {
                                                              agentGenerationContinuation: { ...item.metadata.agentGenerationContinuation, status: "failed" as const },
                                                          }
                                                        : {}),
                                                },
                                            }
                                          : item,
                                  )
                                : current,
                        );
                    } finally {
                        recoveringTaskIdsRef.current.delete(taskId);
                        settledTaskIds.add(taskId);
                        updateSourceSummaries();
                    }
                }),
            );
            if (!isCurrentProject()) return;
            updateSourceSummaries();
            setNodes((current) =>
                isCurrentProject()
                    ? current.map((node) => {
                          if (!node.metadata?.isBatchRoot || !node.metadata.batchChildIds?.length || node.metadata.taskId) return node;
                          const children = node.metadata.batchChildIds.map((id) => current.find((item) => item.id === id)).filter(Boolean) as CanvasNodeData[];
                          const primary = children.find((item) => item.id === node.metadata?.primaryImageId && item.metadata?.content) || children.find((item) => item.metadata?.content);
                          const loading = children.some((item) => item.metadata?.status === NODE_STATUS_LOADING);
                          const failed = children.find((item) => item.metadata?.status === NODE_STATUS_ERROR);
                          return {
                              ...node,
                              metadata: {
                                  ...node.metadata,
                                  ...(primary
                                      ? {
                                            content: primary.metadata?.content,
                                            storageKey: primary.metadata?.storageKey,
                                            mimeType: primary.metadata?.mimeType,
                                            bytes: primary.metadata?.bytes,
                                            naturalWidth: primary.metadata?.naturalWidth,
                                            naturalHeight: primary.metadata?.naturalHeight,
                                            primaryImageId: primary.id,
                                        }
                                      : {}),
                                  status: primary ? NODE_STATUS_SUCCESS : loading ? NODE_STATUS_LOADING : NODE_STATUS_ERROR,
                                  errorDetails: primary ? undefined : failed?.metadata?.errorDetails || "全部图片生成失败",
                              },
                          };
                      })
                    : current,
            );
        },
        [applyGenerationTaskResult, bindGenerationTask, message, nodesRef, observeSubscribedGenerationTask, setNodes],
    );

    useEffect(() => {
        const coordinator = recoveryCoordinatorRef.current!;
        if (!projectLoaded) {
            void coordinator.abortAndDrain();
            return;
        }
        void coordinator
            .switchProject(projectId, async (context) => {
                recoveringTaskIdsRef.current.clear();
                consumerControllerRef.current = context.controller;
                await runGenerationConsumer(context.signal, async (signal) => recoverInterruptedGenerationTasks(context.projectId, signal, () => !signal.aborted && context.isCurrentProject()));
            })
            .catch((error) => {
                if (!(error instanceof Error && error.name === "AbortError")) throw error;
            });
        return () => {
            void coordinator.abortAndDrain();
        };
    }, [projectId, projectLoaded, recoverInterruptedGenerationTasks]);

    useEffect(
        () => () => {
            void recoveryCoordinatorRef.current?.abortAndDrain();
            consumerControllerRef.current.abort();
            generationRequestsRef.current.forEach((request) => request.controller.abort());
            generationRequestsRef.current.clear();
        },
        [],
    );

    useEffect(() => {
        if (!projectLoaded || localMode) return;
        nodes.forEach((node) => {
            const taskId = node.metadata?.taskId;
            if (!taskId || !node.metadata?.content || node.metadata.status !== NODE_STATUS_SUCCESS || (node.type !== CanvasNodeType.Image && node.type !== CanvasNodeType.Video && node.type !== CanvasNodeType.Audio)) return;
            const saveKey = `${taskId}:${node.id}`;
            if (autoSavedTaskIdsRef.current.has(saveKey)) return;
            autoSavedTaskIdsRef.current.add(saveKey);
            void runGenerationConsumer(consumerControllerRef.current.signal, async (signal) => {
                await saveGeneratedAsset(node, taskId, signal);
            }).catch((error) => {
                autoSavedTaskIdsRef.current.delete(saveKey);
                if (error instanceof Error && error.name === "AbortError") return;
                message.warning({
                    key: `canvas-asset-sync:${projectId}`,
                    content: error instanceof Error ? `生成结果已保留，但项目资产同步失败：${error.message}` : "生成结果已保留，但项目资产同步失败",
                    duration: 4,
                });
            });
        });
    }, [localMode, message, nodes, projectId, projectLoaded, saveGeneratedAsset]);

    return {
        autoDownloadErrors,
        clearAutoDownloadErrors: () => setAutoDownloadErrors([]),
        retryAutoDownload,
        applyGenerationTaskResult,
        bindGenerationTask,
        finishGenerationRequest,
        openNodeTaskDetails,
        retrieveTaskResult,
        retrievingTaskId,
        retrievalFeedback: retrievalFeedback && retrievalFeedback.taskId === taskDetail?.id ? retrievalFeedback.text : undefined,
        runningNodeId,
        setRunningNodeId,
        setTaskDetail,
        startGenerationRequest,
        taskDetail: taskDetail ? taskDetailQuery.data?.task ?? taskDetail : null,
        taskDetailLoading: taskDetailQuery.isLoading,
        taskDetailError: taskDetailQuery.isError,
        taskDetailLogs: taskDetailQuery.data?.logs ?? [],
    };
}
