import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";
import ts from "typescript";
import { canonicalize } from "json-canonicalize";
import { webcrypto } from "node:crypto";

function definitions(file, names) {
    const source = readFileSync(new URL(file, import.meta.url), "utf8");
    const parsed = ts.createSourceFile(file, source, ts.ScriptTarget.ES2022, true);
    return parsed.statements.filter(statement => names.includes(statement.name?.text))
        .map(statement => statement.getText(parsed).replace(/^export /, "")).join("\n");
}

// 执行实际结果构建、消费者和素材匹配；仅替换网络、像素I/O及账号/持久化边界。
const javascript = ts.transpileModule([
    definitions("../../src/services/canvas-generation-consumer.ts", ["throwIfAborted", "consumeCanvasEmotionGenerationResult"]).replaceAll('await import("@/services/local-workspace-repository")', "await loadProjectModule()"),
    definitions("../../src/services/host-generation-admission.ts", ["isCanvasEditorToolInput", "isCanvasEditorToolTask", "canvasTaskCanUpdateNode", "canvasNodeHasDeliveredTaskResult"]),
    definitions("../../src/services/generation-consumer-dedupe.ts", ["generationEffectApplied"]),
    definitions("../../src/lib/canvas/canvas-generation-task-sync.ts", ["generationTaskInput", "generationTaskMode", "reuseGeneratedMediaStorageKey", "workflowMetadataForResultNode", "imageMetadata", "completedTaskMetadata", "applyGeneratedMediaResultMetadata", "buildGenerationTaskNodeResult"]),
    definitions("../../src/lib/canvas/canvas-project-generation.ts", ["generationTaskMetadata", "normalizeTaskProgress"]),
    definitions("../../src/lib/canvas/canvas-patch-merge.ts", ["record", "equal", "mergeValue", "mergeItems", "applyCanvasPatch", "mergeCanvasRefreshPatch"]),
    definitions("../../src/lib/canvas/canvas-node-size.ts", ["fitNodeSize", "nodeSizeFromRatio"]),
    definitions("../../src/lib/canvas/canvas-node-semantics.ts", ["mediaResultMetadata"]),
    definitions("../../src/lib/canvas/canvas-node-asset.ts", ["findCanvasNodeAsset", "sameAssetResource", "assetStorageKey"]),
].join("\n"), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;

function setup() {
    const scope = { userScope: "101", epoch: 1 };
    let active = scope;
    const source = { id: "source", type: "image", metadata: { storageKey: "resource:102", content: "/changed-source.png" } };
    const emotionEdit = { sourceNodeId: "source", sourceStorageKey: "resource:101", faceBox: { x: 225, y: 50, width: 55, height: 55 }, editRegion: { x: 178, y: 8, width: 142, height: 152 } };
    const node = { id: "target", type: "image", title: "角色2 · 期待", position: { x: 600, y: 100 }, width: 420, height: 236.25, metadata: { taskId: "task", status: "loading", prompt: "冻结提示词", size: "320x180", references: ["resource:101"], emotionEdit } };
    let project = { id: "canvas", nodes: [source, node], connections: [{ id: "edge", fromNodeId: "source", toNodeId: "target" }] };
    const events = [];
    const globals = {
        DOMException,
        canonicalize,
        CanvasNodeType: { Image: "image", Video: "video", Audio: "audio", Text: "text" },
        NODE_DEFAULT_SIZE: { image: { width: 720, height: 405 } },
        MEDIA_NODE_MIN_SIZE: { width: 420, height: 236 },
        assertUserScope: expected => { if (active !== expected) throw new Error("账号已切换"); },
        attachNodeEffectKey: (task, target, slot) => `attach-node:${task}:${target}:${slot}`,
        parseBackendGenerationResult: task => JSON.parse(task.resultJson),
        ownedResourceIdFromMediaRef: () => "",
        canvasResourceKeysEquivalent: (left, right) => left === right,
        useCanvasStore: { getState: () => ({ projects: [project] }) },
        loadProjectModule: async () => ({ openLocalCanvasProjectFromBackend: async () => project }),
        defaultGenerationResultMediaIO: {
            resolveImageUrl: async (key, fallback) => { events.push({ kind: "source", key }); return key ? `/file/${key}` : fallback; },
            compositeEmotionImage: async (original, generated, region, face) => {
                events.push({ kind: "composite", original, generated, region, face });
                return "data:image/png;base64,derived";
            },
        },
        uploadImage: async (data, progress, expected, canvasId, identity) => {
            globals.assertUserScope(expected);
            events.push({ kind: "upload", data, canvasId, identity });
            return { storageKey: "resource:301", url: "/derived.png", width: 320, height: 180, bytes: 2048, mimeType: "image/png" };
        },
    };
    const context = vm.createContext(globals);
    vm.runInContext(`${javascript}\nthis.consume = consumeCanvasEmotionGenerationResult; this.build = buildGenerationTaskNodeResult; this.taskMetadata = generationTaskMetadata; this.findAsset = findCanvasNodeAsset;`, context);
    const task = { id: "task", type: "canvas_image", status: "succeeded", prompt: "冻结提示词", inputJson: JSON.stringify({ mode: "image", prompt: "冻结提示词", metadata: { nodeId: "target", sourceNodeId: "source", edit: "emotion", emotionEditMode: "local-composite", emotion: emotionEdit, emotionPromptDraft: "冻结提示词" } }), outputs: [{ outputIndex: 0, mediaType: "image", materializedAssetId: "provider-asset" }], resultJson: JSON.stringify({ images: [{ outputIndex: 0, storageKey: "resource:201", dataUrl: "/provider.png", width: 256, height: 256 }] }) };
    const input = { canvasId: "canvas", nodeId: "target", task, outputIndex: 0, expectedScope: scope, nodesRef: { current: project.nodes }, isCurrent: () => true, setNodes: nodes => { events.push({ kind: "display" }); input.nodesRef.current = nodes; } };
    const runtime = {
        attachResult: async (task, target, slot, consumer, signal) => { await consumer({ signal }); return "applied"; },
        ensureAsset: async options => { events.push({ kind: "asset", node: options.node }); return { assetId: "derived-asset", confirmed: true }; },
        persistEffect: async effect => { events.push({ kind: "persist", effect }); project = { ...project, nodes: effect.nodes }; return project; },
        syncProject: async () => { events.push({ kind: "sync" }); },
    };
    const replaceTarget = patch => {
        input.nodesRef.current = input.nodesRef.current.map(item => item.id === "target" ? { ...item, ...patch, metadata: { ...item.metadata, ...patch.metadata } } : item);
    };
    return { input, runtime, events, source, context, consume: () => context.consume(input, runtime), replaceTarget, switchAccount: () => { active = { userScope: "202", epoch: 2 }; } };
}

test("实际表情消费者读取冻结原图，合成后以独立资源/素材保存，再确认完成", async () => {
    const environment = setup();
    await environment.consume();
    assert.deepEqual(environment.events.map(event => event.kind), ["source", "composite", "upload", "asset", "persist", "display"]);
    assert.equal(environment.events[0].key, "resource:101");
    assert.equal(environment.events[1].original, "/file/resource:101");
    assert.equal(environment.events[1].generated, "/provider.png");
    assert.equal(environment.events[2].identity, "image:101:emotion:task:0");
    const result = environment.input.nodesRef.current[1];
    assert.equal(result.metadata.storageKey, "resource:301");
    assert.equal(result.metadata.assetId, "derived-asset");
    assert.equal(result.metadata.status, "success");
    assert.equal(result.metadata.naturalWidth, 320);
    assert.equal(result.width, 420);
    assert.equal(result.height, 236.25);
    assert.deepEqual(result.position, { x: 600, y: 100 });
    assert.deepEqual(Array.from(result.metadata.generationEffectKeys), ["attach-node:task:target:0"]);
    assert.equal(environment.input.nodesRef.current[0], environment.source);
});

test("部分交付的真实槽位可合成并返回确认成品，任务状态保持原样", async () => {
    for (const status of ["running", "failed", "cancelled"]) {
        const environment = setup();
        environment.input.task.status = status;
        environment.input.task.progress = 0;
        environment.input.task.outputs = [{ outputIndex: 0, mediaType: "image", materializedAssetId: "provider-zero" }, { outputIndex: 2, mediaType: "image", materializedAssetId: "provider-two" }];
        environment.input.task.resultJson = JSON.stringify({ images: [{ outputIndex: 0, dataUrl: "/provider-0.png" }, { outputIndex: 2, dataUrl: "/provider-2.png" }] });
        environment.input.outputIndex = 2;
        const delivered = await environment.consume();
        assert.equal(environment.events.find(event => event.kind === "composite").generated, "/provider-2.png");
        assert.equal(environment.events.find(event => event.kind === "upload").identity, "image:101:emotion:task:2");
        assert.equal(environment.input.nodesRef.current[1].metadata.taskStatus, status);
        assert.deepEqual(JSON.parse(JSON.stringify(delivered)), { outputIndex: 2, storageKey: "resource:301", mimeType: "image/png" });
    }
});

for (const status of ["failed", "cancelled"]) test(`表情成品确认收尾时原任务转为 ${status}，仍保留成品和真实终态`, async () => {
    const environment = setup();
    environment.input.task.status = "running";
    environment.input.task.stage = "saving";
    environment.input.task.progress = 58;
    environment.replaceTarget({ metadata: { taskStatus: "running", taskStage: "saving", taskProgress: 58 } });
    environment.runtime.attachResult = async (_task, _target, _slot, consumer, signal) => {
        await consumer({ signal });
        environment.replaceTarget({ metadata: { status: "error", taskStatus: status, taskStage: "terminal", taskProgress: 72, taskErrorCode: "other-output-failed" } });
        return "applied";
    };
    const confirmed = await environment.consume();
    const result = environment.input.nodesRef.current.find(node => node.id === "target");
    assert.equal(confirmed.storageKey, "resource:301");
    assert.equal(result.metadata.storageKey, "resource:301");
    assert.deepEqual(Array.from(result.metadata.generationEffectKeys), ["attach-node:task:target:0"]);
    assert.equal(result.metadata.status, "success");
    assert.equal(result.metadata.taskStatus, status);
    assert.equal(result.metadata.taskStage, "terminal");
    assert.equal(result.metadata.taskProgress, 72);
    assert.equal(result.metadata.taskErrorCode, "other-output-failed");
});

for (const status of ["running", "succeeded", "failed", "cancelled"]) test(`任务在合成期间更新为 ${status} 时，保存的成品保留最新任务状态`, async () => {
    const environment = setup();
    Object.assign(environment.input.task, { status: "running", progress: 58, stage: "saving", delivery: [{ outputIndex: 0, phase: "download", downloadedBytes: 512, uploadedBytes: 0, totalBytes: 1024 }] });
    environment.replaceTarget({ metadata: environment.context.taskMetadata(environment.input.task) });
    const latest = {
        ...environment.input.task,
        status,
        progress: 72,
        stage: status === "running" ? "archiving" : status,
        errorCode: status === "failed" ? "partial_success" : undefined,
        failureDiagnostics: status === "failed" ? { summary: "second output failed", source: "provider" } : undefined,
        delivery: [{ outputIndex: 0, phase: "complete", downloadedBytes: 1024, uploadedBytes: 1024, totalBytes: 1024 }],
        updatedAt: "2026-11-09T00:00:02Z",
    };
    environment.runtime.ensureAsset = async () => {
        environment.replaceTarget({ metadata: { ...environment.context.taskMetadata(latest), status: status === "running" ? "loading" : status === "succeeded" ? "success" : "error" } });
        return { assetId: "derived-asset", confirmed: true };
    };
    await environment.consume();
    for (const node of [environment.events.find(event => event.kind === "persist").effect.nodes[1], environment.input.nodesRef.current[1]]) {
        assert.equal(node.metadata.taskStatus, status);
        assert.equal(node.metadata.taskStage, latest.stage);
        assert.equal(node.metadata.taskProgress, 72);
        assert.deepEqual(JSON.parse(JSON.stringify(node.metadata.taskDelivery)), latest.delivery);
        assert.equal(node.metadata.taskErrorCode, latest.errorCode);
        assert.deepEqual(JSON.parse(JSON.stringify(node.metadata.taskFailureDiagnostics ?? null)), latest.failureDiagnostics ?? null);
        assert.equal(node.metadata.status, "success");
        assert.equal(node.metadata.storageKey, "resource:301");
    }
});

test("合成确认期间任务两次推进，采纳成品时保留最后一次实时进度", async () => {
    const environment = setup();
    Object.assign(environment.input.task, { status: "running", progress: 58, stage: "saving", delivery: [{ outputIndex: 0, phase: "download", downloadedBytes: 580, uploadedBytes: 0, totalBytes: 1000 }] });
    environment.replaceTarget({ metadata: environment.context.taskMetadata(environment.input.task) });
    const advance = (progress) => ({ ...environment.input.task, progress, delivery: [{ outputIndex: 0, phase: "download", downloadedBytes: progress * 10, uploadedBytes: 0, totalBytes: 1000 }] });
    environment.runtime.ensureAsset = async () => {
        environment.replaceTarget({ metadata: environment.context.taskMetadata(advance(65)) });
        return { assetId: "derived-asset", confirmed: true };
    };
    environment.runtime.attachResult = async (_task, _target, _slot, consumer, signal) => {
        await consumer({ signal });
        environment.replaceTarget({ metadata: environment.context.taskMetadata(advance(72)) });
        return "applied";
    };
    await environment.consume();
    const persisted = environment.events.find(event => event.kind === "persist").effect.nodes[1];
    const displayed = environment.input.nodesRef.current[1];
    assert.equal(persisted.metadata.taskProgress, 65);
    assert.equal(displayed.metadata.taskProgress, 72);
    assert.equal(displayed.metadata.taskDelivery[0].downloadedBytes, 720);
    assert.equal(displayed.metadata.status, "success");
    assert.equal(displayed.metadata.storageKey, "resource:301");
});

test("同任务其它槽后到时，不覆盖已确认的表情合成图", async () => {
    const environment = setup();
    environment.input.task.outputs = [{ outputIndex: 2, mediaType: "image", materializedAssetId: "provider-two" }, { outputIndex: 0, mediaType: "image", materializedAssetId: "provider-zero" }];
    environment.input.task.resultJson = JSON.stringify({ images: [{ outputIndex: 2, dataUrl: "/provider-2.png" }, { outputIndex: 0, dataUrl: "/provider-0.png" }] });
    environment.input.outputIndex = 2;
    await environment.consume();
    environment.events.length = 0;
    environment.input.outputIndex = 0;
    const later = await environment.consume();
    assert.equal(later, undefined);
    assert.equal(environment.input.nodesRef.current[1].metadata.storageKey, "resource:301");
    assert.equal(environment.events.some(event => event.kind === "composite" || event.kind === "upload"), false);
});

test("再次恢复已保存的合成图只确认原保存，不再合成或上传", async () => {
    const environment = setup();
    await environment.consume();
    environment.events.length = 0;
    await environment.consume();
    assert.deepEqual(environment.events.map(event => event.kind), ["sync", "display"]);
    assert.equal(environment.input.nodesRef.current[1].metadata.storageKey, "resource:301");
});

for (const change of ["修改提示词", "替换资源", "改绑任务", "删除节点"]) {
    test(`同槽恢复同步期间${change}不能回填旧快照`, async () => {
        const environment = setup();
        await environment.consume();
        environment.events.length = 0;
        environment.runtime.syncProject = async () => {
            if (change === "修改提示词") environment.replaceTarget({ metadata: { prompt: "新提示" } });
            if (change === "替换资源") environment.replaceTarget({ metadata: { content: "/new.png", storageKey: "resource:302", assetId: "manual" } });
            if (change === "改绑任务") environment.replaceTarget({ metadata: { taskId: "other" } });
            if (change === "删除节点") environment.input.nodesRef.current = environment.input.nodesRef.current.filter(node => node.id !== "target");
        };
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => event.kind === "display"), false);
        const node = environment.input.nodesRef.current.find(item => item.id === "target");
        if (change === "修改提示词") assert.equal(node.metadata.prompt, "新提示");
        if (change === "替换资源") assert.equal(node.metadata.storageKey, "resource:302");
        if (change === "改绑任务") assert.equal(node.metadata.taskId, "other");
        if (change === "删除节点") assert.equal(node, undefined);
    });
}

