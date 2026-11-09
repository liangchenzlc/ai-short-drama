import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const root = fileURLToPath(new URL("../..", import.meta.url));
const stubs = {
    "@/lib/generation-error": "export const generationErrorMessage = value => value;",
    "@/services/api/request": "export const http = {}; export const apiBaseURL = ''; export class ApiError extends Error {}",
    "@/lib/localforage-storage": "export const localForageStorageForScope = () => ({});",
    "@/services/host-generation-admission": "export const createCanvasTaskAdmission = () => ({});",
    "@/services/canvas-generation-consumer": "export const persistCanvasGenerationSource = () => {};",
    "@/services/api/task-text-stream": "export const consumeTaskTextStream = () => {}; export const createTaskTextStreamParser = () => ({});",
    "@/services/diagnostics/client-diagnostics": "export const recordDiagnosticEvent = () => {};",
};
const bundled = await build({
    stdin: { contents: 'export { createGenerationTaskSubscriptionService } from "./src/services/api/task-center.ts"; export { setActiveUserScope } from "./src/lib/user-scope.ts";', resolveDir: root },
    tsconfig: `${root}/tsconfig.json`, bundle: true, write: false, format: "esm", platform: "node", target: "node22",
    plugins: [{ name: "subscription-boundaries", setup(builder) {
        builder.onResolve({ filter: /^@\// }, args => args.path in stubs ? { path: args.path, namespace: "controlled" } : undefined);
        builder.onLoad({ filter: /.*/, namespace: "controlled" }, args => ({ contents: stubs[args.path], loader: "js" }));
    } }],
});
const { createGenerationTaskSubscriptionService, setActiveUserScope } = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`);
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const task = { id: "task", status: "succeeded", type: "canvas_image" };

test("两个订阅共享一次观察，连续两次断网后仍会恢复", { timeout: 9000 }, async () => {
    setActiveUserScope("account-a");
    let attempts = 0;
    const seen = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => { attempts++; if (attempts < 3) throw new Error("offline"); return task; },
        waitTask: async () => assert.fail("终态无需再次等待"),
        notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => seen.push(["a", value.id]));
    const stopB = service.subscribe(["task"], value => seen.push(["b", value.id]));
    try {
        await pause(4800);
        assert.equal(attempts, 3);
        assert.deepEqual(seen, [["a", "task"], ["b", "task"]]);
    } finally { stopA(); stopB(); }
});

test("最后一个订阅取消时中止在途查询，不发布迟到结果", async () => {
    setActiveUserScope("account-a");
    let signal;
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const seen = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async (_id, options) => { signal = options?.signal; return pending; },
        waitTask: async () => task, notifyTaskChanged: () => {},
    });
    const stop = service.subscribe(["task"], value => seen.push(value));
    await pause(0);
    stop();
    release(task);
    await pause(0);
    assert.equal(signal?.aborted, true);
    assert.deepEqual(seen, []);
});

test("账号切换中止旧观察，新账号重新查询原任务", async () => {
    setActiveUserScope("account-a");
    const signals = [];
    const seen = [];
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const service = createGenerationTaskSubscriptionService({
        queryTask: async (_id, options) => { signals.push(options?.signal); return signals.length === 1 ? pending : task; },
        waitTask: async () => task, notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => seen.push(["a", value.id]));
    await pause(0);
    setActiveUserScope("account-b");
    const stopB = service.subscribe(["task"], value => seen.push(["b", value.id]));
    release(task);
    await pause(20);
    try {
        assert.equal(signals[0]?.aborted, true);
        assert.equal(signals.length, 2);
        assert.deepEqual(seen, [["b", "task"]]);
    } finally { stopA(); stopB(); }
});

test("等待函数发布失败终态后抛错，不把终态当断网重试", { timeout: 5000 }, async () => {
    setActiveUserScope("account-a");
    let attempts = 0;
    const seen = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => { attempts++; return { ...task, status: "running" }; },
        waitTask: async (_id, options) => { options.onTaskUpdate({ ...task, status: "failed" }); throw new Error("任务失败"); },
        notifyTaskChanged: () => {},
    });
    const stop = service.subscribe(["task"], value => seen.push(value.status));
    try {
        await pause(2300);
        assert.equal(attempts, 1);
        assert.deepEqual(seen, ["running", "failed"]);
    } finally { stop(); }
});

test("取消订阅后在途等待不能广播迟到终态", async () => {
    setActiveUserScope("account-a");
    let options;
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const seen = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => ({ ...task, status: "running" }),
        waitTask: async (_id, value) => { options = value; return pending; }, notifyTaskChanged: () => {},
    });
    const stop = service.subscribe(["task"], value => seen.push(value.status));
    await pause(0);
    stop();
    options.onTaskUpdate(task);
    release(task);
    await pause(0);
    assert.equal(options.signal.aborted, true);
    assert.deepEqual(seen, ["running"]);
});

test("失败观察全部退出后，重新订阅读取原任务最新恢复状态", async () => {
    setActiveUserScope("account-a");
    let status = "failed";
    let attempts = 0;
    const seen = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => { attempts++; return { ...task, status }; },
        waitTask: async () => assert.fail("终态无需等待"), notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => seen.push(value.status));
    await pause(0);
    stopA();
    status = "succeeded";
    const stopB = service.subscribe(["task"], value => seen.push(value.status));
    await pause(0);
    stopB();
    assert.equal(attempts, 2);
    assert.deepEqual(seen, ["failed", "succeeded"]);
});

test("旧失败订阅仍在时，新订阅先读取原任务最新终态", async () => {
    setActiveUserScope("account-a");
    let status = "failed";
    let queries = 0;
    const seenA = [], seenB = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => { queries++; return { ...task, status }; },
        waitTask: async () => assert.fail("终态无需等待"), notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => seenA.push(value.status));
    let stopB;
    try {
        await pause(0);
        assert.deepEqual(seenA, ["failed"]);
        status = "succeeded";
        stopB = service.subscribe(["task"], value => seenB.push(value.status));
        assert.deepEqual(seenB, [], "新订阅不能先收到已过时的失败状态");
        await pause(0);
        assert.equal(queries, 2);
        assert.deepEqual(seenA, ["failed", "succeeded"]);
        assert.deepEqual(seenB, ["succeeded"]);
    } finally { stopA(); stopB?.(); }
});

test("终态刷新在途时多个新订阅共享一次查询", async () => {
    setActiveUserScope("account-a");
    let queries = 0;
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const seenA = [], seenB = [], seenC = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => { queries++; return queries === 1 ? { ...task, status: "failed" } : pending; },
        waitTask: async () => assert.fail("终态无需等待"), notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => seenA.push(value.status));
    let stopB, stopC;
    try {
        await pause(0);
        stopB = service.subscribe(["task"], value => seenB.push(value.status));
        stopC = service.subscribe(["task"], value => seenC.push(value.status));
        await pause(0);
        assert.equal(queries, 2, "同时加入的新订阅应合并为一次刷新");
        assert.deepEqual(seenB, []);
        assert.deepEqual(seenC, []);
        release({ ...task, status: "succeeded" });
        await pause(0);
        assert.deepEqual(seenA, ["failed", "succeeded"]);
        assert.deepEqual(seenB, ["succeeded"]);
        assert.deepEqual(seenC, ["succeeded"]);
    } finally { release(task); stopA(); stopB?.(); stopC?.(); }
});

test("终态广播收尾时加入的订阅等待一次新查询，不收到旧广播", async () => {
    setActiveUserScope("account-a");
    let queries = 0;
    let stopB, stopC;
    const seenA = [], seenB = [], seenC = [];
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => ({ ...task, status: ++queries === 1 ? "failed" : "succeeded" }),
        waitTask: async () => assert.fail("终态无需等待"), notifyTaskChanged: () => {},
    });
    const stopA = service.subscribe(["task"], value => {
        seenA.push(value.status);
        if (value.status === "failed") {
            stopB = service.subscribe(["task"], next => seenB.push(next.status));
            stopC = service.subscribe(["task"], next => seenC.push(next.status));
        }
    });
    try {
        await pause(0);
        await pause(0);
        assert.equal(queries, 2, "原观察收尾后应启动且仅启动一次刷新");
        assert.deepEqual(seenA, ["failed", "succeeded"]);
        assert.deepEqual(seenB, ["succeeded"]);
        assert.deepEqual(seenC, ["succeeded"]);
    } finally { stopA(); stopB?.(); stopC?.(); }
});

for (const action of ["切换账号", "最后退订"]) test(`订阅回调内${action}后不向全局广播旧任务`, async () => {
    setActiveUserScope("account-a");
    const previousWindow = globalThis.window;
    const previousCustomEvent = globalThis.CustomEvent;
    const broadcasts = [], seen = [];
    globalThis.window = { dispatchEvent: event => broadcasts.push(event) };
    globalThis.CustomEvent = class { constructor(type, options) { this.type = type; this.detail = options.detail; } };
    let stop;
    const service = createGenerationTaskSubscriptionService({
        queryTask: async () => ({ ...task, status: "failed" }),
        waitTask: async () => assert.fail("终态无需等待"),
    });
    try {
        stop = service.subscribe(["task"], value => {
            seen.push(value.status);
            if (action === "切换账号") setActiveUserScope("account-b");
            else stop();
        });
        await pause(0);
        assert.deepEqual(seen, ["failed"]);
        assert.deepEqual(broadcasts, [], "回调期间观察失效后不能广播给新账号或已退订页面");
    } finally {
        stop?.();
        if (previousWindow === undefined) delete globalThis.window; else globalThis.window = previousWindow;
        if (previousCustomEvent === undefined) delete globalThis.CustomEvent; else globalThis.CustomEvent = previousCustomEvent;
    }
});
