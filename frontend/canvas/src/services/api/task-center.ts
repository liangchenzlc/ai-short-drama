import { generationErrorMessage } from "@/lib/generation-error";
import { assertUserScope, captureUserScope, isUserScopeAbandonedError, userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { subscribeUserScope } from "@/lib/user-scope";
import { http, apiBaseURL, ApiError, type BackendEnvelope, type HttpRequestConfig } from "@/services/api/request";
import { localForageStorageForScope } from "@/lib/localforage-storage";
import { createCanvasTaskAdmission } from "@/services/host-generation-admission";
import { consumeTaskTextStream, createTaskTextStreamParser, type TaskTextStreamEvent } from "@/services/api/task-text-stream";
import { recordDiagnosticEvent } from "@/services/diagnostics/client-diagnostics";

export type { BackendEnvelope } from "@/services/api/request";

export type TaskStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type ProviderCancelStatus = "requested" | "confirmed" | "uncertain";
export type GenerationTaskResultState = "NOT_AVAILABLE" | "PENDING_MATERIALIZATION" | "MATERIALIZING" | "READY" | "FAILED_RETRYABLE" | "FAILED_PERMANENT";
export type GenerationTaskOutput = {
    outputIndex: number;
    mediaType: "image" | "video" | "audio";
    providerArtifactRef?: string;
    materializedAssetId?: string;
    materializationErrorCode?: string;
};

export type GenerationTaskDelivery = {
    outputIndex: number;
    phase: "download" | "upload" | "verify" | "complete";
    downloadedBytes: number;
    uploadedBytes: number;
    totalBytes: number | null;
};

export type GenerationTask = {
    failureDiagnostics?: import("@/lib/generation-error").GenerationFailureDiagnostics;
    id: string;
    clientOperationId?: string;
    retryOf?: string;
    attemptGroupId?: string;
    projectId?: string;
    type: string;
    status: TaskStatus;
    progress?: number;
    stage?: string;
    prompt: string;
    operation?: string;
    provider?: string;
    model?: string;
    providerRequestId?: string;
    canResume?: boolean;
    providerCancelStatus?: ProviderCancelStatus;
    providerCancelError?: string;
    providerCancelAttempts?: number;
    providerCancelRequestedAt?: string;
    providerCancelledAt?: string;
    errorCode?: string;
    officialStatus?: "pending" | "processing" | "completed" | "failed" | "cancelled";
    receiptRecorded?: boolean;
    previewUrl?: string;
    previewKind?: "image" | "video";
    previewPosterUrl?: string;
    inputJson?: string;
    resultJson?: string;
    resultState?: GenerationTaskResultState;
    outputs?: GenerationTaskOutput[];
    delivery?: GenerationTaskDelivery[];
    textDraft?: string;
    textDraftSequence?: number;
    error?: string;
    attempts: number;
    startedAt?: string;
    completedAt?: string;
    createdAt: string;
    updatedAt: string;
    clientContext?: {
        source?: string;
        sceneId?: string;
        conversationId?: string;
        messageId?: string;
        nodeId?: string;
        sourceNodeId?: string;
        batchIndex?: number;
        batchCount?: number;
            chapterId?: string;
		chapterOperation?: "characters" | "storyboard";
		shotId?: string;
		workflowStepId?: string;
		artifactType?: string;
	};
    created_at?: string;
    updated_at?: string;
};

export type ProviderTaskQueryResult = {
    task: GenerationTask;
    providerStatus: string;
    recovered: boolean;
};

export type TaskTextDelta = {
    id: string;
    taskId: string;
    sequence: number;
    content: string;
    byteCount: number;
    createdAt: string;
    expiresAt: string;
};

export type TaskTextReplay = {
    deltas: TaskTextDelta[];
    textDraft?: string;
    finalText?: string;
    complete: boolean;
    status: TaskStatus;
    stage?: string;
    progress: number;
    error?: string;
};

export type TaskLog = {
    summary?: string;
    id: string;
    taskId: string;
    level: "info" | "warn" | "error";
    stage: string;
    errorCode?: string;
    provenance: "task_state" | "provider_observation" | "background_reconcile" | "manual_refresh" | "backend";
    observedAt?: string;
    createdAt: string;
};

export type CreateTaskInput = {
    projectId?: string;
    type?: string;
    operation?: string;
    prompt: string;
    provider?: string;
    model?: string;
	logicalModelId?: string;
    input?: Record<string, unknown>;
};

export type CanvasStoryboardTaskInput = CreateTaskInput & {
    projectId: string;
    type: "canvas_text";
    operation: "storyboard";
    input: Record<string, unknown> & {
        mode: "text";
        prompt: string;
        canvasAssets: import("@/lib/canvas/canvas-storyboard-assets").StoryboardAssetCatalogItem[];
        requirements: string;
        projectStyle: import("@/lib/canvas/canvas-storyboard-context").StoryboardGenerationContext["projectStyle"];
        characters: import("@/lib/canvas/canvas-storyboard-context").StoryboardGenerationContext["characters"];
        shotDurationSeconds: number;
        shotCount: number;
        metadata: { nodeId: string; sourceNodeId: string; clientOperationId: string } & Record<string, unknown>;
    };
};
const canvasTaskAdmission = createCanvasTaskAdmission<GenerationTask>({
    store: (scope) => localForageStorageForScope(scope.userScope),
    assertCurrent: assertUserScope,
    saveSource: async (input, scope) => {
        const { persistCanvasGenerationSource } = await import("@/services/canvas-generation-consumer");
        await persistCanvasGenerationSource(input, scope);
    },
    post: (input, operationId, expectedScope, signal) => http.post<GenerationTask>("/tasks", input, {
        expectedScope, signal, headers: { "Idempotency-Key": operationId },
    }),
    isUncertain: (error) => error instanceof ApiError && (error.status === undefined || error.status === 408 || error.status >= 500),
});

export function createGenerationTask(input: CreateTaskInput, config?: HttpRequestConfig) {
    const expectedScope = config?.expectedScope ?? captureUserScope();
    const submission = input.projectId && input.type?.startsWith("canvas_")
        ? canvasTaskAdmission.submit(input, expectedScope, config?.signal)
        : http.post<GenerationTask>("/tasks", input, config);
    return submission.then((task) => {
        recordDiagnosticEvent({ level: "info", category: "task", message: "任务已创建", taskId: task.id, projectId: task.projectId });
        notifyCanvasTaskCreated(task);
        return task;
    });
}

export type GenerationTaskPageRequest = {
    limit: number;
    projectId?: string;
    clientOperationId?: string;
    activeOnly: boolean;
    sourceNodeId?: string;
    cursor?: string;
};

type GenerationTaskPage<T> = { tasks: T[]; nextCursor?: string };
type GenerationTaskListOptions = { projectId?: string; activeOnly?: boolean; clientOperationId?: string; sourceNodeId?: string };
type GenerationTaskListDependencies = {
    listBackend?(limit: number, options?: GenerationTaskListOptions, signal?: AbortSignal): Promise<GenerationTask[]>;
    listBackendPage?(request: GenerationTaskPageRequest, signal?: AbortSignal): Promise<GenerationTaskPage<GenerationTask>>;
};

const defaultGenerationTaskListDependencies: GenerationTaskListDependencies = {
    listBackendPage: async (page, signal) => ({
        tasks: await http.get<GenerationTask[]>("/tasks", {
                params: { pageSize: Math.min(page.limit, 100), projectId: page.projectId, clientOperationId: page.clientOperationId, sourceNodeId: page.sourceNodeId, activeOnly: page.activeOnly || undefined },
                signal,
            }),
    }),
};

export async function listGenerationTasks(limit = 30, options?: GenerationTaskListOptions, dependencies: GenerationTaskListDependencies = defaultGenerationTaskListDependencies, signal?: AbortSignal) {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const boundedLimit = Number.isFinite(limit) ? Math.max(1, Math.min(10_000, Math.trunc(limit))) : 30;
    const baseRequest = {
        limit: Math.min(100, boundedLimit),
        ...(options?.projectId ? { projectId: options.projectId } : {}),
        ...(options?.clientOperationId ? { clientOperationId: options.clientOperationId } : {}),
        ...(options?.sourceNodeId ? { sourceNodeId: options.sourceNodeId } : {}),
        activeOnly: options?.activeOnly === true,
    } satisfies GenerationTaskPageRequest;
    const backendPageReader =
        dependencies.listBackendPage ??
        (async (page: GenerationTaskPageRequest, pageSignal?: AbortSignal) => ({
            tasks:
                (await dependencies.listBackend?.(
                    page.limit,
                    {
                        ...(page.projectId ? { projectId: page.projectId } : {}),
                        ...(page.clientOperationId ? { clientOperationId: page.clientOperationId } : {}),
                        ...(page.sourceNodeId ? { sourceNodeId: page.sourceNodeId } : {}),
                        activeOnly: page.activeOnly,
                    },
                    pageSignal,
                )) ?? [],
        }));
    const backendTasks = await collectGenerationTaskPages(backendPageReader, baseRequest, boundedLimit, signal);
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    return backendTasks
        .filter((task) => !options?.projectId || task.projectId === options.projectId)
        .filter((task) => !options?.clientOperationId || task.clientOperationId === options.clientOperationId)
        .filter((task) => !options?.sourceNodeId || task.clientContext?.sourceNodeId === options.sourceNodeId)
        .filter((task) => !options?.activeOnly || task.status === "queued" || task.status === "running")
        .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt) || right.id.localeCompare(left.id))
        .slice(0, boundedLimit);
}