for (const change of ["修改提示词", "替换资源", "改绑任务", "删除节点"]) {
    test(`效果确认收尾期间${change}不能回填旧合成图`, async () => {
        const environment = setup();
        environment.runtime.attachResult = async (_task, _target, _slot, consumer, signal) => {
            await consumer({ signal });
            if (change === "修改提示词") environment.replaceTarget({ metadata: { prompt: "新提示" } });
            if (change === "替换资源") environment.replaceTarget({ metadata: { status: "success", content: "/new.png", storageKey: "resource:302", assetId: "manual" } });
            if (change === "改绑任务") environment.replaceTarget({ metadata: { taskId: "other" } });
            if (change === "删除节点") environment.input.nodesRef.current = environment.input.nodesRef.current.filter(node => node.id !== "target");
            return "applied";
        };
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => event.kind === "display"), false);
        const node = environment.input.nodesRef.current.find(item => item.id === "target");
        if (change === "修改提示词") assert.equal(node.metadata.prompt, "新提示");
        if (change === "替换资源") assert.equal(node.metadata.storageKey, "resource:302");
        if (change === "改绑任务") assert.equal(node.metadata.taskId, "other");
        if (change === "删除节点") assert.equal(node, undefined);
    });
}

test("效果确认收尾期间的节点标题和其它节点编辑不被旧快照覆盖", async () => {
    const environment = setup();
    environment.runtime.attachResult = async (_task, _target, _slot, consumer, signal) => {
        await consumer({ signal });
        environment.replaceTarget({ title: "新标题" });
        environment.input.nodesRef.current = [...environment.input.nodesRef.current.filter(node => node.id !== "source"), { id: "new-node", type: "image", metadata: {} }];
        return "applied";
    };
    await environment.consume();
    assert.equal(environment.input.nodesRef.current.find(node => node.id === "target").title, "新标题");
    assert.equal(environment.input.nodesRef.current.some(node => node.id === "source"), false);
    assert.equal(environment.input.nodesRef.current.some(node => node.id === "new-node"), true);
});

