import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";
import vm from "node:vm";
import { build } from "esbuild";
import ts from "typescript";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const modulePath = fileURLToPath(new URL("../../src/lib/canvas/canvasAutoDownload.ts", import.meta.url));

async function loadAutoDownload() {
    assert.ok(existsSync(modulePath), "画布自动下载尚未实现");
    const result = await build({ entryPoints: [modulePath], tsconfig: `${canvasRoot}/tsconfig.json`, bundle: true, write: false, format: "esm", platform: "node", target: "node22" });
    return import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString("base64")}`);
}

const scope = { userScope: "account-a", epoch: 1 };
const task = {
    id: "task-1", status: "succeeded", type: "canvas_image", projectId: "canvas-1",
    outputs: [
        { outputIndex: 4, mediaType: "image", materializedAssetId: "asset-4" },
        { outputIndex: 9, mediaType: "image", materializedAssetId: "asset-9" },
    ],
    resultJson: JSON.stringify({ mode: "image", images: [
        { outputIndex: 9, storageKey: "resource:109", mimeType: "image/png" },
        { outputIndex: 4, storageKey: "resource:104", mimeType: "image/jpeg" },
    ] }),
};

function environment() {
    const claims = new Set();
    const downloads = [];
    const errors = [];
    let current = scope;
    let enabled = true;
    const options = {
        title: "镜头", scope, eligible: true,
        enabled: () => enabled,
        isCurrent: () => current.userScope === scope.userScope && current.epoch === scope.epoch,
        claim: async (account, taskId, index) => {
            const key = JSON.stringify([account, taskId, index]);
            if (claims.has(key)) return undefined;
            claims.add(key);
            let started = false;
            return { start: () => { started = true; }, release: async () => { if (!started) claims.delete(key); } };
        },
        prepare: async () => {},
        download: async item => downloads.push(item),
        onError: error => errors.push(error),
    };
    return { options, downloads, errors, setScope: value => { current = value; }, setEnabled: value => { enabled = value; } };
}

test("仅本次发起或恢复中任务可下载，旧成功任务和关闭偏好不触发", async () => {
    const { createCanvasAutoDownloadTracker, autoDownloadCanvasTask } = await loadAutoDownload();
    const tracker = createCanvasAutoDownloadTracker();
    assert.equal(tracker.includes(task.id, scope), false);
    const env = environment();
    await autoDownloadCanvasTask(task, { ...env.options, eligible: tracker.includes(task.id, scope) });
    tracker.track(task.id, scope);
    env.setEnabled(false);
    await autoDownloadCanvasTask(task, { ...env.options, eligible: tracker.includes(task.id, scope) });
    assert.equal(env.downloads.length, 0);
    env.setEnabled(true);
    await autoDownloadCanvasTask(task, { ...env.options, eligible: tracker.includes(task.id, scope) });
    assert.deepEqual(env.downloads.map(item => item.outputIndex), [4, 9]);
    assert.equal(tracker.includes(task.id, { ...scope, epoch: 3 }), false);
    assert.equal(tracker.includes(task.id, { userScope: "account-b", epoch: 1 }), false);
});

test("完成后清除待观察任务，稍后打开开关或重放旧结果不会补下旧作品", async () => {
    const { createCanvasAutoDownloadTracker } = await loadAutoDownload();
    const tracker = createCanvasAutoDownloadTracker();
    tracker.track(task.id, scope);
    tracker.forget(task.id, { userScope: "account-b", epoch: 2 });
    assert.equal(tracker.includes(task.id, scope), true);
    tracker.forget(task.id, scope);
    assert.equal(tracker.includes(task.id, scope), false);
});

test("真实输出序号匹配已归档原件；轮询、重放和两个观察者只发起一次", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    await Promise.all([autoDownloadCanvasTask(task, env.options), autoDownloadCanvasTask(task, env.options)]);
    await autoDownloadCanvasTask(task, env.options);
    assert.deepEqual(env.downloads.map(({ outputIndex, storageKey }) => [outputIndex, storageKey]), [[4, "resource:104"], [9, "resource:109"]]);
    assert.ok(env.downloads[0].fileName.endsWith(".jpg"));
    assert.ok(env.downloads[1].fileName.endsWith(".png"));
});

test("任务运行中和最终部分失败时，仅对各个已交付输出发起一次下载", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    const first = { ...task, status: "running", outputs: [task.outputs[1]] };
    await autoDownloadCanvasTask(first, env.options);
    await autoDownloadCanvasTask({ ...task, status: "failed" }, env.options);
    assert.deepEqual(env.downloads.map(({ outputIndex, storageKey }) => [outputIndex, storageKey]), [[9, "resource:109"], [4, "resource:104"]]);
});

test("表情编辑仅下载确认后的合成成品，失败或其它槽不下载供应商原图", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    await autoDownloadCanvasTask(task, { ...env.options, confirmedOutputs: [] });
    assert.equal(env.downloads.length, 0);
    assert.equal(env.errors.length, 0);
    await autoDownloadCanvasTask(task, { ...env.options, confirmedOutputs: [{ outputIndex: 9, storageKey: "resource:301", mimeType: "image/png" }] });
    assert.deepEqual(env.downloads.map(({ outputIndex, storageKey }) => [outputIndex, storageKey]), [[9, "resource:301"]]);
    await autoDownloadCanvasTask(task, { ...env.options, confirmedOutputs: [{ outputIndex: 9, storageKey: "resource:301", mimeType: "image/png" }] });
    assert.equal(env.downloads.length, 1);
});

for (const stage of ["资源读取", "去重登记"]) for (const change of ["删除节点", "改绑任务", "替换资源", "更换输出槽", "切换账号"]) {
    test(`表情成品${stage}期间${change}不能下载旧图`, async () => {
        const actual = await loadAutoDownload();
        const source = readFileSync(new URL("../../src/pages/canvas/use-canvas-generation.ts", import.meta.url), "utf8");
        const parsed = ts.createSourceFile("use-canvas-generation.ts", source, ts.ScriptTarget.ES2022, true);
        const hook = parsed.statements.find(statement => ts.isFunctionDeclaration(statement) && statement.name?.text === "useCanvasGeneration").getText(parsed).replace(/^export /, "");
        const emotionTask = { ...task, inputJson: JSON.stringify({ mode: "image", metadata: { edit: "emotion", emotionEditMode: "local-composite", emotion: {} } }) };
        const output = { outputIndex: 9, storageKey: "resource:301", mimeType: "image/png" };
        const effect = `attach-node:${task.id}:target:${output.outputIndex}`;
        const nodesRef = { current: [{ id: "target", type: "image", title: "表情", metadata: { taskId: task.id, status: "success", content: "/derived.png", storageKey: output.storageKey, generationEffectKeys: [effect], emotionEdit: {} } }] };
        let currentScope = scope;
        let startHead, releaseHead, startClaim, releaseClaim;
        const headStarted = new Promise(resolve => { startHead = resolve; });
        const headPending = new Promise(resolve => { releaseHead = resolve; });
        const claimStarted = new Promise(resolve => { startClaim = resolve; });
        const claimPending = new Promise(resolve => { releaseClaim = resolve; });
        const downloads = [];
        let claims = 0;
        const context = vm.createContext({
            AbortController, DOMException, Map, Set, Promise,
            App: { useApp: () => ({ message: {} }) },
            useCallback: callback => callback,
            useEffect: () => {},
            useRef: value => ({ current: value }),
            useState: value => [value, () => {}],
            useQueryClient: () => ({}), useTaskDetails: () => ({}), isLocalWorkspaceMode: () => true,
            createCanvasGenerationRecoveryCoordinator: () => ({}),
            createCanvasAutoDownloadTracker: actual.createCanvasAutoDownloadTracker,
            autoDownloadCanvasTask: actual.autoDownloadCanvasTask,
            generationTaskInput: value => JSON.parse(value.inputJson || "{}"),
            captureUserScope: () => currentScope,
            userScopeMatches: expected => expected.userScope === currentScope.userScope && expected.epoch === currentScope.epoch,
            NODE_STATUS_LOADING: "loading", NODE_STATUS_SUCCESS: "success", NODE_STATUS_ERROR: "error",
            canvasTaskCanUpdateNode: (node, value) => !node.metadata?.taskId || node.metadata.taskId === value.id,
            canvasNodeHasDeliveredTaskResult: node => Boolean(node.metadata?.generationEffectKeys?.length && node.metadata?.content),
            generationTaskMetadata: value => ({ taskId: value.id, taskStatus: value.status }),
            bindBackendCanvasGenerationResult: async input => { input.onBindingStatus("bound"); return output; },
            CanvasGenerationDurableAckError: class extends Error {},
            isUserScopeAbandonedError: () => false,
            attachNodeEffectKey: (taskId, nodeId, index) => `attach-node:${taskId}:${nodeId}:${index}`,
            useConfigStore: { getState: () => ({ config: { autoDownloadGeneratedMedia: "true" } }) },
            http: { raw: async () => { startHead(); await headPending; } },
            resourceIdFromStorageKey: key => key.replace("resource:", ""),
            resourceFileUrl: id => `/resources/${id}/file`,
            claimCanvasAutoDownload: async () => { claims++; startClaim(); await claimPending; return { start: () => {}, release: async () => {} }; },
            downloadOwnedOrBrowserMedia: async value => { downloads.push(value); },
        });
        vm.runInContext(ts.transpileModule(`${hook}\nthis.createHook = useCanvasGeneration;`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
        const setNodes = update => { nodesRef.current = typeof update === "function" ? update(nodesRef.current) : update; };
        const controller = context.createHook({ projectId: "canvas", projectLoaded: true, nodes: nodesRef.current, nodesRef, setNodes });
        controller.startGenerationRequest("target", "target");
        controller.bindGenerationTask("target", emotionTask);
        await controller.applyGenerationTaskResult("target", emotionTask);
        await headStarted;
        if (stage === "去重登记") { releaseHead(); await claimStarted; }
        if (change === "删除节点") nodesRef.current = [];
        else if (change === "改绑任务") nodesRef.current[0].metadata.taskId = "other-task";
        else if (change === "替换资源") nodesRef.current[0].metadata.storageKey = "resource:302";
        else if (change === "更换输出槽") nodesRef.current[0].metadata.generationEffectKeys = [`attach-node:${task.id}:target:4`];
        else currentScope = { userScope: "account-b", epoch: 2 };
        releaseHead();
        releaseClaim();
        await new Promise(resolve => setTimeout(resolve, 0));
        assert.equal(downloads.length, 0);
        assert.equal(claims, stage === "资源读取" ? 0 : 1);
    });
}

test("多视频输出按真实槽位下载各自原文件", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    const video = { ...task, type: "canvas_video", outputs: [
        { outputIndex: 0, mediaType: "video", materializedAssetId: "video-0" },
        { outputIndex: 2, mediaType: "video", materializedAssetId: "video-2" },
    ], resultJson: JSON.stringify({ mode: "video", videos: [
        { outputIndex: 2, storageKey: "resource:102", mimeType: "video/mp4" },
        { outputIndex: 0, storageKey: "resource:100", mimeType: "video/mp4" },
    ] }) };
    await autoDownloadCanvasTask(video, env.options);
    assert.deepEqual(env.downloads.map(({ outputIndex, storageKey }) => [outputIndex, storageKey]), [[0, "resource:100"], [2, "resource:102"]]);
    assert.equal(env.errors.length, 0);
});

test("账号、任务、输出序号分别去重，未归档和外部临时地址不可下载", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    await autoDownloadCanvasTask(task, env.options);
    await autoDownloadCanvasTask({ ...task, id: "task-2" }, env.options);
    await autoDownloadCanvasTask(task, { ...env.options, scope: { userScope: "account-b", epoch: 1 } });
    assert.equal(env.downloads.length, 6);
    const invalid = { ...task, id: "task-3", outputs: [{ outputIndex: 4, mediaType: "image" }, { outputIndex: 9, mediaType: "image", materializedAssetId: "asset" }], resultJson: JSON.stringify({ images: [{ outputIndex: 4, storageKey: "resource:104" }, { outputIndex: 9, storageKey: "https://provider.test/temp.png" }] }) };
    await autoDownloadCanvasTask(invalid, env.options);
    assert.equal(env.downloads.length, 6);
});

test("读取期间账号切换或关闭自动下载不会触发旧下载", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    for (const change of ["scope", "enabled"]) {
        const env = environment();
        const options = { ...env.options, prepare: async () => { if (change === "scope") env.setScope({ userScope: "account-b", epoch: 2 }); else env.setEnabled(false); } };
        await autoDownloadCanvasTask(task, options);
        assert.equal(env.downloads.length, 0);
    }
});

for (const change of ["账号", "节点"]) test(`去重登记在途${change}失效后，恢复可重新下载`, async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    const occupied = new Set();
    let valid = true;
    let invalidate = true;
    const options = {
        ...env.options,
        confirmedOutputs: [{ outputIndex: 9, storageKey: "resource:301", mimeType: "image/png" }],
        isCurrent: () => valid,
        claim: async (account, taskId, index) => {
            const key = JSON.stringify([account, taskId, index]);
            if (occupied.has(key)) return undefined;
            occupied.add(key);
            if (invalidate) { invalidate = false; valid = false; }
            let started = false;
            return { start: () => { started = true; }, release: async () => { if (!started) occupied.delete(key); } };
        },
    };
    await autoDownloadCanvasTask(task, options);
    assert.equal(env.downloads.length, 0);
    valid = true;
    await autoDownloadCanvasTask(task, options);
    assert.deepEqual(env.downloads.map(item => item.storageKey), ["resource:301"]);
    await autoDownloadCanvasTask(task, options);
    assert.equal(env.downloads.length, 1);
});

test("读取或发起失败会反馈，失败不影响其余输出", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    await autoDownloadCanvasTask(task, { ...env.options, prepare: async key => { if (key === "resource:104") throw new Error("读取失败"); } });
    assert.equal(env.errors.length, 1);
    assert.equal(env.downloads[0].outputIndex, 9);
});

test("任务结果缺失或格式错误时反馈失败并保留手动下载", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    for (const resultJson of ["{", JSON.stringify({ images: [] })]) {
        const env = environment();
        await autoDownloadCanvasTask({ ...task, resultJson }, env.options);
        assert.equal(env.errors.length, resultJson === "{" ? 1 : 2);
        assert.equal(env.downloads.length, 0);
    }
});

test("多个失败输出分别提供真实任务、序号和原始资源供手动下载，缺资源保留身份", async () => {
    const { autoDownloadCanvasTask } = await loadAutoDownload();
    const env = environment();
    const failures = [];
    await autoDownloadCanvasTask(task, {
        ...env.options,
        prepare: async () => { throw new Error("不可用"); },
        onError: (_error, output) => failures.push(output),
    });
    assert.deepEqual(failures.map(({ taskId, outputIndex, storageKey }) => [taskId, outputIndex, storageKey]), [
        ["task-1", 4, "resource:104"], ["task-1", 9, "resource:109"],
    ]);
    assert.ok(failures.every(output => output.fileName));
    const missing = [];
    await autoDownloadCanvasTask({ ...task, resultJson: JSON.stringify({ images: [] }) }, { ...env.options, onError: (_error, output) => missing.push(output) });
    assert.deepEqual(missing.map(({ taskId, outputIndex }) => [taskId, outputIndex]), [["task-1", 4], ["task-1", 9]]);
    assert.ok(missing.every(output => !output.storageKey));
});


async function identityDownloadScenario({ status, target, edit, retry }) {
    const actual = await loadAutoDownload();
    const source = readFileSync(new URL("../../src/pages/canvas/use-canvas-generation.ts", import.meta.url), "utf8");
    const parsed = ts.createSourceFile("use-canvas-generation.ts", source, ts.ScriptTarget.ES2022, true);
    const hook = parsed.statements.find(statement => ts.isFunctionDeclaration(statement) && statement.name?.text === "useCanvasGeneration").getText(parsed).replace(/^export /, "");
    const observedTask = {
        id: "identity-task", projectId: "canvas", type: "canvas_image", status, prompt: "emotion", attempts: 1,
        createdAt: "2026-11-09T00:00:00Z", updatedAt: "2026-11-09T00:00:01Z", clientOperationId: retry ? "retry-op" : "first-op",
        ...(retry ? { retryOf: "old-task" } : {}), clientContext: { nodeId: "target", sourceNodeId: "source" },
        inputJson: JSON.stringify({ mode: "image", prompt: "emotion", metadata: { nodeId: "target", sourceNodeId: "source", edit, emotionEditMode: "local-composite", emotion: { sourceNodeId: "source" }, ...(retry ? { retry: true } : {}) } }),
        outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "provider-asset" }],
        resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:201", mimeType: "image/png" }] }),
    };
    const nodesRef = { current: [{ id: "target", type: "image", title: "image", metadata: { taskId: observedTask.id, status: "loading", emotionEdit: { sourceNodeId: "source" } } }] };
    const downloads = [];
    const context = vm.createContext({
        AbortController, DOMException, Map, Set, Promise,
        App: { useApp: () => ({ message: {} }) }, useCallback: callback => callback, useEffect: () => {},
        useRef: value => ({ current: value }), useState: value => [value, () => {}], useQueryClient: () => ({}),
        useTaskDetails: () => ({}), isLocalWorkspaceMode: () => true, createCanvasGenerationRecoveryCoordinator: () => ({}),
        createCanvasAutoDownloadTracker: actual.createCanvasAutoDownloadTracker, autoDownloadCanvasTask: actual.autoDownloadCanvasTask,
        generationTaskInput: value => JSON.parse(value.inputJson || "{}"), captureUserScope: () => scope, userScopeMatches: () => true,
        NODE_STATUS_LOADING: "loading", NODE_STATUS_SUCCESS: "success", NODE_STATUS_ERROR: "error",
        canvasTaskCanUpdateNode: (node, value) => !node.metadata?.taskId || node.metadata.taskId === value.id,
        canvasNodeHasDeliveredTaskResult: () => false, canvasTaskFailureMetadata: () => ({}),
        generationTaskMetadata: value => ({ taskId: value.id, taskStatus: value.status }),
        bindBackendCanvasGenerationResult: async () => { if (target !== "current") throw new Error("target unavailable"); },
        CanvasGenerationDurableAckError: class extends Error {}, isUserScopeAbandonedError: () => false,
        attachNodeEffectKey: (id, node, index) => `attach-node:${id}:${node}:${index}`,
        useConfigStore: { getState: () => ({ config: { autoDownloadGeneratedMedia: "true" } }) },
        http: { raw: async () => {} }, resourceIdFromStorageKey: key => key.replace("resource:", ""), resourceFileUrl: id => `/resources/${id}/file`,
        claimCanvasAutoDownload: async () => ({ start: () => {}, release: async () => {} }),
        downloadOwnedOrBrowserMedia: async value => { downloads.push(value); },
    });
    vm.runInContext(ts.transpileModule(`${hook}\nthis.createHook = useCanvasGeneration;`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const setNodes = update => { nodesRef.current = typeof update === "function" ? update(nodesRef.current) : update; };
    const controller = context.createHook({ projectId: "canvas", projectLoaded: true, nodes: nodesRef.current, nodesRef, setNodes });
    controller.startGenerationRequest("target", "source");
    controller.bindGenerationTask("target", observedTask);
    if (target === "deleted") nodesRef.current = [];
    if (target === "replaced") nodesRef.current = [{ id: "target", type: "image", metadata: { taskId: "other", content: "/other.png" } }];
    if (target === "current") await controller.applyGenerationTaskResult("target", observedTask);
    else await assert.rejects(controller.applyGenerationTaskResult("target", observedTask));
    await new Promise(resolve => setTimeout(resolve, 0));
    return downloads;
}

for (const status of ["running", "succeeded", "failed"]) for (const target of ["deleted", "replaced"]) {
    test(`no raw emotion download when ${status} task target is ${target}`, async () => {
        const downloads = await identityDownloadScenario({ status, target, edit: "emotion", retry: status === "failed" });
        assert.deepEqual(downloads, []);
    });
}

test("ordinary edit downloads its own result despite stale node emotion metadata", async () => {
    const downloads = await identityDownloadScenario({ status: "succeeded", target: "current", edit: "mask", retry: false });
    assert.equal(downloads.length, 1);
    assert.equal(downloads[0].resourceId, "201");
});