async function collectGenerationTaskPages<T>(readPage: (request: GenerationTaskPageRequest, signal?: AbortSignal) => Promise<GenerationTaskPage<T>>, baseRequest: GenerationTaskPageRequest, limit: number, signal?: AbortSignal) {
    const items: T[] = [];
    const seenCursors = new Set<string>();
    let cursor: string | undefined;
    do {
        if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
        const response = await readPage({ ...baseRequest, ...(cursor ? { cursor } : {}) }, signal);
        const page = Array.isArray(response) ? { tasks: response as T[] } : response;
        items.push(...page.tasks);
        if (!page.nextCursor || seenCursors.has(page.nextCursor)) break;
        seenCursors.add(page.nextCursor);
        cursor = page.nextCursor;
    } while (items.length < limit);
    return items.slice(0, limit);
}

export function queryGenerationTask(id: string, options?: { signal?: AbortSignal; expectedScope?: CapturedUserScope }) {
    return http.get<GenerationTask>(`/tasks/${encodeURIComponent(id)}`, { signal: options?.signal, expectedScope: options?.expectedScope });
}

type GenerationTaskSubscriptionDependencies = {
    queryTask(id: string, options?: { signal?: AbortSignal; expectedScope?: CapturedUserScope }): Promise<GenerationTask>;
    waitTask(id: string, options?: { initialTask?: GenerationTask; onTaskUpdate?: (task: GenerationTask) => void; signal?: AbortSignal; expectedScope?: CapturedUserScope }): Promise<GenerationTask>;
    notifyTaskChanged?: (task: GenerationTask) => void;
};

