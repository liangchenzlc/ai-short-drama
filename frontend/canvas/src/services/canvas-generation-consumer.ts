import type { Dispatch, SetStateAction } from "react";
import { canonicalize } from "json-canonicalize";

import { canvasGenerationNodeChanged, parseCanvasStorageDocument, rebaseCanvasProjects, serializeCanvasStorageDocument } from "@/lib/canvas/canvas-storage-revision";
import { mergeCanvasRefreshPatch } from "@/lib/canvas/canvas-patch-merge";
import { buildGenerationTaskNodeResult, defaultGenerationResultMediaIO, generationTaskInput } from "@/lib/canvas/canvas-generation-task-sync";
import { localForageStorageForScope } from "@/lib/localforage-storage";
import { getActiveUserScope } from "@/lib/user-scope";
import { assertUserScope, captureUserScope, isUserScopeAbandonedError, UserScopeAbandonedError, userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { bindCanvasTaskOutput, type CanvasTaskBindReceipt } from "@/services/api/operations";
import { ApiError } from "@/services/api/request";
import type { GenerationTask, GenerationTaskOutput } from "@/services/api/task-center";
import { canvasGenerationOperationBase, canvasNodeHasDeliveredTaskResult, canvasTaskAdmissionIdentity, canvasTaskCanUpdateNode, isCanvasEditorToolInput, isCanvasEditorToolTask, type CanvasTaskAdmissionInput } from "@/services/host-generation-admission";
import { CanvasBackendSubmitPausedError, CanvasStaleScopeError, isCanvasRevisionConflict } from "@/services/canvas-revision-conflict";
import { generationEffectApplied } from "@/services/generation-consumer-dedupe";
import { attachNodeEffectKey } from "@/services/generation-task-materializer";
import { persistCanvasDocument, readLocalCanvasProjectFromBackend, withCanvasGenerationBinding } from "@/services/local-workspace-repository";
import { attachGenerationTaskNode, ensureCanvasNodeAsset, hydrateBackendGeneratedOutputs } from "@/services/project-asset-sync";
import { uploadImage } from "@/services/image-storage";
import { useAssetStore } from "@/stores/use-asset-store";
import {
    CANVAS_STORE_KEY,
    canvasStoreStorageRevision,
    commitPendingCanvasStorePersistenceLocked,
    flushCanvasStorePersistence,
    pendingCanvasStorePersistence,
    rebasePendingCanvasStorePersistenceAfterGenerationCommitLocked,
    reconcileCanvasGenerationFailure,
    recordCanvasStorageDocument,
    registerCanvasGenerationPersistenceAttempt,
    useCanvasStore,
    withCanvasStorePersistenceLock,
    withCanvasStorePersistenceSuppressed,
    type CanvasProject,
} from "@/stores/canvas/use-canvas-store";
import type { CanvasAssistantSession, CanvasConnection, CanvasNodeData } from "@/types/canvas";

function throwIfAborted(signal?: AbortSignal) {
    if (signal?.aborted) throw new DOMException("The operation was aborted", "AbortError");
}

export class CanvasGenerationDurableAckError extends Error {
    readonly cause: unknown;

    constructor(cause: unknown) {
        super(cause instanceof Error ? cause.message : "画布生成副作用持久化失败");
        this.name = "CanvasGenerationDurableAckError";
        this.cause = cause;
    }
}

export function isCanvasGenerationDurableAckError(error: unknown): error is CanvasGenerationDurableAckError {
    return error instanceof CanvasGenerationDurableAckError;
}

export class CanvasBindFlushError extends Error {
    readonly cause: unknown;

    constructor(cause: unknown) {
        super(cause instanceof Error ? cause.message : "本地草稿还没保存，生成结果没有写到画布");
        this.name = "CanvasBindFlushError";
        this.cause = cause;
    }
}

export class CanvasBindProjectionAdoptionError extends Error {
    constructor() {
        super("这次生成结果没能写进画布。请再试一次。");
        this.name = "CanvasBindProjectionAdoptionError";
    }
}

export type AdoptServerConfirmedProjection = (project: CanvasProject, scope: string, entryCapturedScope?: CapturedUserScope) => Promise<CanvasProject | undefined>;
type PersistCanvasDocumentWithScope = (id: string, patch: { nodes?: CanvasNodeData[]; connections?: CanvasConnection[] }, entryCapturedScope?: CapturedUserScope) => Promise<void>;

type CanvasGenerationLiveProjectState = Pick<CanvasProject, "nodes" | "connections" | "chatSessions" | "activeChatId">;
type CanvasGenerationLiveProjectAdapter = {
    read: () => CanvasGenerationLiveProjectState;
    write: (state: CanvasGenerationLiveProjectState) => void;
};

export function createCanvasGenerationLiveProjectAdapter(input: {
    nodesRef: { current: CanvasNodeData[] };
    connectionsRef: { current: CanvasConnection[] };
    chatSessionsRef: { current: CanvasAssistantSession[] };
    activeChatIdRef: { current: string | null };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
    setConnections: Dispatch<SetStateAction<CanvasConnection[]>>;
    setChatSessions: Dispatch<SetStateAction<CanvasAssistantSession[]>>;
    setActiveChatId: Dispatch<SetStateAction<string | null>>;
}): CanvasGenerationLiveProjectAdapter {
    return {
        read: () => ({ nodes: input.nodesRef.current, connections: input.connectionsRef.current, chatSessions: input.chatSessionsRef.current, activeChatId: input.activeChatIdRef.current }),
        write: (state) => {
            input.nodesRef.current = state.nodes;
            input.connectionsRef.current = state.connections;
            input.chatSessionsRef.current = state.chatSessions;
            input.activeChatIdRef.current = state.activeChatId;
            input.setNodes(state.nodes);
            input.setConnections(state.connections);
            input.setChatSessions(state.chatSessions);
            input.setActiveChatId(state.activeChatId);
        },
    };
}

const canvasGenerationLiveAdapters = new Map<string, CanvasGenerationLiveProjectAdapter>();

function canvasGenerationLiveAdapterKey(scope: string, projectId: string) {
    return `${scope}\0${projectId}`;
}

export function registerCanvasGenerationLiveProject(input: { scope: string; projectId: string; adapter: CanvasGenerationLiveProjectAdapter }) {
    const key = canvasGenerationLiveAdapterKey(input.scope, input.projectId);
    canvasGenerationLiveAdapters.set(key, input.adapter);
    return () => {
        if (canvasGenerationLiveAdapters.get(key) === input.adapter) canvasGenerationLiveAdapters.delete(key);
    };
}

export async function persistCanvasGenerationSource(input: CanvasTaskAdmissionInput, expectedScope: CapturedUserScope) {
    assertUserScope(expectedScope);
    const { projectId, nodeId, sourceNodeId, operationId } = canvasTaskAdmissionIdentity(input);
    const key = canvasGenerationLiveAdapterKey(expectedScope.userScope, projectId);
    const adapter = canvasGenerationLiveAdapters.get(key);
    if (!adapter) throw new CanvasStaleScopeError();
    const state = adapter.read();
    if (!state.nodes.some((node) => node.id === sourceNodeId) || !state.nodes.some((node) => node.id === nodeId)) {
        throw new Error("生成来源或目标节点尚未保存，请重新打开画布后再试");
    }
    const tool = isCanvasEditorToolInput(input);
    const next = tool ? state : {
        ...state,
        nodes: state.nodes.map((node) => {
            if (node.id === nodeId) return {
                ...node, metadata: { ...node.metadata, generatedFromNodeId: sourceNodeId, taskId: undefined, taskClientOperationId: operationId, taskStatus: "queued" as const, taskStage: "submit", status: "loading" as const },
            };
            if (node.id === sourceNodeId && node.type === "config") return {
                ...node, metadata: { ...node.metadata, taskId: undefined, taskClientOperationId: canvasGenerationOperationBase(operationId, input.input?.metadata as Record<string, unknown>), status: "loading" as const },
            };
            return node;
        }),
    };
    if (!tool) adapter.write(next);
    await persistCanvasDocument(projectId, { nodes: next.nodes, connections: next.connections }, expectedScope);
    assertUserScope(expectedScope);
    if (canvasGenerationLiveAdapters.get(key) !== adapter) throw new CanvasStaleScopeError();
}

function reconcileCanvasGenerationLiveProject(scope: string, durableDocument: ReturnType<typeof parseCanvasStorageDocument>, baseProject: CanvasProject, attemptedProject: CanvasProject) {
    const adapter = canvasGenerationLiveAdapters.get(canvasGenerationLiveAdapterKey(scope, attemptedProject.id));
    if (!adapter) return;
    const durableProject = durableDocument.state.projects.find((project) => project.id === attemptedProject.id);
    if (!durableProject) return;
    const live = adapter.read();
    const liveProject: CanvasProject = { ...attemptedProject, ...live };
    const rebased = rebaseCanvasProjects({
        document: { ...durableDocument, state: { projects: [durableProject] } },
        baseProjects: [attemptedProject],
        localProjects: [liveProject],
        baseRevision: durableDocument.storageRevision,
    });
    const reconciled = rebased.document.state.projects.find((project) => project.id === attemptedProject.id) ?? durableProject;
    adapter.write({ nodes: reconciled.nodes, connections: reconciled.connections, chatSessions: reconciled.chatSessions, activeChatId: reconciled.activeChatId });
}

export async function applyCanvasGenerationTaskNodeEffect(input: {
    projectId: string;
    nodeId: string;
    task: GenerationTask;
    output: GenerationTaskOutput;
    effectKey: string;
    signal?: AbortSignal;
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
}) {
    await bindBackendCanvasGenerationResult({
        canvasId: input.projectId,
        nodeId: input.nodeId,
        task: input.task,
        outputIndex: input.output.outputIndex,
        signal: input.signal,
        isCurrent: () => !input.signal?.aborted,
        nodesRef: input.nodesRef,
        setNodes: input.setNodes,
    });
}

export type BindBackendCanvasGenerationRuntime = {
    hydrateOutputs?: typeof hydrateBackendGeneratedOutputs;
    persistDocument?: PersistCanvasDocumentWithScope;
    bindOutput?: typeof bindCanvasTaskOutput;
    readCanvas?: typeof readLocalCanvasProjectFromBackend;
    adoptConfirmedProjection?: AdoptServerConfirmedProjection;
    captureScope?: () => CapturedUserScope;
    liveScope?: () => CapturedUserScope;
    consumeEmotionResult?: typeof consumeCanvasEmotionGenerationResult;
};

export type CanvasGenerationBindingStatus = NonNullable<CanvasTaskBindReceipt["bindingStatus"]> | "unavailable";

export async function bindBackendCanvasGenerationResult(input: {
    canvasId: string;
    nodeId: string;
    task: GenerationTask;
    outputIndex?: number;
    signal?: AbortSignal;
    isCurrent: () => boolean;
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
    onBindingStatus?: (status: CanvasGenerationBindingStatus) => void;
    verifyExisting?: boolean;
    runtime?: BindBackendCanvasGenerationRuntime;
}) {
    if (isCanvasEditorToolTask(input.task)) throw new Error("编辑器工具结果不能绑定为节点作品");
    const target = input.nodesRef.current.find((node) => node.id === input.nodeId);
    const isEmotion = generationTaskInput(input.task)?.metadata?.edit === "emotion";
    let kind = target && ["image", "video", "audio"].includes(target.type) ? target.type : undefined;
    if (isEmotion) kind = "image";
    const selected = input.task.outputs?.find((output) => output.materializedAssetId && (input.outputIndex === undefined || output.outputIndex === input.outputIndex) && (!kind || output.mediaType === kind));
    if (kind && input.task.outputs?.length && !selected) {
        input.onBindingStatus?.("unavailable");
        return;
    }
    const outputIndex = input.outputIndex ?? selected?.outputIndex ?? 0;
    if (input.task.status !== "succeeded" && !input.task.outputs?.some((output) => output.outputIndex === outputIndex && output.materializedAssetId)) {
        throw new Error("任务输出尚未交付到画布");
    }
    const runtime = input.runtime ?? {};
    const liveScope = runtime.liveScope ?? captureUserScope;
    const capturedScope = (runtime.captureScope ?? captureUserScope)();
    const capturedCanvasId = input.canvasId;
    const hydrateOutputs = runtime.hydrateOutputs ?? hydrateBackendGeneratedOutputs;
    const bindOutput = runtime.bindOutput ?? bindCanvasTaskOutput;

    assertBindDispatchScope(capturedScope, liveScope);
    if (isEmotion) {
        const confirmed = await (runtime.consumeEmotionResult ?? consumeCanvasEmotionGenerationResult)({ ...input, outputIndex, expectedScope: capturedScope });
        assertBindDispatchScope(capturedScope, liveScope);
        input.onBindingStatus?.(confirmed ? "bound" : "replaced");
        return confirmed;
    }
    await hydrateOutputs(input.task, input.signal, {
        writeAsset: (asset) => {
            if (!userScopeMatches(capturedScope, liveScope())) return;
            useAssetStore.setState((state) => (state.assets.some((item) => item.id === asset.id) ? state : { assets: [asset, ...state.assets] }));
        },
    });
    assertBindDispatchScope(capturedScope, liveScope);

    const adopted = await withCanvasGenerationBinding(capturedCanvasId, capturedScope, async (transaction) => {
        const persistDocument: PersistCanvasDocumentWithScope = runtime.persistDocument ?? (async (_id, _patch, entryCapturedScope) => {
            assertUserScope(entryCapturedScope ?? capturedScope, liveScope());
            await transaction.flushDocument();
        });
        const adoptConfirmedProjection: AdoptServerConfirmedProjection = runtime.adoptConfirmedProjection ?? ((project) => transaction.adoptProjection(project));
        const live = useCanvasStore.getState().projects.find((project) => project.id === capturedCanvasId);
        const node = live?.nodes.find((item) => item.id === input.nodeId);
        if (input.task.outputs?.length && node && canvasNodeHasDeliveredTaskResult(node, input.task.id)) {
            const sameOutput = node.metadata?.assetId === selected?.materializedAssetId && node.metadata?.generationEffectKeys?.includes(attachNodeEffectKey(input.task.id, input.nodeId, outputIndex));
            if (!sameOutput || !input.verifyExisting) {
                input.onBindingStatus?.(sameOutput ? "bound" : "replaced");
                return;
            }
        }
        if (live) {
            try {
                await persistDocument(capturedCanvasId, { nodes: live.nodes, connections: live.connections }, capturedScope);
            } catch (error) {
                if (error instanceof Error && error.name === "AbortError") throw error;
                if (isUserScopeAbandonedError(error)) throw error;
                if (error instanceof CanvasStaleScopeError) throw error;
                assertBindDispatchScope(capturedScope, liveScope);
                // 画布 document.commit 的陈旧 revision / 已暂停提交不能当成生成失败：
                // 资源已落盘，bind 回执才是画布真相；继续绑定后由三路合并保留并发节点。
                if (!(isCanvasRevisionConflict(error) || error instanceof CanvasBackendSubmitPausedError)) {
                    throw error instanceof CanvasBindFlushError ? error : new CanvasBindFlushError(error);
                }
            }
        }
        assertBindDispatchScope(capturedScope, liveScope);

        let response: Awaited<ReturnType<typeof bindCanvasTaskOutput>>;
        try {
            response = await bindOutput({
                operationId: attachNodeEffectKey(input.task.id, input.nodeId, outputIndex),
                canvasId: capturedCanvasId,
                taskId: input.task.id,
                nodeId: input.nodeId,
                outputIndex,
                signal: input.signal,
                expectedScope: capturedScope,
            });
        } catch (error) {
            if (!(error instanceof ApiError && error.reason === "node_output_mismatch")) throw error;
            const latest = await (runtime.readCanvas ?? readLocalCanvasProjectFromBackend)(capturedCanvasId, capturedScope);
            assertBindDispatchScope(capturedScope, liveScope);
            const confirmedNode = latest.nodes.find((item) => item.id === input.nodeId);
            if (!confirmedNode || !canvasNodeHasDeliveredTaskResult(confirmedNode, input.task.id)) throw error;
            input.onBindingStatus?.("replaced");
            return adoptConfirmedProjection(latest, capturedScope.userScope, capturedScope);
        }
    assertBindDispatchScope(capturedScope, liveScope);

    const receipt = response.result ?? {};
    if (receipt.bindingStatus) input.onBindingStatus?.(receipt.bindingStatus);
    if (receipt.bindingStatus === "deleted" && !receipt.canvas) return;
    const canonical = canonicalCanvasFromReceipt(capturedCanvasId, receipt);
    return adoptConfirmedProjection(canonical, capturedScope.userScope, capturedScope);
    });
    assertBindDispatchScope(capturedScope, liveScope);
    if (adopted && input.isCurrent()) {
        input.nodesRef.current = adopted.nodes;
        input.setNodes(adopted.nodes);
    }
}

type CanvasEmotionGenerationInput = {
    canvasId: string;
    nodeId: string;
    task: GenerationTask;
    outputIndex: number;
    expectedScope: CapturedUserScope;
    signal?: AbortSignal;
    isCurrent: () => boolean;
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
};

export type CanvasEmotionGenerationRuntime = {
    buildResult?: typeof buildGenerationTaskNodeResult;
    ensureAsset?: typeof ensureCanvasNodeAsset;
    persistEffect?: typeof persistCanvasGenerationEffect;
    attachResult?: typeof attachGenerationTaskNode;
    syncProject?: (id: string, expectedScope: CapturedUserScope) => Promise<void>;
};

export async function consumeCanvasEmotionGenerationResult(input: CanvasEmotionGenerationInput, runtime: CanvasEmotionGenerationRuntime = {}) {
    const taskInput = generationTaskInput(input.task);
    const taskEmotion = taskInput?.metadata?.emotion;
    const taskPrompt = taskInput?.prompt ?? input.task.prompt;
    const assertCurrent = () => {
        throwIfAborted(input.signal);
        assertUserScope(input.expectedScope);
        const node = input.nodesRef.current.find((item) => item.id === input.nodeId);
        if (!node?.metadata?.emotionEdit || node.metadata.taskId !== input.task.id || node.metadata.fileUpload === "uploading" || !canvasTaskCanUpdateNode(node, input.task)) {
            throw new Error("表情编辑节点已删除或已切换任务，未覆盖当前内容");
        }
        if (canonicalize(node.metadata.emotionEdit) !== canonicalize(taskEmotion)) throw new Error("表情编辑参数已变化，未用旧结果覆盖当前内容");
        if (node.metadata.prompt !== taskPrompt) throw new Error("表情编辑提示词已变化，未用旧结果覆盖当前内容");
        if ((node.metadata.composerContent ?? node.metadata.prompt) !== taskInput?.metadata?.emotionPromptDraft) throw new Error("表情编辑草稿已变化，未用旧结果覆盖当前内容");
        if (!taskEmotion?.sourceStorageKey || node.metadata.references?.length !== 1 || node.metadata.references[0] !== taskEmotion.sourceStorageKey) throw new Error("表情编辑参考图已变化，未用旧结果覆盖当前内容");
        return node;
    };
    const currentNode = assertCurrent();
    if (!input.task.outputs?.some((output) => output.outputIndex === input.outputIndex && output.mediaType === "image" && output.materializedAssetId)) {
        throw new Error("表情编辑输出尚未交付");
    }
    const effectKey = attachNodeEffectKey(input.task.id, input.nodeId, input.outputIndex);
    if (canvasNodeHasDeliveredTaskResult(currentNode, input.task.id) && !generationEffectApplied(currentNode.metadata || {}, effectKey)) return;
    const initialNodes = input.nodesRef.current;
    const fingerprint = JSON.stringify([currentNode.metadata?.emotionEdit, currentNode.metadata?.references, currentNode.metadata?.prompt, currentNode.metadata?.composerContent, currentNode.metadata?.content, currentNode.metadata?.storageKey, currentNode.metadata?.assetId]);
    const assertSameInput = () => {
        const current = assertCurrent();
        if (JSON.stringify([current.metadata?.emotionEdit, current.metadata?.references, current.metadata?.prompt, current.metadata?.composerContent, current.metadata?.content, current.metadata?.storageKey, current.metadata?.assetId]) !== fingerprint) {
            throw new Error("表情编辑参数已变化，未用旧结果覆盖当前内容");
        }
        return current;
    };
    let persisted: CanvasProject | undefined;
    await (runtime.attachResult ?? attachGenerationTaskNode)(input.task, input.nodeId, input.outputIndex, async ({ signal }) => {
        const node = assertSameInput();
        const syncProject = runtime.syncProject ?? (async (id, expected) => {
            const { syncLocalCanvasProjectToBackend } = await import("@/services/local-workspace-repository");
            await syncLocalCanvasProjectToBackend(id, expected);
        });
        if (generationEffectApplied(node.metadata || {}, effectKey) && node.metadata?.status === "success" && node.metadata.storageKey) {
            await syncProject(input.canvasId, input.expectedScope);
            assertSameInput();
            persisted = useCanvasStore.getState().projects.find((project) => project.id === input.canvasId);
            return;
        }
        const updated = await (runtime.buildResult ?? buildGenerationTaskNodeResult)(node, input.task, input.nodesRef.current, {
            ...defaultGenerationResultMediaIO,
            uploadImage: (data) => {
                assertCurrent();
                throwIfAborted(signal);
                return uploadImage(data, undefined, input.expectedScope, input.canvasId, `image:${input.expectedScope.userScope}:emotion:${input.task.id}:${input.outputIndex}`);
            },
        }, input.outputIndex);
        const current = assertSameInput();
        throwIfAborted(signal);
        const resultNode = { ...updated, title: current.title, position: current.position };
        const asset = await (runtime.ensureAsset ?? ensureCanvasNodeAsset)({
            canvasId: input.canvasId, node: resultNode, source: "canvas-generation", taskId: input.task.id, signal, expectedScope: input.expectedScope,
        });
        const latest = assertSameInput();
        throwIfAborted(signal);
        if (!asset.confirmed) throw new Error("表情合成图片尚未永久保存，未标记生成完成");
        const previousNodes = input.nodesRef.current;
        const taskMetadata = Object.fromEntries(Object.entries(latest.metadata || {}).filter(([key]) => key.startsWith("task")));
        const completedNode = {
            ...resultNode,
            title: latest.title,
            position: latest.position,
            metadata: { ...resultNode.metadata, ...taskMetadata, assetId: asset.assetId, generationEffectKeys: Array.from(new Set([...(resultNode.metadata?.generationEffectKeys || []), effectKey])) },
        };
        persisted = await (runtime.persistEffect ?? persistCanvasGenerationEffect)({
            projectId: input.canvasId, effectKey, previousNodes, nodes: previousNodes.map((item) => item.id === input.nodeId ? completedNode : item), signal, expectedScope: input.expectedScope,
        });
        assertUserScope(input.expectedScope);
        assertSameInput();
        const confirmed = persisted.nodes.find((item) => item.id === input.nodeId);
        if (confirmed?.metadata?.taskId !== input.task.id || confirmed.metadata.storageKey !== completedNode.metadata.storageKey || !generationEffectApplied(confirmed.metadata, effectKey)) {
            throw new Error("表情合成结果尚未确认保存");
        }
    }, input.signal);
    assertUserScope(input.expectedScope);
    throwIfAborted(input.signal);
    if (!persisted) {
        const { openLocalCanvasProjectFromBackend } = await import("@/services/local-workspace-repository");
        persisted = await openLocalCanvasProjectFromBackend(input.canvasId, input.expectedScope) ?? undefined;
    }
    assertUserScope(input.expectedScope);
    if (!input.isCurrent()) return;
    const live = assertSameInput();
    const node = persisted?.nodes.find((item) => item.id === input.nodeId);
    if (node?.metadata?.taskId !== input.task.id || !node.metadata.storageKey || !generationEffectApplied(node.metadata, effectKey)) throw new Error("表情合成结果尚未确认保存");
    const taskMetadata = Object.fromEntries(Object.entries(live.metadata || {}).filter(([key]) => key.startsWith("task")));
    const baseline = initialNodes.map((item) => item.id === input.nodeId ? { ...item, metadata: { ...item.metadata, ...taskMetadata, status: live.metadata?.status } } : item);
    const incoming = { ...persisted!, nodes: persisted!.nodes.map((item) => item.id === input.nodeId ? { ...item, metadata: { ...item.metadata, ...taskMetadata } } : item) };
    const merged = mergeCanvasRefreshPatch({ ...persisted!, nodes: baseline }, incoming, input.nodesRef.current, persisted!.connections);
    const current = merged.nodes.find((item) => item.id === input.nodeId);
    if (current?.metadata?.taskId !== input.task.id || current.metadata.storageKey !== node.metadata.storageKey || !generationEffectApplied(current.metadata, effectKey)) throw new Error("表情合成结果尚未确认保存");
    input.nodesRef.current = merged.nodes;
    input.setNodes(merged.nodes);
    return { outputIndex: input.outputIndex, storageKey: node.metadata.storageKey, mimeType: node.metadata.mimeType };
}

function assertBindDispatchScope(expected: CapturedUserScope, live: () => CapturedUserScope) {
    if (!userScopeMatches(expected, live())) throw new UserScopeAbandonedError();
}

function canonicalCanvasFromReceipt(canvasId: string, receipt: CanvasTaskBindReceipt): CanvasProject {
    if (receipt.bindingStatus !== "bound" && receipt.bindingStatus !== "replaced" && receipt.bindingStatus !== "deleted") {
        throw new CanvasBindProjectionAdoptionError();
    }
    if (!isCanvasRevision(receipt.revision) || receipt.revision === "0") {
        throw new CanvasBindProjectionAdoptionError();
    }
    const raw = receipt.canvas;
    if (!raw || typeof raw !== "object") throw new CanvasBindProjectionAdoptionError();
    const document = raw as CanvasProject;
    if (typeof document.id === "string" && document.id && document.id !== canvasId) throw new CanvasBindProjectionAdoptionError();
    if (!Array.isArray(document.nodes) || !Array.isArray(document.connections)) throw new CanvasBindProjectionAdoptionError();
    return {
        ...document,
        id: canvasId,
        revision: receipt.revision,
        nodes: document.nodes as CanvasNodeData[],
        connections: document.connections,
    };
}

export async function persistCanvasOperationContinuationEffect(input: {
    projectId: string;
    nodeId: string;
    continuation: NonNullable<NonNullable<CanvasNodeData["metadata"]>["agentGenerationContinuation"]>;
    effectKey: string;
    signal?: AbortSignal;
    previousNodes?: CanvasNodeData[];
    nodesRef: { current: CanvasNodeData[] };
    setNodes: Dispatch<SetStateAction<CanvasNodeData[]>>;
}) {
    throwIfAborted(input.signal);
    const previousNodes = input.previousNodes ?? input.nodesRef.current;
    const currentNodes = input.nodesRef.current;
    const currentNode = currentNodes.find((node) => node.id === input.nodeId);
    if (!currentNode) throw new Error("画布中找不到 Agent continuation 节点");
    if (generationEffectApplied(currentNode.metadata || {}, input.effectKey) && currentNode.metadata?.agentGenerationContinuation?.status === "completed") return;

    const nodes = currentNodes.map((node) =>
        node.id === input.nodeId
            ? {
                  ...node,
                  metadata: {
                      ...node.metadata,
                      agentGenerationContinuation: input.continuation,
                      generationEffectKeys: Array.from(new Set([...(node.metadata?.generationEffectKeys || []), input.effectKey])),
                  },
              }
            : node,
    );
    let persistedProject: CanvasProject;
    try {
        persistedProject = await persistCanvasGenerationEffect({
            projectId: input.projectId,
            effectKey: input.effectKey,
            previousNodes,
            nodes,
            signal: input.signal,
        });
    } catch (error) {
        if (error instanceof Error && error.name === "AbortError") throw error;
        throw new CanvasGenerationDurableAckError(error);
    }
    input.nodesRef.current = persistedProject.nodes;
    input.setNodes(persistedProject.nodes);
}

type CinematicCanvasRollbackState = Pick<CanvasProject, "nodes" | "connections">;

type IdentifiedCanvasEntity = { id: string };

function sameCanvasEntity(left: unknown, right: unknown) {
    return JSON.stringify(left) === JSON.stringify(right);
}

function reconcileCinematicEntities<T extends IdentifiedCanvasEntity>(previous: T[], attempted: T[], live: T[]): T[] {
    const previousById = new Map(previous.map((entity) => [entity.id, entity]));
    const attemptedById = new Map(attempted.map((entity) => [entity.id, entity]));
    const cinematicIds = new Set<string>();
    for (const id of new Set([...previousById.keys(), ...attemptedById.keys()])) {
        if (!sameCanvasEntity(previousById.get(id), attemptedById.get(id))) cinematicIds.add(id);
    }

    const reconciled: T[] = [];
    const included = new Set<string>();
    for (const liveEntity of live) {
        if (!cinematicIds.has(liveEntity.id)) {
            reconciled.push(liveEntity);
            included.add(liveEntity.id);
            continue;
        }
        const previousEntity = previousById.get(liveEntity.id);
        if (!previousEntity) continue;
        reconciled.push(previousEntity);
        included.add(previousEntity.id);
    }

    for (let previousIndex = 0; previousIndex < previous.length; previousIndex += 1) {
        const previousEntity = previous[previousIndex]!;
        if (!cinematicIds.has(previousEntity.id) || included.has(previousEntity.id)) continue;
        let insertAt = reconciled.length;
        for (let index = previousIndex - 1; index >= 0; index -= 1) {
            const predecessorIndex = reconciled.findIndex((entity) => entity.id === previous[index]!.id);
            if (predecessorIndex >= 0) {
                insertAt = predecessorIndex + 1;
                break;
            }
        }
        if (insertAt === reconciled.length) {
            for (let index = previousIndex + 1; index < previous.length; index += 1) {
                const successorIndex = reconciled.findIndex((entity) => entity.id === previous[index]!.id);
                if (successorIndex >= 0) {
                    insertAt = successorIndex;
                    break;
                }
            }
        }
        reconciled.splice(insertAt, 0, previousEntity);
        included.add(previousEntity.id);
    }
    return reconciled;
}

function reconcileCinematicAckFailureCanvas(input: {
    previousNodes: CanvasNodeData[];
    attemptedNodes: CanvasNodeData[];
    liveNodes: CanvasNodeData[];
    previousConnections: CanvasConnection[];
    attemptedConnections: CanvasConnection[];
    liveConnections: CanvasConnection[];
}): CinematicCanvasRollbackState {
    return {
        nodes: reconcileCinematicEntities(input.previousNodes, input.attemptedNodes, input.liveNodes),
        connections: reconcileCinematicEntities(input.previousConnections, input.attemptedConnections, input.liveConnections),
    };
}

function reconcileCinematicActiveChatId(previous: string | null, attempted: string | null, live: string | null) {
    return live === attempted ? previous : live;
}

function reconcileCinematicAckFailureSessions(input: { previous: CanvasAssistantSession[]; attempted: CanvasAssistantSession[]; live: CanvasAssistantSession[]; effectKey: string }) {
    const previousById = new Map(input.previous.map((session) => [session.id, session]));
    const attemptedById = new Map(input.attempted.map((session) => [session.id, session]));
    return input.live.map((liveSession) => {
        const previousSession = previousById.get(liveSession.id);
        const attemptedSession = attemptedById.get(liveSession.id);
        if (!previousSession || !attemptedSession || !generationEffectApplied(attemptedSession, input.effectKey) || generationEffectApplied(previousSession, input.effectKey)) return liveSession;

        const pendingMessageId = previousSession.pendingBackendSession?.messageId;
        let messages = liveSession.messages;
        if (pendingMessageId) {
            const pendingMessage = previousSession.messages.find((message) => message.id === pendingMessageId);
            if (pendingMessage) {
                let replaced = false;
                messages = liveSession.messages.map((message) => {
                    if (message.id !== pendingMessageId) return message;
                    replaced = true;
                    return pendingMessage;
                });
                if (!replaced) {
                    const previousIndex = Math.max(
                        0,
                        previousSession.messages.findIndex((message) => message.id === pendingMessageId),
                    );
                    const insertAt = Math.min(previousIndex, messages.length);
                    messages = [...messages.slice(0, insertAt), pendingMessage, ...messages.slice(insertAt)];
                }
            }
        }

        const generationEffectKeys = Array.from(new Set([...(previousSession.generationEffectKeys || []), ...(liveSession.generationEffectKeys || []).filter((key) => key !== input.effectKey)]));
        const restored: CanvasAssistantSession = {
            ...liveSession,
            pendingBackendSession: previousSession.pendingBackendSession,
            messages,
            updatedAt: liveSession.updatedAt === attemptedSession.updatedAt ? previousSession.updatedAt : liveSession.updatedAt,
        };
        if (generationEffectKeys.length) restored.generationEffectKeys = generationEffectKeys;
        else delete restored.generationEffectKeys;
        return restored;
    });
}

export async function persistCanvasCinematicSessionContinuationEffect(input: {
    projectId: string;
    effectKey: string;
    previousNodes: CanvasNodeData[];
    nodes: CanvasNodeData[];
    previousConnections: CanvasConnection[];
    connections: CanvasConnection[];
    previousChatSessions: CanvasAssistantSession[];
    chatSessions: CanvasAssistantSession[];
    previousActiveChatId: string | null;
    activeChatId: string | null;
    signal?: AbortSignal;
    readLiveSessionState: () => { sessions: CanvasAssistantSession[]; activeChatId: string | null };
    restoreLiveSessions: (sessions: CanvasAssistantSession[], activeChatId: string | null) => void;
    restoreLiveSnapshot?: (state: CinematicCanvasRollbackState) => void;
}) {
    const scope = getActiveUserScope();
    const liveAdapter = canvasGenerationLiveAdapters.get(canvasGenerationLiveAdapterKey(scope, input.projectId));
    const initialLive = liveAdapter?.read();
    const safeOrdinaryState = reconcileCinematicAckFailureCanvas({
        previousNodes: input.previousNodes,
        attemptedNodes: input.nodes,
        liveNodes: initialLive?.nodes ?? input.nodes,
        previousConnections: input.previousConnections,
        attemptedConnections: input.connections,
        liveConnections: initialLive?.connections ?? input.connections,
    });
    const safeOrdinaryActiveChatId = reconcileCinematicActiveChatId(input.previousActiveChatId, input.activeChatId, initialLive?.activeChatId ?? input.activeChatId);
    if (getActiveUserScope() === scope) {
        useCanvasStore.getState().updateProject(input.projectId, { ...safeOrdinaryState, activeChatId: safeOrdinaryActiveChatId });
    }

    try {
        return await persistCanvasGenerationEffect({
            projectId: input.projectId,
            effectKey: input.effectKey,
            previousNodes: input.previousNodes,
            nodes: input.nodes,
            previousConnections: input.previousConnections,
            connections: input.connections,
            previousChatSessions: input.previousChatSessions,
            chatSessions: input.chatSessions,
            previousActiveChatId: input.previousActiveChatId,
            activeChatId: input.activeChatId,
            signal: input.signal,
        });
    } catch (error) {
        const latestLive = liveAdapter?.read();
        const liveSessionState = input.readLiveSessionState();
        const reconciledSessions = reconcileCinematicAckFailureSessions({
            previous: input.previousChatSessions,
            attempted: input.chatSessions,
            live: liveSessionState.sessions,
            effectKey: input.effectKey,
        });
        const reconciledActiveChatId = reconcileCinematicActiveChatId(input.previousActiveChatId, input.activeChatId, liveSessionState.activeChatId);
        const reconciledCanvas = reconcileCinematicAckFailureCanvas({
            previousNodes: input.previousNodes,
            attemptedNodes: input.nodes,
            liveNodes: latestLive?.nodes ?? input.nodes,
            previousConnections: input.previousConnections,
            attemptedConnections: input.connections,
            liveConnections: latestLive?.connections ?? input.connections,
        });
        if (liveAdapter && latestLive) {
            liveAdapter.write({ ...latestLive, nodes: reconciledCanvas.nodes, connections: reconciledCanvas.connections, chatSessions: reconciledSessions, activeChatId: reconciledActiveChatId });
        }
        input.restoreLiveSnapshot?.(reconciledCanvas);
        if (getActiveUserScope() === scope) {
            useCanvasStore.getState().updateProject(input.projectId, { ...reconciledCanvas, chatSessions: reconciledSessions, activeChatId: reconciledActiveChatId });
            try {
                await flushCanvasStorePersistence();
            } catch {
                // 保留 latest safe snapshot 给后续普通 persistence retry；原始 generation ack 错误仍是本次退出语义。
            }
        }
        input.restoreLiveSessions(reconciledSessions, reconciledActiveChatId);
        if (error instanceof Error && error.name === "AbortError") throw error;
        throw new CanvasGenerationDurableAckError(error);
    }
}

export type CanvasGenerationEffectInput = {
    projectId: string;
    effectKey: string;
    previousNodes?: CanvasNodeData[];
    nodes?: CanvasNodeData[];
    previousConnections?: CanvasConnection[];
    connections?: CanvasConnection[];
    previousChatSessions?: CanvasAssistantSession[];
    chatSessions?: CanvasAssistantSession[];
    previousActiveChatId?: string | null;
    activeChatId?: string | null;
    signal?: AbortSignal;
    expectedScope?: CapturedUserScope;
};

function generationProjectDelta(input: CanvasGenerationEffectInput, memoryProject: CanvasProject) {
    const stampedNodes = (input.nodes || []).filter((node) => generationEffectApplied(node.metadata || {}, input.effectKey));
    const stampedSessions = (input.chatSessions || []).filter((session) => generationEffectApplied(session, input.effectKey));

    if (input.connections && !input.previousConnections) throw new Error("生成副作用缺少连接前置快照");

    const baseProject: CanvasProject = {
        ...memoryProject,
        nodes: input.previousNodes ?? [],
        connections: input.previousConnections ?? [],
        chatSessions: input.previousChatSessions ?? [],
        activeChatId: input.previousActiveChatId !== undefined ? input.previousActiveChatId : memoryProject.activeChatId,
    };
    const localProject: CanvasProject = {
        ...baseProject,
        nodes: input.nodes ? (input.previousNodes ? input.nodes : stampedNodes) : baseProject.nodes,
        connections: input.connections ?? baseProject.connections,
        chatSessions: input.chatSessions ? (input.previousChatSessions ? input.chatSessions : stampedSessions) : baseProject.chatSessions,
        activeChatId: input.activeChatId !== undefined ? input.activeChatId : baseProject.activeChatId,
        updatedAt: new Date().toISOString(),
    };
    return { baseProject, localProject, stamped: stampedNodes.length > 0 || stampedSessions.length > 0 };
}

function rebaseCommittedCanvasGenerationOntoLiveProject(scope: string, projectId: string, committedDocument: ReturnType<typeof parseCanvasStorageDocument>, liveBaseProject: CanvasProject, baseRevision: number) {
    const committedProject = committedDocument.state.projects.find((project) => project.id === projectId);
    if (!committedProject) return undefined;
    const storeProject = getActiveUserScope() === scope ? useCanvasStore.getState().projects.find((project) => project.id === projectId) : undefined;
    const liveAdapter = canvasGenerationLiveAdapters.get(canvasGenerationLiveAdapterKey(scope, projectId));
    const liveState = liveAdapter?.read();
    const liveProject: CanvasProject = {
        ...(storeProject ?? committedProject),
        ...(liveState ?? {}),
    };
    const liveDocument = {
        ...committedDocument,
        state: {
            projects: committedDocument.state.projects.map((project) => (project.id === projectId ? liveProject : project)),
        },
    };
    const rebased = rebaseCanvasProjects({
        document: liveDocument,
        baseProjects: [liveBaseProject],
        localProjects: [committedProject],
        baseRevision,
    }).document.state.projects.find((project) => project.id === projectId);
    if (!rebased) return undefined;
    return { ...rebased, nodes: rebased.nodes.map((node) => {
        const previous = liveBaseProject.nodes.find((item) => item.id === node.id);
        const generated = committedProject.nodes.find((item) => item.id === node.id);
        const current = liveProject.nodes.find((item) => item.id === node.id);
        if (!previous || !generated || !current || !generated.metadata?.generationEffectKeys?.some((key) => !previous.metadata?.generationEffectKeys?.includes(key))) return node;
        return canvasGenerationNodeChanged(previous, generated, current) ? current : node;
    }) };
}

export async function persistCanvasGenerationEffect(input: CanvasGenerationEffectInput) {
    throwIfAborted(input.signal);
    const expected = input.expectedScope ?? captureUserScope();
    assertUserScope(expected);
    const scope = expected.userScope;
    if (!useCanvasStore.getState().projects.some((project) => project.id === input.projectId)) {
        const { loadCanvasProjectForEditing } = await import("@/services/local-workspace-sync");
        await loadCanvasProjectForEditing(input.projectId);
        throwIfAborted(input.signal);
        if (scope !== getActiveUserScope()) throw new Error("账号已切换，无法写入生成结果");
    }
    const baseRevision = canvasStoreStorageRevision(scope);
    const memoryProjects = useCanvasStore.getState().projects;
    const memoryProject = memoryProjects.find((candidate) => candidate.id === input.projectId);
    if (!memoryProject) throw new Error("画布项目不存在，无法持久化生成副作用");

    const delta = generationProjectDelta(input, memoryProject);
    if (!delta.stamped) throw new Error("生成副作用缺少持久幂等标记");

    const unregisterAttempt = registerCanvasGenerationPersistenceAttempt(scope, input.projectId, input.effectKey, {
        previousNodes: input.previousNodes,
        nodes: input.nodes,
        previousConnections: input.previousConnections,
        connections: input.connections,
        previousChatSessions: input.previousChatSessions,
        chatSessions: input.chatSessions,
    });

    try {
        const persisted = await withCanvasStorePersistenceLock(
            scope,
            async () => {
            let latestDurable: ReturnType<typeof parseCanvasStorageDocument> | undefined;
            let generationCommittedProject: CanvasProject | undefined;
            let reconcileLiveOnFailure = false;
            try {
                throwIfAborted(input.signal);
                const storage = localForageStorageForScope(scope);
                await commitPendingCanvasStorePersistenceLocked(scope);
                throwIfAborted(input.signal);

                const durable = parseCanvasStorageDocument(await storage.getItem(CANVAS_STORE_KEY), memoryProjects);
                latestDurable = durable;
                throwIfAborted(input.signal);
                const rebased = rebaseCanvasProjects({
                    document: durable,
                    baseProjects: [delta.baseProject],
                    localProjects: [delta.localProject],
                    baseRevision,
                });
                if (rebased.conflicts.some((conflict) => conflict.reason === "concurrent-update")) {
                    reconcileLiveOnFailure = true;
                    throw new Error("画布生成副作用与并发修改冲突");
                }
                if (rebased.conflicts.length) {
                    reconcileLiveOnFailure = true;
                    throw new Error("画布生成副作用与已删除内容冲突");
                }

                throwIfAborted(input.signal);
                await storage.setItem(CANVAS_STORE_KEY, serializeCanvasStorageDocument(rebased.document));
                // Dedicated generation setItem resolving is the commit point. From here, abort or ordinary persistence failures cannot negate the committed effect.
                latestDurable = rebased.document;
                generationCommittedProject = rebased.document.state.projects.find((candidate) => candidate.id === input.projectId);
                recordCanvasStorageDocument(scope, rebased.document);
                rebasePendingCanvasStorePersistenceAfterGenerationCommitLocked(scope, rebased.document);

                while (pendingCanvasStorePersistence(scope)) {
                    const ordinaryDocument = await commitPendingCanvasStorePersistenceLocked(scope);
                    if (ordinaryDocument) {
                        latestDurable = ordinaryDocument;
                        recordCanvasStorageDocument(scope, ordinaryDocument);
                    }
                }

                const finalDocument = parseCanvasStorageDocument(await storage.getItem(CANVAS_STORE_KEY), rebased.document.state.projects);
                latestDurable = finalDocument;
                recordCanvasStorageDocument(scope, finalDocument);
                const persistedProject = rebaseCommittedCanvasGenerationOntoLiveProject(scope, input.projectId, finalDocument, memoryProject, baseRevision) ?? generationCommittedProject;
                if (!persistedProject) throw new Error("画布项目不存在，无法确认生成副作用");
                if (getActiveUserScope() === scope) {
                    const update = () => useCanvasStore.setState((state) => ({
                        projects: state.projects.map((project) => (project.id === input.projectId ? persistedProject : project)),
                    }));
                    const durableProject = finalDocument.state.projects.find((project) => project.id === input.projectId);
                    if (JSON.stringify(persistedProject) === JSON.stringify(durableProject)) withCanvasStorePersistenceSuppressed(update);
                    else {
                        update();
                        const corrected = await commitPendingCanvasStorePersistenceLocked(scope);
                        if (corrected) latestDurable = corrected;
                    }
                }
                return persistedProject;
            } catch (error) {
                if (generationCommittedProject) {
                    if (latestDurable) {
                        recordCanvasStorageDocument(scope, latestDurable);
                        return rebaseCommittedCanvasGenerationOntoLiveProject(scope, input.projectId, latestDurable, memoryProject, baseRevision) ?? generationCommittedProject;
                    }
                    return generationCommittedProject;
                }
                if (latestDurable) {
                    recordCanvasStorageDocument(scope, latestDurable);
                    reconcileCanvasGenerationFailure(scope, latestDurable.state.projects);
                    if (reconcileLiveOnFailure) reconcileCanvasGenerationLiveProject(scope, latestDurable, delta.baseProject, delta.localProject);
                }
                throw error;
            }
            },
            { requireCrossRealmLock: true },
        );
        // 本地缓存不是完成回执；合成图已有本人素材身份，再用当前 document.commit
        // 保存图与效果标记，避免调用旧 Go generated-assets 路由。
        assertUserScope(expected);
        if (getActiveUserScope() === scope) {
            const { syncLocalCanvasProjectToBackend } = await import("@/services/local-workspace-repository");
            await syncLocalCanvasProjectToBackend(input.projectId, expected);
        }
        assertUserScope(expected);
        return useCanvasStore.getState().projects.find((project) => project.id === input.projectId) ?? persisted;
    } finally {
        unregisterAttempt();
    }
}
import { isCanvasRevision } from "@/lib/canvas/canvas-server-revision";
