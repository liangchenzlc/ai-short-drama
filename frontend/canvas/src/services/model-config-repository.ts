import { getLocalModelConfig, saveLocalModelConfig, type LocalModelConfigPayload } from "@/services/api/workspace";
import { normalizeConfigSnapshot, useConfigStore, type AiConfig } from "@/stores/use-config-store";
import { reconcileHostModelConfigAck } from "@/services/host-model-config-ack";
import { ApiError } from "@/services/api/request";
import { assertUserScope, captureUserScope, type CapturedUserScope } from "@/lib/user-scope-guard";

export type ModelConfigPersistenceState = {
    status: "idle" | "hydrating" | "saving" | "saved" | "error";
    revision: string;
    dirty: boolean;
    error: string;
    failure?: "conflict" | "invalid" | "retryable";
};

type ModelConfigRepositoryDependencies = {
    read: () => Promise<LocalModelConfigPayload>;
    write: (config: AiConfig, expectedRevision: string) => Promise<{ saved: boolean; revision: string; config?: AiConfig }>;
    acknowledge?: (submitted: AiConfig, current: AiConfig, durable: AiConfig) => AiConfig;
    applyRefresh?: (config: AiConfig) => void;
    assertActive?: () => void;
};

export function createModelConfigRepository(dependencies: ModelConfigRepositoryDependencies) {
    let state: ModelConfigPersistenceState = { status: "idle", revision: "0", dirty: false, error: "" };
    let hydrated = false;
    let latestConfig: AiConfig | null = null;
    let generation = 0;
    let drainPromise: Promise<void> | null = null;
    let conflictRevision: string | null = null;
    let resolveHydration: (() => void) | null = null;
    const hydrationBarrier = new Promise<void>((resolve) => {
        resolveHydration = resolve;
    });
    const listeners = new Set<(next: ModelConfigPersistenceState) => void>();

    const publish = (patch: Partial<ModelConfigPersistenceState>) => {
        state = { ...state, ...patch };
        listeners.forEach((listener) => listener(state));
    };

    const hydrate = async () => {
        publish({ status: "hydrating", error: "" });
        try {
            dependencies.assertActive?.();
            const result = await dependencies.read();
            dependencies.assertActive?.();
            state = { status: "idle", revision: result.revision, dirty: Boolean(latestConfig), error: "" };
            if (conflictRevision !== result.revision) conflictRevision = null;
            hydrated = true;
            resolveHydration?.();
            resolveHydration = null;
            if (latestConfig) void scheduleDrain();
            return result;
        } catch (error) {
            publish({ status: "error", error: error instanceof Error ? error.message : "读取模型配置失败" });
            throw error;

        }
    };

    const runDrain = async () => {
        while (hydrated && latestConfig && state.dirty) {
            const config = latestConfig;
            const savingGeneration = generation;
            publish({ status: "saving", error: "", failure: undefined });
            try {
                dependencies.assertActive?.();
                const result = await dependencies.write(config, state.revision);
                dependencies.assertActive?.();
                if (result.config && latestConfig && dependencies.acknowledge) latestConfig = dependencies.acknowledge(config, latestConfig, result.config);
                state = { status: "saved", revision: result.revision, dirty: generation !== savingGeneration, error: "" };
            } catch (error) {
                const failure = error instanceof ApiError && error.status === 409 ? "conflict" : error instanceof ApiError && error.status === 422 ? "invalid" : "retryable";
                if (failure !== "conflict" && generation !== savingGeneration) continue;
                if (failure === "conflict") conflictRevision = state.revision;
                publish({ status: "error", dirty: true, failure, error: error instanceof Error ? error.message : "保存模型配置失败" });
                return;
            }
        }
        listeners.forEach((listener) => listener(state));
    };

    const scheduleDrain = (): Promise<void> => {
        if (!hydrated) return hydrationBarrier.then(scheduleDrain);
        if (conflictRevision === state.revision) return Promise.resolve();
        if (!drainPromise) {
            drainPromise = runDrain().finally(() => {
                drainPromise = null;
            });
        }
        return drainPromise;
    };

    const commit = (config: AiConfig) => {
        latestConfig = config;
        generation += 1;
        publish({ dirty: true });
        return scheduleDrain();
    };

    const refresh = async (merge: (durable: AiConfig) => AiConfig = config => config, assertActive: () => void = () => {}) => {
        const observedGeneration = generation;
        dependencies.assertActive?.();
        assertActive();
        if (drainPromise) await drainPromise;
        dependencies.assertActive?.();
        assertActive();
        const assertClean = () => {
            if (!hydrated || state.dirty || conflictRevision !== null || generation !== observedGeneration) {
                throw new Error("模型配置仍有未保存输入或冲突，请先处理草稿后更新企业目录");
            }
        };
        assertClean();
        const result = await dependencies.read();
        dependencies.assertActive?.();
        assertActive();
        assertClean();
        const config = merge(result.config);
        dependencies.applyRefresh?.(config);
        latestConfig = config;
        generation += 1;
        publish({ status: "saved", revision: result.revision, dirty: false, error: "" });
        return { ...result, config };
    };

    const discardAndReload = async () => {
        const observedGeneration = generation;
        try {
            dependencies.assertActive?.();
            if (drainPromise) await drainPromise;
            dependencies.assertActive?.();
            const result = await dependencies.read();
            dependencies.assertActive?.();
            if (generation !== observedGeneration) throw new Error("重新读取期间出现新的更改，请确认后重试");
            dependencies.applyRefresh?.(result.config);
            latestConfig = result.config;
            generation += 1;
            conflictRevision = null;
            publish({ status: "saved", revision: result.revision, dirty: false, error: "", failure: undefined });
        } catch (error) {
            publish({ status: "error", dirty: true, error: error instanceof Error ? error.message : "重新读取失败" });
            throw error;
        }
    };

    return {
        hydrate,
        refresh,
        discardAndReload,
        commit,
        flush: scheduleDrain,
        getState: () => state,
        subscribe: (listener: (next: ModelConfigPersistenceState) => void) => {
            listeners.add(listener);
            return () => listeners.delete(listener);
        },
    };
}