export function createGenerationTaskSubscriptionService(dependencies: GenerationTaskSubscriptionDependencies) {
    type Entry = {
        listeners: Set<(task: GenerationTask) => void>;
        scope: CapturedUserScope;
        controller: AbortController;
        unsubscribeScope: () => void;
        latest?: GenerationTask;
        observation?: Promise<void>;
        retryTimer?: ReturnType<typeof setTimeout>;
        refreshRequested?: boolean;
    };
    const entries = new Map<string, Entry>();
    const active = (entry: Entry) => entry.listeners.size > 0 && !entry.controller.signal.aborted && userScopeMatches(entry.scope);
    const terminal = (task?: GenerationTask) => task?.status === "succeeded" || task?.status === "failed" || task?.status === "cancelled";
    const stop = (key: string, entry: Entry) => {
        if (entries.get(key) !== entry) return;
        entries.delete(key);
        if (entry.retryTimer) clearTimeout(entry.retryTimer);
        entry.controller.abort();
        entry.unsubscribeScope();
        entry.listeners.clear();
    };
    const publish = (entry: Entry, task: GenerationTask) => {
        if (!active(entry)) return;
        entry.latest = task;
        for (const listener of [...entry.listeners]) {
            if (!active(entry)) return;
            if (entry.listeners.has(listener)) listener(task);
        }
        if (!active(entry)) return;
        // Auxiliary broadcast failures must never prevent direct subscribers
        // from receiving a durable task update.
        try {
            if (dependencies.notifyTaskChanged) dependencies.notifyTaskChanged(task);
            else if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
                window.dispatchEvent(new CustomEvent("canvas:task-updated", { detail: { task } }));
            }
        } catch (error) {
            console.warn("生成任务的辅助通知失败，本地订阅者已正常更新", { taskId: task.id, error });
        }
    };
    const observe = (id: string, entry: Entry) => {
        if (entry.observation || entry.retryTimer || !active(entry) || terminal(entry.latest)) return;
        const observation = (async () => {
            const options = { signal: entry.controller.signal, expectedScope: entry.scope };
            const initial = await dependencies.queryTask(id, options);
            publish(entry, initial);
            if (!active(entry) || terminal(initial)) return;
            const result = await dependencies.waitTask(id, {
                ...options,
                initialTask: initial,
                onTaskUpdate: (task) => publish(entry, task),
            });
            publish(entry, result);
        })();
        entry.observation = observation;
        void observation.then(() => {
            if (entry.observation !== observation) return;
            entry.observation = undefined;
            if (entry.refreshRequested && active(entry)) {
                entry.refreshRequested = false;
                entry.latest = undefined;
                observe(id, entry);
            }
        }, (error) => {
            if (entry.observation !== observation) return;
            entry.observation = undefined;
            if (entry.refreshRequested && active(entry)) {
                entry.refreshRequested = false;
                entry.latest = undefined;
                observe(id, entry);
                return;
            }
            if (!active(entry) || terminal(entry.latest)) return;
            console.warn("生成任务观察中断，将继续查询原任务", { taskId: id, error: error instanceof Error ? error.message : String(error) });
            entry.retryTimer = setTimeout(() => {
                entry.retryTimer = undefined;
                observe(id, entry);
            }, 2000);
        });
    };
    return {
        subscribe(ids: readonly string[], listener: (task: GenerationTask) => void) {
            const uniqueIds = [...new Set(ids)];
            const scope = captureUserScope();
            for (const id of uniqueIds) {
                const key = JSON.stringify([scope.userScope, scope.epoch, id]);
                let entry = entries.get(key);
                if (!entry) {
                    entry = { listeners: new Set(), scope, controller: new AbortController(), unsubscribeScope: () => {} };
                    const current = entry;
                    entry.unsubscribeScope = subscribeUserScope(() => { if (!userScopeMatches(current.scope)) stop(key, current); });
                    entries.set(key, entry);
                }
                entry.listeners.add(listener);
                if (terminal(entry.latest)) {
                    if (entry.observation) entry.refreshRequested = true;
                    else entry.latest = undefined;
                } else if (entry.latest) listener(entry.latest);
                observe(id, entry);
            }
            return () => {
                for (const id of uniqueIds) {
                    const key = JSON.stringify([scope.userScope, scope.epoch, id]);
                    const entry = entries.get(key);
                    if (!entry) continue;
                    entry.listeners.delete(listener);
                    if (!entry.listeners.size) stop(key, entry);
                }
            };
        },
    };
}

