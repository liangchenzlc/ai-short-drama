import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const options = { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS };
const revisionExports = {};
const revision = readFileSync(new URL("../../src/lib/canvas/canvas-storage-revision.ts", import.meta.url), "utf8");
vm.runInContext(ts.transpileModule(revision, { compilerOptions: options }).outputText, vm.createContext({ exports: revisionExports, require: () => ({ normalizeAssetCategory: value => value, sameCanvasContent: (a, b) => JSON.stringify(a) === JSON.stringify(b) }) }));
const source = readFileSync(new URL("../../src/services/canvas-generation-consumer.ts", import.meta.url), "utf8");
const tree = ts.createSourceFile("consumer.ts", source, ts.ScriptTarget.ESNext, true);
const names = new Set(["generationProjectDelta", "rebaseCommittedCanvasGenerationOntoLiveProject", "persistCanvasGenerationEffect"]);
const definitions = tree.statements.filter(statement => ts.isFunctionDeclaration(statement) && names.has(statement.name?.text)).map(statement => statement.getText(tree)).join("\n");

for (const change of ["删除", "修改提示词", "替换资源"]) test(`本地提交后${change}且远端断网，重开仍保留用户操作`, async () => {
    const node = { id: "n", type: "image", metadata: { taskId: "t", status: "loading", prompt: "原提示" } };
    const generated = { ...node, metadata: { ...node.metadata, status: "success", content: "file:601", storageKey: "resource:601", generationEffectKeys: ["effect"] } };
    const base = { id: "p", revision: "1", nodes: [node], connections: [], chatSessions: [], activeChatId: null };
    const document = { state: { projects: [base] }, version: 0, storageRevision: 1, tombstones: { projects: {}, nodes: {}, connections: {}, sessions: {}, messages: {} } };
    let stored = JSON.stringify(document), state = { projects: [base] }, live = structuredClone(base), queued, writes = 0, remote, offline = true;
    const write = async (_name, value) => {
        stored = value;
        if (++writes !== 1) return;
        if (change === "删除") live.nodes = [];
        if (change === "修改提示词") live.nodes[0].metadata.prompt = "新提示";
        if (change === "替换资源") Object.assign(live.nodes[0].metadata, { status: "success", content: "file:602", storageKey: "resource:602" });
    };
    const storage = { getItem: async () => stored, setItem: write };
    const repository = { syncLocalCanvasProjectToBackend: async () => { if (offline) throw new Error("network-offline"); remote = structuredClone(state.projects[0]); } };
    const context = vm.createContext({
        exports: {}, console, AbortController, Date,
        require: path => { if (path === "@/services/local-workspace-repository") return repository; throw new Error(`unexpected import ${path}`); },
        throwIfAborted: () => {}, captureUserScope: () => ({ userScope: "s" }), assertUserScope: () => {}, getActiveUserScope: () => "s", canvasStoreStorageRevision: () => 1,
        useCanvasStore: { getState: () => state, setState: update => { state = { ...state, ...(typeof update === "function" ? update(state) : update) }; if (!context.suppressed) queued = structuredClone(state); } },
        generationEffectApplied: (metadata, key) => Boolean(metadata.generationEffectKeys?.includes(key)),
        registerCanvasGenerationPersistenceAttempt: () => () => {}, withCanvasStorePersistenceLock: (_scope, operation) => operation(),
        localForageStorageForScope: () => storage,
        commitPendingCanvasStorePersistenceLocked: async () => {
            if (!queued) return null;
            const durable = revisionExports.parseCanvasStorageDocument(stored);
            const next = revisionExports.rebaseCanvasProjects({ document: durable, baseProjects: durable.state.projects, localProjects: queued.projects, baseRevision: durable.storageRevision }).document;
            queued = undefined;
            await storage.setItem("canvas", revisionExports.serializeCanvasStorageDocument(next));
            return next;
        },
        parseCanvasStorageDocument: revisionExports.parseCanvasStorageDocument,
        serializeCanvasStorageDocument: revisionExports.serializeCanvasStorageDocument,
        rebaseCanvasProjects: revisionExports.rebaseCanvasProjects,
        recordCanvasStorageDocument: () => {}, rebasePendingCanvasStorePersistenceAfterGenerationCommitLocked: () => {}, pendingCanvasStorePersistence: () => queued,
        canvasGenerationLiveAdapters: new Map([["s\0p", { read: () => live }]]), canvasGenerationLiveAdapterKey: (scope, id) => `${scope}\0${id}`, canvasGenerationNodeChanged: revisionExports.canvasGenerationNodeChanged,
        CANVAS_STORE_KEY: "canvas", suppressed: false,
        withCanvasStorePersistenceSuppressed: operation => { context.suppressed = true; try { return operation(); } finally { context.suppressed = false; } },
    });
    vm.runInContext(ts.transpileModule(definitions, { compilerOptions: options }).outputText, context);
    await assert.rejects(context.exports.persistCanvasGenerationEffect({ projectId: "p", effectKey: "effect", previousNodes: [node], nodes: [generated] }), /network-offline/);
    const reopened = revisionExports.parseCanvasStorageDocument(stored).state.projects[0];
    const matches = project => {
        const current = project.nodes.find(item => item.id === "n");
        if (change === "删除") return current === undefined;
        if (current?.metadata.generationEffectKeys?.includes("effect")) return false;
        return change === "修改提示词" ? current?.metadata.prompt === "新提示" && !current.metadata.storageKey : current?.metadata.storageKey === "resource:602";
    };
    assert.equal(matches(live), true);
    assert.equal(matches(state.projects[0]), true);
    assert.equal(matches(reopened), true, "重读 IndexedDB 不得恢复旧生成结果");
    offline = false;
    await repository.syncLocalCanvasProjectToBackend();
    assert.equal(matches(remote), true);
});