let applyingAcknowledgement = false;
function applyAcknowledgedConfig(config: AiConfig) {
    const normalized = normalizeConfigSnapshot({ config }).config;
    applyingAcknowledgement = true;
    try { useConfigStore.getState().replaceConfig(normalized); }
    finally { applyingAcknowledgement = false; }
    return normalized;
}
type ScopedRepository = {
    scope: CapturedUserScope;
    hydrated: boolean;
    repository: ReturnType<typeof createModelConfigRepository>;
};

let active: ScopedRepository | undefined;
const listeners = new Set<(state: ModelConfigPersistenceState) => void>();

function activeRepository(): ScopedRepository {
    const scope = captureUserScope();
    if (active?.scope.userScope === scope.userScope && active.scope.epoch === scope.epoch) return active;
    const repository = createModelConfigRepository({
        read: () => getLocalModelConfig(scope),
        write: (config, revision) => saveLocalModelConfig(config, revision, scope),
        acknowledge: (submitted, current, durable) => applyAcknowledgedConfig(reconcileHostModelConfigAck(submitted, current, durable)),
        applyRefresh: applyAcknowledgedConfig,
        assertActive: () => assertUserScope(scope),
    });
    const entry = { scope, hydrated: false, repository };
    repository.subscribe(state => {
        const current = captureUserScope();
        if (active === entry && current.userScope === scope.userScope && current.epoch === scope.epoch) listeners.forEach(listener => listener(state));
    });
    active = entry;
    return entry;
}

export function modelConfigAcknowledgementInProgress() { return applyingAcknowledgement; }

export async function hydrateModelConfig() {
    const entry = activeRepository();
    const result = await entry.repository.hydrate();
    assertUserScope(entry.scope);
    entry.hydrated = true;
    return result;
}
export function refreshModelConfig(merge: (durable: AiConfig) => AiConfig) {
    return activeRepository().repository.refresh(merge);
}
export function discardAndReloadModelConfig() { return activeRepository().repository.discardAndReload(); }
export function commitModelConfig(config: AiConfig) {
    const entry = activeRepository();
    return entry.hydrated ? entry.repository.commit(config) : Promise.resolve();
}
export function flushModelConfig() {
    const entry = activeRepository();
    return entry.hydrated ? entry.repository.flush() : Promise.resolve();
}
export function getModelConfigPersistenceState() { return activeRepository().repository.getState(); }
export function subscribeModelConfigPersistence(listener: (state: ModelConfigPersistenceState) => void) {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
}