const generationTaskSubscriptionService = createGenerationTaskSubscriptionService({
    queryTask: (id, options) => queryGenerationTask(id, options),
    waitTask: (id, options) => waitForGenerationTask(id, options),
});

export function subscribeGenerationTasks(ids: readonly string[], listener: (task: GenerationTask) => void) {
    return generationTaskSubscriptionService.subscribe(ids, listener);
}

export function appendTaskTextDelta(id: string, content: string) {
    return http.post<TaskTextDelta>(`/tasks/${encodeURIComponent(id)}/text-deltas`, { content });
}

export function completeTextReplayTask(id: string, text: string) {
    return http.post<GenerationTask>(`/tasks/${encodeURIComponent(id)}/text-replay-complete`, { text });
}

export function queryTaskTextReplay(id: string, after = 0) {
    return http.get<TaskTextReplay>(`/tasks/${encodeURIComponent(id)}/text-deltas`, { params: { after } });
}

export function retryGenerationTask(id: string) {
    return http.post<GenerationTask>(`/tasks/${encodeURIComponent(id)}/retry`);
}

export function resumeGenerationTask(id: string, scope: CapturedUserScope) {
    return http.post<GenerationTask>(`/tasks/${encodeURIComponent(id)}/resume`, undefined, { expectedScope: scope });
}

export function cancelGenerationTask(id: string) {
    return http.post<GenerationTask>(`/tasks/${encodeURIComponent(id)}/cancel`).then((task) => {
        window.dispatchEvent(new CustomEvent("canvas:task-cancelled", { detail: { task } }));
        return task;
    });
}