test("已完成效果可读取并采纳原成品", async () => {
    const environment = setup();
    const generated = { ...environment.input.nodesRef.current[1], metadata: { ...environment.input.nodesRef.current[1].metadata, status: "success", content: "/derived.png", storageKey: "resource:301", generationEffectKeys: ["attach-node:task:target:0"] } };
    environment.runtime.attachResult = async () => "completed";
    environment.context.loadProjectModule = async () => ({ openLocalCanvasProjectFromBackend: async () => ({ id: "canvas", nodes: [environment.source, generated], connections: [] }) });
    const confirmed = await environment.consume();
    assert.equal(confirmed.storageKey, "resource:301");
    assert.equal(environment.input.nodesRef.current[1].metadata.storageKey, "resource:301");
});

for (const change of ["修改提示词", "替换资源", "改绑任务", "删除节点"]) {
    test(`读取已完成效果期间${change}不能采纳旧快照`, async () => {
        const environment = setup();
        const generated = { ...environment.input.nodesRef.current[1], metadata: { ...environment.input.nodesRef.current[1].metadata, status: "success", content: "/derived.png", storageKey: "resource:301", generationEffectKeys: ["attach-node:task:target:0"] } };
        environment.runtime.attachResult = async () => "completed";
        environment.context.loadProjectModule = async () => ({ openLocalCanvasProjectFromBackend: async () => {
            if (change === "修改提示词") environment.replaceTarget({ metadata: { prompt: "新提示" } });
            if (change === "替换资源") environment.replaceTarget({ metadata: { status: "success", content: "/new.png", storageKey: "resource:302", assetId: "manual" } });
            if (change === "改绑任务") environment.replaceTarget({ metadata: { taskId: "other" } });
            if (change === "删除节点") environment.input.nodesRef.current = environment.input.nodesRef.current.filter(node => node.id !== "target");
            return { id: "canvas", nodes: [environment.source, generated], connections: [] };
        } });
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => event.kind === "display"), false);
    });
}

test("派生保存失败不回填成功，重试复用同一个图片上传键", async () => {
    const environment = setup();
    const persist = environment.runtime.persistEffect;
    environment.runtime.persistEffect = async () => { throw new Error("controlled save failure"); };
    await assert.rejects(environment.consume(), /controlled save failure/);
    assert.equal(environment.input.nodesRef.current[1].metadata.status, "loading");
    assert.equal(environment.events.some(event => event.kind === "display"), false);
    environment.runtime.persistEffect = persist;
    await environment.consume();
    assert.deepEqual(environment.events.filter(event => event.kind === "upload").map(event => event.identity), ["image:101:emotion:task:0", "image:101:emotion:task:0"]);
});

test("画布回执缺少合成图及效果标记时不确认副作用", async () => {
    const environment = setup();
    environment.runtime.persistEffect = async () => ({ id: "canvas", nodes: environment.input.nodesRef.current });
    await assert.rejects(environment.consume(), /尚未确认/);
    assert.equal(environment.events.some(event => event.kind === "display"), false);
});

for (const failure of ["missing-region", "not-confirmed", "task-replaced", "account-switched"]) {
    test(`表情异常 ${failure} 保留原节点且不持久确认成功`, async () => {
        const environment = setup();
        if (failure === "missing-region") environment.replaceTarget({ metadata: { emotionEdit: { ...environment.input.nodesRef.current[1].metadata.emotionEdit, editRegion: undefined } } });
        if (failure === "not-confirmed") environment.runtime.ensureAsset = async () => ({ confirmed: false });
        if (failure === "task-replaced") environment.replaceTarget({ metadata: { taskId: "new-task" } });
        if (failure === "account-switched") environment.switchAccount();
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => event.kind === "persist" || event.kind === "display"), false);
        assert.equal(environment.input.nodesRef.current.find(node => node.id === "target").metadata.status, "loading");
    });
}

test("原来源节点删除后仍使用任务冻结的原图恢复表情成品", async () => {
    const environment = setup();
    environment.input.nodesRef.current = environment.input.nodesRef.current.filter(node => node.id !== "source");
    const result = await environment.consume();
    assert.equal(result.storageKey, "resource:301");
    assert.equal(environment.events.find(event => event.kind === "source").key, "resource:101");
    assert.equal(environment.input.nodesRef.current[0].metadata.storageKey, "resource:301");
});

test("合成期间目标引用改变时不能回填旧图", async () => {
    const environment = setup();
    environment.runtime.ensureAsset = async () => {
        environment.replaceTarget({ metadata: { references: ["resource:102"] } });
        return { assetId: "derived-asset", confirmed: true };
    };
    await assert.rejects(environment.consume());
    assert.equal(environment.events.some(event => event.kind === "persist" || event.kind === "display"), false);
    assert.deepEqual(environment.input.nodesRef.current[1].metadata.references, ["resource:102"]);
});

for (const references of [["resource:102"], ["resource:101", "resource:102"], []]) test(`消费排队前用户更改引用 ${references.join(",") || "empty"} 时保留用户修改`, async () => {
    const environment = setup();
    environment.replaceTarget({ metadata: { references } });
    await assert.rejects(environment.consume());
    assert.equal(environment.events.some(event => ["source", "composite", "upload", "persist", "display"].includes(event.kind)), false);
    assert.deepEqual(environment.input.nodesRef.current[1].metadata.references, references);
});

test("素材保存期间切换账号不能写入或回填旧表情结果", async () => {
    const environment = setup();
    environment.runtime.ensureAsset = async () => { environment.switchAccount(); return { confirmed: true, assetId: "old-account-asset" }; };
    await assert.rejects(environment.consume(), /账号已切换/);
    assert.equal(environment.events.some(event => event.kind === "persist" || event.kind === "display"), false);
});

