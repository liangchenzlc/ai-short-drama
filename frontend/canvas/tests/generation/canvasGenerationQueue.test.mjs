import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../../src/stores/canvas/use-canvas-store.ts", import.meta.url), "utf8");
const parsed = ts.createSourceFile("store.ts", source, ts.ScriptTarget.ESNext, true);
const names = new Set(["rebasePendingCanvasStorePersistenceAfterGenerationCommitLocked", "hasUnconfirmedGenerationKey", "samePersistenceValue", "rollbackGenerationValue", "pendingGenerationAttempt", "rollbackGenerationConnections", "ordinaryCanvasProjectSnapshot", "hasGenerationEffectKeys", "sameGenerationEffectKeys", "ordinaryCanvasPersistenceState"]);
const definitions = parsed.statements.filter(statement => ts.isFunctionDeclaration(statement) && statement.name && names.has(statement.name.text)).map(statement => statement.getText(parsed).replace(/^export /, "")).join("\n");
const revision = readFileSync(new URL("../../src/lib/canvas/canvas-storage-revision.ts", import.meta.url), "utf8");
const revisionExports = {};
const revisionContext = vm.createContext({ exports: revisionExports, require: name => name === "@/lib/asset-category" ? { normalizeAssetCategory: value => value } : { sameCanvasContent: (a, b) => JSON.stringify(a) === JSON.stringify(b) }, console });
vm.runInContext(ts.transpileModule(revision, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText, revisionContext);

function runQueue(change, changeResult = () => {}) {
    const queue = new Map(), memory = new Map(), attempts = new Map();
    const context = vm.createContext({ queuedCanvasPersists: queue, canvasMemoryStates: memory, pendingCanvasGenerationAttempts: attempts, canvasDocumentBase: () => undefined, rebaseCanvasProjects: revisionExports.rebaseCanvasProjects, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged, sameCanvasGenerationResult: revisionExports.sameCanvasGenerationResult, console });
    vm.runInContext(ts.transpileModule(definitions, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const key = "attach-node:t:n:2";
    const node = { id: "n", type: "image", title: "原题", position: { x: 0, y: 0 }, metadata: { taskId: "t", taskStatus: "running", status: "loading", prompt: "原提示" } };
    const project = { id: "p", revision: "1", nodes: [node], connections: [], chatSessions: [], activeChatId: null };
    const completedNode = { ...node, metadata: { ...node.metadata, status: "success", content: "file:601", storageKey: "resource:601", generationEffectKeys: [key] } };
    const completed = { ...project, nodes: [completedNode] };
    changeResult(completedNode);
    const live = change(structuredClone(project));
    const committed = { state: { projects: [completed] }, storageRevision: 2, version: 0, tombstones: { projects: {}, nodes: {}, connections: {}, sessions: {}, messages: {} } };
    queue.set("s", { baseProjects: [project], baseRevision: 1, state: { projects: [live] }, token: 1 });
    memory.set("s", { projects: [live] });
    attempts.set("s\0p", new Map([[key, { previousNodes: [node], nodes: [completedNode] }]]));
    context.rebasePendingCanvasStorePersistenceAfterGenerationCommitLocked("s", committed);
    const pending = queue.get("s");
    const result = revisionExports.rebaseCanvasProjects({ document: committed, baseProjects: pending.baseProjects, localProjects: pending.state.projects, baseRevision: pending.baseRevision });
    return JSON.parse(JSON.stringify(result.document.state.projects[0]));
}

test("待保存的旧生成状态不能覆盖已确认的成品", () => {
    const node = runQueue(project => project).nodes[0];
    assert.equal(node.metadata.storageKey, "resource:601");
    assert.equal(node.metadata.status, "success");
    assert.deepEqual(node.metadata.generationEffectKeys, ["attach-node:t:n:2"]);
});

test("合成提交期间的拖动和无关字段修改与成品同时保留", () => {
    const node = runQueue(project => { project.nodes[0].position.x = 123; project.nodes[0].title = "新标题"; return project; }).nodes[0];
    assert.equal(node.position.x, 123);
    assert.equal(node.title, "新标题");
    assert.equal(node.metadata.storageKey, "resource:601");
});

test("合成提交期间删除节点不会复活", () => {
    assert.equal(runQueue(project => { project.nodes = []; return project; }).nodes.length, 0);
});

test("合成提交期间替换媒体保留用户作品，不把它标为合成成品", () => {
    const node = runQueue(project => { Object.assign(project.nodes[0].metadata, { status: "success", content: "file:602", storageKey: "resource:602" }); return project; }).nodes[0];
    assert.equal(node.metadata.storageKey, "resource:602");
    assert.equal(node.metadata.content, "file:602");
    assert.equal(node.metadata.generationEffectKeys?.includes("attach-node:t:n:2") || false, false);
});

test("双方修改同一标题时保留用户的最新修改", () => {
    const node = runQueue(project => { project.nodes[0].title = "用户标题"; return project; }, completed => { completed.title = "生成标题"; }).nodes[0];
    assert.equal(node.title, "用户标题");
    assert.equal(node.metadata.storageKey, "resource:601");
});

test("提交期间修改生成输入不确认旧输入的成品", () => {
    const node = runQueue(project => { project.nodes[0].metadata.prompt = "新提示"; return project; }).nodes[0];
    assert.equal(node.metadata.prompt, "新提示");
    assert.equal(node.metadata.storageKey, undefined);
    assert.equal(node.metadata.generationEffectKeys?.includes("attach-node:t:n:2") || false, false);
});

test("迟到的任务失败状态保留已交付成品", () => {
    const node = runQueue(project => { Object.assign(project.nodes[0].metadata, { taskStatus: "failed", status: "error" }); return project; }).nodes[0];
    assert.equal(node.metadata.taskStatus, "failed");
    assert.equal(node.metadata.status, "success");
    assert.equal(node.metadata.storageKey, "resource:601");
});

for (const change of ["替换资源", "替换资源且残留旧标记", "修改提示词", "改绑任务"]) test(`普通保存不能把旧 effect 标记补给${change}后的节点`, () => {
    const queue = new Map(), memory = new Map(), attempts = new Map();
    const context = vm.createContext({ queuedCanvasPersists: queue, canvasMemoryStates: memory, pendingCanvasGenerationAttempts: attempts, canvasDocumentBase: () => undefined, rebaseCanvasProjects: revisionExports.rebaseCanvasProjects, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged, sameCanvasGenerationResult: revisionExports.sameCanvasGenerationResult, console });
    vm.runInContext(ts.transpileModule(definitions, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const key = "attach-node:t:n:2";
    const durable = { id: "n", type: "image", metadata: { taskId: "t", prompt: "原提示", status: "success", content: "file:601", storageKey: "resource:601", assetId: "generated", generationEffectKeys: [key] } };
    const local = { id: "n", type: "image", metadata: { taskId: "t", prompt: "原提示", status: "loading" } };
    if (change.startsWith("替换资源")) Object.assign(local.metadata, { status: "success", content: "file:602", storageKey: "resource:602", assetId: "manual", ...(change.endsWith("残留旧标记") ? { generationEffectKeys: [key] } : {}) });
    if (change === "修改提示词") local.metadata.prompt = "新提示";
    if (change === "改绑任务") local.metadata.taskId = "other";
    const project = node => ({ id: "p", nodes: [node], connections: [], chatSessions: [], activeChatId: null });
    const projected = context.ordinaryCanvasPersistenceState("s", { projects: [project(local)] }, [project(durable)]);
    const node = projected.projects[0].nodes[0];
    assert.equal(node.metadata.generationEffectKeys?.includes(key) || false, false);
    if (change.startsWith("替换资源")) assert.equal(node.metadata.storageKey, "resource:602");
    if (change === "修改提示词") assert.equal(node.metadata.prompt, "新提示");
    if (change === "改绑任务") assert.equal(node.metadata.taskId, "other");
});

for (const type of ["config", "text"]) for (const edited of [false, true]) test(`普通保存保留${type}节点${edited ? "编辑后" : "未变化时"}的已确认 effect`, () => {
    const context = vm.createContext({ queuedCanvasPersists: new Map(), canvasMemoryStates: new Map(), pendingCanvasGenerationAttempts: new Map(), canvasDocumentBase: () => undefined, rebaseCanvasProjects: revisionExports.rebaseCanvasProjects, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged, sameCanvasGenerationResult: revisionExports.sameCanvasGenerationResult, console });
    vm.runInContext(ts.transpileModule(definitions, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const key = "agent-continuation:t:n";
    const node = { id: "n", type, title: "旧标题", metadata: { agentGenerationContinuation: { taskId: "t", status: "completed" }, generationEffectKeys: [key] } };
    const local = structuredClone(node);
    if (edited) local.title = "新标题";
    const project = value => ({ id: "p", nodes: [value], connections: [], chatSessions: [], activeChatId: null });
    const projected = context.ordinaryCanvasPersistenceState("s", { projects: [project(local)] }, [project(node)]).projects[0].nodes[0];
    assert.deepEqual(Array.from(projected.metadata.generationEffectKeys || []), [key]);
    assert.equal(projected.title, edited ? "新标题" : "旧标题");
    assert.equal(projected.metadata.agentGenerationContinuation.status, "completed");
});

test("替换媒体只移除对应旧媒体 effect，不删除同节点的助手 effect", () => {
    const context = vm.createContext({ queuedCanvasPersists: new Map(), canvasMemoryStates: new Map(), pendingCanvasGenerationAttempts: new Map(), canvasDocumentBase: () => undefined, rebaseCanvasProjects: revisionExports.rebaseCanvasProjects, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged, sameCanvasGenerationResult: revisionExports.sameCanvasGenerationResult, console });
    vm.runInContext(ts.transpileModule(definitions, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const mediaKey = "attach-node:t:n:2", agentKey = "agent-continuation:t:n";
    const durable = { id: "n", type: "image", metadata: { taskId: "t", content: "file:601", storageKey: "resource:601", generationEffectKeys: [mediaKey, agentKey] } };
    const local = { ...durable, metadata: { ...durable.metadata, content: "file:602", storageKey: "resource:602" } };
    const project = value => ({ id: "p", nodes: [value], connections: [], chatSessions: [], activeChatId: null });
    const projected = context.ordinaryCanvasPersistenceState("s", { projects: [project(local)] }, [project(durable)]).projects[0].nodes[0];
    assert.deepEqual(Array.from(projected.metadata.generationEffectKeys || []), [agentKey]);
    assert.equal(projected.metadata.storageKey, "resource:602");
});

for (const change of ["修改提示词", "替换资源", "改绑任务", "删除节点"]) test(`专用保存后的 live 合并保留${change}且不确认旧成品`, () => {
    const consumer = readFileSync(new URL("../../src/services/canvas-generation-consumer.ts", import.meta.url), "utf8");
    const tree = ts.createSourceFile("consumer.ts", consumer, ts.ScriptTarget.ESNext, true);
    const names = ["canvasGenerationLiveAdapterKey", "rebaseCommittedCanvasGenerationOntoLiveProject"];
    const source = tree.statements.filter(statement => ts.isFunctionDeclaration(statement) && names.includes(statement.name?.text)).map(statement => statement.getText(tree)).join("\n");
    const key = "attach-node:t:n:2";
    const original = { id: "n", metadata: { taskId: "t", status: "loading", prompt: "原提示" } };
    const result = { id: "n", metadata: { taskId: "t", status: "success", prompt: "原提示", content: "file:601", storageKey: "resource:601", assetId: "generated", generationEffectKeys: [key] } };
    const base = { id: "p", revision: "1", nodes: [original], connections: [], chatSessions: [], activeChatId: null };
    const committed = { state: { projects: [{ ...base, nodes: [result] }] }, storageRevision: 2, version: 0, tombstones: { projects: {}, nodes: {}, connections: {}, sessions: {}, messages: {} } };
    const live = structuredClone(base);
    if (change === "修改提示词") live.nodes[0].metadata.prompt = "新提示";
    if (change === "替换资源") Object.assign(live.nodes[0].metadata, { status: "success", content: "file:602", storageKey: "resource:602", assetId: "manual" });
    if (change === "改绑任务") live.nodes[0].metadata.taskId = "other";
    if (change === "删除节点") live.nodes = [];
    const adapters = new Map([["s\0p", { read: () => live }]]);
    const context = vm.createContext({ canvasGenerationLiveAdapters: adapters, getActiveUserScope: () => "s", useCanvasStore: { getState: () => ({ projects: [base] }) }, rebaseCanvasProjects: revisionExports.rebaseCanvasProjects, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged });
    vm.runInContext(ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText, context);
    const actual = context.rebaseCommittedCanvasGenerationOntoLiveProject("s", "p", committed, base, 1);
    if (change === "删除节点") assert.equal(actual.nodes.length, 0);
    else {
        const node = actual.nodes[0];
        assert.equal(node.metadata.generationEffectKeys?.includes(key) || false, false);
        if (change === "修改提示词") assert.equal(node.metadata.prompt, "新提示");
        if (change === "替换资源") assert.equal(node.metadata.storageKey, "resource:602");
        if (change === "改绑任务") assert.equal(node.metadata.taskId, "other");
    }
});

test("服务器确认旧表情后不能把成品叠加到更新过的提示词", () => {
    const source = readFileSync(new URL("../../src/lib/canvas/canvas-document-rebase.ts", import.meta.url), "utf8");
    const exports = {};
    const context = vm.createContext({ exports, require: () => ({ canonicalizeCanvasMedia: value => value }) });
    vm.runInContext(ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText, context);
    const result = { id: "n", metadata: { taskId: "t", status: "success", prompt: "原提示", content: "file:601", storageKey: "resource:601", generationEffectKeys: ["attach-node:t:n:2"], emotionEdit: { sourceNodeId: "source" } } };
    const local = { id: "n", metadata: { taskId: "t", status: "loading", prompt: "新提示", composerContent: "新提示", emotionEdit: { sourceNodeId: "source" } } };
    const project = node => ({ id: "p", nodes: [node], connections: [], chatSessions: [] });
    const settled = exports.settleInFlightGenerationOverlay({ base: project(result), local: project(local), remote: project(result) });
    assert.equal(settled.nodes[0].metadata.prompt, "新提示");
    assert.equal(settled.nodes[0].metadata.storageKey, undefined);
    assert.equal(settled.nodes[0].metadata.generationEffectKeys, undefined);
});

test("表情输入未变时迟到失败仍保留已交付成品", () => {
    const source = readFileSync(new URL("../../src/lib/canvas/canvas-document-rebase.ts", import.meta.url), "utf8");
    const exports = {};
    const context = vm.createContext({ exports, require: () => ({ canonicalizeCanvasMedia: value => value }) });
    vm.runInContext(ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText, context);
    const result = { id: "n", metadata: { taskId: "t", taskStatus: "failed", status: "success", prompt: "原提示", content: "file:601", storageKey: "resource:601", generationEffectKeys: ["attach-node:t:n:2"], emotionEdit: { sourceNodeId: "source" } } };
    const local = { id: "n", metadata: { taskId: "t", taskStatus: "failed", status: "error", prompt: "原提示", emotionEdit: { sourceNodeId: "source" } } };
    const project = node => ({ id: "p", nodes: [node], connections: [], chatSessions: [] });
    const settled = exports.settleInFlightGenerationOverlay({ base: project(result), local: project(local), remote: project(result) });
    assert.equal(settled.nodes[0].metadata.storageKey, "resource:601");
    assert.equal(settled.nodes[0].metadata.status, "success");
    assert.equal(settled.nodes[0].metadata.taskStatus, "failed");
});