export function queryFailedVideoProviderTask(id: string, options?: { signal?: AbortSignal }) {
    return http.post<ProviderTaskQueryResult>(`/tasks/${encodeURIComponent(id)}/query-provider`, undefined, { timeout: 0, signal: options?.signal });
}

export function canRetrieveVideoResult(task: GenerationTask) {
    return task.status === "failed" && (task.type.startsWith("canvas_video") || task.type.startsWith("video_")) && Boolean(task.providerRequestId);
}

export function refreshGenerationTaskStatus(id: string, options?: { signal?: AbortSignal }) {
    return http.get<GenerationTask>(`/tasks/${encodeURIComponent(id)}`, { signal: options?.signal });
}

export function deleteGenerationTask(id: string) {
    return http.delete<void>(`/tasks/${encodeURIComponent(id)}`);
}

export async function listTaskLogs(id: string, options?: { signal?: AbortSignal }) {
    const raw = await http.get<Array<{ summary?: unknown; level?: unknown; message?: unknown; payload?: unknown; createdAt?: unknown }>>(`/tasks/${encodeURIComponent(id)}/logs`, { signal: options?.signal });
    return raw.map((log, index) => projectBackendSafeTaskLog(id, log, index));
}

export function formatTaskLog(log: TaskLog) {
    if (log.summary) return log.summary;
    return [`stage=${log.stage}`, ...(log.errorCode ? [`error=${log.errorCode}`] : []), `provenance=${log.provenance}`, ...(log.observedAt ? [`observedAt=${log.observedAt}`] : [])].join(" ");
}

export function projectBackendSafeTaskLog(taskId: string, raw: { summary?: unknown; level?: unknown; message?: unknown; payload?: unknown; createdAt?: unknown }, index: number): TaskLog {
    const text = [raw.message, raw.payload].filter((value): value is string => typeof value === "string").join(" ");
    const stage = safeTaskLogStage(text) || "backend_event";
    const errorCode = safeTaskLogErrorCode(text);
    const createdAt = typeof raw.createdAt === "string" && Number.isFinite(Date.parse(raw.createdAt)) ? raw.createdAt : "1970-01-01T00:00:00.000Z";
    return {
        id: `safe:${taskId}:${index}`,
        ...(typeof raw.summary === "string" ? { summary: raw.summary } : {}),
        taskId,
        level: raw.level === "error" ? "error" : raw.level === "warn" ? "warn" : "info",
        stage,
        ...(errorCode ? { errorCode } : {}),
        provenance: "backend",
        createdAt,
    };
}

function safeTaskLogStage(value: unknown) {
    if (typeof value !== "string") return undefined;
    const match = value.match(/(?:^|[^a-z0-9_])(queued|submitting|submitted|generating|submission_unknown|processing|completed|succeeded|failed|cancelled)(?:$|[^a-z0-9_])/i);
    return match?.[1]?.toLowerCase();
}

const SAFE_TASK_LOG_ERROR_CODES = new Set(["provider_query_failed", "provider_submission_unknown", "provider_reference_invalid"]);

function safeTaskLogErrorCode(value: unknown) {
    if (typeof value !== "string") return undefined;
    for (const match of value.matchAll(/(?:model|provider)_[a-z0-9_]{2,80}/gi)) {
        const errorCode = match[0].toLowerCase();
        if (SAFE_TASK_LOG_ERROR_CODES.has(errorCode)) return errorCode;
    }
    return undefined;
}

export type WaitForGenerationTaskOptions = {
    signal?: AbortSignal;
    intervalMs?: number;
    timeoutMs?: number;
    initialTask?: GenerationTask;
    onTaskUpdate?: (task: GenerationTask) => void;
    onTextDelta?: (text: string) => void;
    useTextEvents?: boolean;
    expectedScope?: CapturedUserScope;
};

export function shouldUseTaskTextEvents(options?: Pick<WaitForGenerationTaskOptions, "onTextDelta" | "useTextEvents">) {
    return Boolean(options?.onTextDelta || options?.useTextEvents);
}