test("素材保存期间修改提示词保留新输入，不能回填旧表情结果", async () => {
    const environment = setup();
    environment.runtime.ensureAsset = async () => { environment.replaceTarget({ metadata: { prompt: "新输入" } }); return { confirmed: true, assetId: "derived-asset" }; };
    await assert.rejects(environment.consume(), /已变化/);
    assert.equal(environment.input.nodesRef.current[1].metadata.prompt, "新输入");
    assert.equal(environment.events.some(event => event.kind === "persist" || event.kind === "display"), false);
});

for (const change of ["修改提示词", "替换资源", "改绑任务", "删除节点"]) {
    test(`画布保存回执在途时${change}不能回填旧合成图`, async () => {
        const environment = setup();
        environment.runtime.persistEffect = async effect => {
            if (change === "修改提示词") environment.replaceTarget({ metadata: { prompt: "新提示" } });
            if (change === "替换资源") environment.replaceTarget({ metadata: { status: "success", content: "/new.png", storageKey: "resource:302", assetId: "manual" } });
            if (change === "改绑任务") environment.replaceTarget({ metadata: { taskId: "other" } });
            if (change === "删除节点") environment.input.nodesRef.current = environment.input.nodesRef.current.filter(node => node.id !== "target");
            return { id: "canvas", nodes: effect.nodes };
        };
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => event.kind === "display"), false);
        const current = environment.input.nodesRef.current.find(node => node.id === "target");
        if (change === "修改提示词") assert.equal(current.metadata.prompt, "新提示");
        if (change === "替换资源") assert.equal(current.metadata.storageKey, "resource:302");
        if (change === "改绑任务") assert.equal(current.metadata.taskId, "other");
        if (change === "删除节点") assert.equal(current, undefined);
    });
}

test("同任务原图不能冒用为表情合成图的素材身份", () => {
    const environment = setup();
    const node = { id: "target", type: "image", metadata: { taskId: "task", storageKey: "resource:301" } };
    const provider = { id: "provider-asset", kind: "image", metadata: { taskId: "task", nodeId: "target", canvasId: "canvas" }, data: { storageKey: "resource:201" } };
    const derived = { ...provider, id: "derived-asset", data: { storageKey: "resource:301" } };
    assert.equal(environment.context.findAsset([provider], node, "canvas", "task"), undefined);
    assert.equal(environment.context.findAsset([provider, derived], node, "canvas", "task"), derived);
});


test("normal image construction ignores stale emotion metadata", async () => {
    const environment = setup();
    environment.input.task.inputJson = JSON.stringify({ mode: "image", metadata: { edit: "mask" } });
    const io = { ...environment.context.defaultGenerationResultMediaIO, uploadImage: async () => { environment.events.push({ kind: "upload" }); return { storageKey: "wrong", url: "/wrong", width: 320, height: 180, bytes: 4, mimeType: "image/png" }; } };
    const result = await environment.context.build(environment.input.nodesRef.current[1], environment.input.task, environment.input.nodesRef.current, io);
    assert.equal(result.metadata.storageKey, "resource:201");
    assert.equal(environment.events.some(event => event.kind === "composite" || event.kind === "upload"), false);
});

test("emotion task without composite parameters cannot bind raw image", async () => {
    const environment = setup();
    environment.replaceTarget({ metadata: { emotionEdit: undefined } });
    await assert.rejects(environment.context.build(environment.input.nodesRef.current[1], environment.input.task, environment.input.nodesRef.current, environment.context.defaultGenerationResultMediaIO));
    assert.equal(environment.events.some(event => event.kind === "composite" || event.kind === "upload"), false);
});

for (const change of ["表情参数", "上传替换"]) test(`排队回填前${change}已变化，不能覆盖新节点`, async () => {
    const environment = setup();
    if (change === "表情参数") {
        const emotionEdit = environment.input.nodesRef.current[1].metadata.emotionEdit;
        environment.replaceTarget({ metadata: { emotionEdit: { ...emotionEdit, editRegion: { ...emotionEdit.editRegion, x: 179 } } } });
    } else {
        environment.replaceTarget({ metadata: { resultOrigin: "upload", fileUpload: "uploading" } });
    }
    await assert.rejects(environment.consume());
    assert.equal(environment.events.some(event => ["composite", "upload", "persist", "display"].includes(event.kind)), false);
});

test("任务与节点表情参数的对象键顺序不影响恢复", async () => {
    const environment = setup();
    const input = JSON.parse(environment.input.task.inputJson);
    input.metadata.emotion = Object.fromEntries(Object.entries(input.metadata.emotion).reverse());
    environment.input.task.inputJson = JSON.stringify(input);
    await environment.consume();
    assert.equal(environment.input.nodesRef.current[1].metadata.storageKey, "resource:301");
});

test("排队前编辑尚无成品的表情节点提示词，不能将旧结果标记为新提示词的结果", async () => {
    const environment = setup();
    environment.replaceTarget({ metadata: { prompt: "新提示词", composerContent: "新提示词" } });
    await assert.rejects(environment.consume());
    assert.equal(environment.events.some(event => ["composite", "upload", "persist", "display"].includes(event.kind)), false);
    assert.equal(environment.input.nodesRef.current[1].metadata.prompt, "新提示词");
});

for (const changed of [false, true]) test(`已有成品的表情重试：草稿${changed ? "改变时保留新输入" : "未改变时允许回填"}`, async () => {
    const environment = setup();
    const taskInput = JSON.parse(environment.input.task.inputJson);
    taskInput.metadata.retry = true;
    taskInput.metadata.emotionPromptDraft = "用户原始草稿";
    environment.input.task.inputJson = JSON.stringify(taskInput);
    environment.input.task.retryOf = "older-task";
    environment.replaceTarget({ metadata: { content: "/previous.png", storageKey: "resource:111", composerContent: changed ? "编辑后的草稿" : "用户原始草稿" } });
    if (changed) {
        await assert.rejects(environment.consume());
        assert.equal(environment.events.some(event => ["composite", "upload", "persist", "display"].includes(event.kind)), false);
        assert.equal(environment.input.nodesRef.current[1].metadata.composerContent, "编辑后的草稿");
    } else {
        await environment.consume();
        assert.equal(environment.input.nodesRef.current[1].metadata.storageKey, "resource:301");
        assert.equal(environment.input.nodesRef.current[1].metadata.composerContent, "用户原始草稿");
    }
});

