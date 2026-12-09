import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const options = { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS };
const revisionExports = {};
const revision = readFileSync(new URL("../../src/lib/canvas/canvas-storage-revision.ts", import.meta.url), "utf8");
vm.runInContext(ts.transpileModule(revision, { compilerOptions: options }).outputText, vm.createContext({
    exports: revisionExports,
    require: () => ({ normalizeAssetCategory: value => value, sameCanvasContent: (a, b) => JSON.stringify(a) === JSON.stringify(b) }),
}));
const lifecycle = readFileSync(new URL("../../src/pages/canvas/use-canvas-project-lifecycle.ts", import.meta.url), "utf8");
const tree = ts.createSourceFile("lifecycle.ts", lifecycle, ts.ScriptTarget.ES2022, true);
let autosave, persist;
function visit(node) {
    if (ts.isCallExpression(node) && node.expression.getText(tree) === "useEffect" && node.arguments[0]?.getText(tree).includes('"editor.autosave"')) autosave = node.arguments[0].getText(tree);
    if (ts.isVariableDeclaration(node) && node.name.getText(tree) === "persistLocalEdits") persist = node.initializer.arguments[0].getText(tree);
    ts.forEachChild(node, visit);
}
visit(tree);
assert.ok(autosave, "必须执行真实的编辑器 autosave effect");
assert.ok(persist, "必须执行真实的显式保存回调");
const code = ts.transpileModule(`this.autosave = ${autosave}; this.persist = ${persist};`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;

for (const entry of ["autosave", "explicit", "reupload"]) for (const change of ["other-node", "move", "progress", "prompt", "media", "delete"]) test(`生成结果本地提交后 ${entry} 保留 ${change}`, async () => {
    const source = { id: "source", type: "image", position: { x: 0, y: 0 }, metadata: { content: "source", ...(entry === "reupload" ? { storageKey: "image:101:source" } : {}) } };
    const target = { id: "target", type: "image", position: { x: 10, y: 10 }, metadata: { taskId: "task", taskStatus: "running", status: "loading", prompt: "old", references: ["source"] } };
    const generated = { ...target, metadata: { ...target.metadata, status: "success", content: "file:601", storageKey: "resource:601", generationEffectKeys: ["attach-node:task:target:2"] } };
    const baseNodes = [source, target];
    const nodes = structuredClone(baseNodes);
    nodes[0].metadata.naturalWidth = 16;
    if (change === "move") nodes[1].position.x = 90;
    if (change === "progress") Object.assign(nodes[1].metadata, { taskStatus: "failed", status: "error", taskProgress: 100 });
    if (change === "prompt") nodes[1].metadata.prompt = "new";
    if (change === "media") Object.assign(nodes[1].metadata, { content: "file:602", storageKey: "resource:602", status: "success" });
    if (change === "delete") nodes.pop();
    const observed = { nodes: baseNodes, connections: [], chatSessions: [], activeChatId: null, canvasAppearance: { mode: "dark" }, backgroundMode: "dots", showImageInfo: false };
    const stored = { id: "canvas", nodes: [source, generated], connections: [], chatSessions: [], activeChatId: null, appearance: observed.canvasAppearance, backgroundMode: "dots", showImageInfo: false };
    const writes = [];
    const context = vm.createContext({
        flushPendingNodeWrites() {},
        projectId: "canvas", projectLoaded: true, localMode: true, editorProjectIdRef: { current: "canvas" }, historyPausedRef: { current: false },
        observedContentRef: { current: observed }, observedAtRender: observed, nodes, connections: [], chatSessions: [], activeChatId: null,
        canvasAppearance: observed.canvasAppearance, backgroundMode: "dots", showImageInfo: false,
        nodesRef: { current: nodes }, connectionsRef: { current: [] },
        useCanvasStore: { getState: () => ({ projects: [stored], openProject: () => stored }) },
        updateProject: (_id, patch) => { if (patch.nodes) writes.push(patch); }, scheduleLocalCanvasBackendSync: () => {}, traceCanvasGraph: () => {},
        CanvasNodeType: { Image: "image", Video: "video", Audio: "audio" }, AbortController, DOMException, Map,
        captureUserScope: () => ({ userScope: "101" }), assertUserScope: () => {},
        imageRecoveryControllers: { current: new Set() }, viewportRef: { current: { x: 0, y: 0, k: 1 } },
        retryPendingImageUpload: async () => ({ url: "source-new", storageKey: "resource:301" }),
        imageMetadata: image => ({ content: image.url, storageKey: image.storageKey }),
        ensureCanvasNodeAsset: async () => ({ confirmed: true, assetId: "source-asset" }),
        useAssetStore: { getState: () => ({ assets: [] }) },
        setNodes: value => { context.nodesRef.current = value; },
        flushCanvasStorePersistence: async () => {}, syncLocalCanvasProjectToBackend: async () => {},
        saveHostCanvasViewport: async () => {}, saveHostCanvasViewPreferences: async () => {},
        mergeCanvasGenerationAutosaveNodes: revisionExports.mergeCanvasGenerationAutosaveNodes,
    });
    vm.runInContext(code, context);
    if (entry === "autosave") context.autosave();
    else await context.persist({ requireRemote: entry === "reupload" });
    assert.ok(writes.length, "必须保存真实编辑");
    for (const saved of writes) {
    assert.equal(saved.nodes[0].metadata.naturalWidth, 16);
    const actual = saved.nodes.find(node => node.id === "target");
    if (change === "delete") { assert.equal(actual, undefined); continue; }
    if (change === "prompt") {
        assert.equal(actual.metadata.prompt, "new");
        assert.equal(actual.metadata.storageKey, undefined);
        continue;
    }
    if (change === "media") {
        assert.equal(actual.metadata.storageKey, "resource:602");
        assert.equal(actual.metadata.generationEffectKeys, undefined);
        continue;
    }
    assert.equal(actual.metadata.storageKey, "resource:601");
    assert.deepEqual(Array.from(actual.metadata.generationEffectKeys), ["attach-node:task:target:2"]);
    if (change === "move") assert.equal(actual.position.x, 90);
    if (change === "progress") {
        assert.equal(actual.metadata.taskStatus, "failed");
        assert.equal(actual.metadata.taskProgress, 100);
        assert.equal(actual.metadata.status, "success");
    }
    }
});