export async function waitForGenerationTask(id: string, options?: WaitForGenerationTaskOptions) {
    if (shouldUseTaskTextEvents(options)) return waitForGenerationTaskTextEvents(id, options || {});
    const startedAt = Date.now();
    const intervalMs = options?.intervalMs || 2000;
    let lastTask = options?.initialTask;
    let lastQueryError: unknown;
    let consecutiveFailures = 0;
    try {
        while (Date.now() - startedAt < (options?.timeoutMs || taskWaitTimeoutMs(lastTask))) {
            if (options?.signal?.aborted) throw new DOMException("Aborted", "AbortError");
            let task: GenerationTask;
            try {
                task = await queryGenerationTask(id, { signal: options?.signal, expectedScope: options?.expectedScope });
                if (options?.expectedScope) assertUserScope(options.expectedScope);
                lastTask = task;
                lastQueryError = undefined;
                consecutiveFailures = 0;
                options?.onTaskUpdate?.(task);
            } catch (error) {
                if (isUserScopeAbandonedError(error)) throw error;
                lastQueryError = error;
                consecutiveFailures += 1;
                // 连续失败说明查询通道已不可用，继续轮询只会空转到整体超时；
                // 保留少量容忍度（约 10 秒）以跳过瞬时抖动后直接报错，便于用户尽早处理。
                if (consecutiveFailures >= 5) {
                    throw error instanceof Error ? error : new Error(String(error));
                }
                await delay(intervalMs, options?.signal);
                continue;
            }
            if (task.status === "succeeded") {
                return task;
            }
            if (task.status === "failed" || task.status === "cancelled") {
                throw new Error(task.error ? generationErrorMessage(task.error) : `任务${task.status === "cancelled" ? "已取消" : "失败"}`);
            }
            await delay(intervalMs, options?.signal);
        }
    } catch (error) {
        if (options?.signal?.aborted) {
            // Abort 只停止当前页面的状态监听，不能把已发起的上游任务改成取消状态。
            throw new DOMException("Aborted", "AbortError");
        }
        throw error;
    }
    throw new Error(lastQueryError instanceof Error ? `任务状态同步失败：${lastQueryError.message}` : "任务执行超时，请稍后重试");
}

async function waitForGenerationTaskTextEvents(id: string, options: WaitForGenerationTaskOptions) {
    const startedAt = Date.now();
    const intervalMs = options.intervalMs || 1000;
    const expectedScope = options.expectedScope ?? captureUserScope();
    assertUserScope(expectedScope);
    let lastTask = options.initialTask;
    let lastEventId = 0;
    let fullText = "";
    let lastStreamError: unknown;
    if (!lastTask) {
        lastTask = await queryGenerationTask(id, { signal: options.signal, expectedScope });
        assertUserScope(expectedScope);
        options.onTaskUpdate?.(lastTask);
    }
    if (Number.isSafeInteger(lastTask.textDraftSequence) && (lastTask.textDraftSequence ?? -1) >= 0) {
        lastEventId = lastTask.textDraftSequence ?? 0;
        fullText = lastTask.textDraft || "";
        if (fullText) options.onTextDelta?.(fullText);
    }
    const timeoutMs = options.timeoutMs || taskWaitTimeoutMs(lastTask);
    while (Date.now() - startedAt < timeoutMs) {
        if (options.signal?.aborted) throw new DOMException("Aborted", "AbortError");
        assertUserScope(expectedScope);
        let terminalReceived = false;
        try {
            const base = String(apiBaseURL).replace(/\/+$/, "");
            const cursor = lastEventId > 0 ? `?after=${encodeURIComponent(String(lastEventId))}` : "";
            const path = `/tasks/${encodeURIComponent(id)}/text-events`;
            const response = await fetch(`${base}${path}${cursor}`, {
                headers: { Accept: "text/event-stream", "X-Canvas-Actor": expectedScope.userScope },
                credentials: "include",
                signal: options.signal,
            });
            if (!response.ok) throw new TaskTextStreamFatalError(await taskTextStreamHTTPError(response));
            if (!(response.headers.get("content-type") || "").toLowerCase().includes("text/event-stream")) {
                throw new TaskTextStreamFatalError("任务文本流接口未返回事件流，请检查后端地址和反向代理配置");
            }
            if (!response.body) throw new Error("任务文本流不可用");
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            const parser = createTaskTextStreamParser();
            const onEvent = (event: TaskTextStreamEvent) => {
                assertUserScope(expectedScope);
                const payload = asTaskTextStreamRecord(event.data);
                if (event.event === "delta") {
                    const sequence = numberValue(payload.sequence) || event.id || 0;
                    if (sequence <= lastEventId) return;
                    const content = typeof payload.content === "string" ? payload.content : "";
                    lastEventId = sequence;
                    if (!content) return;
                    fullText += content;
                    options.onTextDelta?.(fullText);
                    if (lastTask) {
                        lastTask = { ...lastTask, textDraft: fullText, textDraftSequence: lastEventId };
                        options.onTaskUpdate?.(lastTask);
                    }
                    return;
                }
                if (event.event === "progress") {
                    if (!lastTask) return;
                    lastTask = {
                        ...lastTask,
                        ...(isTaskStatus(payload.status) ? { status: payload.status } : {}),
                        ...(typeof payload.stage === "string" ? { stage: payload.stage } : {}),
                        ...(numberValue(payload.progress) !== undefined ? { progress: numberValue(payload.progress) } : {}),
                    };
                    options.onTaskUpdate?.(lastTask);
                    return;
                }
                if (event.event === "terminal") {
                    terminalReceived = true;
                    if (typeof payload.finalText === "string" && payload.finalText !== fullText) {
                        fullText = payload.finalText;
                        options.onTextDelta?.(fullText);
                    }
                    return;
                }
                if (event.event === "error") throw new Error(typeof payload.message === "string" ? payload.message : "任务文本流不可用");
            };
            try {
                for (;;) {
                    const { done, value } = await reader.read();
                    assertUserScope(expectedScope);
                    if (done) break;
                    consumeTaskTextStream(parser, decoder.decode(value, { stream: true }), onEvent);
                }
                consumeTaskTextStream(parser, decoder.decode(), onEvent, true);
            } finally {
                await reader.cancel().catch(() => undefined);
                reader.releaseLock();
            }
            if (terminalReceived) {
                const completed = await queryGenerationTask(id, { signal: options.signal, expectedScope });
                assertUserScope(expectedScope);
                options.onTaskUpdate?.(completed);
                if (completed.status === "succeeded") return completed;
                if (completed.status === "failed" || completed.status === "cancelled") {
                    throw new TaskTextStreamFatalError(completed.error ? generationErrorMessage(completed.error) : `任务${completed.status === "cancelled" ? "已取消" : "失败"}`);
                }
            }
            lastStreamError = new Error("任务文本流连接提前结束");
        } catch (error) {
            if (options.signal?.aborted) throw new DOMException("Aborted", "AbortError");
            if (isUserScopeAbandonedError(error)) throw error;
            if (error instanceof TaskTextStreamFatalError) throw error;
            lastStreamError = error;
        }
        await delay(intervalMs, options.signal);
    }
    throw new Error(lastStreamError instanceof Error ? `任务文本流同步失败：${lastStreamError.message}` : "任务执行超时，请稍后重试");
}