const retryOperationCode = ts.transpileModule([
    definitions("../../src/lib/canvas/canvas-generation-layout.ts", ["canGenerateImageInPlace", "canGenerateMediaInPlace"]),
    definitions("../../src/lib/canvas/canvas-node-semantics.ts", ["mediaResultMetadata", "isCanvasMediaNode", "hasCanvasMediaContent"]),
    definitions("../../src/lib/canvas/canvas-generation-task-sync.ts", ["imageMetadata"]),
    definitions("../../src/lib/canvas/canvas-storage-revision.ts", ["deepEqual", "canvasGenerationNodeChanged"]),
    definitions("../../src/lib/canvas/canvas-project-generation.ts", ["findRetrySourceNode"]),
    definitions("../../src/components/canvas/canvas-node-generation.ts", ["buildNodeGenerationContext", "findPendingMediaConversionInput"]).replace("function buildNodeGenerationContext(", "function realBuildNodeGenerationContext("),
    definitions("../../src/pages/canvas/canvas-image-generation-executor.ts", ["executeImageGeneration"]),
    definitions("../../src/pages/canvas/use-canvas-generation-retry.ts", ["useCanvasGenerationRetry", "retryModeForNode", "markMissingReferences"]),
    definitions("../../src/pages/canvas/use-canvas-upload.ts", ["useCanvasUpload"]),
].join("\n"), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;

function retryOperationEnvironment() {
    const emotionEdit = { sourceNodeId: "source", sourceStorageKey: "resource:101", characterName: "A", presetId: "happy", faceBox: { x: 0, y: 0, width: 16, height: 16 }, editRegion: { x: 0, y: 0, width: 16, height: 16 } };
    const source = { id: "source", type: "image", position: { x: 0, y: 0 }, width: 200, height: 200, metadata: { content: "/source.png", storageKey: "resource:101" } };
    const target = { id: "target", type: "image", title: "emotion", position: { x: 200, y: 0 }, width: 200, height: 200, metadata: { content: "/emotion.png", storageKey: "resource:201", taskId: "old-emotion", prompt: "old emotion", emotionEdit, generationResultPlacement: "replace-node" } };
    const nodesRef = { current: [source, target] };
    const connectionsRef = { current: [] };
    const setNodes = update => { nodesRef.current = typeof update === "function" ? update(nodesRef.current) : update; };
    const setConnections = update => { connectionsRef.current = typeof update === "function" ? update(connectionsRef.current) : update; };
    const submissions = [], errors = [], sourceReads = [], contextPrompts = [], styleSources = [], skillCalls = [];
    let failFirst = false;
    let interfaceType = "other-image";
    let normalizePrompt = value => value;
    let styleExecution = () => null;
    let skillExecution = value => ({ prompt: value.prompt, metadata: {} });
    let useRealContext = false;
    let hydrateContext = async value => value;
    let onPreparing;
    const scope = { userScope: "101", epoch: 1 };
    let activeScope = scope;
    const config = { model: "model", size: "auto", count: "1", quality: "high" };
    const context = vm.createContext({
        AbortController, DOMException, Map, Set, Promise, crypto: { randomUUID: () => "new-operation" },
        window: { setTimeout: () => 1, clearTimeout: () => {} },
        CanvasNodeType: { Image: "image", Video: "video", Audio: "audio", Text: "text", Script: "script", Config: "config", MediaConversion: "media-conversion" },
        NODE_DEFAULT_SIZE: { image: { width: 200, height: 200 }, text: { width: 200, height: 100 }, config: { width: 200, height: 100 } },
        NODE_STATUS_LOADING: "loading", NODE_STATUS_SUCCESS: "success", NODE_STATUS_ERROR: "error", NODE_STATUS_IDLE: "idle",
        useCallback: value => value, useEffect: () => {}, useRef: value => ({ current: value }), useState: value => [value, () => {}],
        App: { useApp: () => ({ message: { error: value => errors.push(value), warning: value => errors.push(value), info: () => {} } }) },
        useEffectiveConfig: () => config, useConfigStore: selector => selector({ isAiConfigReady: () => true }),
        useCanvasStore: { getState: () => ({ updateProject: () => {} }) },
        canvasMediaNodeRole: () => "result", canvasMediaNodeOrigin: () => "generated",
        retireImageBatchChildren: (_node, nodes, connections) => ({ nodes, connections, removedIds: [] }),
        canvasImageReferenceLimitError: () => "", getGenerationCount: () => 1,
        buildImageGenerationMetadata: (generationType, value) => ({ generationType, model: value.model, size: value.size, references: [] }),
        canvasGenerationPromptMetadata: (composerContent, prompt) => ({ composerContent, prompt }),
        nodeSizeFromRatio: () => undefined, buildImageGenerationNodeTitle: () => "image", nanoid: () => "new-id",
        imageGenerationReferenceConnections: () => [],
        runCanvasGenerationTaskToConsumer: async (input, handlers) => {
            submissions.push(input);
            if (failFirst) { failFirst = false; handlers.bindTask({ id: "ordinary-task" }); throw new Error("ordinary generation failed"); }
        },
        isGenerationCanceled: () => false, canvasGenerationFailureMetadata: error => ({ errorDetails: error.message }),
        generationFailureNodeStatus: () => "error", generationFailureMetadata: error => ({ errorDetails: error.message }), canvasNodeHasDeliveredTaskResult: () => false,
        isDepthCaptureResultNode: () => false, isCanvasWorkflowProvider: () => false,
        buildGenerationConfig: () => config, buildNodeGenerationContext: (id, nodes, connections, prompt, assets, promptOnly) => { contextPrompts.push({ id, prompt }); return useRealContext ? context.realBuildNodeGenerationContext(id, nodes, connections, prompt, assets, promptOnly) : { prompt, referenceImages: [], referenceVideos: [], referenceAudios: [] }; },
        hydrateNodeGenerationContext: value => hydrateContext(value),
        skillRuntime: { prepare: async value => { skillCalls.push(value); return skillExecution(value); } }, resolveCanvasStyleExecution: (_nodes, source, prompt) => { styleSources.push(source.id); return styleExecution(prompt); },
        resolveModelRequestConfig: () => ({ interfaceType }), resolveMetadataReferences: async () => [],
        canvasGenerationRetryBlocked: () => false, shouldBlockAutomaticRetry: () => false,
        createGenerationRetryContext: async () => ({ clientOperationId: "retry-op" }),
        resolveImageUrl: async key => { sourceReads.push(key); return "/source.png"; },
        buildEmotionImageArtifacts: async () => ({ editRegion: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16, sourceDataUrl: "crop", characterDataUrl: "face", maskDataUrl: "mask" }),
        prepareEmotionGenerationSource: async input => { sourceReads.push(input.storageKey); await onPreparing?.(); return { sourceStorageKey: input.storageKey, editRegion: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16, sourceDataUrl: "crop", characterDataUrl: "face", maskDataUrl: "mask" }; },
        resourceFileUrl: id => `/resources/${id}/file`, resourceIdFromStorageKey: value => value?.startsWith("resource:") ? value.slice(9) : "", captureUserScope: () => activeScope,
        assertUserScope: expected => { if (expected !== activeScope) throw Object.assign(new Error("account switched"), { name: "UserScopeAbandonedError" }); },
        userScopeMatches: expected => expected === activeScope, isUserScopeAbandonedError: error => error?.name === "UserScopeAbandonedError",
        emotionGenerationSize: () => "16x16", modelCapabilityConfigFor: () => ({ image: { references: { maskSupported: true } } }),
        resolveEmotionEditPlan: () => ({ mode: "local-composite" }), sourceNodeReferenceImages: () => [{ id: "source", storageKey: "resource:101", dataUrl: "" }],
        normalizeEmotionPromptForProvider: value => normalizePrompt(value), emotionProviderMask: () => undefined,
        useCanvasOwnerLifetime: () => ({ lifetime: { current: () => 1, capture: () => 1 }, mountedRef: { current: true } }),
        createOwnedCanvasUploadGuard: () => ({ owner: 1, expectedScope: scope, signal: new AbortController().signal, alive: () => true }),
        shouldSuppressOwnedCanvasCallback: () => false,
        createFileUploadPlaceholder: async (id) => ({ id, type: "image", width: 200, height: 200, metadata: {} }),
        uploadNodeType: () => "image", uploadPercent: () => undefined, isLocalRuntimeMode: () => false,
        uploadImage: async () => ({ url: "/replacement.png", storageKey: "resource:301", width: 200, height: 200, bytes: 10, mimeType: "image/png" }),
        ensureCanvasNodeAsset: async () => ({}), persistOwnedCanvasUploadNode: async () => ({ confirmed: true }),
    });
    vm.runInContext(`${retryOperationCode}\nthis.execute = executeImageGeneration; this.retryHook = useCanvasGenerationRetry; this.uploadHook = useCanvasUpload;`, context);
    const noop = () => {};
    const common = { projectId: "canvas", nodesRef, connectionsRef, setNodes, setConnections, setRunningNodeId: noop, setSelectedNodeIds: noop, setSelectedConnectionId: noop, setDialogNodeId: noop, startGenerationRequest: (_id, _source, _running, controller = new AbortController()) => controller, finishGenerationRequest: noop, bindGenerationTask: (_id, task) => setNodes(current => current.map(node => node.id === "target" ? { ...node, metadata: { ...node.metadata, taskId: task.id } } : node)), applyGenerationTaskResult: async () => {} };
    return {
        nodesRef, connectionsRef, submissions, errors, sourceReads, contextPrompts, styleSources, skillCalls, emotionEdit, setPromptNormalizer: value => { normalizePrompt = value; }, setStyleExecution: value => { styleExecution = value; }, setSkillExecution: value => { skillExecution = value; }, setRealContext: () => { useRealContext = true; }, setHydration: value => { hydrateContext = value; }, setPreparation: value => { onPreparing = value; }, switchAccount: () => { activeScope = { userScope: "202", epoch: 2 }; },
        current: () => nodesRef.current.find(node => node.id === "target"),
        generate: async () => {
            failFirst = true;
            await context.execute({ ...common, nodeId: "target", sourceNode: nodesRef.current.find(node => node.id === "target"), canvasNodes: nodesRef.current, canvasConnections: connectionsRef.current, prompt: "ordinary prompt", effectivePrompt: "ordinary prompt", generationConfig: config, generationContext: { referenceImages: [] }, controller: new AbortController(), styleMetadata: {}, skillMetadata: {}, showError: noop, registerPendingNodeIds: noop });
        },
        retry: async (emotion = false, addedSkills = []) => {
            interfaceType = emotion ? "openai-image" : "other-image";
            const retry = context.retryHook({ ...common, addedSkills, assets: [] });
            await retry(nodesRef.current.find(node => node.id === "target"));
        },
        replace: async () => {
            const upload = context.uploadHook({ ...common, canvasId: "canvas", readOnly: false, selectedNodeIdsRef: { current: new Set() }, getCanvasCenter: () => ({ x: 0, y: 0 }), screenToCanvas: () => ({ x: 0, y: 0 }), setContextMenu: noop });
            return upload.replaceNodeMedia("target", { type: "image/png", name: "replacement.png" }, scope);
        },
    };
}

test("表情成品原位普通生图失败后，重试提交普通图片任务", async () => {
    const environment = retryOperationEnvironment();
    await environment.generate();
    assert.equal(environment.current().metadata.emotionEdit, undefined);
    await environment.retry();
    assert.equal(environment.submissions.length, 2);
    assert.equal(environment.submissions[1].metadata.edit, undefined);
    assert.equal(environment.errors.length, 0);
});

test("上传替换表情成品后清除旧表情参数", async () => {
    const environment = retryOperationEnvironment();
    assert.equal(await environment.replace(), true, environment.errors.join(", "));
    assert.equal(environment.current().metadata.storageKey, "resource:301");
    assert.equal(environment.current().metadata.taskId, undefined);
    assert.equal(environment.current().metadata.emotionEdit, undefined);
});

test("真正表情任务重试仍按原表情参数提交", async () => {
    const environment = retryOperationEnvironment();
    await environment.retry(true);
    assert.equal(environment.submissions.length, 1);
    assert.deepEqual(environment.sourceReads, ["resource:101"]);
    assert.equal(environment.submissions[0].metadata.edit, "emotion");
    assert.equal(environment.submissions[0].metadata.emotion.sourceNodeId, "source");
    assert.equal(environment.current().metadata.emotionEdit.sourceNodeId, "source");
});

test("表情重试冻结用户草稿，即使发送提示词经过处理", async () => {
    const environment = retryOperationEnvironment();
    environment.current().metadata.composerContent = "用户原始草稿";
    environment.setPromptNormalizer(value => `处理后:${value}`);
    await environment.retry(true);
    assert.equal(environment.submissions[0].prompt, "处理后:用户原始草稿");
    assert.equal(environment.submissions[0].metadata.emotionPromptDraft, "用户原始草稿");
    assert.equal(environment.current().metadata.composerContent, "用户原始草稿");
});

test("表情重试使用当前草稿，同时保留上游配置的画风上下文", async () => {
    const environment = retryOperationEnvironment();
    environment.current().metadata.composerContent = "当前表情草稿";
    environment.nodesRef.current.push(
        { id: "reference", type: "image", metadata: { storageKey: "resource:100" } },
        { id: "config", type: "config", metadata: { composerContent: "上游配置提示词" } },
    );
    environment.connectionsRef.current = [
        { id: "reference-config", fromNodeId: "reference", toNodeId: "config" },
        { id: "config-source", fromNodeId: "config", toNodeId: "source" },
        { id: "source-target", fromNodeId: "source", toNodeId: "target" },
    ];
    environment.setStyleExecution(prompt => ({ prompt: `画风:${prompt}`, profileJson: "style", plan: { id: "style-plan" } }));
    environment.setPromptNormalizer(value => `模型:${value}`);
    await environment.retry(true);
    assert.equal(environment.submissions.length, 1, environment.errors.join(", "));
    assert.equal(environment.contextPrompts.length, 0);
    assert.equal(environment.skillCalls[0].prompt, "当前表情草稿");
    assert.equal(environment.styleSources[0], "config");
    assert.equal(environment.submissions[0].prompt, "模型:画风:当前表情草稿");
    assert.equal(environment.submissions[0].metadata.emotionPromptDraft, "当前表情草稿");
    assert.equal(environment.submissions[0].metadata.styleProfileJson, "style");
    assert.equal(environment.submissions[0].referenceImages.length, 2);
});

test("表情重试不受上游处理中转换节点影响，仍使用画风与技能", async () => {
    const environment = retryOperationEnvironment();
    environment.current().metadata.composerContent = "当前表情草稿";
    environment.nodesRef.current.push(
        { id: "reference", type: "image", metadata: { storageKey: "resource:100" } },
        { id: "conversion", type: "media-conversion", title: "待转换", metadata: { mediaConversion: { status: "processing" } } },
        { id: "config", type: "config", metadata: { composerContent: "上游配置提示词" } },
    );
    environment.connectionsRef.current = [
        { fromNodeId: "reference", toNodeId: "conversion" }, { fromNodeId: "conversion", toNodeId: "config" },
        { fromNodeId: "config", toNodeId: "source" }, { fromNodeId: "source", toNodeId: "target" },
    ];
    environment.setRealContext();
    environment.setSkillExecution(value => ({ prompt: `技能:${value.prompt}`, metadata: { skillIds: ["skill-1"] } }));
    environment.setStyleExecution(prompt => ({ prompt: `画风:${prompt}`, profileJson: "style", plan: { id: "style-plan" } }));
    await environment.retry(true, [{ id: "skill-1" }]);
    assert.equal(environment.submissions.length, 1, environment.errors.join(", "));
    assert.deepEqual(environment.sourceReads, ["resource:101"]);
    assert.equal(environment.skillCalls[0].prompt, "当前表情草稿");
    assert.equal(environment.skillCalls[0].skills[0].id, "skill-1");
    assert.equal(environment.styleSources[0], "config");
    assert.equal(environment.submissions[0].prompt, "画风:技能:当前表情草稿");
    assert.equal(environment.submissions[0].metadata.emotionPromptDraft, "当前表情草稿");
    assert.equal(environment.submissions[0].metadata.skillIds[0], "skill-1");
    assert.equal(environment.submissions[0].metadata.styleProfileJson, "style");
    assert.equal(environment.submissions[0].referenceImages.length, 2);
});

test("表情重试不读取失效的上游参考", async () => {
    const environment = retryOperationEnvironment();
    environment.nodesRef.current.push({ id: "config", type: "config", metadata: {} });
    environment.connectionsRef.current = [{ fromNodeId: "config", toNodeId: "source" }, { fromNodeId: "source", toNodeId: "target" }];
    environment.setHydration(async () => { throw new Error("上游参考已失效"); });
    await environment.retry(true);
    assert.equal(environment.submissions.length, 1, environment.errors.join(", "));
    assert.deepEqual(environment.sourceReads, ["resource:101"]);
});

test("普通图片重试仍检查上游转换节点", async () => {
    const environment = retryOperationEnvironment();
    delete environment.current().metadata.emotionEdit;
    environment.nodesRef.current.push(
        { id: "conversion", type: "media-conversion", title: "待转换", metadata: { mediaConversion: { status: "processing" } } },
        { id: "config", type: "config", metadata: { composerContent: "普通图片" } },
    );
    environment.connectionsRef.current = [
        { fromNodeId: "conversion", toNodeId: "config" }, { fromNodeId: "config", toNodeId: "source" }, { fromNodeId: "source", toNodeId: "target" },
    ];
    environment.setRealContext();
    await environment.retry();
    assert.equal(environment.submissions.length, 0);
    assert.match(environment.errors[0], /仍在处理中/);
});

test("表情重试从旧任务冻结原图裁片，即使源节点已被替换", async () => {
    const environment = retryOperationEnvironment();
    environment.nodesRef.current[0].metadata = { content: "/new-source.png", storageKey: "resource:999" };
    environment.current().metadata.emotionEdit.sourceStorageKey = "resource:101";
    await environment.retry(true);
    assert.equal(environment.submissions.length, 1);
    assert.deepEqual(environment.sourceReads, ["resource:101"]);
    assert.equal(environment.submissions[0].metadata.emotion.sourceStorageKey, "resource:101");
    assert.equal(environment.submissions[0].referenceImages.length, 2);
    assert.deepEqual(Array.from(environment.current().metadata.references), ["resource:101"]);
});

for (const change of ["references", "draft", "parameters", "task", "delete-source", "delete-target", "account"]) test(`重试原图准备期间 ${change} 变化不提交旧任务或覆盖用户输入`, async () => {
    const environment = retryOperationEnvironment();
    environment.setPreparation(() => {
        if (change === "account") return environment.switchAccount();
        if (change === "delete-source") environment.nodesRef.current = environment.nodesRef.current.filter(node => node.id !== "source");
        if (change === "delete-target") environment.nodesRef.current = environment.nodesRef.current.filter(node => node.id !== "target");
        if (["references", "draft", "parameters", "task"].includes(change)) environment.nodesRef.current = environment.nodesRef.current.map(node => node.id !== "target" ? node : { ...node, metadata: { ...node.metadata,
            ...(change === "references" ? { references: ["resource:999"] } : {}),
            ...(change === "draft" ? { composerContent: "new draft" } : {}),
            ...(change === "parameters" ? { emotionEdit: { ...node.metadata.emotionEdit, presetId: "new-preset" } } : {}),
            ...(change === "task" ? { taskId: "other-task" } : {}),
        } });
    });
    await environment.retry(true);
    assert.equal(environment.submissions.length, 0);
    if (change === "references") assert.deepEqual(environment.current().metadata.references, ["resource:999"]);
    if (change === "draft") assert.equal(environment.current().metadata.composerContent, "new draft");
    if (change === "parameters") assert.equal(environment.current().metadata.emotionEdit.presetId, "new-preset");
    if (change === "task") assert.equal(environment.current().metadata.taskId, "other-task");
});

function emotionSubmissionEnvironment() {
    const source = readFileSync(new URL("../../src/pages/canvas/use-canvas-media-tools.ts", import.meta.url), "utf8");
    const parsed = ts.createSourceFile("use-canvas-media-tools.ts", source, ts.ScriptTarget.ES2022, true);
    const hook = parsed.statements.find(statement => ts.isFunctionDeclaration(statement) && statement.name?.text === "useCanvasMediaTools");
    const declaration = hook.body.statements.find(statement => ts.isVariableStatement(statement) && statement.declarationList.declarations.some(item => item.name.getText(parsed) === "generateEmotionNode"));
    const sourceNode = { id: "source", type: "image", position: { x: 0, y: 0 }, width: 200, height: 200, metadata: { content: "/source.png", storageKey: "resource:101" } };
    const nodes = [sourceNode], nodesRef = { current: nodes }, submissions = [];
    const noop = () => {};
    const context = vm.createContext({
        AbortController, Set, Promise,
        useCallback: value => value, effectiveConfig: { model: "fixture" }, projectId: "canvas", userScopeMatches: () => true, nodesRef,
        buildGenerationConfig: () => ({ model: "fixture", quality: "high" }), emotionGenerationSize: () => "16x16", isAiConfigReady: () => true,
        resolveModelRequestConfig: () => ({ interfaceType: "openai-image" }), modelCapabilityConfigFor: () => ({ image: { references: { maskSupported: true } } }),
        resolveEmotionEditPlan: () => ({ mode: "local-composite" }), nodeReferenceImage: () => ({ id: "source", storageKey: "resource:101", dataUrl: "" }),
        nanoid: () => "target", resolveImageEditStyle: () => ({ prompt: "画风处理", metadata: {} }), normalizeEmotionPromptForProvider: value => `模型:${value}`,
        buildImageGenerationMetadata: () => ({ references: ["resource:101"], generationType: "edit" }), emotionProviderMask: () => undefined,
        NODE_STATUS_LOADING: "loading", CanvasNodeType: { Image: "image" }, message: { info: noop, error: noop, warning: noop },
        setEmotionNodeId: noop, setRunningNodeId: noop, setConnections: noop, setSelectedNodeIds: noop, setSelectedConnectionId: noop, setDialogNodeId: noop,
        setNodes: update => { const next = typeof update === "function" ? update(nodes) : update; nodes.splice(0, nodes.length, ...next); },
        startGenerationRequest: () => new AbortController(), finishGenerationRequest: noop, bindGenerationTask: noop, applyGenerationTaskResult: noop,
        runCanvasGenerationTaskToConsumer: async input => { submissions.push(input); },
    });
    vm.runInContext(ts.transpileModule(`${declaration.getText(parsed)}\nthis.generateEmotionNode = generateEmotionNode;`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const payload = { characterName: "A", presetId: "happy", intimacy: 1, arousal: 1, label: "happy", prompt: "草稿", sourceStorageKey: "resource:101", editRegion: { x: 0, y: 0, width: 16, height: 16 }, faceBox: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16, sourceDataUrl: "crop", characterDataUrl: "face", maskDataUrl: "mask" };
    return { nodes, nodesRef, submissions, sourceNode, generate: () => context.generateEmotionNode(sourceNode, payload) };
}

test("首发表情任务冻结节点初始可编辑提示词", async () => {
    const environment = emotionSubmissionEnvironment();
    await environment.generate();
    assert.equal(environment.nodes[1].metadata.prompt, "模型:画风处理");
    assert.equal(environment.nodes[1].metadata.composerContent, undefined);
    assert.equal(environment.submissions[0].metadata.emotionPromptDraft, "模型:画风处理");
    assert.equal(environment.submissions[0].metadata.emotion.sourceStorageKey, "resource:101");
    assert.deepEqual(Array.from(environment.nodes[1].metadata.references), ["resource:101"]);
});

for (const change of ["content", "storageKey", "uploading", "deleted"]) test(`原图准备后来源节点 ${change} 时不提交表情任务`, async () => {
    const environment = emotionSubmissionEnvironment();
    if (change === "deleted") environment.nodesRef.current = [];
    else environment.nodesRef.current = [{ ...environment.sourceNode, metadata: { ...environment.sourceNode.metadata, ...(change === "uploading" ? { fileUpload: "uploading" } : { [change]: change === "content" ? "/replacement.png" : "resource:999" }) } }];
    await environment.generate();
    assert.equal(environment.submissions.length, 0);
    assert.equal(environment.nodes.length, 1);
});

function emotionSourceEnvironment({ display = "old image", stored = "old image", storageKey = "resource:101" } = {}) {
    const scope = { userScope: "101", epoch: 1 };
    let currentScope = scope;
    const sourceBlob = new Blob([display], { type: "image/png" });
    const storedBlob = new Blob([stored], { type: "image/png" });
    const captured = { uploads: [], crops: [] };
    const objectUrls = new Map();
    const upload = { run: async blob => { captured.uploads.push(await blob.text()); return { id: "202", status: "ready", provider: "minio", kind: "image" }; } };
    const globals = {
        Blob, DOMException, crypto: webcrypto,
        URL: { createObjectURL: blob => { objectUrls.set("blob:frozen", blob); return "blob:frozen"; }, revokeObjectURL: () => {} },
        assertUserScope: expected => { if (expected !== currentScope) throw new Error("account switched"); },
        resourceIdFromStorageKey: key => /^resource:(\d+)$/.exec(key || "")?.[1] || "",
        ownedResourceIdFromMediaRef: (_key, url) => /^\/resources\/(\d+)\/file$/.exec(url || "")?.[1] || "",
        resourceStorageKey: id => `resource:${id}`,
        getResource: async () => ({ id: "101", status: "ready", provider: "minio", kind: "image" }),
        getImageBlob: async () => storedBlob,
        fetch: async () => ({ ok: true, blob: async () => sourceBlob }),
        uploadResourceFile: (...args) => upload.run(...args),
        buildEmotionImageArtifacts: async url => { captured.crops.push(await objectUrls.get(url).text()); return { sourceDataUrl: "crop", characterDataUrl: "face", maskDataUrl: "mask", editRegion: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16 }; },
    };
    const source = definitions("../../src/lib/canvas/canvas-generation-task-sync.ts", ["prepareEmotionGenerationSource"]);
    const context = vm.createContext(globals);
    vm.runInContext(ts.transpileModule(`${source}\nthis.prepare = typeof prepareEmotionGenerationSource === "function" ? prepareEmotionGenerationSource : undefined;`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const input = { content: "blob:display", storageKey, canvasId: "canvas", expectedScope: scope, faceBox: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16, signal: new AbortController().signal };
    return { input, context, captured, upload, switchAccount: () => { currentScope = { userScope: "other", epoch: 2 }; }, prepare: () => { assert.equal(typeof context.prepare, "function", "表情原图冻结入口尚未接入"); return context.prepare(input); } };
}

test("与永久资源字节一致的展示图片直接复用，裁片使用同一份字节", async () => {
    const environment = emotionSourceEnvironment();
    const result = await environment.prepare();
    assert.equal(result.sourceStorageKey, "resource:101");
    assert.deepEqual(environment.captured.uploads, []);
    assert.deepEqual(environment.captured.crops, ["old image"]);
});

test("展示地址直接指向本人永久原图时走鉴权读取，不重复上传", async () => {
    const environment = emotionSourceEnvironment();
    environment.input.content = "/resources/101/file";
    environment.context.fetch = async () => assert.fail("资源地址应通过本人鉴权读取");
    const result = await environment.prepare();
    assert.equal(result.sourceStorageKey, "resource:101");
    assert.deepEqual(environment.captured.crops, ["old image"]);
    assert.deepEqual(environment.captured.uploads, []);
});

test("展示图片与旧资源不同，裁片和新永久资源使用同一份新字节", async () => {
    const environment = emotionSourceEnvironment({ display: "new image", stored: "old image" });
    const result = await environment.prepare();
    assert.equal(result.sourceStorageKey, "resource:202");
    assert.deepEqual(environment.captured.uploads, ["new image"]);
    assert.deepEqual(environment.captured.crops, ["new image"]);
});

test("原图上传在途时源节点换图，裁片仍使用已上传的原字节", async () => {
    const environment = emotionSourceEnvironment({ display: "before replacement", storageKey: "image:local" });
    let entered, release;
    const started = new Promise(resolve => { entered = resolve; });
    const pending = new Promise(resolve => { release = resolve; });
    environment.upload.run = async blob => { environment.captured.uploads.push(await blob.text()); entered(); await pending; return { id: "202", status: "ready", provider: "minio", kind: "image" }; };
    const result = environment.prepare();
    await started;
    environment.input.content = "blob:replacement";
    environment.input.storageKey = "resource:999";
    release();
    assert.equal((await result).sourceStorageKey, "resource:202");
    assert.deepEqual(environment.captured.uploads, ["before replacement"]);
    assert.deepEqual(environment.captured.crops, ["before replacement"]);
});

for (const failure of ["upload", "account"]) test(`原图${failure}失败时不裁片、不提交生成`, async () => {
    const environment = emotionSourceEnvironment({ storageKey: "image:local" });
    environment.upload.run = async () => {
        if (failure === "account") { environment.switchAccount(); return { id: "202", status: "ready", provider: "minio", kind: "image" }; }
        throw new Error("upload failed");
    };
    await assert.rejects(environment.prepare());
    assert.deepEqual(environment.captured.crops, []);
});

for (const resource of [
    { id: "202", status: "pending", provider: "minio", kind: "image" },
    { id: "202", status: "ready", provider: "local", kind: "image" },
    { id: "202", status: "ready", provider: "minio", kind: "video" },
]) test(`原图资源 ${resource.status}/${resource.provider}/${resource.kind} 未确认时不裁片`, async () => {
    const environment = emotionSourceEnvironment({ storageKey: "image:local" });
    environment.upload.run = async () => resource;
    await assert.rejects(environment.prepare());
    assert.deepEqual(environment.captured.crops, []);
});

test("原图上传期间取消后不再裁片", async () => {
    const environment = emotionSourceEnvironment({ storageKey: "image:local" });
    const controller = new AbortController();
    environment.input.signal = controller.signal;
    environment.upload.run = async () => { controller.abort(); return { id: "202", status: "ready", provider: "minio", kind: "image" }; };
    await assert.rejects(environment.prepare(), error => error.name === "AbortError");
    assert.deepEqual(environment.captured.crops, []);
});

function emotionWorkspaceConfirmation(onPrepare) {
    const source = readFileSync(new URL("../../src/components/canvas/canvas-emotion-workspace.tsx", import.meta.url), "utf8");
    const parsed = ts.createSourceFile("canvas-emotion-workspace.tsx", source, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
    const component = parsed.statements.find(statement => ts.isFunctionDeclaration(statement) && statement.name?.text === "CanvasEmotionWorkspace");
    const declaration = component.body.statements.find(statement => ts.isVariableStatement(statement) && statement.declarationList.declarations.some(item => item.name.getText(parsed) === "confirmGeneration"));
    const scope = { userScope: "101", epoch: 1 }, confirmed = [], errors = [];
    let activeScope = scope;
    const node = { id: "source", metadata: { content: "blob:original", storageKey: "resource:101" } };
    const sourceRef = { current: node };
    const preparationRef = { current: null };
    const context = vm.createContext({
        AbortController, DOMException, Error,
        characters: [{ id: "character", name: "A", faceBox: { id: "face", x: 0, y: 0, width: 16, height: 16, source: "manual" } }],
        activeCharacterId: "character", imageSize: { width: 16, height: 16 }, preset: { id: "happy", intimacy: 1, arousal: 1, label: "happy" },
        node, sourceRef, dataUrl: node.metadata.content, projectId: "canvas", preparationRef,
        setStatus: () => {}, setError: value => { if (value) errors.push(value); },
        captureUserScope: () => scope, assertUserScope: expected => { if (expected !== activeScope) throw Object.assign(new Error("account switched"), { name: "UserScopeAbandonedError" }); },
        isUserScopeAbandonedError: error => error?.name === "UserScopeAbandonedError",
        prepareEmotionGenerationSource: async input => { await onPrepare?.(input); return { sourceStorageKey: "resource:101", sourceDataUrl: "crop", characterDataUrl: "face", maskDataUrl: "mask", editRegion: { x: 0, y: 0, width: 16, height: 16 }, imageWidth: 16, imageHeight: 16 }; },
        buildEmotionPrompt: () => "prompt", onConfirm: payload => confirmed.push(payload),
    });
    vm.runInContext(ts.transpileModule(`${declaration.getText(parsed)}\nthis.confirm = confirmGeneration;`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    return { node, sourceRef, context, confirmed, errors, preparationRef, switchAccount: () => { activeScope = { userScope: "202", epoch: 2 }; } };
}

test("表情面板冻结失败时显示错误且不提交生成", async () => {
    const environment = emotionWorkspaceConfirmation(() => { throw new Error("upload failed"); });
    await environment.context.confirm();
    assert.deepEqual(environment.confirmed, []);
    assert.deepEqual(environment.errors, ["upload failed"]);
});

for (const change of ["account", "unmount"]) test(`表情面板冻结期间 ${change} 后不提交生成`, async () => {
    let environment;
    environment = emotionWorkspaceConfirmation(() => { if (change === "account") environment.switchAccount(); else environment.preparationRef.current.abort(); });
    await environment.context.confirm();
    assert.deepEqual(environment.confirmed, []);
});

for (const change of ["content", "storageKey", "uploading"]) test(`裁片期间来源 ${change} 改变会取消本次面板请求`, async () => {
    let environment;
    environment = emotionWorkspaceConfirmation(input => {
        assert.equal(input.content, "blob:original");
        assert.equal(input.storageKey, "resource:101");
        environment.sourceRef.current = { ...environment.node, metadata: { ...environment.node.metadata, ...(change === "content" ? { content: "blob:replacement" } : change === "storageKey" ? { storageKey: "resource:999" } : { fileUpload: "uploading" }) } };
    });
    await environment.context.confirm();
    assert.deepEqual(environment.confirmed, []);
});
