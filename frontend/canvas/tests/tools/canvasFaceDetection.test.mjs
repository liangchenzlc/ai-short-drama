import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

function deferred() {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}

const source = readFileSync(new URL("../../src/lib/canvas/canvas-face-detection.ts", import.meta.url), "utf8").replace("import.meta.url", '"http://localhost/test"');
const detectorCode = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;
function detectorEnvironment(stage) {
    const gate = deferred(), started = deferred(), workers = [];
    const image = { closed: 0, close() { this.closed++; } };
    const response = { ok: true, blob: async () => { if (stage === "blob") { started.resolve(); return gate.promise; } return {}; } };
    class FakeWorker {
        constructor() { workers.push(this); }
        postMessage(value) {
            this.message = value;
            if (stage !== "worker") queueMicrotask(() => this.onmessage({ data: { id: value.id, faces: [{ id: "old" }], imageWidth: 16, imageHeight: 16 } }));
            else started.resolve();
        }
        terminate() {}
    }
    const exports = {};
    const context = vm.createContext({
        exports, URL, DOMException, AbortController, Map, Promise,
        __BEEFTV_HEAVY_MEDIA_ENABLED__: true, Worker: FakeWorker,
        fetch: async () => { if (stage === "fetch") { started.resolve(); return gate.promise; } return response; },
        createImageBitmap: async () => { if (stage === "bitmap") { started.resolve(); return gate.promise; } return image; },
    });
    vm.runInContext(detectorCode, context);
    return { detect: exports.detectCanvasFaces, gate, started, response, image, workers };
}

for (const stage of ["fetch", "blob", "bitmap", "worker"]) test(`人脸识别在 ${stage} 期间取消后不交付旧结果`, async () => {
    const env = detectorEnvironment(stage);
    const controller = new AbortController();
    const result = env.detect("image", controller.signal);
    await env.started.promise;
    controller.abort();
    if (stage === "fetch") env.gate.resolve(env.response);
    if (stage === "blob") env.gate.resolve({});
    if (stage === "bitmap") env.gate.resolve(env.image);
    await assert.rejects(result, error => error.name === "AbortError");
    if (stage === "bitmap") assert.equal(env.image.closed, 1, "取消后释放已解码 bitmap");
    if (stage !== "worker") assert.equal(env.workers.length, 0, "取消后不再启动识别 worker");
    else {
        const worker = env.workers[0];
        worker.onmessage({ data: { id: worker.message.id, faces: [{ id: "old" }], imageWidth: 16, imageHeight: 16 } });
    }
});

const workspaceSource = readFileSync(new URL("../../src/components/canvas/canvas-emotion-workspace.tsx", import.meta.url), "utf8");
const workspaceTree = ts.createSourceFile("workspace.tsx", workspaceSource, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
let effect;
function visit(node) {
    if (ts.isCallExpression(node) && node.expression.getText(workspaceTree) === "useEffect" && node.arguments[0]?.getText(workspaceTree).includes("detectCanvasFaces")) effect = node.arguments[0].getText(workspaceTree);
    ts.forEachChild(node, visit);
}
visit(workspaceTree);
assert.ok(effect, "必须执行真实 workspace 人脸检测 effect");
const workspaceCode = ts.transpileModule(`this.effect = ${effect};`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;

for (const outcome of ["result", "error"]) test(`切换图片后人脸识别迟到的 ${outcome} 不修改工作区`, async () => {
    const pending = deferred(), writes = [];
    const context = vm.createContext({
        AbortController, DOMException, dataUrl: "old-image", preparationRef: { current: null }, neutralEmotionPreset: {},
        detectCanvasFaces: () => pending.promise,
        setStatus: value => writes.push(["status", value]), setError: value => writes.push(["error", value]),
        setFaces: value => writes.push(["faces", value]), setCharacters: () => {}, setActiveCharacterId: () => {},
        setPreset: () => {}, setImageSize: value => writes.push(["imageSize", value]),
    });
    vm.runInContext(workspaceCode, context);
    const cleanup = context.effect();
    writes.length = 0;
    if (outcome === "result") pending.resolve({ imageWidth: 16, imageHeight: 16, faces: [{ id: "old" }] });
    else pending.reject(new Error("old detector error"));
    cleanup();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(writes, []);
});