function asTaskTextStreamRecord(value: unknown): Record<string, unknown> {
    return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function numberValue(value: unknown) {
    return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function isTaskStatus(value: unknown): value is TaskStatus {
    return value === "queued" || value === "running" || value === "succeeded" || value === "failed" || value === "cancelled";
}

class TaskTextStreamFatalError extends Error {
    constructor(message: string) {
        super(message);
        this.name = "TaskTextStreamFatalError";
    }
}

async function taskTextStreamHTTPError(response: Response) {
    try {
        const payload = await response.json() as { msg?: unknown };
        if (typeof payload.msg === "string" && payload.msg.trim()) return payload.msg;
    } catch {
        // SSE 错误响应可能是空正文或网关 HTML，只返回状态码，避免泄露正文。
    }
    return `任务文本流请求失败（HTTP ${response.status}）`;
}

function taskWaitTimeoutMs(task?: GenerationTask) {
    const type = task?.type || "";
    if (type.includes("storyboard")) return 13 * 60 * 1000;
    if (type.includes("video")) return 32 * 60 * 1000;
    if (type.includes("image")) return 10 * 60 * 1000;
    if (type.includes("text") || type.includes("audio")) return 12 * 60 * 1000;
    return 10 * 60 * 1000;
}

function delay(ms: number, signal?: AbortSignal) {
    return new Promise<void>((resolve, reject) => {
        const timer = window.setTimeout(resolve, ms);
        signal?.addEventListener(
            "abort",
            () => {
                window.clearTimeout(timer);
                reject(new DOMException("Aborted", "AbortError"));
            },
            { once: true },
        );
    });
}

function notifyCanvasTaskCreated(task: GenerationTask) {
    if (typeof window === "undefined" || !task.projectId) return;
    window.dispatchEvent(new CustomEvent("canvas:task-created", { detail: { task } }));
}
