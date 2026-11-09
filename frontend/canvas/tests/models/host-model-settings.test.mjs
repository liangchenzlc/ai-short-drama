import assert from "node:assert/strict";
import test from "node:test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";

const sessionFile = fileURLToPath(new URL("../../src/lib/user-session.ts", import.meta.url));
const sessionImports = new Map([...readFileSync(sessionFile, "utf8").matchAll(/import \{([^}]+)\} from "([^"]+)";/g)].map(([, names, path]) => [path, names.split(",").map(name => name.trim()).filter(name => !name.startsWith("type "))]));
const stubs = {
    "@/stores/use-user-store": "export const useUserStore = Object.assign(() => undefined, { getState: () => ({ user: null }) }); export const defaultFeatureAvailability = {};",
    "@/services/api/workspace": "export const getLocalModelConfig = (...args) => globalThis.modelTestBoundary.modelRead(...args); export const saveLocalModelConfig = (...args) => globalThis.modelTestBoundary.modelWrite(...args);",
    "@/services/host-session": "export const getAuthenticatedCanvasBootstrap = async () => { throw new Error('unexpected bootstrap'); };",
    "@/services/api/generation-task": "export const prepareBackendGenerationTask = options => globalThis.modelTestBoundary.prepare(options); export const runBackendGenerationTask = () => { throw new Error('canvas task must not be submitted'); };",
    "@/services/api/request": "export class ApiError extends Error { constructor(message, options = {}) { super(message); Object.assign(this, options); } } export const http = { post: (...args) => globalThis.modelTestBoundary.post(...args), put: (...args) => globalThis.modelTestBoundary.put(...args), get: (...args) => globalThis.modelTestBoundary.get(...args) };",
    "@/lib/user-scope-guard": "export const captureUserScope = () => ({...globalThis.modelTestBoundary.scope}); export const assertUserScope = expected => { const live = captureUserScope(); if (live.userScope !== expected.userScope || live.epoch !== expected.epoch) throw new Error('账号已切换'); };",
};
const bundled = await build({
    stdin: { contents: 'export * from "./src/services/host-model-config.ts"; export * from "./src/services/host-model-config-ack.ts"; export * from "./src/services/model-config-repository.ts"; export * from "./src/services/host-model-test.ts"; export * from "./src/lib/user-session.ts"; export * from "./src/lib/model-connection-test.ts"; export * from "./src/stores/use-model-connection-tests.ts"; export * from "./src/lib/assistant-model.ts"; export { saveLocalModelConfig } from "./src/services/api/workspace.ts"; export { defaultConfig, normalizeConfigSnapshot, normalizeModelOptionValue, resolveModelChannel, logicalModelIDForConfig, resolveModelRequestConfig, useConfigStore } from "./src/stores/use-config-store.ts"; export { setActiveUserScope } from "./src/lib/user-scope.ts"; export { ApiError } from "@/services/api/request";', resolveDir: fileURLToPath(new URL("../..", import.meta.url)) },
    tsconfig: fileURLToPath(new URL("../../tsconfig.json", import.meta.url)), bundle: true, write: false, format: "esm", platform: "node", target: "node22",
    plugins: [{ name: "external-boundaries", setup(builder) {
        builder.onResolve({ filter: /^@\// }, args => {
            if (args.path in stubs) return { path: args.path, namespace: "controlled" };
            if (args.importer === sessionFile && args.path !== "@/stores/use-config-store") return { path: args.path, namespace: "session-boundary" };
        });
        builder.onLoad({ filter: /.*/, namespace: "controlled" }, args => ({ contents: stubs[args.path], loader: "js" }));
        builder.onLoad({ filter: /.*/, namespace: "session-boundary" }, args => ({ contents: sessionImports.get(args.path).map(name => `export const ${name} = {};`).join("\n"), loader: "js" }));
    } }],
});
const { sourceModelConfig, modelPreferences, defaultConfig, normalizeConfigSnapshot, normalizeModelOptionValue, resolveModelChannel, logicalModelIDForConfig, resolveModelRequestConfig, assistantModelOptions, saveLocalModelConfig, useConfigStore, localWorkspaceConfig, reconcileHostModelConfigAck, createModelConfigRepository, hydrateModelConfig, commitModelConfig, flushModelConfig, runHostModelTest, testChannelModelConnection, useModelConnectionTests, currentModelConnectionReceipt, setActiveUserScope, ApiError } = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`);
const channel = (id = "personal") => ({ id, name: "个人服务", baseUrl: "https://provider.example/v1", apiKey: "draft-key", secretKey: "draft-secret", apiFormat: "openai", enabled: true, models: ["model"], modelProfiles: [{ model: "model", capability: "text", protocol: "chat-completion" }] });
const config = () => normalizeConfigSnapshot({ config: { ...defaultConfig, textModel: "personal::model", model: "personal::model", channels: [channel()] } }).config;
const defer = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const tick = () => new Promise(resolve => setImmediate(resolve));

const hostModel = (fields = {}) => ({ id: "9007199254740999", name: "宿主文本", model_key: "current-model", provider: "openai", service_type: "text", enabled: true, has_api_key: true, is_default: true,
    ...fields });

test("画布滚轮偏好随账号模型偏好保存，模型更改和保存回执不抹掉用户选择", () => {
    const saved = sourceModelConfig({ row_version: "1", preferences: { size: "16:9", wheelBehavior: "pan" }, models: [hostModel()] });
    assert.equal(saved.wheelBehavior, "pan");
    assert.equal(modelPreferences({ ...saved, size: "4:3" }).wheelBehavior, "pan");
    const editing = { ...saved, wheelBehavior: "zoom" };
    const ack = reconcileHostModelConfigAck(saved, editing, saved);
    assert.equal(ack.wheelBehavior, "zoom");
});

test("模型和滚轮设置往返时保留个人预设及生成默认值", () => {
    const creation = { customPresets: [{ id: "p1", name: "晨雾", prompt: "晨雾中的山谷", modes: ["image"] }], image: { ratio: "16:9", count: "2" } };
    const saved = sourceModelConfig({ row_version: "1", preferences: { wheelBehavior: "pan", creation }, models: [hostModel()] });
    assert.deepEqual(saved.creation, creation);
    assert.deepEqual(modelPreferences({ ...saved, wheelBehavior: "zoom" }).creation, creation);
    const current = { ...saved, creation: { ...creation, image: { ratio: "9:16" } } };
    assert.deepEqual(reconcileHostModelConfigAck(saved, current, saved).creation, current.creation);
});

test("自动下载按账号偏好默认关闭，保存回执保留进行中的新选择", () => {
    const a = sourceModelConfig({ row_version: "1", preferences: { autoDownloadGeneratedMedia: "true", wheelBehavior: "pan" }, models: [hostModel()] });
    const b = sourceModelConfig({ row_version: "1", preferences: {}, models: [hostModel()] });
    assert.equal(a.autoDownloadGeneratedMedia, "true");
    assert.equal(b.autoDownloadGeneratedMedia, "false");
    assert.equal(modelPreferences(a).autoDownloadGeneratedMedia, "true");
    const current = { ...a, autoDownloadGeneratedMedia: "false" };
    const acknowledged = reconcileHostModelConfigAck(a, current, a);
    assert.equal(acknowledged.autoDownloadGeneratedMedia, "false");
    assert.equal(acknowledged.wheelBehavior, "pan");
});

test("宿主目录使用当前模型身份并保留协议能力和逻辑ID", () => {
    const runtime = { version: 1, api_format: "claude", protocol: "claude-api", reference_asset_origin: "https://reference.example", concurrency_limit: 3,
        capability_config: { text: { streaming: false, thinking: true } }, default_options: { thinking: true }, logical_capability_spec: { options: {} }, logical_capability_profiles: [{ options: {} }], video_capabilities_version: "fixture-v1" };
    const canonical = "host-9007199254740999::current-model";
    const value = sourceModelConfig({ row_version: "1", preferences: { textModel: canonical, model: canonical, assistantModel: canonical }, models: [hostModel({ runtime_profile: runtime, has_secret_key: true, headers: [{ name: "X-Private", has_value: true }] })], channels: [channel()] });
    assert.equal(value.channels.length, 1);
    assert.equal(value.textModel, canonical);
    assert.equal(value.assistantModel, canonical);
    assert.equal(normalizeModelOptionValue("personal::old-model", value.channels), "");
    assert.equal(normalizeModelOptionValue("host-9007199254740999::renamed-model", value.channels), canonical);
    assert.equal(value.channels[0].modelProfiles[0].logicalModelId, "9007199254740999");
    assert.deepEqual(value.channels[0].modelProfiles[0].capabilityConfig, runtime.capability_config);
    assert.deepEqual(value.channels[0].modelProfiles[0].defaultOptions, runtime.default_options);
    assert.deepEqual(value.channels[0].modelProfiles[0].logicalCapabilityProfiles, runtime.logical_capability_profiles);
    assert.equal(value.channels[0].concurrencyLimit, 3);
    assert.equal(value.channels[0].referenceAssetOrigin, runtime.reference_asset_origin);
    assert.equal(resolveModelRequestConfig(value, canonical).interfaceType, "claude-api");
    assert.equal(logicalModelIDForConfig(value), "9007199254740999");
    assert.equal(value.channels[0].apiKey, "");
    assert.deepEqual(value.channels[0].headers, [{ name: "X-Private", value: "" }]);
});

test("未知旧渠道即使模型同名也不解析到首个宿主模型或取得逻辑ID", () => {
    const value = sourceModelConfig({ row_version: "1", preferences: { model: "deleted::current-model" }, models: [hostModel()] });
    assert.equal(resolveModelChannel(value, value.model).enabled, false);
    assert.equal(logicalModelIDForConfig(value), "");
    assert.equal(resolveModelRequestConfig(value, value.model).credentialRef, undefined);
    assert.equal(useConfigStore.getState().isAiConfigReady(value, value.model), false);
});

test("宿主助手目录不再使用企业白名单，所有具备对话协议的文本模型都可用", () => {
    const models = [hostModel({ model_key: "gpt-6-astra" }), hostModel({ id: "22", model_key: "other-text" }), hostModel({ id: "23", model_key: "manual-text" })];
    const value = sourceModelConfig({ row_version: "1", preferences: {}, models });
    assert.deepEqual(assistantModelOptions(value), ["host-9007199254740999::gpt-6-astra", "host-22::other-text", "host-23::manual-text"]);
});

test("真实工作区PUT仅传个人偏好与版本，源渠道及密钥不会进入HTTP正文", async () => {
    const value = sourceModelConfig({ row_version: "7", preferences: {}, models: [hostModel()] });
    value.channels.push(channel());
    const requests = [];
    boundary({ put: async (...args) => { requests.push(args); return { row_version: "8", preferences: args[1].preferences, models: [hostModel()] }; } });
    const acknowledged = await saveLocalModelConfig(value, "7");
    assert.equal(requests[0][0], "/workspace/model-config");
    assert.deepEqual(Object.keys(requests[0][1]).sort(), ["expected_row_version", "preferences"]);
    assert.equal(requests[0][1].expected_row_version, "7");
    assert.equal(JSON.stringify(requests[0][1]).includes("draft-key"), false);
    assert.equal(acknowledged.revision, "8");
    assert.deepEqual(acknowledged.config.channels.map(item => item.id), ["host-9007199254740999"]);
});

test("无法解析、禁用及空目录的显式选择保留且不能就绪，不随机采用其他模型", () => {
    for (const models of [[hostModel()], [hostModel({ enabled: false })], []]) {
        const value = sourceModelConfig({ row_version: "1", preferences: { textModel: "deleted::model", model: "deleted::model", assistantModel: "deleted::model" }, models });
        assert.equal(value.textModel, "deleted::model");
        assert.equal(value.model, "deleted::model");
        assert.equal(value.assistantModel, "deleted::model");
        assert.equal(useConfigStore.getState().isAiConfigReady(value, value.model), false);
    }
    const noDefault = sourceModelConfig({ row_version: "1", preferences: {}, models: [hostModel({ is_default: false })] });
    assert.equal(noDefault.textModel, "");
    const withDefault = sourceModelConfig({ row_version: "1", preferences: {}, models: [hostModel()] });
    assert.equal(withDefault.textModel, "host-9007199254740999::current-model");
});

test("画布仅保存个人偏好，ACK采用宿主只读目录且保留保存期间的新偏好", () => {
    const submitted = sourceModelConfig({ row_version: "1", preferences: {}, models: [hostModel()] });
    const current = structuredClone(submitted);
    current.audioSpeed = "1.5";
    current.channels.push(channel());
    const durable = sourceModelConfig({ row_version: "2", preferences: {}, models: [hostModel({ model_key: "renamed-model" })] });
    const acknowledged = reconcileHostModelConfigAck(submitted, current, durable);
    assert.deepEqual(acknowledged.channels, durable.channels);
    assert.equal(acknowledged.audioSpeed, "1.5");
    const preferences = modelPreferences(acknowledged);
    assert.equal(preferences.audioSpeed, "1.5");
    for (const key of ["channels", "apiKey", "apiFormat", "runningHub", "hostModelDirectory"]) assert.equal(key in preferences, false);
});

test("宿主模型经真实工作区恢复保留选择与逻辑ID，同时剔除源旧系统代理", () => {
    const id = "9007199254740999";
    const source = sourceModelConfig({ row_version: "1", preferences: { textModel: `host-${id}::gpt-fixture` }, models: [{ id, name: "宿主文本", model_key: "gpt-fixture", service_type: "text", enabled: true, has_api_key: true }], channels: [channel()] });
    source.channels.push({ ...channel("old-system"), scope: "system" });
    const restored = localWorkspaceConfig(source);
    assert.equal(restored.textModel, `host-${id}::gpt-fixture`);
    assert.equal(restored.channels[0].modelProfiles[0].logicalModelId, id);
    assert.equal(restored.channels[0].scope, "system");
    assert.deepEqual(restored.channels.map(item => item.id), [`host-${id}`]);
});

test("真实工作区恢复保留宿主RunningHub条目和保存标记，旧本地连接被剔除", () => {
    const source = sourceModelConfig({ row_version: "1", preferences: {}, models: [hostModel({
        service_type: "image", runtime_profile: { protocol: "runninghub-workflow-image",
            runninghub_workflow: { kind: "workflow", workflow_id: "workflow-17", title: "工作流" } },
    })] });
    Object.assign(source.runningHub, { apiKey: "stale-key", baseUrl: "https://stale.example", uploadApiKey: "stale-upload", walletApiKey: "stale-wallet" });
    const restored = localWorkspaceConfig(source);
    assert.equal(restored.runningHub.workflows.length, 1);
    assert.equal(restored.runningHub.workflows[0].logicalModelId, "9007199254740999");
    assert.equal(restored.runningHub.workflows[0].hasApiKey, true);
    assert.equal(restored.runningHub.workflowId, "workflow-17");
    for (const key of ["apiKey", "baseUrl", "uploadApiKey", "walletApiKey"]) assert.equal(restored.runningHub[key], "");
    assert.deepEqual(localWorkspaceConfig({ ...source, hostModelDirectory: false }).runningHub, defaultConfig.runningHub);
});

test("保存ACK采用真实逻辑ID与脱敏结果", () => {
    const submitted = config();
    const durable = structuredClone(submitted);
    Object.assign(durable.channels[0], { apiKey: "", secretKey: "", hasApiKey: true, hasSecretKey: true, credentialRef: "host:9007199254740999" });
    durable.channels[0].modelProfiles[0].logicalModelId = "9007199254740999";
    const acknowledged = reconcileHostModelConfigAck(submitted, submitted, durable);
    assert.equal(acknowledged.channels[0].apiKey, "");
    assert.equal(acknowledged.channels[0].secretKey, "");
    assert.equal(acknowledged.channels[0].modelProfiles[0].logicalModelId, "9007199254740999");
});

test("ACK不覆盖保存期间的新密钥、能力、偏好，亦不复活已删除渠道", () => {
    const submitted = config();
    submitted.channels.push(channel("deleted"));
    const durable = structuredClone(submitted);
    durable.channels[0].apiKey = "";
    durable.channels[0].modelProfiles[0].logicalModelId = "9007199254740999";
    const current = structuredClone(submitted);
    current.channels[0].apiKey = "new-draft-key";
    current.channels[0].modelProfiles[0].displayName = "新名称";
    current.channels = [current.channels[0], channel("new")];
    current.audioSpeed = "1.5";
    const acknowledged = reconcileHostModelConfigAck(submitted, current, durable);
    assert.equal(acknowledged.channels[0].apiKey, "new-draft-key");
    assert.equal(acknowledged.channels[0].modelProfiles[0].displayName, "新名称");
    assert.equal(acknowledged.channels[0].modelProfiles[0].logicalModelId, "9007199254740999");
    assert.equal(acknowledged.audioSpeed, "1.5");
    assert.deepEqual(acknowledged.channels.map(item => item.id), ["personal", "new"]);
});

test("串行保存先接收ACK再以新版本保存并发输入，没有额外保存回声", async () => {
    const firstAck = defer();
    const writes = [];
    const repository = createModelConfigRepository({ read: async () => ({ config: config(), revision: "7" }), write: async (body, revision) => {
        writes.push({ body: structuredClone(body), revision });
        if (writes.length === 1) return firstAck.promise;
        return { saved: true, revision: "9", config: body };
    }, acknowledge: reconcileHostModelConfigAck });
    await repository.hydrate();
    const first = config();
    const saving = repository.commit(first);
    const second = structuredClone(first);
    second.channels[0].apiKey = "new-draft-key";
    void repository.commit(second);
    const durable = structuredClone(first);
    durable.channels[0].apiKey = "";
    durable.channels[0].modelProfiles[0].logicalModelId = "9007199254740999";
    firstAck.resolve({ saved: true, revision: "8", config: durable });
    await saving;
    await repository.flush();
    assert.equal(writes.length, 2);
    assert.deepEqual(writes.map(item => item.revision), ["7", "8"]);
    assert.equal(writes[1].body.channels[0].apiKey, "new-draft-key");
    assert.equal(writes[1].body.channels[0].modelProfiles[0].logicalModelId, "9007199254740999");
    assert.equal(repository.getState().dirty, false);
});

test("A 的在途保存及排队修改不会写入 B，也不会以旧回执覆盖 B 的输入", async () => {
    const firstAck = defer();
    const writes = [];
    const env = boundary({
        modelRead: async () => ({ config: config(), revision: "7", health: "ready", source: "host" }),
        modelWrite: async (body, revision) => {
            writes.push({ scope: env.scope.userScope, revision, wheelBehavior: body.wheelBehavior });
            if (writes.length === 1) return firstAck.promise;
            return { saved: true, revision: "9", config: body };
        },
    });
    await hydrateModelConfig();
    const first = { ...config(), wheelBehavior: "pan" };
    const saving = commitModelConfig(first);
    void commitModelConfig({ ...first, wheelBehavior: "zoom" });
    env.scope = { userScope: "account-B", epoch: 2 };
    await hydrateModelConfig();
    const accountB = { ...config(), wheelBehavior: "auto", audioSpeed: "2" };
    useConfigStore.getState().replaceConfig(accountB);
    firstAck.resolve({ saved: true, revision: "8", config: first });
    await saving;
    await flushModelConfig();
    assert.deepEqual(writes, [{ scope: "account-A", revision: "7", wheelBehavior: "pan" }]);
    assert.equal(useConfigStore.getState().config.audioSpeed, "2");
});

test("A→B→A 后第一次 A 的回执不能覆盖新会话", async () => {
    const oldAck = defer();
    const env = boundary({
        scope: { userScope: "account-A", epoch: 10 },
        modelRead: async () => ({ config: config(), revision: "7", health: "ready", source: "host" }),
        modelWrite: async () => oldAck.promise,
    });
    await hydrateModelConfig();
    const saving = commitModelConfig({ ...config(), audioSpeed: "1.5" });
    env.scope = { userScope: "account-B", epoch: 11 };
    await hydrateModelConfig();
    env.scope = { userScope: "account-A", epoch: 12 };
    await hydrateModelConfig();
    useConfigStore.getState().replaceConfig({ ...config(), audioSpeed: "2" });
    oldAck.resolve({ saved: true, revision: "8", config: { ...config(), audioSpeed: "1.5" } });
    await saving;
    assert.equal(useConfigStore.getState().config.audioSpeed, "2");
});

test("切换账号后恢复服务端偏好前不提交上一个账号的缓存", async () => {
    const writes = [];
    const env = boundary({
        scope: { userScope: "account-A", epoch: 20 },
        modelRead: async () => ({ config: config(), revision: "7", health: "ready", source: "host" }),
        modelWrite: async body => { writes.push({ scope: env.scope.userScope, audioSpeed: body.audioSpeed }); return { saved: true, revision: "8", config: body }; },
    });
    await hydrateModelConfig();
    env.scope = { userScope: "account-B", epoch: 21 };
    void commitModelConfig({ ...config(), audioSpeed: "1.5" });
    await hydrateModelConfig();
    await flushModelConfig();
    assert.deepEqual(writes, []);
});

test("工作区偏好写入使用请求开始时捕获的账号", async () => {
    const expectedScope = { userScope: "account-A", epoch: 30 };
    let requestOptions;
    boundary({ put: async (_url, payload, options) => {
        requestOptions = options;
        return { row_version: "8", preferences: payload.preferences, models: [] };
    } });
    await saveLocalModelConfig(config(), "7", expectedScope);
    assert.deepEqual(requestOptions?.expectedScope, expectedScope);
});

for (const status of [422, 503]) {
    test(`${status}旧请求失败后继续保存更新的草稿，旧回执不覆盖后续更改`, async () => {
        let rejectFirst;
        const first = new Promise((_, reject) => { rejectFirst = reject; });
        const second = defer();
        const writes = [];
        const states = [];
        const repository = createModelConfigRepository({
            read: async () => ({ config: config(), revision: "7" }),
            write: async (body, revision) => {
                writes.push({ body: structuredClone(body), revision });
                if (writes.length === 1) return first;
                if (writes.length === 2) return second.promise;
                return { saved: true, revision: "9", config: body };
            },
            acknowledge: reconcileHostModelConfigAck,
        });
        repository.subscribe(state => states.push({ ...state }));
        await repository.hydrate();
        const oversized = { ...config(), creation: { customPresets: [{ id: "p1", name: "超限", prompt: "x".repeat(70000), modes: ["image"] }] } };
        const corrected = { ...oversized, creation: { customPresets: [] } };
        const saving = repository.commit(oversized);
        void repository.commit(corrected);
        rejectFirst(new ApiError("保存失败", { status }));
        await tick();
        assert.equal(writes.length, 2, "旧请求失败后应发送已修正的最新草稿");
        assert.deepEqual(writes[1].body.creation.customPresets, []);
        assert.equal(writes[1].revision, "7");
        assert.equal(repository.getState().status, "saving");
        assert.equal(states.some(state => state.status === "error"), false, "旧请求的错误不能覆盖较新的草稿");
        void repository.commit({ ...corrected, wheelBehavior: "pan" });
        second.resolve({ saved: true, revision: "8", config: corrected });
        await saving;
        assert.deepEqual(writes.map(item => item.revision), ["7", "7", "8"]);
        assert.deepEqual(writes[2].body.creation.customPresets, []);
        assert.equal(writes[2].body.wheelBehavior, "pan");
        assert.equal(repository.getState().revision, "9");
        assert.equal(repository.getState().dirty, false);
        assert.equal(repository.getState().error, "");
    });
}

test("409在途遇到新草稿仍保留冲突，不能自动重试", async () => {
    let rejectFirst;
    const first = new Promise((_, reject) => { rejectFirst = reject; });
    const writes = [];
    const repository = createModelConfigRepository({ read: async () => ({ config: config(), revision: "7" }), write: async (body, revision) => { writes.push({ body, revision }); return first; } });
    await repository.hydrate();
    const saving = repository.commit({ ...config(), wheelBehavior: "zoom" });
    void repository.commit({ ...config(), wheelBehavior: "pan" });
    rejectFirst(new ApiError("保存冲突", { status: 409 }));
    await saving;
    await repository.flush();
    assert.equal(writes.length, 1);
    assert.deepEqual(repository.getState(), { status: "error", revision: "7", dirty: true, error: "保存冲突", failure: "conflict" });
});

test("409保留原草稿与版本，不自动覆盖或重试", async () => {
    let calls = 0;
    const repository = createModelConfigRepository({ read: async () => ({ config: config(), revision: "7" }), write: async () => { calls++; throw new ApiError("保存冲突", { status: 409 }); } });
    await repository.hydrate();
    await repository.commit(config());
    await repository.flush();
    await repository.commit(config());
    await tick();
    assert.equal(calls, 1);
    assert.deepEqual(repository.getState(), { status: "error", revision: "7", dirty: true, error: "保存冲突", failure: "conflict" });
});

test("网络失败可保留草稿手动重试，422提示修改内容", async () => {
    for (const [status, expected] of [[503, "retryable"], [422, "invalid"]]) {
        const writes = [];
        const repository = createModelConfigRepository({ read: async () => ({ config: config(), revision: "7" }), write: async (body, revision) => {
            writes.push({ body, revision });
            if (writes.length === 1) throw new ApiError("保存失败", { status });
            return { saved: true, revision: "8", config: body };
        } });
        await repository.hydrate();
        const draft = { ...config(), wheelBehavior: "zoom" };
        await repository.commit(draft);
        assert.equal(repository.getState().failure, expected);
        assert.equal(repository.getState().dirty, true);
        if (status === 503) {
            await repository.flush();
            assert.equal(writes[1].body.wheelBehavior, "zoom");
            assert.equal(writes[1].revision, "7");
            assert.equal(repository.getState().dirty, false);
        }
    }
});

test("确认丢弃冲突草稿后读取服务端版本，新的输入可继续保存", async () => {
    const saved = { ...config(), wheelBehavior: "pan" };
    let reads = 0;
    const writes = [];
    let applied;
    const repository = createModelConfigRepository({
        read: async () => ({ config: saved, revision: ++reads === 1 ? "7" : "8", health: "ready", source: "host" }),
        write: async (body, revision) => {
            writes.push({ body, revision });
            if (writes.length === 1) throw new ApiError("保存冲突", { status: 409 });
            return { saved: true, revision: "9", config: body };
        },
        applyRefresh: value => { applied = value; },
    });
    await repository.hydrate();
    await repository.commit({ ...saved, wheelBehavior: "zoom" });
    assert.equal(repository.getState().dirty, true);
    assert.equal(applied, undefined);
    assert.equal(typeof repository.discardAndReload, "function");
    await repository.discardAndReload();
    assert.equal(applied.wheelBehavior, "pan");
    assert.equal(repository.getState().revision, "8");
    assert.equal(repository.getState().dirty, false);
    await repository.commit({ ...saved, wheelBehavior: "auto" });
    assert.deepEqual(writes.map(write => write.revision), ["7", "8"]);
    assert.equal(writes[1].body.wheelBehavior, "auto");
});

test("重新读取期间出现的新草稿不会被服务端响应覆盖", async () => {
    const pending = defer();
    let reads = 0;
    let applied;
    const repository = createModelConfigRepository({
        read: async () => ++reads === 1 ? { config: config(), revision: "7" } : pending.promise,
        write: async () => { throw new ApiError("保存冲突", { status: 409 }); },
        applyRefresh: value => { applied = value; },
    });
    await repository.hydrate();
    await repository.commit({ ...config(), wheelBehavior: "zoom" });
    assert.equal(typeof repository.discardAndReload, "function");
    const reload = repository.discardAndReload();
    await tick();
    void repository.commit({ ...config(), wheelBehavior: "pan" });
    pending.resolve({ config: config(), revision: "8" });
    await assert.rejects(reload, /重新读取期间.*更改/);
    assert.equal(applied, undefined);
    assert.equal(repository.getState().dirty, true);
});

function boundary(overrides = {}) {
    globalThis.modelTestBoundary = { scope: { userScope: "account-A", epoch: 1 }, prepare: async () => ({ input: { config: { count: "1", baseUrl: "private", apiKey: "private", secretKey: "private" }, textOptions: { stream: false, thinking: false } } }), post: async () => ({ id: "9007199254740999", status: "succeeded", result: { mode: "text", text: "OK" }, canCancel: false }), get: async () => { assert.fail("unexpected polling"); }, ...overrides };
    return globalThis.modelTestBoundary;
}

test("clean企业目录刷新静默采用真实版本，下次显式输入使用新revision", async () => {
    let reads = 0;
    const writes = [];
    let applied;
    const repository = createModelConfigRepository({ read: async () => ({ config: config(), revision: ++reads === 1 ? "7" : "9" }), applyRefresh: config => { applied = config; }, write: async (body, revision) => { writes.push(revision); return { saved: true, revision: "10", config: body }; } });
    await repository.hydrate();
    await repository.refresh();
    assert.ok(applied);
    assert.equal(repository.getState().revision, "9");
    assert.deepEqual(writes, []);
    await repository.commit(config());
    assert.deepEqual(writes, ["9"]);
});

test("企业目录刷新拒绝409草稿，不能自动读取新版本再提交覆盖", async () => {
    let reads = 0;
    let writes = 0;
    const repository = createModelConfigRepository({ read: async () => { reads++; return { config: config(), revision: "7" }; }, write: async () => { writes++; throw new ApiError("保存冲突", { status: 409 }); }, applyRefresh: () => assert.fail("must preserve draft") });
    await repository.hydrate();
    await repository.commit(config());
    await assert.rejects(repository.refresh(), /未保存输入或冲突/);
    await repository.flush();
    assert.equal(reads, 1);
    assert.equal(writes, 1);
    assert.equal(repository.getState().revision, "7");
    assert.equal(repository.getState().dirty, true);
});

test("两个clean目录GET逆序完成时旧快照不能回退已应用revision", async () => {
    const oldRead = defer();
    const newRead = defer();
    const applied = [];
    let reads = 0;
    const repository = createModelConfigRepository({ read: async () => ++reads === 1 ? { config: config(), revision: "7" } : reads === 2 ? oldRead.promise : newRead.promise, write: async () => assert.fail("refresh must not submit"), applyRefresh: current => applied.push(current) });
    await repository.hydrate();
    const older = repository.refresh();
    const newer = repository.refresh();
    newRead.resolve({ config: config(), revision: "9" });
    await newer;
    oldRead.resolve({ config: config(), revision: "8" });
    await assert.rejects(older, /未保存输入或冲突/);
    assert.equal(repository.getState().revision, "9");
    assert.equal(applied.length, 1);
});

test("目录读取期间新增输入保持草稿，旧server快照不能覆盖或更新其版本", async () => {
    const fresh = defer();
    const saving = defer();
    let reads = 0;
    const repository = createModelConfigRepository({ read: async () => ++reads === 1 ? { config: config(), revision: "7" } : fresh.promise, write: async () => saving.promise, applyRefresh: () => assert.fail("must preserve newer input") });
    await repository.hydrate();
    const refreshing = repository.refresh();
    const committed = repository.commit(config());
    fresh.resolve({ config: config(), revision: "9" });
    await assert.rejects(refreshing, /未保存输入或冲突/);
    assert.equal(repository.getState().revision, "7");
    saving.resolve({ saved: true, revision: "8" });
    await committed;
});

test("目录刷新等待drain后及GET后检查账号epoch，不读取或应用另一账号", async () => {
    for (const abandon of ["drain", "read"]) {
        let active = true;
        let reads = 0;
        const waiting = defer();
        const repository = createModelConfigRepository({ read: async () => ++reads === 1 ? { config: config(), revision: "7" } : waiting.promise, write: async () => waiting.promise, applyRefresh: () => assert.fail("must not apply another account") });
        await repository.hydrate();
        const committed = abandon === "drain" ? repository.commit(config()) : null;
        const refreshing = repository.refresh(undefined, () => { if (!active) throw new Error("账号已切换"); });
        active = false;
        waiting.resolve(abandon === "drain" ? { saved: true, revision: "8" } : { config: config(), revision: "9" });
        await assert.rejects(refreshing, /账号已切换/);
        if (committed) await committed;
        assert.equal(reads, abandon === "drain" ? 1 : 2);
    }
});

test("模型测试只提交本人独立任务，临时连接留在POST且安全生成config不含密钥", async () => {
    const calls = [];
    boundary({ post: async (...args) => { calls.push(args); return { id: "9007199254740999", status: "succeeded", result: { mode: "text", text: "OK" } }; } });
    assert.equal((await runHostModelTest({ mode: "text", config: config(), prompt: "OK" })).text, "OK");
    assert.equal(calls.length, 1);
    assert.equal(calls[0][0], "/model-tests");
    const [url, body, request] = calls[0];
    assert.equal(body.channel.apiKey, "draft-key");
    assert.equal(body.model, "model");
    assert.equal(body.clientOperationId, request.headers["Idempotency-Key"]);
    assert.deepEqual(body.config, { count: "1" });
    assert.equal("projectId" in body, false);
});

test("受理不明重放相同正文与幂等键，继续观察真实原任务", async () => {
    const calls = [];
    boundary({ post: async (...args) => { calls.push(args); if (calls.length === 1) throw new ApiError("响应丢失", { status: 503 }); return { id: "9007199254740999", status: "succeeded", result: { mode: "text", text: "OK" } }; } });
    await runHostModelTest({ mode: "text", config: config(), prompt: "replay" });
    assert.equal(calls.length, 2);
    assert.deepEqual(calls[0][1], calls[1][1]);
    assert.equal(calls[0][2].headers["Idempotency-Key"], calls[1][2].headers["Idempotency-Key"]);
});

test("409及程序异常均不自动提交第二次模型测试", async () => {
    for (const error of [new ApiError("conflict", { status: 409 }), new TypeError("invalid code")]) {
        let calls = 0;
        boundary({ post: async () => { calls++; throw error; } });
        await assert.rejects(runHostModelTest({ mode: "text", config: config(), prompt: error.message }), thrown => thrown === error);
        assert.equal(calls, 1);
    }
});

test("无效模型测试回执不能当成成功或触发第二次供应商提交", async () => {
    for (const receipt of [{ id: 42, status: "succeeded" }, { id: "0", status: "succeeded" }, { id: "42", status: "unknown" }]) {
        let calls = 0;
        boundary({ post: async () => { calls++; return receipt; } });
        await assert.rejects(runHostModelTest({ mode: "text", config: config(), prompt: "invalid receipt" }), /模型测试回执无效/);
        assert.equal(calls, 1);
    }
});

test("账号 A→B→A 后不复用旧临时密钥任务的幂等身份", async () => {
    const calls = [];
    const env = boundary({ post: async (...args) => { calls.push(args); throw new ApiError("响应丢失", { status: 503 }); } });
    const options = { mode: "text", config: config(), prompt: "epoch" };
    await assert.rejects(runHostModelTest(options));
    env.scope.epoch = 3;
    env.post = async (...args) => { calls.push(args); return { id: "9007199254740999", status: "succeeded", result: { mode: "text", text: "OK" } }; };
    await runHostModelTest(options);
    assert.notEqual(calls[0][2].headers["Idempotency-Key"], calls.at(-1)[2].headers["Idempotency-Key"]);
});

test("账号变化或观察取消后不使用旧响应、不发起取消供应商请求", async () => {
    for (const abandon of ["account", "abort"]) {
        const accepted = defer();
        const controller = new AbortController();
        let calls = 0;
        const env = boundary({ post: async () => { calls++; return accepted.promise; } });
        const watching = runHostModelTest({ mode: "text", config: config(), prompt: abandon, signal: controller.signal });
        await tick();
        if (abandon === "account") env.scope.epoch++;
        else controller.abort();
        accepted.resolve({ id: "9007199254740999", status: "succeeded", result: { mode: "text", text: "old" } });
        await assert.rejects(watching, abandon === "account" ? /账号已切换/ : { name: "AbortError" });
        assert.equal(calls, 1);
    }
});

test("已受理模型测试轮询断网，再次试听只查询原任务", async () => {
    const calls = [];
    const env = boundary({
        post: async (...args) => { calls.push(["post", ...args]); return { id: "913", status: "running" }; },
        get: async (...args) => { calls.push(["get", ...args]); throw new ApiError("网络断开", { status: 503 }); },
    });
    const options = { mode: "audio", config: config(), prompt: "试听断网恢复" };
    await assert.rejects(runHostModelTest(options), /网络断开/);
    env.get = async (...args) => { calls.push(["get", ...args]); return { id: "913", status: "succeeded", result: { mode: "audio", audio: { storageKey: "resource:913" } } }; };
    assert.equal((await runHostModelTest(options)).audio.storageKey, "resource:913");
    assert.equal(calls.filter(([method]) => method === "post").length, 1, "已受理任务不得重复提交");
    assert.equal(calls.at(-1)[1], "/model-tests/913");
});

test("停止观察已受理的模型测试后再次试听，继续观察同一任务", async () => {
    const accepted = defer();
    const controller = new AbortController();
    let posts = 0;
    const env = boundary({
        post: async () => { posts++; return { id: "914", status: "running" }; },
        get: async () => accepted.promise,
    });
    const options = { mode: "audio", config: config(), prompt: "试听停止恢复" };
    const watching = runHostModelTest({ ...options, signal: controller.signal });
    await new Promise(resolve => setTimeout(resolve, 1100));
    controller.abort();
    accepted.resolve({ id: "914", status: "running" });
    await assert.rejects(watching, { name: "AbortError" });
    env.get = async () => ({ id: "914", status: "succeeded", result: { mode: "audio", audio: { storageKey: "resource:914" } } });
    assert.equal((await runHostModelTest(options)).audio.storageKey, "resource:914");
    assert.equal(posts, 1, "停止只结束观察，不重新创建已受理任务");
});

test("源模型测试保留注入执行器与逻辑ID，空供应商结果不能标为测试通过", async () => {
    const active = channel();
    active.modelProfiles[0].logicalModelId = "9007199254740999";
    const runTask = async options => { assert.equal(options.config.channels[0].modelProfiles[0].logicalModelId, "9007199254740999"); return { mode: "text", text: "OK" }; };
    assert.equal(await testChannelModelConnection(active, "model", "text", "chat-completion", runTask), "已收到文本响应");
    await assert.rejects(testChannelModelConnection(active, "model", "text", "chat-completion", async () => ({ mode: "text", text: " " })), /没有返回可用结果/);
    assert.equal(await testChannelModelConnection(active, "model", "video", "openai-videos", async () => ({ mode: "video", video: { dataUrl: "/model-test.mp4" } })), "已完成视频生成，可在任务中心查看结果");
});

test("模型测试回执只属于当前账号会话，切换账号立即清空且A→B→A不恢复旧凭据证据", () => {
    const active = channel();
    setActiveUserScope("receipt-A");
    useModelConnectionTests.getState().record(active, "model", { success: true, detail: "已收到文本响应" });
    const previous = useModelConnectionTests.getState().receipts;
    assert.equal(currentModelConnectionReceipt(previous, active, "model").success, true);
    setActiveUserScope("receipt-B");
    assert.deepEqual(useModelConnectionTests.getState().receipts, {});
    assert.equal(currentModelConnectionReceipt(previous, active, "model"), undefined);
    setActiveUserScope("receipt-A");
    assert.equal(currentModelConnectionReceipt(previous, active, "model"), undefined);
    setActiveUserScope("guest");
});
