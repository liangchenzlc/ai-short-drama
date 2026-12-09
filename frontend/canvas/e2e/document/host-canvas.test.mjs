import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";
import { chromium } from "playwright";
import { createServer } from "vite";

const testCacheDir = resolve(".runtime/vite-e2e-host-canvas");

function emotionTaskInput(nodes) {
    const metadata = nodes.find(node => node.id === "pending").metadata;
    return JSON.stringify({ mode: "image", prompt: metadata.prompt, metadata: { nodeId: "pending", sourceNodeId: "source", edit: "emotion", emotionEditMode: "local-composite", emotion: metadata.emotionEdit, emotionPromptDraft: metadata.composerContent ?? metadata.prompt } });
}

test("同槽表情恢复同步期间编辑提示词，不覆盖新输入", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const downloads = [];
        page.on("download", value => downloads.push(value));
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAGklEQVR4nGPoWHXmPyWYYdSAUQNGDRguBgAAg4/9H3pBC7cAAAAASUVORK5CYII=", "base64");
        const file = id => `/api/v1/canvas-runtime/resources/${id}/file`;
        const effect = "attach-node:871:pending:2";
        const nodes = [
            { id: "source", type: "image", title: "原图", position: { x: 100, y: 260 }, width: 180, height: 180, metadata: { status: "success", content: file(501), storageKey: "resource:501" } },
            { id: "pending", type: "image", title: "表情", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "success", taskId: "871", taskStatus: "running", prompt: "原提示", composerContent: "原提示", content: file(601), storageKey: "resource:601", assetId: "derived", generationEffectKeys: [effect], references: ["resource:501"], emotionEdit: { sourceNodeId: "source", sourceStorageKey: "resource:501", faceBox: { x: 0, y: 0, width: 16, height: 16 }, editRegion: { x: 0, y: 0, width: 16, height: 16 } } } },
        ];
        let releaseTask, releaseCommit, commitStarted;
        let held = false;
        const taskGate = new Promise(resolve => { releaseTask = resolve; });
        const commitGate = new Promise(resolve => { releaseCommit = resolve; });
        const commitReceived = new Promise(resolve => { commitStarted = resolve; });
        const api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            const request = route.request();
            if (path.endsWith("/commits") && !held) { held = true; commitStarted(); await commitGate; return false; }
            if (path === "/canvas-runtime/tasks/871") {
                await taskGate;
                await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status: "running", prompt: "原提示", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, clientContext: { nodeId: "pending", sourceNodeId: "source" }, inputJson: emotionTaskInput(nodes), outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "provider-asset" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:502", dataUrl: file(502), mimeType: "image/png" }] }) } });
            } else if (/^\/canvas-runtime\/resources\/(501|601)\/file$/.test(path)) await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
            else return false;
            return true;
        } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.locator('[data-node-id="pending"]').click({ timeout: 60000 });
        const editor = page.getByRole("textbox", { name: "图片提示词" });
        await page.evaluate(async () => {
            const { useCanvasStore } = await import("/canvas-app/src/stores/canvas/use-canvas-store.ts");
            const project = useCanvasStore.getState().projects.find(item => item.id === "parity-canvas");
            useCanvasStore.getState().updateProject(project.id, { nodes: project.nodes.map(node => node.id === "source" ? { ...node, title: "原图更新" } : node) });
        });
        try {
            await Promise.race([commitReceived, new Promise((_, reject) => { const timer = setTimeout(() => reject(new Error("首次画布提交未开始")), 20000); timer.unref(); })]);
            releaseTask();
            await page.waitForFunction(async () => {
                const { localForageStorageForScope } = await import("/canvas-app/src/lib/localforage-storage.ts");
                const record = await localForageStorageForScope("111").getItem("infinite-canvas:generation-effect:111:attach-node:871:pending:2");
                return record && JSON.parse(record).state === "pending";
            }, undefined, { timeout: 15000 });
            await editor.fill("更新提示");
        } finally { releaseTask(); releaseCommit(); }
        await waitForSavedDocument(api, doc => doc.nodes.find(node => node.id === "pending")?.metadata.composerContent === "更新提示");
        assert.equal(await editor.evaluate(element => element.isContentEditable ? element.innerText : element.value), "更新提示");
        const saved = api.document().nodes.find(node => node.id === "pending");
        assert.equal(saved.metadata.storageKey, "resource:601");
        assert.equal(downloads.length, 0);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

for (const phase of ["local", "server", "offline"]) test({ local: "表情本地提交刚落盘时修改提示词，不能确认旧成品", server: "表情服务器确认在途时修改提示词，不能确认旧成品", offline: "表情本地提交后删除节点且远端断网，重读不复活" }[phase], { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        await context.addInitScript(({ phase }) => {
            const put = IDBObjectStore.prototype.put;
            IDBObjectStore.prototype.put = function (value, key) {
                const request = put.call(this, value, key);
                if (phase !== "server" && typeof key === "string" && key.includes("canvas_store") && typeof value === "string" && value.includes("attach-node:871:pending:2") && !window.__emotionRaceFired) {
                    request.transaction.addEventListener("complete", () => {
                        if (!window.__emotionRaceFired && window.__emotionRaceAction) {
                            window.__emotionRaceFired = true;
                            window.__emotionRaceAction();
                        }
                    });
                }
                return request;
            };
        }, { phase });
        const page = await context.newPage();
        const downloads = [];
        const pageErrors = [];
        page.on("download", value => downloads.push(value));
        page.on("pageerror", error => pageErrors.push(error.message));
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAGklEQVR4nGPoWHXmPyWYYdSAUQNGDRguBgAAg4/9H3pBC7cAAAAASUVORK5CYII=", "base64");
        const file = id => `/api/v1/canvas-runtime/resources/${id}/file`;
        const nodes = [
            { id: "source", type: "image", title: "原图", position: { x: 100, y: 260 }, width: 180, height: 180, metadata: { status: "success", content: file(501), storageKey: "resource:501" } },
            { id: "pending", type: "image", title: "表情", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running", prompt: "原提示", references: ["resource:501"], emotionEdit: { sourceNodeId: "source", sourceStorageKey: "resource:501", faceBox: { x: 0, y: 0, width: 16, height: 16 }, editRegion: { x: 0, y: 0, width: 16, height: 16 } } } },
        ];
        let releaseTask;
        const heldTask = new Promise(resolve => { releaseTask = resolve; });
        let releaseCommit, commitStarted;
        let generationCommitHeld = false;
        let failedRequests = 0;
        const requests = [];
        const heldCommit = new Promise(resolve => { releaseCommit = resolve; });
        const commitReceived = new Promise(resolve => { commitStarted = resolve; });
        const api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            const request = route.request();
            requests.push(`${request.method()} ${path}`);
            if (phase === "offline" && (path.endsWith("/commits") || path === "/canvas-runtime/resources/normalize") && await page.evaluate(() => Boolean(window.__emotionRaceFired))) {
                failedRequests++;
                await route.fulfill({ status: 503, json: { error: { code: "unavailable", message: "模拟断网" } } });
                return true;
            }
            if (phase === "server" && path.endsWith("/commits") && request.postDataJSON()?.source_document?.nodes?.some(node => node.id === "pending" && node.metadata?.generationEffectKeys?.includes("attach-node:871:pending:2")) && !generationCommitHeld) {
                generationCommitHeld = true;
                commitStarted();
                await heldCommit;
                return false;
            }
            if (path === "/canvas-runtime/tasks/871") {
                await heldTask;
                await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status: "running", prompt: "原提示", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, clientContext: { nodeId: "pending", sourceNodeId: "source" }, inputJson: emotionTaskInput(nodes), outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "provider-asset" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:502", dataUrl: file(502), mimeType: "image/png" }] }) } });
            } else if (path === "/canvas-runtime/resources" && request.method() === "POST") await route.fulfill({ json: { resource: { id: "601", kind: "image", mimeType: "image/png", size: image.length, width: 16, height: 16 } } });
            else if (/^\/canvas-runtime\/resources\/(501|502|601)\/file$/.test(path)) await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
            else if (/^\/canvas-runtime\/assets\/[^/]+$/.test(path) && request.method() === "PUT") await route.fulfill({ json: { asset: request.postDataJSON().asset } });
            else return false;
            return true;
        } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.locator('[data-node-id="pending"]').waitFor({ timeout: 60000 });
        await page.evaluate(async ({ phase }) => {
            const lifecycle = await fetch("/canvas-app/src/pages/canvas/use-canvas-project-lifecycle.ts").then(response => response.text());
            const syncUrl = lifecycle.match(/from\s+"([^\"]*local-workspace-sync\.ts[^\"]*)"/)?.[1];
            const storeUrl = lifecycle.match(/from\s+"([^\"]*use-canvas-store\.ts[^\"]*)"/)?.[1];
            if (!syncUrl || !storeUrl) throw new Error("未能定位编辑器实际使用的状态模块");
            const { useCanvasStore } = await import(storeUrl);
            const { notifyCanvasRefresh } = await import(syncUrl);
            window.__emotionRaceStore = useCanvasStore;
            const project = structuredClone(useCanvasStore.getState().projects.find(item => item.id === "parity-canvas"));
            window.__emotionRaceAction = () => {
                const nodes = phase === "offline" ? project.nodes.filter(node => node.id !== "pending") : project.nodes.map(node => node.id === "pending" ? { ...node, metadata: { ...node.metadata, prompt: "新提示" } } : node);
                const changed = { ...project, nodes };
                notifyCanvasRefresh(changed, undefined);
            };
        }, { phase });
        if (phase === "server") {
            await page.locator('[data-node-id="pending"]').click();
            await page.getByRole("textbox", { name: "图片提示词" }).waitFor({ timeout: 10000 });
        }
        releaseTask();
        if (phase === "server") {
            try {
                await commitReceived;
                await page.getByRole("textbox", { name: "图片提示词" }).fill("新提示");
                await page.evaluate(() => { window.__emotionRaceFired = true; });
            } finally { releaseCommit(); }
        }
        await page.waitForFunction(() => window.__emotionRaceFired, undefined, { timeout: 45000 });
        await page.waitForFunction(async () => {
            const { localForageStorageForScope } = await import("/canvas-app/src/lib/localforage-storage.ts");
            const record = await localForageStorageForScope("111").getItem("infinite-canvas:generation-effect:111:attach-node:871:pending:2");
            return record && JSON.parse(record).state === "released";
        }, undefined, { timeout: 20000 });
        const matches = node => phase === "offline" ? !node : Boolean(node && !node.metadata.generationEffectKeys?.includes("attach-node:871:pending:2") && (node.metadata.composerContent ?? node.metadata.prompt) === "新提示" && !node.metadata.storageKey);
        if (phase !== "offline") await waitForSavedDocument(api, doc => matches(doc.nodes.find(node => node.id === "pending"))).catch(async error => {
            const store = await page.evaluate(() => window.__emotionRaceStore.getState().projects.find(project => project.id === "parity-canvas")?.nodes.find(node => node.id === "pending"));
            throw new Error(`${error.message}\n${JSON.stringify({ phase, pageErrors, store, saved: api.document().nodes.find(node => node.id === "pending"), commits: api.commits.map(doc => doc.nodes.find(node => node.id === "pending")) })}`, { cause: error });
        });
        const local = await page.evaluate(async () => {
            const { localForageStorageForScope } = await import("/canvas-app/src/lib/localforage-storage.ts");
            const raw = await localForageStorageForScope("111").getItem("infinite-canvas:canvas_store");
            return { durable: JSON.parse(raw).state.projects.find(project => project.id === "parity-canvas")?.nodes.find(node => node.id === "pending"), store: window.__emotionRaceStore.getState().projects.find(project => project.id === "parity-canvas")?.nodes.find(node => node.id === "pending") };
        });
        for (const node of [local.durable, local.store, ...(phase === "offline" ? [] : [api.document().nodes.find(item => item.id === "pending")])]) assert.equal(matches(node), true, JSON.stringify({ phase, node }));
        assert.equal(await page.locator('[data-node-id="pending"]').count(), phase === "offline" ? 0 : 1);
        if (phase === "offline") assert.ok(failedRequests > 0, `必须真实经历远端同步失败: ${JSON.stringify({ requests, pageErrors, unimplemented: [...api.unimplemented] })}`);
        assert.equal(downloads.length, 0);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

for (const scenario of ["success", "switch", "retry"]) test({ success: "表情成品保存后下载合成图而非供应商原图", switch: "表情成品保存期间切换账号不下载", retry: "表情合成失败后从原任务恢复并下载成品" }[scenario], { timeout: 120000 }, async () => {
    const switched = scenario === "switch";
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const pageErrors = [];
        page.on("pageerror", error => pageErrors.push(error.message));
        const downloads = [];
        page.on("download", item => downloads.push(item));
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAGklEQVR4nGPoWHXmPyWYYdSAUQNGDRguBgAAg4/9H3pBC7cAAAAASUVORK5CYII=", "base64");
        const file = id => `/api/v1/canvas-runtime/resources/${id}/file`;
        const nodes = [
            { id: "source", type: "image", title: "原图", position: { x: 100, y: 260 }, width: 180, height: 180, metadata: { status: "success", content: file(501), storageKey: "resource:501" } },
            { id: "pending", type: "image", title: "表情", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running", prompt: "表情", references: ["resource:501"], emotionEdit: { sourceNodeId: "source", sourceStorageKey: "resource:501", faceBox: { x: 0, y: 0, width: 16, height: 16 }, editRegion: { x: 0, y: 0, width: 16, height: 16 } } } },
        ];
        const requests = [];
        let releaseAsset;
        let assetStarted;
        let failUpload = scenario === "retry";
        let taskStatus = "running";
        const heldAsset = new Promise(resolve => { releaseAsset = resolve; });
        const assetReceived = new Promise(resolve => { assetStarted = resolve; });
        const api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            const request = route.request();
            requests.push(`${request.method()} ${path}`);
            if (switched && path.endsWith("/commits") && request.headers()["x-canvas-actor"] !== "111") await route.fulfill({ status: 403, json: { error: { code: "forbidden", message: "画布不属于当前账号" } } });
            else if (path === "/canvas-runtime/tasks/871") await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status: taskStatus, prompt: "表情", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, clientContext: { nodeId: "pending", sourceNodeId: "source" }, inputJson: emotionTaskInput(nodes), outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "provider-asset" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:502", dataUrl: file(502), mimeType: "image/png" }] }) } });
            else if (path === "/canvas-runtime/resources" && request.method() === "POST") {
                if (failUpload) await route.fulfill({ status: 413, json: { error: { message: "模拟保存失败" } } });
                else await route.fulfill({ json: { resource: { id: "601", kind: "image", mimeType: "image/png", size: image.length, width: 16, height: 16 } } });
            }
            else if (/^\/canvas-runtime\/resources\/(501|502|601)\/file$/.test(path)) await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
            else if (/^\/canvas-runtime\/assets\/[^/]+$/.test(path) && request.method() === "PUT") {
                if (switched) { assetStarted(); await heldAsset; }
                await route.fulfill({ json: { asset: request.postDataJSON().asset } });
            } else return false;
            return true;
        } });
        const download = page.waitForEvent("download", { timeout: 35000 });
        void download.catch(() => undefined);
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        if (scenario === "retry") {
            await page.getByRole("button", { name: "从原任务重新合成" }).waitFor({ timeout: 20000 });
            assert.equal(await page.evaluate(async () => (await indexedDB.databases()).some(database => database.name === "canvas-auto-download")), false);
            const terminalUpload = page.waitForResponse(response => response.url().endsWith("/canvas-runtime/resources") && response.request().method() === "POST" && response.status() === 413, { timeout: 15000 });
            taskStatus = "failed";
            await page.waitForFunction(() => document.querySelector('[data-node-id="pending"]')?.getAttribute("data-task-status") === "failed", undefined, { timeout: 15000 });
            await terminalUpload;
            await page.waitForFunction(async () => {
                const { localForageStorageForScope } = await import("/canvas-app/src/lib/localforage-storage.ts");
                const { getActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts");
                const scope = getActiveUserScope();
                const record = await localForageStorageForScope(scope).getItem(`infinite-canvas:generation-effect:${scope}:attach-node:871:pending:2`);
                return record && JSON.parse(record).state === "released";
            }, undefined, { timeout: 15000 });
            failUpload = false;
            await page.getByRole("button", { name: "从原任务重新合成" }).click();
        }
        if (switched) {
            try {
                await Promise.race([assetReceived, new Promise((_, reject) => { const timer = setTimeout(() => reject(new Error(`素材保存未开始: ${requests.join(", ")}`)), 45000); timer.unref(); })]);
                await page.evaluate(async () => { const { setActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts"); setActiveUserScope("other-account"); });
                releaseAsset();
                await page.waitForTimeout(2000);
                assert.equal(requests.some(request => request === "HEAD /canvas-runtime/resources/601/file"), false);
                assert.equal(downloads.length, 0);
            } catch (error) {
                console.error("表情切换账号诊断", error, { requests, pageErrors });
                throw error;
            } finally { releaseAsset(); }
        } else {
            const delivered = await download.catch(async error => {
                const state = await page.evaluate(async () => {
                    const { useCanvasStore } = await import("/canvas-app/src/stores/canvas/use-canvas-store.ts");
                    const { localForageStorageForScope } = await import("/canvas-app/src/lib/localforage-storage.ts");
                    const { getActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts");
                    const scope = getActiveUserScope();
                    return { locks: await navigator.locks.query(), effect: await localForageStorageForScope(scope).getItem(`infinite-canvas:generation-effect:${scope}:attach-node:871:pending:2`), live: useCanvasStore.getState().projects.find(project => project.id === "parity-canvas")?.nodes.find(node => node.id === "pending")?.metadata };
                });
                throw new Error(`${error.message}\n${JSON.stringify({ requests, unimplemented: [...api.unimplemented], pageErrors, state, commits: api.commits.map(doc => doc.nodes.find(node => node.id === "pending")?.metadata), node: await page.locator('[data-node-id="pending"]').innerText().catch(() => ""), saved: api.document().nodes.find(node => node.id === "pending")?.metadata })}`, { cause: error });
            });
            assert.match(delivered.suggestedFilename(), /871_3\.png$/);
            assert.match(delivered.url(), /\/resources\/601\/file/);
            assert.ok(requests.includes("HEAD /canvas-runtime/resources/601/file"));
            assert.equal(requests.includes("HEAD /canvas-runtime/resources/502/file"), false);
            assert.equal(api.document().nodes.find(node => node.id === "pending")?.metadata.storageKey, "resource:601");
        }
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("表情合成失败后可从部分交付的原任务重新合成", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const imageUrl = "/api/v1/canvas-runtime/resources/501/file";
        const nodes = [{ id: "pending", type: "image", title: "表情", position: { x: 420, y: 260 }, width: 320, height: 220, metadata: { status: "loading", taskId: "871", taskStatus: "running", prompt: "表情", references: ["resource:501"], emotionEdit: { sourceNodeId: "source", sourceStorageKey: "resource:501" } } }];
        let reads = 0;
        let submits = 0;
        let status = "running";
        await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            if (path === "/canvas-runtime/tasks/871") {
                reads++;
                await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status, prompt: "表情", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, clientContext: { nodeId: "pending", sourceNodeId: "source" }, inputJson: emotionTaskInput(nodes), outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "asset-2" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, dataUrl: imageUrl }] }) } });
            } else if (path === "/canvas-runtime/tasks" && route.request().method() === "POST") { submits++; await route.fulfill({ status: 500 }); }
            else return false;
            return true;
        } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const node = page.locator('[data-node-id="pending"]');
        await node.waitFor({ state: "visible", timeout: 60000 });
        await node.getByRole("button", { name: "从原任务重新合成" }).waitFor({ timeout: 15000 });
        assert.equal(await page.evaluate(async () => (await indexedDB.databases()).some(database => database.name === "canvas-auto-download")), false, "合成失败不能占用下载去重记录");
        status = "failed";
        await node.getByRole("button", { name: "从原任务重新合成" }).click();
        await page.getByText("情绪编辑任务缺少局部合成区域，已拒绝使用整图重绘结果", { exact: false }).waitFor({ timeout: 10000 });
        assert.ok(reads >= 1);
        assert.equal(submits, 0);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("重开已交付部分结果的画布后继续订阅，迟到失败不隐藏媒体", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
        const url = "/api/v1/canvas-runtime/resources/501/file";
        const output = { outputIndex: 7, mediaType: "image", materializedAssetId: "asset-871" };
        const timestamp = new Date().toISOString();
        let status = "running";
        let reads = 0;
        let bindings = 0;
        const asset = { id: "asset-871", kind: "image", title: "部分结果", coverUrl: url, tags: [], createdAt: initial.createdAt, updatedAt: initial.updatedAt, data: { dataUrl: url, storageKey: "resource:501", width: 1, height: 1, bytes: image.length, mimeType: "image/png" } };
        const nodes = [{ id: "pending", type: "image", title: "部分结果", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "success", taskId: "871", taskStatus: "running", content: url, storageKey: "resource:501", assetId: "asset-871", generationEffectKeys: ["attach-node:871:pending:7"] } }];
        const api = await installApi(page, { nodes, route: async (route, path) => {
            if (path === "/canvas-runtime/tasks/871") {
                reads++;
                await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status, stage: status === "running" ? "saving" : "failed", progress: 99, prompt: "部分结果", attempts: 1, createdAt: timestamp, updatedAt: timestamp, resultState: "READY", outputs: [output], delivery: [{ outputIndex: 7, phase: "download", downloadedBytes: 8 * 1024 * 1024, uploadedBytes: 4 * 1024 * 1024, totalBytes: 16 * 1024 * 1024 }], error: status === "failed" ? "其他输出失败" : undefined, resultJson: JSON.stringify({ mode: "image", images: [{ outputIndex: 7, storageKey: "resource:501", url }] }) } });
            } else if (path === "/canvas-runtime/assets/asset-871") await route.fulfill({ json: { asset } });
            else if (path === "/canvas-runtime/tasks/871/logs") await route.fulfill({ json: [] });
            else if (path === "/canvas-runtime/ops/canvas.task.bind") { bindings++; await route.fulfill({ status: 500 }); }
            else if (path === "/canvas-runtime/resources/501/file") await route.fulfill({ contentType: "image/png", body: image });
            else return false;
            return true;
        } });
        const firstRead = page.waitForResponse(response => response.url().endsWith("/canvas-runtime/tasks/871"), { timeout: 60000 });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const node = page.locator('[data-node-id="pending"]');
        await node.waitFor({ state: "visible", timeout: 60000 });
        await page.waitForFunction(() => document.querySelector('[data-node-id="pending"]')?.getAttribute("data-task-status") === "running");
        await firstRead;
        assert.ok(reads >= 1, "已绑定的运行中任务必须在重开后重新订阅");
        await page.getByRole("button", { name: "任务进行中，查看详情" }).click();
        const details = page.getByRole("dialog", { name: "任务详情" });
        await details.getByText("输出 8 · 取回中 · 取回 8.0 MB / 16 MB · 保存 4.0 MB").waitFor({ state: "visible" });
        assert.equal(await details.getByText("99%").count(), 0);
        await mkdir(resolve(".runtime/browser"), { recursive: true });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-delivery-progress-1440.png") });
        await page.setViewportSize({ width: 1280, height: 800 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-delivery-progress-1280.png") });
        await details.getByRole("button", { name: "Close" }).click();
        status = "failed";
        await page.waitForFunction(() => document.querySelector('[data-node-id="pending"]')?.getAttribute("data-task-status") === "failed", null, { timeout: 12000 });
        assert.equal(await node.getAttribute("data-node-status"), "success");
        assert.equal(await node.locator("img").count(), 1);
        assert.equal(bindings, 0, "后到状态不能重新绑定覆盖已有输出");
        await page.getByRole("button", { name: "任务失败，查看详情" }).click();
        const dialog = page.getByRole("dialog", { name: "任务详情" });
        await dialog.getByText("失败", { exact: true }).waitFor();
        await page.reload();
        await page.locator('[data-node-id="pending"]').waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "任务失败，查看详情" }).waitFor({ state: "visible", timeout: 12000 });
        assert.equal(api.document().nodes.find(item => item.id === "pending").metadata.assetId, "asset-871");
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("节点绑定失败时已交付输出仍可自动下载", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
        const url = "/api/v1/canvas-runtime/resources/501/file";
        const nodes = [{ id: "pending", type: "image", title: "结果", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running" } }];
        const asset = { id: "asset-871", kind: "image", title: "结果", coverUrl: url, tags: [], createdAt: initial.createdAt, updatedAt: initial.updatedAt, data: { dataUrl: url, storageKey: "resource:501", width: 1, height: 1, bytes: image.length, mimeType: "image/png" } };
        await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            if (path === "/canvas-runtime/tasks/871") await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status: "failed", prompt: "部分结果", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, resultState: "READY", error: "部分结果失败", outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "asset-871" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:501", url, mimeType: "image/png" }] }) } });
            else if (path === "/canvas-runtime/assets/asset-871") await route.fulfill({ json: { asset } });
            else if (path === "/canvas-runtime/ops/canvas.task.bind") await route.fulfill({ status: 409, json: { detail: "节点绑定冲突" } });
            else if (path === "/canvas-runtime/resources/501/file") await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: {}, resource_aliases: {} } });
            else return false;
            return true;
        } });
        const download = page.waitForEvent("download", { timeout: 45000 });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        assert.match((await download).suggestedFilename(), /871_3\.png$/);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("先交付槽2再交付槽0，画布保留原媒体并分别下载", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const downloads = [];
        page.on("download", download => downloads.push(download.suggestedFilename()));
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
        const media = (index) => ({ outputIndex: index, storageKey: `resource:${501 + index}`, url: `/api/v1/canvas-runtime/resources/${501 + index}/file`, mimeType: "image/png", width: 1, height: 1, bytes: image.length });
        const output = (index) => ({ outputIndex: index, mediaType: "image", materializedAssetId: `asset-${index}` });
        const asset = (index) => ({ id: `asset-${index}`, kind: "image", title: "结果", coverUrl: media(index).url, tags: [], createdAt: initial.createdAt, updatedAt: initial.updatedAt, data: { dataUrl: media(index).url, ...media(index) } });
        let stage = 1;
        const bindings = [];
        const nodes = [{ id: "pending", type: "image", title: "结果", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running" } }];
        let api;
        api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            if (path === "/canvas-runtime/tasks/871") {
                const indexes = stage === 1 ? [2] : [0, 2];
                await route.fulfill({ json: { id: "871", projectId: "parity-canvas", type: "canvas_image", status: stage === 3 ? "failed" : "running", stage: stage === 3 ? "failed" : "saving", prompt: "部分结果", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, resultState: "READY", outputs: indexes.map(output), error: stage === 3 ? "部分失败" : undefined, resultJson: JSON.stringify({ images: indexes.map(media) }) } });
            } else if (path === "/canvas-runtime/assets/asset-0") await route.fulfill({ json: { asset: asset(0) } });
            else if (path === "/canvas-runtime/assets/asset-2") await route.fulfill({ json: { asset: asset(2) } });
            else if (["/canvas-runtime/resources/501/file", "/canvas-runtime/resources/503/file"].includes(path)) await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: {}, resource_aliases: {} } });
            else if (path === "/canvas-runtime/ops/canvas.task.bind") {
                const index = route.request().postDataJSON().params.outputIndex;
                bindings.push(index);
                assert.equal(index, 2);
                const document = api.document();
                document.revision = String(BigInt(document.revision) + 1n);
                document.nodes = document.nodes.map(node => node.id === "pending" ? { ...node, metadata: { ...node.metadata, status: "success", taskStatus: "running", content: media(2).url, storageKey: media(2).storageKey, assetId: "asset-2", generationEffectKeys: ["attach-node:871:pending:2"] } } : node);
                await route.fulfill({ json: { op: "canvas.task.bind", replayed: false, result: { bindingStatus: "bound", revision: document.revision, canvas: document } } });
            } else return false;
            return true;
        } });
        const first = page.waitForEvent("download", { timeout: 60000 });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        assert.match((await first).suggestedFilename(), /871_3\.png$/);
        stage = 2;
        await page.waitForEvent("download", { timeout: 20000 });
        assert.deepEqual(downloads.map(value => value.match(/871_\d+\.png$/)?.[0]), ["871_3.png", "871_1.png"]);
        stage = 3;
        const node = page.locator('[data-node-id="pending"]');
        await page.waitForFunction(() => document.querySelector('[data-node-id="pending"]')?.getAttribute("data-task-status") === "failed", null, { timeout: 15000 });
        assert.equal(await node.getAttribute("data-node-status"), "success");
        assert.deepEqual(bindings, [2]);
        assert.equal(api.document().nodes.find(item => item.id === "pending").metadata.assetId, "asset-2");
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

for (const bindingStatus of ["replaced", "deleted", "different_task"]) test(`取回原视频时节点${{ replaced: "已撤销", deleted: "已删除", different_task: "已改绑其他任务" }[bindingStatus]}不会误报放回画布`, { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const url = "/api/v1/canvas-runtime/resources/501/file";
        const failed = { id: "871", projectId: "parity-canvas", type: "canvas_video", status: "failed", stage: "failed", prompt: "恢复视频", attempts: 1, providerRequestId: "provider-871", clientContext: { nodeId: "pending" }, createdAt: initial.createdAt, updatedAt: initial.updatedAt, error: "取回失败" };
        const recovered = { ...failed, status: "succeeded", stage: "completed", error: undefined, resultState: "READY", outputs: [{ outputIndex: 2, mediaType: "video", materializedAssetId: "asset-2" }], resultJson: JSON.stringify({ videos: [{ outputIndex: 2, storageKey: "resource:501", dataUrl: url, url, mimeType: "video/mp4" }] }) };
        const asset = { id: "asset-2", kind: "video", title: "视频", coverUrl: "", tags: [], createdAt: initial.createdAt, updatedAt: initial.updatedAt, data: { url, storageKey: "resource:501", width: 1920, height: 1080, bytes: 100, mimeType: "video/mp4" } };
        const nodes = [{ id: "pending", type: "video", title: "视频", position: { x: 420, y: 260 }, width: 300, height: 210, metadata: { status: "error", taskId: "871", taskStatus: "failed", errorDetails: "取回失败" } }];
        let releaseQuery;
        let queryStarted;
        const heldQuery = new Promise(resolve => { releaseQuery = resolve; });
        const queryReceived = new Promise(resolve => { queryStarted = resolve; });
        let api;
        api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            if (path === "/canvas-runtime/tasks/871") await route.fulfill({ json: failed });
            else if (path === "/canvas-runtime/tasks/871/logs") await route.fulfill({ json: [] });
            else if (path === "/canvas-runtime/tasks/871/query-provider") {
                if (bindingStatus === "different_task") { queryStarted(); await heldQuery; }
                await route.fulfill({ json: { recovered: true, providerStatus: "completed", task: recovered } });
            }
            else if (path === "/canvas-runtime/assets/asset-2") await route.fulfill({ json: { asset } });
            else if (path === "/canvas-runtime/resources/501/file") await route.fulfill({ contentType: "video/mp4", body: Buffer.from("video-result") });
            else if (path === "/canvas-runtime/ops/canvas.task.bind") {
                assert.notEqual(bindingStatus, "different_task", "节点已改绑其他任务时不能提交旧结果绑定");
                assert.equal(route.request().postDataJSON().params.outputIndex, 2);
                if (bindingStatus === "deleted") await route.fulfill({ json: { result: { bindingStatus: "deleted" } } });
                else {
                    const document = api.document();
                    document.revision = String(BigInt(document.revision) + 1n);
                    document.nodes = document.nodes.map(node => node.id === "pending" ? { ...node, metadata: { taskId: "871", status: "idle", content: "" } } : node);
                    await route.fulfill({ json: { result: { bindingStatus: "replaced", revision: document.revision, canvas: document } } });
                }
            } else return false;
            return true;
        } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const node = page.locator('[data-node-id="pending"]');
        await node.getByRole("button", { name: "查看详情" }).click({ timeout: 60000 });
        const dialog = page.getByRole("dialog", { name: "任务详情" });
        const download = page.waitForEvent("download", { timeout: 15000 });
        void download.catch(() => undefined);
        const click = dialog.getByRole("button", { name: "取回结果" }).click({ timeout: 15000 });
        if (bindingStatus === "different_task") {
            await queryReceived;
            await page.evaluate(async () => {
                const { useCanvasStore } = await import("/canvas-app/src/stores/canvas/use-canvas-store.ts");
                const lifecycle = await fetch("/canvas-app/src/pages/canvas/use-canvas-project-lifecycle.ts").then(response => response.text());
                const syncUrl = lifecycle.match(/from\s+"([^\"]*local-workspace-sync\.ts[^\"]*)"/)?.[1];
                if (!syncUrl) throw new Error("编辑器同步模块未加载");
                const { notifyCanvasRefresh } = await import(syncUrl);
                const project = useCanvasStore.getState().projects.find(item => item.id === "parity-canvas");
                const nodes = project.nodes.map(node => node.id === "pending" ? { ...node, metadata: { ...node.metadata, taskId: "other-task" } } : node);
                notifyCanvasRefresh({ ...project, nodes }, undefined);
            });
            await page.waitForFunction(() => document.querySelector('[data-node-id="pending"]')?.getAttribute("data-task-id") === "other-task", null, { timeout: 10000 });
            releaseQuery();
        }
        await click;
        const expected = bindingStatus === "deleted" ? "视频已取回，原节点已删除，结果保留在素材库。" : bindingStatus === "different_task" ? "视频已取回，原节点已变化或不可用，结果保留在素材库。" : "视频已取回，原节点已变化或未匹配，结果保留在素材库。";
        await page.getByText(expected, { exact: true }).waitFor({ state: "visible", timeout: 10000 }).catch(async error => {
            console.error("取回提示诊断", await page.getByText(expected, { exact: true }).evaluateAll(items => items.map(item => ({ outer: item.outerHTML, parent: item.parentElement?.outerHTML.slice(0, 1200), display: getComputedStyle(item).display, visibility: getComputedStyle(item).visibility, rect: item.getBoundingClientRect().toJSON() }))));
            throw error;
        });
        assert.match((await download).suggestedFilename(), /871_3\.mp4$/);
        assert.equal(await page.getByText("视频已取回并放回画布，未重新生成").count(), 0);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("画布自动下载默认关闭，随账号偏好保存并在刷新后恢复", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const api = await installApi(page, { modelPreferences: { wheelBehavior: "pan" } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.locator('[data-node-id="text-one"]').waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        const toggle = page.getByRole("switch", { name: "生成完成后自动下载" });
        assert.equal(await toggle.getAttribute("aria-checked"), "false");
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.request().postDataJSON()?.preferences?.autoDownloadGeneratedMedia === "true" && response.ok()),
            toggle.click(),
        ]);
        assert.equal(api.modelWrites.at(-1).preferences.wheelBehavior, "pan");
        await page.screenshot({ path: resolve(".runtime/browser/canvas-auto-download-1440.png") });
        await page.reload();
        await page.locator('[data-node-id="text-one"]').waitFor({ state: "visible", timeout: 60000 });
        const appearance = page.getByRole("dialog", { name: "画布外观" });
        if (!(await appearance.isVisible())) await page.getByRole("button", { name: "画布外观", exact: true }).click();
        assert.equal(await toggle.getAttribute("aria-checked"), "true");
        await page.setViewportSize({ width: 1280, height: 800 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-auto-download-1280.png") });
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.request().postDataJSON()?.preferences?.autoDownloadGeneratedMedia === "false" && response.ok()),
            toggle.click(),
        ]);
        assert.equal(api.modelWrites.at(-1).preferences.wheelBehavior, "pan");
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

for (const failedPreflight of [false, true]) test(failedPreflight ? "多个自动下载失败项可逐个手动下载原始输出" : "恢复中的成功任务下载原文件，旧完成任务和刷新重放不重复下载", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const downloads = [];
        const calls = [];
        const diagnostics = [];
        page.on("download", download => downloads.push(download));
        page.on("console", message => { if (message.type() === "error" || message.type() === "warning") diagnostics.push(message.text()); });
        page.on("pageerror", error => diagnostics.push(error.message));
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
        const media = { outputIndex: 7, storageKey: "resource:501", url: "/api/v1/canvas-runtime/resources/501/file", mimeType: "image/png", width: 1, height: 1, bytes: image.length };
        const secondMedia = { ...media, outputIndex: 9, storageKey: "resource:502", url: "/api/v1/canvas-runtime/resources/502/file" };
        const task = { id: "871", projectId: "parity-canvas", type: "canvas_image", status: "succeeded", prompt: "恢复结果", attempts: 1, createdAt: initial.createdAt, updatedAt: initial.updatedAt, outputs: [{ outputIndex: 7, mediaType: "image", materializedAssetId: "asset-871" }, ...(failedPreflight ? [{ outputIndex: 9, mediaType: "image", materializedAssetId: "asset-872" }, { outputIndex: 12, mediaType: "image" }] : [])], resultJson: JSON.stringify({ mode: "image", images: [media, ...(failedPreflight ? [secondMedia] : [])] }) };
        const asset = { id: "asset-871", kind: "image", title: "恢复结果", coverUrl: media.url, tags: [], createdAt: initial.createdAt, updatedAt: initial.updatedAt, data: { dataUrl: media.url, storageKey: media.storageKey, width: 1, height: 1, bytes: image.length, mimeType: "image/png" } };
        const secondAsset = { ...asset, id: "asset-872", coverUrl: secondMedia.url, data: { ...asset.data, dataUrl: secondMedia.url, storageKey: secondMedia.storageKey } };
        const nodes = [
            { id: "pending", type: "image", title: "恢复结果", position: { x: 420, y: 260 }, width: 220, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running" } },
            { id: "old", type: "image", title: "旧作品", position: { x: 750, y: 260 }, width: 220, height: 180, metadata: { status: "success", taskId: "old-task", taskStatus: "succeeded", content: media.url, storageKey: media.storageKey, mimeType: "image/png" } },
        ];
        let api;
        api = await installApi(page, { nodes, modelPreferences: { autoDownloadGeneratedMedia: "true" }, route: async (route, path) => {
            calls.push(`${route.request().method()} ${path}`);
            if (path === "/canvas-runtime/tasks/871") await route.fulfill({ json: task });
            else if (path === "/canvas-runtime/assets/asset-871") await route.fulfill({ json: { asset } });
            else if (path === "/canvas-runtime/assets/asset-872") await route.fulfill({ json: { asset: secondAsset } });
            else if (["/canvas-runtime/resources/501/file", "/canvas-runtime/resources/502/file"].includes(path) && failedPreflight && route.request().method() === "HEAD") await route.fulfill({ status: 503 });
            else if (["/canvas-runtime/resources/501/file", "/canvas-runtime/resources/502/file"].includes(path)) await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(route.request().postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
            else if (path === "/canvas-runtime/ops/canvas.task.bind") {
                assert.equal(route.request().postDataJSON().params.outputIndex, 7);
                const document = api.document();
                document.revision = String(BigInt(document.revision) + 1n);
                document.nodes = document.nodes.map(node => node.id === "pending" ? { ...node, metadata: { ...node.metadata, status: "success", taskStatus: "succeeded", content: media.url, storageKey: media.storageKey, mimeType: "image/png", assetId: asset.id } } : node);
                await route.fulfill({ json: { op: "canvas.task.bind", replayed: false, result: { bindingStatus: "bound", revision: document.revision, canvas: document } } });
            } else return false;
            return true;
        } });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        if (failedPreflight) {
            const notice = page.getByText("自动下载失败", { exact: true });
            await notice.waitFor({ state: "visible", timeout: 25000 });
            const firstDownload = page.getByRole("button", { name: "手动下载任务 871 输出 8", exact: true });
            const secondDownload = page.getByRole("button", { name: "手动下载任务 871 输出 10", exact: true });
            await Promise.all([firstDownload.waitFor({ state: "visible" }), secondDownload.waitFor({ state: "visible" })]);
            await page.getByText("任务 871 · 输出 13：原始素材尚不可用").waitFor({ state: "visible" });
            assert.equal(await page.getByRole("button", { name: "手动下载任务 871 输出 13", exact: true }).count(), 0);
            const claimed = await page.evaluate(async () => {
                const { claimCanvasAutoDownload } = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
                const { captureUserScope } = await import("/canvas-app/src/lib/user-scope-guard.ts");
                const { userScope } = captureUserScope();
                return (await Promise.all([claimCanvasAutoDownload(userScope, "871", 7), claimCanvasAutoDownload(userScope, "871", 9)])).map(Boolean);
            });
            assert.deepEqual(claimed, [true, true]);
            await page.screenshot({ path: resolve(".runtime/browser/canvas-auto-download-error.png") });
            await page.setViewportSize({ width: 1280, height: 800 });
            await page.screenshot({ path: resolve(".runtime/browser/canvas-auto-download-error-1280.png") });
            assert.equal(downloads.length, 0);
            await Promise.all([
                page.waitForEvent("download", { timeout: 15000 }).catch(error => {
                    console.error({ calls, unimplemented: [...api.unimplemented], nodes: api.document().nodes, diagnostics });
                    throw error;
                }),
                firstDownload.click(),
            ]);
            assert.match(downloads[0].suggestedFilename(), /871_8\.png$/);
            await Promise.all([page.waitForEvent("download", { timeout: 15000 }), secondDownload.click()]);
            assert.match(downloads[1].suggestedFilename(), /871_10\.png$/);
        } else {
            await page.waitForEvent("download", { timeout: 25000 }).catch(error => {
                console.error({ calls, unimplemented: [...api.unimplemented], nodes: api.document().nodes, diagnostics });
                throw error;
            });
            assert.match(downloads[0].suggestedFilename(), /871_8\.png$/);
        }
        assert.equal(downloads.length, failedPreflight ? 2 : 1);
        await page.reload();
        await page.locator('[data-node-id="pending"]').waitFor({ state: "visible", timeout: 60000 });
        await page.waitForTimeout(1500);
        assert.equal(downloads.length, failedPreflight ? 2 : 1);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

// These fixtures verify the real editor and HTTP adapter, not providers or Python persistence.
const initial = {
    id: "parity-canvas", workspaceProjectId: "9007199254740995", revision: "1",
    title: "迁移对照", canvasTitle: "主画布", createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
    nodes: [{ id: "text-one", type: "text", title: "文字节点", position: { x: 420, y: 260 }, width: 320, height: 220, metadata: { content: "画布迁移操作验证" } }],
    connections: [], chatSessions: [], activeChatId: null, directorScenes: [],
    viewport: { x: 0, y: 0, k: 1 }, backgroundMode: "dots", showImageInfo: false,
};

async function installApi(page, options = {}) {
    let document = structuredClone(initial);
    if (options.nodes) document.nodes = structuredClone(options.nodes);
    const commits = [];
    const viewportWrites = [];
    const preferenceWrites = [];
    const modelWrites = [];
    const assistantCalls = [];
    const assistantMessages = [...(options.assistantMessages ?? [])];
    const assistantTasks = [...(options.assistantTasks ?? [])];
    const assistantRuns = [];
    const assistantConversation = {
        id: "301", project_id: initial.workspaceProjectId, episode_id: null,
        title: "画布讨论", scope_version: 2, stage: null, subject_type: null,
        subject_id: null, task_type: null, row_version: "1", archived: false,
        last_run_status: null, created_at: initial.createdAt, updated_at: initial.updatedAt,
    };
    const legacyConversation = { ...assistantConversation, id: "401", episode_id: "20", title: "历史画布讨论", scope_version: 1 };
    const legacyMessages = [{ id: "1101", seq: 1, role: "assistant", content: "已保存的旧助手消息", references: [], artifacts: [], created_at: initial.createdAt }];
    let modelPreferences = structuredClone(options.modelPreferences || {});
    let holdCommits = Boolean(options.holdCommits);
    const commitWaiters = [];
    let signalHeldCommit;
    const heldCommit = new Promise(resolve => { signalHeldCommit = resolve; });
    const preferences = () => ({ appearance: document.appearance ?? null, backgroundMode: document.backgroundMode, showImageInfo: document.showImageInfo });
    let accessible = true;
    const unimplemented = new Set();
    const summary = () => ({ id: "9007199254740993", source_key: document.id, project_id: document.workspaceProjectId,
        title: document.title, row_version: document.revision, schema_version: 1, created_at: document.createdAt, updated_at: document.updatedAt });
    await page.route("**/api/v1/**", async route => {
        const request = route.request();
        const path = new URL(request.url()).pathname.replace("/api/v1", "");
        if (options.route && await options.route(route, path)) return;
        if (!accessible && (path.includes("/canvases/") || path.includes("/canvas-workspace/resolve/"))) {
            await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Canvas does not exist" } } });
            return;
        }
        let body;
        if (path === "/auth/me") body = { user: { id: "111", username: "canvas-test", display_name: "画布测试", email: "canvas@example.test" } };
        else if (path === "/agent/status") body = { enabled: true, schema_ready: true };
        else if (path === "/agent/models") body = { items: [{ id: "71", connection_id: "31", connection_name: "测试供应商", name: "对话模型", row_version: "1", model_key: "fixture", protocol: "chat", verified: false, preferred: true }], preferred_id: "71" };
        else if (path === "/agent/skills") body = { items: [], total: 0, offset: 0, limit: 50 };
        else if (path === "/canvas-runtime/assets" || path === "/canvas-runtime/tasks") body = [];
        else if (path === `/projects/${initial.workspaceProjectId}/assets`) body = { items: [], total: 0, offset: 0, limit: 20 };
        else if (path === "/agent/conversations/401") body = legacyConversation;
        else if (path === "/agent/conversations/401/messages") body = { items: legacyMessages, total: legacyMessages.length, offset: 0, limit: 50 };
        else if (path.startsWith("/assistant/")) {
            const method = request.method();
            const input = ["POST", "PATCH"].includes(method) ? request.postDataJSON() : null;
            assistantCalls.push({ path, method, body: input, key: request.headers()["idempotency-key"] });
            if (path === "/assistant/generation-policy") body = { media_generation_enabled: true, policy_version: "1" };
            else if (path === "/assistant/subjects/metadata") body = input.subjects.map(item => ({ ...item, checksum: "a".repeat(64), content_revision: item.revision }));
            else if (/^\/assistant\/tasks\/\d+\/subjects$/.test(path)) {
                const task = assistantTasks.find(item => path.includes(`/tasks/${item.id}/`));
                body = { task_id: task.id, input_revision: task.input_revision, applied_input_revision: task.applied_input_revision, pending: false, items: task.selected_subjects };
            }
            else if (path.startsWith("/assistant/global/")) {
                const conversation = { ...assistantConversation, scope_version: 3, status: "active" };
                if (path === "/assistant/global/conversations") body = { items: [conversation], total: 1, offset: 0, limit: 20 };
                else if (path === "/assistant/global/conversations/301") body = conversation;
                else if (path === "/assistant/global/history") body = { items: [legacyConversation], total: 1, offset: 0, limit: 20 };
                else if (path.endsWith("/state")) body = { conversation_id: "301", title: '新对话', conversation_version: '1', snapshot_cursor: 0, resume_cursor: 0, messages: { items: assistantMessages, total: assistantMessages.length, offset: 0, limit: 50 }, tasks: assistantTasks, runs: assistantRuns, operations: [], inputs: [], trace_blocks: [], has_more_trace: false, trace_before_seq: null, pending_questions: [], has_more_tasks: false, has_more_operations: false };
                else if (path.endsWith("/events")) {
                    await route.fulfill({ contentType: "text/event-stream", body: ": heartbeat\n\n" });
                    return;
                }
                else if (path.endsWith("/attachments")) body = { items: [], total: 0, offset: 0, limit: 50 };
                else if (path.endsWith("/messages") && method === "GET") body = { items: assistantMessages, total: assistantMessages.length, offset: 0, limit: 50 };
                else if (path.endsWith("/messages") && method === "POST") {
                    assert.ok(request.headers()["idempotency-key"]);
                    const previousTask = input.director_edit && assistantTasks.find(item => item.id === input.task_id);
                    const task = previousTask ?? { id: String(501 + assistantTasks.length), conversation_id: "301", goal: input.content, status: "succeeded", phase: "terminal", row_version: "1", plan_revision: "1", plan: { revision: "1", steps: [] }, input_revision: "1", applied_input_revision: "1", control_seq: "0", applied_control_seq: "0", control_state: "none", execution_target: input.execution_target, memory_project_ids: [initial.workspaceProjectId], source_context: null, selected_subjects: [], skills: [], media_limits: { images: null, videos: null, audio: null }, media_usage: {}, active_operation: null, error: null, created_at: initial.createdAt, updated_at: initial.updatedAt };
                    const message = { id: String(1001 + assistantMessages.length), task_id: task.id, seq: assistantMessages.length + 1, role: "user", content: input.content, references: [], artifacts: [], created_at: initial.createdAt };
                    const run = { id: String(901 + assistantRuns.length), task_id: task.id, conversation_id: "301", status: "succeeded", phase: "finished", row_version: "1", mode: "discuss", model_config_id: "71", model_name: "对话模型", error: null, usage: {}, budget: {}, review: null, recovery_states: [], awaiting_artifact_ids: [], created_at: initial.createdAt, updated_at: initial.updatedAt, finished_at: initial.updatedAt, queue_position: 0, waiting_reason: null };
                    assistantMessages.push(message, { ...message, id: String(1002 + assistantMessages.length), seq: message.seq + 1, role: "assistant", content: "一起分析画面与故事节奏。" });
                    if (!previousTask) assistantTasks.push(task);
                    assistantRuns.push(run);
                    body = { message, task, run, cursor: 0 };
                } else {
                    unimplemented.add(`${method} ${path}`);
                    await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Fixture does not implement this feature" } } });
                    return;
                }
            }
            else if (path === "/assistant/conversations/resolve" || path === "/assistant/conversations/301") body = assistantConversation;
            else if (path === "/assistant/conversations") body = { items: [assistantConversation], total: 1, offset: 0, limit: 20 };
            else if (path === "/assistant/legacy-conversations") body = { items: [legacyConversation], total: 1, offset: 0, limit: 20 };
            else if (path.endsWith("/events")) {
                await route.fulfill({ contentType: "text/event-stream", body: ": heartbeat\n\n" });
                return;
            }
            else if (path.endsWith("/state")) body = { conversation_id: "301", cursor: 0, resume_cursor: 0, active_run: null, queued_runs: [] };
            else if (path.endsWith("/runs")) body = { items: [], total: 0, offset: 0, limit: 1 };
            else if (path.endsWith("/attachments")) body = { items: [], total: 0, offset: 0, limit: 50 };
            else if (path.endsWith("/messages") && method === "GET") body = { items: assistantMessages, total: assistantMessages.length, offset: 0, limit: 50 };
            else if (path.endsWith("/messages") && method === "POST") {
                assert.ok(request.headers()["idempotency-key"]);
                assert.equal("task" in input, false);
                assert.equal("mode" in input, false);
                const message = { id: String(1001 + assistantMessages.length), seq: assistantMessages.length + 1, role: "user", content: input.content, references: [], artifacts: [], created_at: initial.createdAt };
                assistantMessages.push(message, { ...message, id: String(1002 + assistantMessages.length), seq: message.seq + 1, role: "assistant", content: "一起分析画面与故事节奏。" });
                body = { message, cursor: 0, run: { id: String(901 + assistantMessages.length), conversation_id: "301", status: "succeeded", phase: "finished", row_version: "1", mode: "discuss", model_config_id: "71", model_name: "对话模型", error: null, usage: {}, budget: {}, review: null, awaiting_artifact_ids: [], created_at: initial.createdAt, updated_at: initial.updatedAt, finished_at: initial.updatedAt, queue_position: 0, waiting_reason: null } };
            } else {
                unimplemented.add(`${method} ${path}`);
                await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Fixture does not implement this feature" } } });
                return;
            }
        }
        else if (path === "/canvas-runtime/workspace/model-config") {
            if (request.method() === "PUT") {
                const input = request.postDataJSON();
                assert.equal("channels" in input, false);
                modelWrites.push(input);
                if (options.enforcePreferenceLimit && Buffer.byteLength(JSON.stringify(input.preferences), "utf8") > 65536) {
                    await route.fulfill({ status: 422, json: { error: { code: "validation_error", message: "canvas preferences exceed 64 KiB" } } });
                    return;
                }
                if (options.failModelPreferencesOnce && modelWrites.length === 1) {
                    await route.fulfill({ status: 503, json: { error: { code: "unavailable", message: "暂时无法保存" } } });
                    return;
                }
                if (options.rejectModelPreferences || (options.rejectModelPreferencesOnce && modelWrites.length === 1)) {
                    await route.fulfill({ status: 409, json: { error: { code: "canvas_model_config_conflict", message: "Model preferences changed" } } });
                    return;
                }
                modelPreferences = input.preferences;
            }
            body = { row_version: String(modelWrites.length), preferences: modelPreferences, models: (options.models || []).map(model => ({ connection_id: "31", connection_name: "测试供应商", ...model })) };
        }
        else if (path === "/canvas-runtime/canvas-projects/parity-canvas/events") {
            await route.fulfill({ status: 200, contentType: "text/event-stream", body: ": connected\n\n" });
            return;
        }
        else if (path === "/canvas-workspace") body = { items: [{ ...summary(), canvas_title: document.canvasTitle, node_count: document.nodes.length, preview_nodes: [], source_document: document }], page: 1, page_size: 50, total: 1, has_more: false };
        else if (path === "/canvas-workspace/resolve/parity-canvas") body = summary();
        else if (path.endsWith("/my-document")) body = { ...summary(), source_document: document };
        else if (path.endsWith("/viewport")) {
            const input = request.postDataJSON();
            assert.deepEqual(input.expected_viewport, document.viewport);
            document.viewport = input.viewport;
            viewportWrites.push(input);
            body = { viewport: document.viewport, preferences: {}, row_version: String(viewportWrites.length) };
        }
        else if (path.endsWith("/view-preferences")) {
            const input = request.postDataJSON();
            assert.deepEqual(input.expected_preferences, preferences());
            document = { ...document, ...input.preferences };
            preferenceWrites.push(input);
            body = { preferences: preferences(), row_version: String(preferenceWrites.length) };
        }
        else if (path.endsWith("/commits")) {
            const input = request.postDataJSON();
            if (holdCommits) await new Promise(resolve => {
                commitWaiters.push(resolve);
                signalHeldCommit();
            });
            if (options.rejectCommits) {
                await route.fulfill({ status: 409, json: { error: { code: "canvas_revision_conflict", message: "画布已变化，当前草稿已保留", details: { current_version: "2" } } } });
                return;
            }
            assert.equal(request.headers()["x-canvas-actor"], "111");
            assert.equal(request.headers()["x-csrf-token"], "browser-fixture");
            assert.ok(request.headers()["idempotency-key"]);
            assert.equal(input.expected_row_version, document.revision);
            document = { ...input.source_document, ...preferences(), viewport: document.viewport, revision: String(BigInt(document.revision) + 1n) };
            commits.push(structuredClone(document));
            body = summary();
        } else {
            unimplemented.add(`${request.method()} ${path}`);
            await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Fixture does not implement this feature" } } });
            return;
        }
        await route.fulfill({ json: body });
    });
    return { commits, viewportWrites, preferenceWrites, modelWrites, assistantCalls, assistantMessages, unimplemented, document: () => document, revoke: () => { accessible = false; },
        heldCommit, waitingCommits: () => commitWaiters.length, releaseCommits: () => { holdCommits = false; for (const release of commitWaiters.splice(0)) release(); } };
}

async function waitForSavedDocument(api, predicate) {
    const deadline = Date.now() + 10000;
    while (!predicate(api.document())) {
        assert.ok(Date.now() < deadline, "画布保存回执应包含最新内容");
        await new Promise(resolve => setTimeout(resolve, 50));
    }
}

test("新建视频节点实际使用账号记忆的参数", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const model = { id: "71", name: "测试视频", model_key: "minimax-h3", provider: "test", service_type: "video", enabled: true, has_api_key: true, is_default: true,
            runtime_profile: { version: 1, api_format: "openai", protocol: "openai-videos", capability_config: { version: 1, video: {
                duration: { selection: "range", min: 5, max: 15, step: 1, default: 5 }, ratios: ["16:9", "9:16"], defaultRatio: "16:9",
                resolutions: ["480p", "720p"], defaultResolution: "480p", operations: ["text_to_video"], defaultOperation: "text_to_video",
            } } } };
        const preset = { id: "p1", name: "晨雾", prompt: "晨雾中的山谷", modes: ["video"] };
        const api = await installApi(page, { models: [model], modelPreferences: { creation: { video: { ratio: "9:16", seconds: "10", videoQuality: "720" }, customPresets: [preset] } } });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="text-one"]').waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "添加节点", exact: true }).click();
        await page.locator(".canvas-create-menu-surface").getByRole("button", { name: "视频", exact: true }).click();
        await waitForSavedDocument(api, document => document.nodes.some(node => node.type === "video"));
        const created = api.document().nodes.find(node => node.type === "video");
        assert.deepEqual([created.metadata.size, created.metadata.seconds, created.metadata.vquality], ["9:16", "10", "720"]);
        const source = page.locator('[data-node-id="text-one"]');
        await source.hover();
        await source.getByRole("button", { name: /^输出连接点，/ }).click();
        await page.locator("[data-connection-create-menu]").getByRole("button", { name: "视频", exact: true }).click();
        await waitForSavedDocument(api, document => document.nodes.filter(node => node.type === "video").length === 2);
        const connected = api.document().nodes.filter(node => node.type === "video")[1];
        assert.deepEqual([connected.metadata.size, connected.metadata.seconds, connected.metadata.vquality], ["9:16", "10", "720"]);
        const composer = page.locator(".canvas-node-composer");
        await composer.getByRole("button", { name: /^高级设置/ }).click();
        const settings = page.locator(".canvas-image-settings-popover:visible");
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.request().postDataJSON()?.preferences?.creation?.video?.ratio === "16:9", { timeout: 6000 }),
            settings.getByRole("button", { name: "16:9", exact: true }).click(),
        ]);
        await waitForSavedDocument(api, document => document.nodes.find(node => node.id === connected.id)?.metadata?.size === "16:9");
        const beforeReset = structuredClone(api.document().nodes.find(node => node.id === connected.id).metadata);
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && !response.request().postDataJSON()?.preferences?.creation?.video, { timeout: 6000 }),
            settings.getByRole("button", { name: "恢复新建默认", exact: true }).click(),
        ]);
        assert.deepEqual(api.modelWrites.at(-1).preferences.creation.customPresets, [preset]);
        assert.deepEqual(api.document().nodes.find(node => node.id === connected.id).metadata, beforeReset);
        await composer.getByRole("button", { name: /^高级设置/ }).click();
        await page.getByRole("button", { name: "添加节点", exact: true }).click();
        await page.locator(".canvas-create-menu-surface").getByRole("button", { name: "视频", exact: true }).click();
        await waitForSavedDocument(api, document => document.nodes.filter(node => node.type === "video").length === 3);
        const afterReset = api.document().nodes.filter(node => node.type === "video")[2];
        assert.deepEqual([afterReset.metadata.size, afterReset.metadata.seconds, afterReset.metadata.vquality], ["16:9", "5", "480"]);
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

for (const mode of ["video", "image"]) {
    test(`旧${mode === "video" ? "视频" : "图片"}节点切换模型后新节点继承有效参数`, { timeout: 120000 }, async () => {
        const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
        const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
        await server?.listen();
        let browser;
        try {
            browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const profile = maxOutputs => mode === "video" ? { version: 1, api_format: "openai", protocol: "openai-videos", capability_config: { version: 1, video: {
                duration: { selection: "range", min: 5, max: 15, step: 1, default: 5 }, ratios: ["16:9", "9:16"], defaultRatio: "16:9",
                resolutions: ["480p", "720p"], defaultResolution: "480p", operations: ["text_to_video"], defaultOperation: "text_to_video",
            } } } : { version: 1, api_format: "openai", protocol: "openai-image", capability_config: { version: 1, image: {
                size: { parameter: "aspect_ratio", values: ["1:1", "9:16"], default: "1:1", allowCustom: false },
                quality: { supported: true, values: ["auto", "high"], default: "auto" }, transparentBackground: { supported: true, default: false }, maxOutputs,
            } } };
            const models = [
                { id: "71", name: "模型甲", model_key: `${mode}-a`, provider: "test", service_type: mode, enabled: true, has_api_key: true, is_default: true, runtime_profile: profile(4) },
                { id: "72", name: "模型乙", model_key: `${mode}-b`, provider: "test", service_type: mode, enabled: true, has_api_key: true, runtime_profile: profile(2) },
            ];
            const metadata = mode === "video"
                ? { nodeRole: "generator", status: "idle", prompt: "镜头", model: "host-71::video-a", size: "9:16", seconds: "10", vquality: "720" }
                : { nodeRole: "generator", status: "idle", prompt: "画面", model: "host-71::image-a", size: "9:16", quality: "high", count: 3 };
            const creation = mode === "video" ? { video: { ratio: "16:9", seconds: "5", videoQuality: "480" } } : { image: { ratio: "1:1", quality: "auto", count: "1" } };
            const api = await installApi(page, { models, modelPreferences: { creation }, nodes: [{ id: "old-node", type: mode, title: "已有节点", position: { x: 300, y: 150 }, width: 400, height: 225, metadata }] });
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
            await page.locator('[data-node-id="old-node"]').waitFor({ timeout: 60000 });
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            await page.locator('[data-node-id="old-node"]').click({ position: { x: 180, y: 8 } });
            const composer = page.locator(".canvas-node-composer");
            await Promise.all([
                page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
                (async () => {
                    await composer.locator('.canvas-composer-model-picker[aria-haspopup="menu"]').click();
                    await page.getByRole("menuitem", { name: /测试供应商/ }).click();
                    await page.getByRole("menuitemradio", { name: /模型乙/ }).click();
                })(),
            ]);
            const remembered = api.modelWrites.at(-1).preferences.creation[mode];
            if (mode === "video") assert.deepEqual([remembered.model, remembered.ratio, remembered.seconds, remembered.videoQuality], ["host-72::video-b", "9:16", "10", "720"]);
            else assert.deepEqual([remembered.model, remembered.ratio, remembered.quality, remembered.count], ["host-72::image-b", "1:1", "auto", "2"]);
            await page.getByRole("button", { name: "添加节点", exact: true }).click();
            await page.locator(".canvas-create-menu-surface").getByRole("button", { name: mode === "video" ? "视频" : "图片", exact: true }).click();
            await waitForSavedDocument(api, document => document.nodes.some(node => node.id !== "old-node" && node.type === mode));
            const created = api.document().nodes.find(node => node.id !== "old-node" && node.type === mode);
            if (mode === "video") assert.deepEqual([created.metadata.model, created.metadata.size, created.metadata.seconds, created.metadata.vquality], ["host-72::video-b", "9:16", "10", "720"]);
            else assert.deepEqual([created.metadata.model, created.metadata.size, created.metadata.quality, created.metadata.count], ["host-72::image-b", "1:1", "auto", 2]);
            await context.close();
        } finally { await browser?.close(); await server?.close(); }
    });
}

for (const nodeValue of ["true", "false"]) {
    test(`视频节点可信素材开关显示并记住节点的 ${nodeValue} 值`, { timeout: 120000 }, async () => {
        const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
        const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
        await server?.listen();
        let browser;
        try {
            browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const profile = { version: 1, api_format: "openai", protocol: "volcengine-ark-video" };
            const models = [
                { id: "71", name: "模型甲", model_key: "seedance-a", provider: "volcengine", service_type: "video", enabled: true, has_api_key: true, is_default: true, runtime_profile: profile },
                { id: "72", name: "模型乙", model_key: "seedance-b", provider: "volcengine", service_type: "video", enabled: true, has_api_key: true, runtime_profile: profile },
            ];
            const globalValue = nodeValue === "true" ? "false" : "true";
            const api = await installApi(page, { models, modelPreferences: { videoArkPrivateAssetUpload: globalValue, creation: { video: { arkPrivateAssetUpload: globalValue } } },
                nodes: [{ id: "old-node", type: "video", title: "已有视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "镜头", model: "host-71::seedance-a", arkPrivateAssetUpload: nodeValue } }] });
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
            await page.locator('[data-node-id="old-node"]').waitFor({ timeout: 60000 });
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            await page.locator('[data-node-id="old-node"]').click({ position: { x: 180, y: 8 } });
            const composer = page.locator(".canvas-node-composer");
            const advanced = composer.getByRole("button", { name: /^高级设置/ });
            await advanced.click();
            const setting = page.locator(".canvas-image-settings-popover:visible").getByText("自动同步可信素材（确认拥有使用权）", { exact: true }).locator("..").getByRole("switch");
            assert.equal(await setting.getAttribute("aria-checked"), nodeValue, "面板应显示节点实际采用的开关");
            await advanced.click();
            await Promise.all([
                page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
                (async () => {
                    await composer.locator('.canvas-composer-model-picker[aria-haspopup="menu"]').click();
                    await page.getByRole("menuitem", { name: /测试供应商/ }).click();
                    await page.getByRole("menuitemradio", { name: /模型乙/ }).click();
                })(),
            ]);
            assert.equal(api.modelWrites.at(-1).preferences.creation.video.arkPrivateAssetUpload, nodeValue);
            await page.getByRole("button", { name: "添加节点", exact: true }).click();
            await page.locator(".canvas-create-menu-surface").getByRole("button", { name: "视频", exact: true }).click();
            await waitForSavedDocument(api, document => document.nodes.some(node => node.id !== "old-node" && node.type === "video"));
            assert.equal(api.document().nodes.find(node => node.id !== "old-node" && node.type === "video").metadata.arkPrivateAssetUpload, nodeValue);
            await context.close();
        } finally { await browser?.close(); await server?.close(); }
    });
}

test("节点预设可保存、搜索、在放大编辑器应用并删除", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const api = await installApi(page, { nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "晨雾中的山谷" } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 }, timeout: 60000 });
        const composer = page.locator(".canvas-node-composer");
        await composer.waitFor();
        assert.equal(await composer.getByRole("button", { name: "预设", exact: true }).isVisible(), true);
        await composer.locator('button[aria-label="预设"]').click();
        await page.locator('input[placeholder="搜索预设或已加入技能"]:visible').last().fill("山谷");
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
            page.getByRole("button", { name: "保存当前提示词为预设" }).click(),
        ]);
        assert.equal(api.modelWrites.at(-1).preferences.creation.customPresets[0].prompt, "晨雾中的山谷");
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        await page.locator('[data-node-id="video-one"]').getByRole("button", { name: "放大编辑提示词", exact: true }).click();
        const dialog = page.getByRole("dialog").filter({ has: page.getByRole("textbox", { name: "视频提示词" }) });
        await dialog.getByRole("button", { name: "预设", exact: true }).click();
        await page.locator('input[placeholder="搜索预设或已加入技能"]:visible').last().fill("山谷");
        await page.locator(".canvas-preset-picker-menu:visible .canvas-preset-picker-option").filter({ hasText: "山谷" }).last().click();
        assert.equal(await dialog.getByRole("textbox", { name: "视频提示词" }).inputValue(), "晨雾中的山谷\n晨雾中的山谷");
        await dialog.getByRole("button", { name: "预设", exact: true }).click();
        await page.getByRole("button", { name: "删除预设 山谷", exact: true }).click();
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
            page.getByRole("button", { name: "确认删除", exact: true }).click(),
        ]);
        assert.deepEqual(api.modelWrites.at(-1).preferences.creation.customPresets, []);
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("图片节点记忆设置并可单独恢复新建默认", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const model = { id: "72", name: "测试图片", model_key: "fixture-image", provider: "test", service_type: "image", enabled: true, has_api_key: true, is_default: true,
            runtime_profile: { version: 1, api_format: "openai", protocol: "openai-image", capability_config: { version: 1, image: {
                size: { parameter: "aspect_ratio", values: ["1:1", "9:16", "16:9"], default: "1:1", allowCustom: false },
                quality: { supported: true, values: ["auto", "high"], default: "auto" }, transparentBackground: { supported: true, default: false }, maxOutputs: 4,
            } } } };
        const api = await installApi(page, { models: [model], modelPreferences: { creation: { image: { ratio: "9:16", quality: "high", count: "2" }, video: { seconds: "10" } } } });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="text-one"]').waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "添加节点", exact: true }).click();
        await page.locator(".canvas-create-menu-surface").getByRole("button", { name: "图片", exact: true }).click();
        await waitForSavedDocument(api, document => document.nodes.some(node => node.type === "image"));
        const created = api.document().nodes.find(node => node.type === "image");
        assert.deepEqual([created.metadata.size, created.metadata.quality, created.metadata.count], ["9:16", "high", 2]);
        const composer = page.locator(".canvas-node-composer");
        await composer.getByRole("button", { name: /^高级设置/ }).click();
        const settings = page.locator(".canvas-image-settings-popover:visible");
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.request().postDataJSON()?.preferences?.creation?.image?.count === "3", { timeout: 6000 }),
            settings.getByRole("button", { name: "3", exact: true }).click(),
        ]);
        await waitForSavedDocument(api, document => document.nodes.find(node => node.id === created.id)?.metadata?.count === 3);
        const beforeReset = structuredClone(api.document().nodes.find(node => node.id === created.id).metadata);
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && !response.request().postDataJSON()?.preferences?.creation?.image, { timeout: 6000 }),
            settings.getByRole("button", { name: "恢复新建默认", exact: true }).click(),
        ]);
        assert.deepEqual(api.modelWrites.at(-1).preferences.creation.video, { seconds: "10" });
        assert.deepEqual(api.document().nodes.find(node => node.id === created.id).metadata, beforeReset);
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("Config 提示词在原光标处应用个人预设并保留素材引用", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const nodes = [initial.nodes[0], { id: "config-one", type: "config", title: "配置", position: { x: 720, y: 160 }, width: 400, height: 350, metadata: { generationMode: "image", composerContent: "前@[node:text-one] 后", status: "idle" } }];
        const api = await installApi(page, { nodes, modelPreferences: { creation: { customPresets: [{ id: "p1", name: "晨雾", prompt: "晨雾", modes: ["image"] }] } } });
        api.document().connections = [{ id: "edge-1", fromNodeId: "text-one", toNodeId: "config-one" }];
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        const config = page.locator('[data-node-id="config-one"]');
        await config.getByRole("button", { name: /组装提示词/ }).click({ timeout: 60000 });
        const composer = page.locator(".canvas-config-composer");
        const editor = composer.locator('[contenteditable="true"]');
        await editor.waitFor();
        await editor.evaluate(element => { element.focus(); const range = document.createRange(); range.setStart(element.firstChild, 1); range.collapse(true); const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range); });
        assert.deepEqual(await editor.evaluate(() => ({ text: window.getSelection().anchorNode.textContent, offset: window.getSelection().anchorOffset })), { text: "前", offset: 1 });
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        await page.locator('input[placeholder="搜索预设或已加入技能"]:visible').fill("晨雾");
        await page.getByRole("button", { name: /晨雾.*我的预设/ }).click();
        await waitForSavedDocument(api, document => document.nodes.find(node => node.id === "config-one")?.metadata?.composerContent?.includes("晨雾"));
        assert.equal(api.document().nodes.find(node => node.id === "config-one").metadata.composerContent, "前晨雾 @文本1 后");
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("个人预设超出账号偏好容量时在面板中显示保存失败", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        await installApi(page, { enforcePreferenceLimit: true, nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "大".repeat(22000) } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 }, timeout: 60000 });
        const composer = page.locator(".canvas-node-composer");
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.status() === 422),
            page.getByRole("button", { name: "保存当前提示词为预设" }).click(),
        ]);
        await page.locator(".canvas-preset-picker-menu:visible").getByRole("alert").filter({ hasText: "偏好未保存" }).waitFor({ state: "visible" });
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        await composer.getByRole("alert").filter({ hasText: "偏好未保存" }).waitFor({ state: "visible" });
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("直接切换模型冲突后保留草稿，明确确认才重读并恢复保存", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve("../../.runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const models = [
            { id: "71", connection_id: "31", connection_name: "供应商甲", name: "通用模型", model_key: "video-a", provider: "test", service_type: "video", enabled: true, has_api_key: true, is_default: true },
            { id: "72", connection_id: "32", connection_name: "供应商乙", name: "通用模型", model_key: "video-b", provider: "test", service_type: "video", enabled: true, has_api_key: true },
        ];
        const api = await installApi(page, { models, rejectModelPreferencesOnce: true, nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "镜头" } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="video-one"]').waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 }, timeout: 60000 });
        const composer = page.locator(".canvas-node-composer");
        const chooseSecondModel = async () => {
            await composer.locator('.canvas-composer-model-picker[aria-haspopup="menu"]').click();
            const first = page.getByRole("menuitem", { name: /供应商甲/ });
            const second = page.getByRole("menuitem", { name: /供应商乙/ });
            await first.waitFor();
            assert.equal(await page.getByRole("menuitemradio").count(), 0);
            const menuPosition = () => second.evaluate(node => {
                const popup = node.closest(".ant-popover");
                return [popup.offsetLeft, popup.offsetTop];
            });
            const before = await menuPosition();
            await first.hover();
            await page.getByRole("menuitemradio", { name: /通用模型.*video-a/ }).waitFor();
            await second.hover();
            const model = page.getByRole("menuitemradio", { name: /通用模型.*video-b/ });
            await model.waitFor();
            await page.getByRole("menu", { name: "供应商甲", exact: true }).waitFor({ state: "hidden" });
            assert.deepEqual(await menuPosition(), before);
            if (!api.modelWrites.length) await page.screenshot({ path: resolve("../../.runtime/browser/canvas-provider-model-menu-1440.png"), animations: "disabled" });
            const box = await model.boundingBox();
            const anchor = await second.boundingBox();
            assert.ok(box.x >= anchor.x + anchor.width, JSON.stringify({ anchor, model: box }));
            await page.mouse.move(box.x + 4, anchor.y + anchor.height / 2, { steps: 12 });
            assert.equal(await second.getAttribute("aria-expanded"), "true");
            await model.click();
        };
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.status() === 409),
            chooseSecondModel(),
        ]);
        const error = composer.getByRole("alert").filter({ hasText: "偏好未保存" });
        await error.waitFor({ state: "visible", timeout: 6000 });
        await error.getByRole("button", { name: "重新读取服务端设置", exact: true }).click();
        await page.getByText(/丢弃尚未保存的本地更改/).waitFor();
        await page.screenshot({ path: resolve("../../.runtime/browser/canvas-preferences-conflict-1440.png"), animations: "disabled" });
        await page.getByRole("button", { name: /取\s*消/ }).click();
        assert.equal(api.modelWrites.length, 1);
        await error.getByRole("button", { name: "重新读取服务端设置", exact: true }).click();
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "GET" && response.ok()),
            page.getByRole("button", { name: "确认重读", exact: true }).click(),
        ]);
        await error.waitFor({ state: "hidden" });
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
            chooseSecondModel(),
        ]);
        assert.equal(api.modelWrites.length, 2);
        assert.equal(api.modelWrites[1].expected_row_version, "1");
        assert.equal(api.modelWrites[1].preferences.creation.video.model, "host-72::video-b");
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("暂时保存失败可直接重试并保留个人预设草稿", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const api = await installApi(page, { failModelPreferencesOnce: true, nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "重试保存的晨雾" } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 }, timeout: 60000 });
        const composer = page.locator(".canvas-node-composer");
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.status() === 503),
            page.getByRole("button", { name: "保存当前提示词为预设" }).click(),
        ]);
        await composer.getByRole("button", { name: "预设", exact: true }).click();
        const error = composer.getByRole("alert").filter({ hasText: "偏好未保存" });
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.request().method() === "PUT" && response.ok()),
            error.getByRole("button", { name: "重新保存", exact: true }).click(),
        ]);
        assert.equal(api.modelWrites.at(-1).preferences.creation.customPresets[0].prompt, "重试保存的晨雾");
        await error.waitFor({ state: "hidden" });
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("只读画布键盘访问不会写入个人预设", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve("../../.runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const api = await installApi(page, { nodes: [{ id: "config-one", type: "config", title: "配置", position: { x: 300, y: 150 }, width: 420, height: 350, metadata: { generationMode: "image", composerContent: "只读提示词", status: "idle" } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas?readonly=1`);
        await page.locator('[data-node-id="config-one"]').waitFor({ timeout: 60000 });
        const originalNodes = structuredClone(api.document().nodes);
        const tabTo = async selector => {
            for (let i = 0; i < 100; i++) {
                if (await page.evaluate(value => document.activeElement?.matches(value), selector)) return true;
                await page.keyboard.press("Tab");
            }
            return false;
        };
        assert.equal(await tabTo(".canvas-config-prompt-button"), true);
        await page.keyboard.press("Enter");
        const composer = page.locator(".canvas-config-composer");
        await composer.waitFor();
        const editor = composer.locator(".canvas-config-composer-editor > [contenteditable]");
        const originalDisplay = await editor.innerText();
        const reachedEditor = await tabTo('.canvas-config-composer [contenteditable="true"]');
        if (reachedEditor) {
            await page.keyboard.press("Control+A");
            await page.keyboard.insertText("不应写入的内容");
        }
        const reachedPreset = await tabTo('.canvas-config-composer button[aria-label="预设"]');
        if (reachedPreset) {
            await page.keyboard.press("Enter");
            const reachedSave = await tabTo('button[aria-label="保存当前提示词为预设"]');
            if (reachedSave) await page.keyboard.press("Enter");
            await page.waitForTimeout(700);
        }
        await page.screenshot({ path: resolve("../../.runtime/browser/canvas-readonly-keyboard-1440.png"), animations: "disabled" });
        await page.waitForTimeout(1200);
        assert.equal(api.commits.length, 0, "只读配置不能提交画布文档");
        assert.deepEqual(api.document().nodes, originalNodes);
        assert.equal(await editor.innerText(), originalDisplay);
        assert.equal(api.modelWrites.length, 0, "只读画布不能通过键盘保存个人预设");
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("画布切到只读后键盘选择模型及参数不能写入账号默认值", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const models = [
            { id: "71", name: "模型甲", model_key: "video-a", provider: "test", service_type: "video", enabled: true, has_api_key: true, is_default: true },
            { id: "72", name: "模型乙", model_key: "video-b", provider: "test", service_type: "video", enabled: true, has_api_key: true },
        ];
        const api = await installApi(page, { models, modelPreferences: { creation: { video: { ratio: "9:16" } } }, nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "镜头" } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await page.locator('[data-node-id="video-one"]').waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 } });
        await page.evaluate(() => { history.pushState({}, "", `${location.pathname}?readonly=1`); window.dispatchEvent(new PopStateEvent("popstate")); });
        await page.locator('[data-canvas-readonly="true"]').waitFor();
        const composer = page.locator(".canvas-node-composer");
        const originalNodes = structuredClone(api.document().nodes);
        assert.equal(await composer.getByRole("button", { name: "预设", exact: true }).count(), 0);
        const prompt = composer.getByRole("textbox", { name: "视频提示词", exact: true });
        await prompt.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.insertText("不应改写的视频提示词");
        const tabTo = async selector => {
            for (let i = 0; i < 100; i++) {
                if (await page.evaluate(value => document.activeElement?.matches(value), selector)) return true;
                await page.keyboard.press("Tab");
            }
            return false;
        };
        assert.equal(await tabTo('.canvas-node-composer .canvas-composer-model-picker[aria-haspopup="menu"]'), false);
        const reachedSettings = await tabTo('.canvas-node-composer button[aria-label^="高级设置"]');
        if (reachedSettings) {
            await page.keyboard.press("Enter");
            const reset = page.getByRole("button", { name: "恢复新建默认", exact: true });
            await reset.waitFor();
            assert.equal(await reset.isDisabled(), true);
            const ratio = page.locator('.canvas-image-settings-popover button').filter({ hasText: "16:9" });
            await ratio.focus();
            await page.keyboard.press("Enter");
            assert.equal(await tabTo('button[title^="仅重置之后新建节点"]'), false);
        }
        await page.waitForTimeout(1200);
        assert.equal(api.commits.length, 0, "只读媒体面板不能提交画布文档");
        assert.deepEqual(api.document().nodes, originalNodes);
        assert.equal(await prompt.inputValue(), "镜头");
        assert.equal(api.modelWrites.length, 0);
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("只读 Config 节点不能切换模式或生成，仍能查看提示词", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve("../../.runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const readOnly of [true, false]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const model = { id: "71", name: "图片模型", model_key: "image-a", provider: "test", service_type: "image", enabled: true, has_api_key: true, is_default: true };
            const api = await installApi(page, { models: [model], nodes: [{ id: "config-one", type: "config", title: "配置", position: { x: 300, y: 150 }, width: 480, height: 520, metadata: { generationMode: "image", workflowProvider: "model", composerContent: "只读提示词", status: "idle" } }] });
            const original = structuredClone(api.document().nodes);
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas${readOnly ? "?readonly=1" : ""}`);
            const panel = page.locator('[data-node-id="config-one"] .canvas-config-node-panel');
            await panel.waitFor({ timeout: 60000 });
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            const mode = panel.locator('.canvas-config-mode[role="radiogroup"]');
            const videoMode = mode.locator("label").filter({ hasText: "视频" }).locator("input");
            await videoMode.evaluate(element => element.focus());
            const modeFocused = await videoMode.evaluate(element => document.activeElement === element);
            if (modeFocused) await page.keyboard.press("Space");
            if (readOnly) {
                const generate = panel.getByRole("button", { name: /开始生成/ });
                await generate.evaluate(element => element.focus());
                if (await generate.evaluate(element => document.activeElement === element)) await page.keyboard.press("Enter");
                await page.waitForTimeout(1500);
                assert.equal(api.commits.length, 0, "只读 Config 节点不能切换模式或生成");
                assert.deepEqual(api.document().nodes, original);
                assert.equal(await generate.isDisabled(), true);
                await page.screenshot({ path: resolve("../../.runtime/browser/canvas-readonly-config-1440.png"), animations: "disabled" });
                await panel.locator(".canvas-config-prompt-button").focus();
                await page.keyboard.press("Enter");
                const editor = page.locator(".canvas-config-composer-editor > [contenteditable]");
                await editor.waitFor();
                assert.equal(await editor.innerText(), "只读提示词");
            } else {
                assert.equal(modeFocused, true, "可编辑模式应能聚焦模式控件");
                assert.equal(await videoMode.isChecked(), true, "空格键应选择视频模式");
                await waitForSavedDocument(api, document => document.nodes[0].metadata.generationMode === "video");
            }
            await context.close();
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("只读 RunningHub 节点的工作流和参数不能通过键盘修改", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const workflow = (id, name, workflowId) => ({ id, name, model_key: workflowId, provider: "runninghub", service_type: "image", enabled: true, has_api_key: true,
            runtime_profile: { protocol: "runninghub-workflow-image", runninghub_workflow: { kind: "workflow", workflow_id: workflowId, title: name, fields: [{ nodeId: "1", fieldName: "cfg", label: "权重", fieldType: "NUMBER", fieldValue: 7, min: 0, max: 20, step: 1 }] } } });
        const api = await installApi(page, { models: [workflow("71", "工作流甲", "workflow-17"), workflow("72", "工作流乙", "workflow-18")], nodes: [{ id: "config-one", type: "config", title: "配置", position: { x: 300, y: 150 }, width: 480, height: 600, metadata: { generationMode: "image", workflowProvider: "runninghub", runningHubWorkflowId: "workflow-17", runningHubWorkflowKind: "workflow", runningHubModelId: "71", workflowParameters: { "field:1:cfg": 7 }, composerContent: "已有提示词", status: "idle" } }] });
        const original = structuredClone(api.document().nodes);
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        const panel = page.locator('[data-node-id="config-one"] .canvas-config-node-panel');
        const parameter = panel.getByLabel("权重");
        await parameter.waitFor({ timeout: 60000 });
        const select = panel.locator('.canvas-compact-control input[role="combobox"]');
        await select.focus();
        await page.keyboard.press("Enter");
        await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').waitFor();
        await page.evaluate(() => { history.pushState({}, "", `${location.pathname}?readonly=1`); window.dispatchEvent(new PopStateEvent("popstate")); });
        await page.locator('[data-canvas-readonly="true"]').waitFor();
        await page.keyboard.press("ArrowDown");
        await page.keyboard.press("Enter");
        assert.equal(await select.isDisabled(), true);
        await parameter.evaluate(element => element.focus());
        if (await parameter.evaluate(element => document.activeElement === element)) {
            await page.keyboard.press("Control+A");
            await page.keyboard.insertText("12");
            await page.keyboard.press("Tab");
        }
        await page.waitForTimeout(1500);
        assert.equal(api.commits.length, 0, "切换只读后工作流和参数不能写入文档");
        assert.deepEqual(api.document().nodes, original);
        assert.equal(await parameter.isDisabled(), true);
        assert.equal(await parameter.inputValue(), "7");
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("只读 RunningHub 节点挂载不自动写入工作流，编辑时仍会初始化", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const readOnly of [true, false]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const model = { id: "71", name: "工作流甲", model_key: "workflow-17", provider: "runninghub", service_type: "image", enabled: true, has_api_key: true,
                runtime_profile: { protocol: "runninghub-workflow-image", runninghub_workflow: { kind: "workflow", workflow_id: "workflow-17", title: "工作流甲" } } };
            const api = await installApi(page, { models: [model], nodes: [{ id: "config-one", type: "config", title: "配置", position: { x: 300, y: 150 }, width: 480, height: 520, metadata: { generationMode: "image", workflowProvider: "runninghub", composerContent: "已有提示词", status: "idle" } }] });
            const original = structuredClone(api.document().nodes);
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas${readOnly ? "?readonly=1" : ""}`);
            await page.waitForFunction(async () => {
                const { useConfigStore } = await import("/canvas-app/src/stores/use-config-store.ts");
                return useConfigStore.getState().config.runningHub.workflows.length === 1;
            }, null, { timeout: 60000 });
            await page.locator('[data-node-id="config-one"] .canvas-config-node-panel').waitFor();
            if (readOnly) {
                await page.waitForTimeout(1500);
                assert.equal(api.commits.length, 0, "只读挂载不能自动选择工作流并提交文档");
                assert.deepEqual(api.document().nodes, original);
            } else {
                await waitForSavedDocument(api, document => document.nodes[0].metadata.runningHubWorkflowId === "workflow-17");
            }
            await context.close();
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("只读画布打开旧式引用不提交，编辑画布仍规范化", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const readOnly of [true, false]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const api = await installApi(page, { nodes: [initial.nodes[0], { id: "config-one", type: "config", title: "配置", position: { x: 750, y: 150 }, width: 480, height: 390, metadata: { generationMode: "image", composerContent: "只读@[node:text-one] 后", status: "idle" } }] });
            api.document().connections = [{ id: "edge-1", fromNodeId: "text-one", toNodeId: "config-one" }];
            const original = structuredClone(api.document().nodes);
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas${readOnly ? "?readonly=1" : ""}`);
            await page.locator('[data-node-id="config-one"]').waitFor({ timeout: 60000 });
            if (readOnly) {
                await page.waitForTimeout(1600);
                assert.equal(api.commits.length, 0, "只读打开不能规范化并提交文档");
                assert.deepEqual(api.document().nodes, original);
                assert.equal(api.modelWrites.length, 0);
            } else {
                await waitForSavedDocument(api, document => document.nodes.find(node => node.id === "config-one")?.metadata?.composerContent === "只读@文本1 后");
            }
            await context.close();
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("个人预设与参数面板在桌面宽度可见", { timeout: 180000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve("../../.runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const [width, height] of [[1280, 800], [1440, 900], [1920, 1080]]) {
            const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const presets = [{ id: "p1", name: "晨雾中的山谷", prompt: "清晨薄雾笼罩山谷，镜头缓慢推进", modes: ["video"] }, { id: "p2", name: "人物近景", prompt: "人物看向窗外，柔和侧光", modes: ["video"] }];
            await installApi(page, { modelPreferences: { creation: { customPresets: presets, video: { ratio: "16:9" } } }, nodes: [{ id: "video-one", type: "video", title: "视频", position: { x: 300, y: 150 }, width: 400, height: 225, metadata: { nodeRole: "generator", status: "idle", prompt: "晨雾中的山谷" } }] });
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
            await page.locator('[data-node-id="video-one"]').waitFor({ timeout: 60000 });
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            await page.locator('[data-node-id="video-one"]').click({ position: { x: 180, y: 8 } });
            const composer = page.locator(".canvas-node-composer");
            await composer.getByRole("button", { name: "预设", exact: true }).click();
            await page.getByRole("button", { name: /晨雾中的山谷.*我的预设/ }).waitFor();
            await page.screenshot({ path: resolve(`../../.runtime/browser/canvas-presets-${width}.png`), animations: "disabled" });
            await composer.getByRole("button", { name: "预设", exact: true }).click();
            await composer.getByRole("button", { name: /^高级设置/ }).click();
            await page.getByRole("button", { name: "恢复新建默认", exact: true }).waitFor();
            await page.screenshot({ path: resolve(`../../.runtime/browser/canvas-creation-settings-${width}.png`), animations: "disabled" });
            await context.close();
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("图片拖线新建 Script 后保存上下文并传递给分镜目标", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
        const api = await installApi(page, { nodes: [{ id: "image-source", type: "image", title: "参考图", position: { x: 200, y: 200 }, width: 220, height: 140, metadata: { content: "/api/v1/canvas-runtime/resources/501/file", storageKey: "resource:501", mimeType: "image/png", status: "success" } }], route: async (route, path) => {
            if (path === "/canvas-runtime/resources/501/file") await route.fulfill({ contentType: "image/png", body: image });
            else if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(route.request().postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
            else return false;
            return true;
        } });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        const source = page.locator('[data-node-id="image-source"]');
        await source.waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await source.hover();
        const pin = source.getByRole("button", { name: /^输出连接点，/ });
        const bounds = await pin.boundingBox();
        await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
        await page.mouse.down();
        await page.mouse.move(bounds.x + bounds.width / 2 + 240, bounds.y + bounds.height / 2 + 70, { steps: 8 });
        await page.mouse.up();
        await page.locator("[data-connection-create-menu]").getByRole("button", { name: "脚本", exact: true }).click();
        await waitForSavedDocument(api, document => document.nodes.some(node => node.type === "script")).catch(async error => { throw new Error(`${error.message}\n${JSON.stringify({ nodes: api.document().nodes.map(item => item.id), visibleNodes: await page.locator("[data-node-id]").evaluateAll(items => items.map(item => item.getAttribute("data-node-id"))), missing: [...api.unimplemented], body: (await page.locator("body").innerText()).slice(-1500) })}`, { cause: error }); });
        const script = api.document().nodes.find(node => node.type === "script");
        const edge = api.document().connections.find(item => item.fromNodeId === "image-source" && item.toNodeId === script.id);
        assert.equal(edge?.toHandleId, "storyboard:context");
        assert.deepEqual(script.metadata.storyboard.referenceNodeIds, ["image-source"]);
        await page.reload();
        const reopened = page.locator(`[data-node-id="${script.id}"]`);
        await reopened.waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await reopened.getByRole("button", { name: "全屏编辑", exact: true }).click();
        const editor = page.getByRole("dialog", { name: "分镜脚本" });
        await editor.getByText("画面描述", { exact: true }).click();
        for (const field of await editor.getByPlaceholder("填写画面描述").all()) await field.fill("山谷晨雾");
        await editor.getByRole("button", { name: "Close" }).click();
        await reopened.getByRole("button", { name: "更多操作", exact: true }).click();
        await page.getByRole("menuitem", { name: /创建.*图片节点/ }).click();
        await waitForSavedDocument(api, document => document.nodes.some(node => node.type === "image" && node.id !== "image-source"));
        const targetImage = api.document().nodes.find(node => node.type === "image" && node.id !== "image-source");
        assert.ok(api.document().connections.some(item => item.fromNodeId === "image-source" && item.toNodeId === targetImage.id && item.relation === "storyboard-asset-reference"));
        await reopened.getByRole("button", { name: "更多操作", exact: true }).click();
        await page.getByRole("menuitem", { name: /创建.*视频节点/ }).click();
        await waitForSavedDocument(api, document => document.nodes.some(node => node.type === "video"));
        const video = api.document().nodes.find(node => node.type === "video");
        assert.ok(api.document().connections.some(item => item.fromNodeId === "image-source" && item.toNodeId === video.id && item.relation === "storyboard-asset-reference"));
        await context.close();
    } finally { await browser?.close(); await server?.close(); }
});

test("画布滚轮偏好可切换并在重载后由账号设置恢复", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4189";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4189, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const api = await installApi(page);
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.locator('[data-node-id="text-one"]').waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        const appearance = page.getByRole("dialog", { name: "画布外观" });
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/workspace/model-config")
                && response.request().method() === "PUT" && response.request().postDataJSON()?.preferences?.wheelBehavior === "pan" && response.ok()),
            appearance.locator("label.ant-segmented-item").filter({ hasText: /^平移$/ }).click(),
        ]);
        assert.equal(await appearance.getByRole("radio", { name: "平移", exact: true }).isChecked(), true);
        await appearance.locator("label.ant-segmented-item-selected").filter({ hasText: /^平移$/ }).waitFor();
        const assertWheelContrast = async () => {
            for (const name of ["自动", "缩放", "平移"]) {
                const contrast = await appearance.locator('[aria-label="滚轮操作"] label.ant-segmented-item').filter({ hasText: new RegExp(`^${name}$`) }).evaluate(label => {
                    const rgb = value => {
                        const channels = value.match(/[\d.]+/g)?.map(Number) || [0, 0, 0, 0];
                        return [channels[0], channels[1], channels[2], channels[3] ?? 1];
                    };
                    const text = label.querySelector(".ant-segmented-item-label > span") || label.querySelector(".ant-segmented-item-label");
                    let background = [0, 0, 0], opacity = 0;
                    for (let element = text; element && opacity < 1; element = element.parentElement) {
                        const [red, green, blue, alpha] = rgb(getComputedStyle(element).backgroundColor);
                        const weight = (1 - opacity) * alpha;
                        background = background.map((value, index) => value + weight * [red, green, blue][index]);
                        opacity += weight;
                    }
                    const [red, green, blue, alpha] = rgb(getComputedStyle(text).color);
                    const foreground = [red, green, blue].map((value, index) => value * alpha + background[index] * (1 - alpha));
                    const luminance = colors => colors.map(value => value / 255).map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
                    const values = [luminance(foreground), luminance(background)].sort((left, right) => right - left);
                    return (values[0] + 0.05) / (values[1] + 0.05);
                });
                assert.ok(contrast >= 4.5, `${name} 的文本对比度 ${contrast.toFixed(2)} 低于 4.5`);
            }
        };
        await assertWheelContrast();
        await page.screenshot({ path: resolve(".runtime/browser/canvas-wheel-settings.png") });
        assert.ok(api.modelWrites.some(value => value.preferences.wheelBehavior === "pan"));
        await page.keyboard.press("Escape");
        const before = await page.locator('[data-node-id="text-one"]').boundingBox();
        assert.ok(before);
        await page.mouse.move(1000, 300);
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/viewport") && response.ok()),
            page.mouse.wheel(0, 100),
        ]);
        const after = await page.locator('[data-node-id="text-one"]').boundingBox();
        assert.ok(after && Math.abs(after.y - before.y + 100) < 1);
        assert.equal(api.document().viewport.k, 1);
        await page.reload();
        await page.locator('[data-node-id="text-one"]').waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        assert.equal(await appearance.getByRole("radio", { name: "平移", exact: true }).isChecked(), true);
        await page.setViewportSize({ width: 1280, height: 800 });
        await Promise.all([
            page.waitForResponse(response => response.url().endsWith("/view-preferences")
                && response.request().postDataJSON()?.preferences?.appearance?.mode === "light" && response.ok()),
            page.getByRole("button", { name: "切换到浅色主题", exact: true }).click(),
        ]);
        assert.equal(await appearance.getByRole("radio", { name: "平移", exact: true }).isChecked(), true);
        await assertWheelContrast();
        await page.screenshot({ path: resolve(".runtime/browser/canvas-wheel-settings-light.png") });
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("助手来源链接定位远处节点，缺失来源保留画布且不修改作品", { timeout: 180000 }, async () => {
    const baseUrl = "http://127.0.0.1:4182";
    const server = await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const width of [1440, 1280]) {
            for (const source of ["far-node", "missing-node", ""]) {
                const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
                try {
                    await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
                    const page = await context.newPage(), errors = [];
                    page.on("pageerror", error => errors.push(error.message));
                    const nodes = [initial.nodes[0], { ...initial.nodes[0], id: "far-node", title: "远处参考", position: { x: 8000, y: 6000 }, metadata: { content: "仅定位，不改正文" } }];
                    const api = await installApi(page, { nodes });
                    await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas${source ? `?node=${source}` : ""}`);
                    if (source === "missing-node") {
                        const notice = page.getByRole("dialog", { name: "引用来源已移除", exact: true });
                        await notice.getByText("引用来源节点已移除，仍可查看原画布。", { exact: true }).waitFor();
                        await notice.getByRole("button", { name: "返回画布", exact: true }).press("Enter");
                        await notice.waitFor({ state: "hidden" });
                    }
                    await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor({ timeout: 60000 });
                    if (source === "far-node") {
                        await page.waitForFunction(() => {
                            const node = document.querySelector('[data-node-id="far-node"][data-node-selected="true"]');
                            if (!node) return false;
                            const bounds = node.getBoundingClientRect();
                            const centerX = bounds.x + bounds.width / 2, centerY = bounds.y + bounds.height / 2;
                            return centerX >= 0 && centerX < innerWidth && centerY >= 0 && centerY < innerHeight;
                        }).catch(async error => {
                            await page.screenshot({ path: resolve(`.runtime/browser/canvas-assistant-source-failure-${width}.png`) });
                            const bounds = await page.locator('[data-node-id="far-node"]').boundingBox();
                            throw new Error(`${error.message}\n${JSON.stringify({ width, source, bounds })}`, { cause: error });
                        });
                        await page.screenshot({ path: resolve(`.runtime/browser/canvas-assistant-source-${width}.png`) });
                    } else {
                        await page.locator('[data-node-id="text-one"]').waitFor();
                        assert.equal(await page.locator('[data-node-selected="true"]').count(), 0);
                    }
                    assert.deepEqual(api.document().nodes, nodes, "来源定位必须保留节点坐标及正文");
                    assert.deepEqual(api.document().connections, []);
                    assert.equal(api.commits.length, 0, "来源定位不得提交业务文档");
                    assert.deepEqual([...api.unimplemented], []);
                    assert.deepEqual(errors, []);
                } finally { await context.close(); }
            }
        }
    } finally { await browser?.close(); await server.close(); }
});

test("视频生成六图参考可提交，准入失败可见且保留已有作品和草稿", { timeout: 180000 }, async () => {
    const baseUrl = "http://127.0.0.1:4182";
    const server = await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const [width, rejectsReferences] of [1440, 1280].flatMap(width => [[width, true], [width, false]])) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const errors = [];
            const submitted = [];
            page.on("pageerror", error => errors.push(error.message));
            const defaults = { version: 1, video: {
                references: { maxImages: 9 }, duration: { selection: "enum", values: Array.from({ length: 12 }, (_, i) => i + 4), default: 5 },
                ratios: ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"], defaultRatio: "16:9",
                resolutions: ["720p", "480p"], defaultResolution: "720p",
                operations: ["text_to_video", "image_to_video", "reference_to_video"], defaultOperation: "text_to_video",
            } };
            const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
            const nodes = Array.from({ length: 6 }, (_, i) => ({ id: `image-${i}`, type: "image", title: `参考图${i + 1}`, position: { x: -1000, y: i * 200 }, width: 160, height: 90,
                metadata: { content: `/api/v1/canvas-runtime/resources/${501 + i}/file`, storageKey: `resource:${501 + i}`, width: 160, height: 90, mimeType: "image/png", status: "success" } }));
            const model = "host-71::seedance-2.0-mini";
            const originalContent = "/api/v1/canvas-runtime/resources/600/file";
            nodes.push({ id: "video-target", type: "video", title: "视频生成测试", position: { x: -140, y: -250 }, width: 280, height: 158,
                metadata: { model, seconds: "15", size: "16:9", vquality: "480p", prompt: "保留六张参考图生成视频", composerContent: "保留六张参考图生成视频",
                    ...(rejectsReferences ? { content: originalContent, storageKey: "resource:600", resultOrigin: "generated", status: "success" } : { nodeRole: "generator", status: "idle", errorDetails: "此前校验失败" }) } });
            const savedModel = { id: "71", name: "已配置视频", model_key: "seedance-2.0-mini", provider: "modelhub", service_type: "video", enabled: true, has_api_key: true, is_default: true,
                runtime_profile: rejectsReferences ? { version: 1, api_format: "openai", protocol: "openai-videos", capability_config: { ...defaults, video: { ...defaults.video, operations: ["text_to_video", "image_to_video"] } } } : null,
                default_capability_config: defaults };
            const taskCreatedAt = new Date().toISOString();
            const api = await installApi(page, { nodes, models: [savedModel], route: async (route, path) => {
                const request = route.request();
                if (path.endsWith("/my-document")) return false;
                if (path === "/canvas-runtime/resources/normalize") await route.fulfill({ json: { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} } });
                else if (/^\/canvas-runtime\/resources\/\d+\/file$/.test(path)) await route.fulfill({ contentType: "image/png", body: image });
                else if (/^\/canvas-runtime\/resources\/\d+$/.test(path)) await route.fulfill({ json: { id: path.split("/").at(-1), userId: "111", kind: "image", status: "ready", provider: "minio", mimeType: "image/png", size: image.length, width: 160, height: 90 } });
                else if (path === "/canvas-runtime/tasks" && request.method() === "POST") {
                    submitted.push(request.postDataJSON());
                    await route.fulfill({ status: 202, json: { id: "881", projectId: "parity-canvas", type: "canvas_video", status: "queued", operation: "reference_to_video", prompt: "保留六张参考图生成视频", createdAt: taskCreatedAt } });
                } else if (path === "/canvas-runtime/tasks/881") await route.fulfill({ json: { id: "881", projectId: "parity-canvas", type: "canvas_video", status: "running", operation: "reference_to_video", prompt: "保留六张参考图生成视频", createdAt: taskCreatedAt } });
                else return false;
                return true;
            } });
            // 保留真实入边，让生成上下文和参数校验走原编辑器逻辑。
            api.document().connections = nodes.filter(node => node.type === "image").map(node => ({ id: `edge-${node.id}`, fromNodeId: node.id, toNodeId: "video-target" }));
            try {
                await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
                const video = page.locator('[data-node-id="video-target"]');
                await video.waitFor({ timeout: 60000 });
                // 生成节点可能超出可见画布区域；点击可见区域上缘，避开中心播放按钮。
                const bounds = await video.boundingBox();
                await video.click({ position: { x: Math.min(width - 20, Math.max(20, bounds.x + bounds.width / 2)) - bounds.x, y: Math.max(80, bounds.y + 8) - bounds.y } });
                const composer = page.locator(".canvas-node-composer");
                await composer.waitFor();
                const geometry = () => composer.evaluate(panel => [panel, panel.querySelector('.canvas-node-composer-editor'), panel.querySelector('[role="textbox"]'), panel.querySelector('.canvas-node-composer-footer')].map(el => el.getBoundingClientRect().toJSON()));
                const before = await geometry();
                const taskCreated = rejectsReferences ? null : page.waitForResponse(response => response.url().endsWith("/canvas-runtime/tasks") && response.request().method() === "POST");
                await composer.getByRole("button", { name: "生成", exact: true }).click();
                const alert = composer.getByRole("alert");
                if (rejectsReferences) {
                    await alert.waitFor({ timeout: 10000 });
                    assert.match(await alert.innerText(), /不支持全模态参考/);
                    assert.deepEqual(await geometry(), before);
                    const nodeBox = await video.boundingBox();
                    await page.evaluate(async () => {
                        const { useCanvasStore } = await import("/canvas-app/src/stores/canvas/use-canvas-store.ts");
                        const store = useCanvasStore.getState(), project = store.projects.find(item => item.id === "parity-canvas");
                        const { notifyCanvasRefresh } = await import("/canvas-app/src/services/local-workspace-sync.ts");
                        notifyCanvasRefresh({ ...project, nodes: project.nodes.map(node => node.id === "video-target" ? { ...node, metadata: { ...node.metadata, outputParameterWarning: "实际输出尺寸与请求不一致" } } : node) }, project);
                    });
                    const marker = video.locator('.canvasNotice.isWarning');
                    await marker.waitFor();
                    const markerBox = await marker.boundingBox();
                    assert.deepEqual(await video.boundingBox(), nodeBox);
                    assert.ok(markerBox.y + markerBox.height <= nodeBox.y);
                    assert.deepEqual(await geometry(), before);
                    assert.equal(await composer.getByRole("textbox", { name: "视频提示词", exact: true }).innerText(), "保留六张参考图生成视频");
                    await waitForSavedDocument(api, doc => Boolean(doc.nodes.find(node => node.id === "video-target")?.metadata.errorDetails));
                    const rejected = api.document().nodes.find(node => node.id === "video-target");
                    assert.equal(rejected.metadata.content, originalContent);
                    assert.equal(rejected.metadata.status, "success");
                    assert.equal(submitted.length, 0);
                    await page.screenshot({ path: resolve(`.runtime/browser/video-generation-validation-${width}.png`) });
                    if (width === 1440) {
                        await page.getByRole("button", { name: "画布外观", exact: true }).click();
                        await page.getByRole("button", { name: "切换到浅色主题", exact: true }).click();
                        await page.getByRole("button", { name: "画布外观", exact: true }).click();
                        await page.waitForFunction(() => document.documentElement.style.colorScheme === "light");
                        assert.equal(await page.evaluate(async () => {
                            const { canvasThemes } = await import("/canvas-app/src/lib/canvas-theme.ts");
                            return canvasThemes.light.node.panel === getComputedStyle(document.documentElement).getPropertyValue("--ui-light-raised").trim() && canvasThemes.light.node.panel !== canvasThemes.dark.node.panel;
                        }), true);
                        await page.screenshot({ path: resolve(".runtime/browser/video-generation-light.png") });
                    }
                } else {
                    await page.waitForFunction(() => Boolean(document.querySelector('[data-node-id="video-target"] .animate-spin')), undefined, { timeout: 10000 });
                    await waitForSavedDocument(api, doc => doc.nodes.find(node => node.id === "video-target")?.metadata.status === "loading");
                    await taskCreated;
                    assert.equal(submitted.length, 1);
                    assert.equal(submitted[0].operation, "reference_to_video");
                    assert.equal(submitted[0].logicalModelId, "71");
                    assert.equal(submitted[0].input.referenceImages.length, 6);
                    assert.equal(submitted[0].input.config.videoSeconds, "15");
                    await alert.waitFor({ state: "hidden" });
                    await page.screenshot({ path: resolve(`.runtime/browser/video-generation-loading-${width}.png`) });
                }
                assert.deepEqual(errors, []);
                assert.deepEqual([...api.unimplemented], []);
            } catch (error) {
                await page.screenshot({ path: resolve(`.runtime/browser/video-generation-failure-${width}.png`) }).catch(() => {});
                throw new Error(`${error.message}\n${JSON.stringify({ errors, submitted, unimplemented: [...api.unimplemented], body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
            } finally { await context.close(); }
        }
    } finally { await browser?.close(); await server.close(); }
});

test("补齐方案：生成中删除确认、视频右键删除和个人风格冲突另存", { timeout: 120000 }, async () => {
    const baseUrl = "http://127.0.0.1:4182";
    const server = await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server.listen();
    let browser;
    let page;
    const errors = [];
    const changes = [];
    let cancelCalls = 0;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        page = await context.newPage();
        page.on("pageerror", error => errors.push(error.message));
        const snapshot = { schemaVersion: 1, presetId: "901", sourceProfileId: "901", title: "测试个人风格", description: "冲突测试", tags: [], prompt: "完整画风测试", negativePrompt: "", assets: [], source: "user", revision: 1, executionPolicy: "compatible-fallback" };
        const entity = (id, profile) => ({ id, userId: "111", name: profile.title, description: profile.description, coverUrl: "", tagsJson: "[]", profileJson: JSON.stringify(profile), favorite: false, rowVersion: "1", revision: profile.revision, createdAt: initial.createdAt, updatedAt: initial.updatedAt });
        const profiles = [entity("901", snapshot)];
        const task = { id: "871", projectId: "parity-canvas", type: "canvas_video", operation: "text_to_video", nodeId: "generating-video", status: "running", progress: 20, prompt: "正在生成", provider: "fixture", model: "fixture", createdAt: initial.createdAt, updatedAt: initial.updatedAt };
        const api = await installApi(page, { nodes: [{ ...initial.nodes[0], metadata: { workflowKind: "styleboard" } }, { id: "generating-video", type: "video", title: "正在生成的视频", position: { x: 800, y: 260 }, width: 280, height: 180, metadata: { status: "loading", taskId: "871", taskStatus: "running", prompt: "正在生成" } }], route: async (route, path) => {
            const request = route.request();
            if (path === "/canvas-runtime/tasks/871/cancel") {
                cancelCalls++;
                await route.fulfill({ status: 503, json: { error: { code: "fixture_cancel_failed", message: "测试取消失败" } } });
            } else if (path === "/canvas-runtime/tasks/871") {
                await route.fulfill({ json: task });
            } else if (path === "/canvas-runtime/tasks") {
                await route.fulfill({ json: [task] });
            } else if (path === "/canvas-runtime/style-profiles/preferences") {
                await route.fulfill({ json: { favorites: [], recent: [] } });
            } else if (path === "/canvas-runtime/style-profiles") {
                if (request.method() === "POST") {
                    const input = request.postDataJSON();
                    changes.push({ method: "POST", input });
                    const profile = JSON.parse(input.profileJson);
                    profiles.push(entity("902", { ...profile, presetId: "902", sourceProfileId: "902" }));
                    await route.fulfill({ json: { profile: profiles.at(-1) } });
                } else await route.fulfill({ json: { profiles } });
            } else if (path === "/canvas-runtime/style-profiles/901" && request.method() === "PATCH") {
                const input = request.postDataJSON();
                changes.push({ method: "PATCH", input });
                assert.equal(input.expected_row_version, "1");
                await route.fulfill({ status: 409, json: { error: { code: "canvas_style_conflict", message: "其他会话已修改风格" } } });
            } else return false;
            return true;
        } });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas?libtvChrome=1`);
        const video = page.locator('[data-node-id="generating-video"]');
        await video.waitFor({ timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await video.click({ position: { x: 70, y: 8 } });
        await page.keyboard.press("Delete");
        const confirmation = page.getByRole("dialog").filter({ hasText: "删除正在生成的节点？" });
        await confirmation.waitFor();
        await confirmation.getByText("任务已提交后可能产生费用。", { exact: true }).waitFor();
        await confirmation.getByRole("button", { name: "取消", exact: true }).click();
        await confirmation.waitFor({ state: "hidden" });
        assert.equal(cancelCalls, 0);
        assert.equal(await video.count(), 1);
        await video.click({ button: "right", position: { x: 70, y: 8 } });
        await page.getByRole("button", { name: "删除节点", exact: true }).click();
        await confirmation.getByRole("button", { name: "确认删除", exact: true }).click();
        await video.waitFor({ state: "hidden" });
        await page.getByText("节点已删除，未能取消的任务将继续运行。", { exact: true }).waitFor();
        assert.equal(cancelCalls, 1);
        await waitForSavedDocument(api, doc => !doc.nodes.some(node => node.id === "generating-video"));

        await page.getByRole("button", { name: "关闭提示", exact: true }).click();
        await page.getByRole("button", { name: "选择画风", exact: true }).click();
        const center = page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: "风格中心", exact: true }) });
        await center.waitFor();
        await center.getByRole("button", { name: /^我的风格/ }).click();
        await center.getByRole("button", { name: "编辑风格", exact: true }).click();
        const editor = page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: "风格编辑器", exact: true }) });
        const title = editor.getByPlaceholder("例如：东方志怪 · 工笔暗彩");
        await title.fill("保留的冲突草稿");
        await editor.getByRole("button", { name: "保存到我的风格", exact: true }).click();
        await editor.getByRole("alert").waitFor();
        assert.equal(await title.inputValue(), "保留的冲突草稿");
        await editor.getByRole("button", { name: "另存为新风格", exact: true }).click();
        assert.equal(await title.inputValue(), "保留的冲突草稿");
        await editor.getByRole("button", { name: "保存到我的风格", exact: true }).click();
        await editor.waitFor({ state: "hidden" });
        await center.getByRole("heading", { name: "保留的冲突草稿", exact: true }).waitFor();
        assert.deepEqual(changes.map(change => change.method), ["PATCH", "POST"]);
        assert.equal(JSON.parse(changes[1].input.profileJson).title, "保留的冲突草稿");
        assert.deepEqual(errors, []);
    } catch (error) {
        await page?.screenshot({ path: resolve(".runtime/browser/canvas-alignment-delete-style-failure.png") }).catch(() => {});
        throw new Error(`${error.message}\n${JSON.stringify({ errors, cancelCalls, changes, body: await page?.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally { await browser?.close(); await server.close(); }
});

test("导演台开发期间隐藏快捷入口，新增菜单和已有节点均不能打开", { timeout: 120000 }, async () => {
    const browserBaseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 720 }]) {
            const context = await browser.newContext({ viewport: size, reducedMotion: "reduce" });
            try {
                await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: browserBaseUrl }]);
                const page = await context.newPage();
                const errors = [];
                page.on("pageerror", error => errors.push(error.message));
                const api = await installApi(page, { nodes: [{
                    id: "director-one", type: "director", title: "导演台 1", position: { x: size.width / 2 - 160, y: 260 }, width: 320, height: 320,
                    metadata: { workflowKind: "shot", directorSceneId: "scene-one", directorShotId: "shot-one" },
                }] });
                await page.goto(`${browserBaseUrl}/canvas-app/canvas/parity-canvas?libtvChrome=1`);
                const node = page.locator('[data-node-id="director-one"]');
                await node.waitFor({ state: "visible", timeout: 60000 }).catch(async error => {
                    await page.screenshot({ path: resolve(`.runtime/browser/director-developing-load-failure-${size.width}.png`) });
                    throw new Error(`${error.message}\n浏览器错误：${JSON.stringify(errors)}\n未实现接口：${JSON.stringify([...api.unimplemented])}\n页面内容：${(await page.locator("body").innerText()).slice(0, 2000)}`, { cause: error });
                });
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                const exitFocus = page.getByRole("button", { name: "退出专注模式", exact: true });
                if (await exitFocus.isVisible()) await exitFocus.click();
                await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                const before = structuredClone(api.document());
                assert.equal(await page.locator(".canvas-libtv-director-entry").count(), 0);
                assert.equal(await page.getByRole("button", { name: "打开导演台", exact: true }).count(), 0);
                const nodeEntry = node.getByRole("button", { name: "导演台正在开发", exact: true });
                assert.equal(await nodeEntry.isDisabled(), true);
                await nodeEntry.evaluate(button => button.click());

                const addEntry = page.getByRole("button", { name: "添加节点", exact: true });
                await addEntry.click();
                const menu = page.locator(".canvas-create-menu-surface");
                await menu.waitFor({ state: "visible" });
                const menuEntry = menu.getByRole("button", { name: /^导演台/ });
                assert.equal(await menuEntry.isDisabled(), true);
                assert.match(await menuEntry.textContent(), /正在开发/);
                await menuEntry.evaluate(button => button.click());
                await page.screenshot({ path: resolve(`.runtime/browser/director-developing-menu-${size.width}.png`) });
                await addEntry.click();
                await menu.waitFor({ state: "hidden" });

                const viewport = await page.locator("[data-canvas-viewport]").boundingBox();
                await page.mouse.click(viewport.x + 12, viewport.y + 50, { button: "right" });
                await page.locator("[data-canvas-context-menu]").getByRole("button", { name: "添加节点", exact: true }).click();
                await menu.waitFor({ state: "visible" });
                assert.equal(await menuEntry.isDisabled(), true);
                assert.match(await menuEntry.textContent(), /正在开发/);
                await menuEntry.evaluate(button => button.click());
                assert.equal(await page.locator("[data-director-workbench='true']").count(), 0);
                assert.equal(await page.locator("[data-node-id]").count(), 1);
                assert.deepEqual(api.document().nodes, before.nodes);
                assert.deepEqual(api.document().directorScenes, before.directorScenes);
                assert.deepEqual(errors, []);
                assert.deepEqual([...api.unimplemented], []);
            } finally {
                await context.close();
            }
        }
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("图形视口预览不重复测量容器，窗口缩放后选区与DPR保持对齐", { timeout: 120000 }, async () => {
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const browserBaseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const deviceScaleFactor of [1, 2]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor, colorScheme: "dark", reducedMotion: "no-preference" });
            try {
                await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: browserBaseUrl }]);
                const page = await context.newPage();
                const errors = [];
                page.on("pageerror", error => errors.push(error.message));
                const api = await installApi(page, { nodes: [
                    { ...initial.nodes[0], width: 160, height: 180 },
                    { ...initial.nodes[0], id: "text-two", title: "第二文字节点", position: { x: 620, y: 260 }, width: 160, height: 180 },
                ] });
                await page.addInitScript(() => {
                    window.__graphicsPreview = { calls: 0, reads: 0, viewports: [] };
                    let inPreview = false;
                    const dispatch = EventTarget.prototype.dispatchEvent;
                    EventTarget.prototype.dispatchEvent = function (event) {
                        const previous = inPreview;
                        if (event.type === "canvas:graphics-viewport-preview") {
                            inPreview = true;
                            window.__graphicsPreview.calls++;
                            window.__graphicsPreview.viewports.push({ ...event.detail });
                        }
                        try { return dispatch.call(this, event); }
                        finally { inPreview = previous; }
                    };
                    const bounds = Element.prototype.getBoundingClientRect;
                    Element.prototype.getBoundingClientRect = function () {
                        if (inPreview && (this.hasAttribute("data-canvas-viewport") || this.hasAttribute("data-node-id"))) window.__graphicsPreview.reads++;
                        return bounds.call(this);
                    };
                });
                await page.goto(`${browserBaseUrl}/canvas-app/canvas/parity-canvas`);
                const node = page.locator('[data-node-id="text-one"]');
                await node.waitFor({ state: "visible" });
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                await page.waitForFunction(() => {
                    const container = document.querySelector("[data-canvas-viewport]");
                    const bounds = document.querySelector('[data-node-id="text-one"]').getBoundingClientRect();
                    return !container.dataset.canvasViewportInteracting && bounds.left >= 0 && bounds.right <= innerWidth && bounds.bottom <= innerHeight - 200;
                });
                await node.locator(".canvas-node-external-header > div > svg").click();
                const panel = page.locator("[data-canvas-node-panel]");
                await panel.waitFor({ state: "visible" });
                const panelBefore = await panel.boundingBox();
                const nodeBefore = await node.boundingBox();
                const before = await page.evaluate(() => ({ ...window.__graphicsPreview }));
                const panBounds = await page.locator("[data-canvas-viewport]").boundingBox();
                const panStart = { x: panBounds.x + panBounds.width - 80, y: panBounds.y + panBounds.height - 140 };
                await page.mouse.move(panStart.x, panStart.y);
                await page.keyboard.down("Space");
                await page.mouse.down();
                for (let step = 1; step <= 12; step++) {
                    await page.mouse.move(panStart.x - step * 3, panStart.y - step * 2);
                    await page.evaluate(() => new Promise(requestAnimationFrame));
                }
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                const panelAfter = await panel.boundingBox();
                const nodeAfter = await node.boundingBox();
                for (const coordinate of ["x", "y"]) {
                    assert.ok(Math.abs((panelAfter[coordinate] - panelBefore[coordinate]) - (nodeAfter[coordinate] - nodeBefore[coordinate])) <= 1, `单选浮层${coordinate}必须逐帧跟随真实节点：${JSON.stringify({ panelBefore, panelAfter, nodeBefore, nodeAfter })}`);
                }
                assert.ok(Math.abs(panelAfter.y - (nodeAfter.y + nodeAfter.height) - 16) <= 1, "无遮挡时单选浮层保持原16px间隔");
                // 在合成预览尚未提交时改变实际容器尺寸。
                await page.setViewportSize({ width: 1280, height: 760 });
                await page.mouse.up();
                await page.keyboard.up("Space");
                const zoomBounds = await page.locator("[data-canvas-viewport]").boundingBox();
                await page.mouse.move(zoomBounds.x + zoomBounds.width - 80, zoomBounds.y + zoomBounds.height - 140);
                await page.keyboard.down("Control");
                for (const delta of [-24, -24, -24, 24, 24, 24]) {
                    await page.mouse.wheel(0, delta);
                    await page.evaluate(() => new Promise(requestAnimationFrame));
                }
                await page.keyboard.up("Control");
                await page.waitForFunction(() => !document.querySelector("[data-canvas-viewport]").dataset.canvasViewportInteracting);
                const after = await page.evaluate(() => ({ ...window.__graphicsPreview }));
                const viewports = after.viewports.slice(before.calls);
                const changed = new Set(viewports.map(viewport => viewport.k)).size > 1 && new Set(viewports.map(viewport => `${viewport.x},${viewport.y}`)).size > 1;
                if (!changed) await page.screenshot({ path: resolve(`.runtime/browser/graphics-preview-dpr${deviceScaleFactor}-failed.png`) });
                assert.ok(changed, `原鼠标平移和缩放必须实际改变图形视口：${JSON.stringify(viewports)}`);
                assert.equal(after.reads - before.reads, 0, "视口预览不能在写入变换后同步测量容器");
                await page.keyboard.down("Control");
                await page.mouse.wheel(0, -48);
                await page.keyboard.up("Control");
                await page.waitForFunction(() => !document.querySelector("[data-canvas-viewport]").dataset.canvasViewportInteracting);
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                const zoomedNode = await node.boundingBox();
                const zoomedPanel = await panel.boundingBox();
                assert.ok(Math.abs(zoomedPanel.y - (zoomedNode.y + zoomedNode.height) - 16) <= 1, `缩放提交后浮层必须继续贴合真实节点边界：${JSON.stringify({ zoomedNode, zoomedPanel })}`);

                for (const size of [{ width: 1280, height: 720 }, { width: 1440, height: 900 }]) {
                    await page.setViewportSize(size);
                    await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                    await page.waitForFunction(() => {
                        const container = document.querySelector("[data-canvas-viewport]");
                        const node = document.querySelector('[data-node-id="text-one"]');
                        if (!node || container.dataset.canvasViewportInteracting) return false;
                        const bounds = node.getBoundingClientRect();
                        return bounds.left >= 0 && bounds.right <= innerWidth && bounds.top >= 0 && bounds.bottom <= innerHeight;
                    });
                    await page.keyboard.press("Escape");
                    // 标题左端与选中节点的左上缩放手柄重叠；点击节点顶部中央完成选择。
                    await node.click({ position: { x: 80, y: 8 } });
                    await page.locator('[data-node-id="text-two"]').click({ modifiers: ["Shift"], position: { x: 80, y: 8 } });
                    await page.locator("[data-canvas-selection-bounds]").waitFor();
                    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                    await page.waitForFunction(() => {
                        const container = document.querySelector("[data-canvas-viewport]");
                        const canvas = document.querySelector("[data-canvas-leafer-overlay] canvas");
                        const bounds = container.getBoundingClientRect();
                        return canvas && Math.abs(canvas.width - bounds.width * devicePixelRatio) <= 1 && Math.abs(canvas.height - bounds.height * devicePixelRatio) <= 1;
                    });
                    const geometry = await page.evaluate(() => {
                        const host = document.querySelector("[data-canvas-leafer-overlay]");
                        const canvas = host.querySelector("canvas");
                        const rect = canvas.getBoundingClientRect();
                        const nodes = [...document.querySelectorAll('[data-node-id][data-node-selected="true"]')].map(node => node.getBoundingClientRect());
                        const bounds = { left: Math.min(...nodes.map(node => node.left)), top: Math.min(...nodes.map(node => node.top)), right: Math.max(...nodes.map(node => node.right)), bottom: Math.max(...nodes.map(node => node.bottom)) };
                        const image = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
                        let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
                        for (let y = 0; y < canvas.height; y++) for (let x = 0; x < canvas.width; x++) {
                            if (image.data[(y * canvas.width + x) * 4 + 3] < 20) continue;
                            left = Math.min(left, x); top = Math.min(top, y);
                            right = Math.max(right, x); bottom = Math.max(bottom, y);
                        }
                        return { preview: host.dataset.canvasLeaferPreview || null, painted: Number.isFinite(left), canvas: { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }, selection: { left: rect.left + left / devicePixelRatio, top: rect.top + top / devicePixelRatio, right: rect.left + (right + 1) / devicePixelRatio, bottom: rect.top + (bottom + 1) / devicePixelRatio }, node: { left: bounds.left, top: bounds.top, right: bounds.right, bottom: bounds.bottom } };
                    });
                    assert.equal(geometry.preview, null);
                    assert.ok(geometry.painted, "选区描边必须绘制到真实canvas");
                    for (const [side, padding] of [["left", -12], ["top", -12], ["right", 12], ["bottom", 12]]) {
                        const expected = padding < 0 ? Math.max(geometry.canvas[side], geometry.node[side] + padding) : Math.min(geometry.canvas[side], geometry.node[side] + padding);
                        assert.ok(Math.abs(geometry.selection[side] - expected) <= 2, `${size.width}px/DPR${deviceScaleFactor}选区${side}未对齐：${JSON.stringify(geometry)}`);
                    }
                    await page.screenshot({ path: resolve(`.runtime/browser/graphics-selection-dpr${deviceScaleFactor}-${size.width}.png`) });
                }
                assert.deepEqual(errors, []);
                assert.deepEqual([...api.unimplemented], []);
            } finally {
                await context.close();
            }
        }
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("原版编辑器拖拽保存、视口和外观独立恢复，撤权后停止编辑", { timeout: 90000 }, async () => {
    // 外部统一 preview 用于复测生产产物；默认仍运行独立画布开发服务器。
    const browserBaseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    let page;
    let api;
    const diagnostics = { errors: [], unimplemented: [], failedRequests: [], httpErrors: [] };
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: browserBaseUrl }]);
        page = await context.newPage();
        page.on("pageerror", error => diagnostics.errors.push(error.stack ?? error.message));
        page.on("requestfailed", request => diagnostics.failedRequests.push({
            method: request.method(), path: new URL(request.url()).pathname,
            error: request.failure()?.errorText,
        }));
        page.on("response", response => {
            if (response.status() >= 400) diagnostics.httpErrors.push({
                method: response.request().method(), path: new URL(response.url()).pathname,
                status: response.status(),
            });
        });
        api = await installApi(page);
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", browserBaseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const node = page.locator('[data-node-id="text-one"]');
        await node.waitFor({ state: "visible", timeout: 60000 });
        await page.locator(".canvas-main-toolbar").waitFor({ state: "visible" });
        await page.evaluate(() => document.fonts.ready);
        const before = await node.boundingBox();
        assert.ok(before);
        const saved = page.waitForResponse(response => response.url().endsWith("/commits") && response.status() === 200);
        await page.mouse.move(before.x + 20, before.y + 8);
        await page.mouse.down();
        await page.mouse.move(before.x + 130, before.y + 68, { steps: 12 });
        await page.mouse.up();
        await page.waitForFunction(() => {
            const node = document.querySelector('[data-node-id="text-one"]');
            return node && node.getBoundingClientRect().x > 480;
        });
        await saved;
        assert.ok(api.commits.some(value => value.nodes[0].position.x !== initial.nodes[0].position.x));
        const after = await node.boundingBox();
        await page.screenshot({ path: resolve(".runtime/browser/canvas-saved.png") });
        await page.reload();
        await node.waitFor({ state: "visible" });
        const restored = await node.boundingBox();
        assert.ok(Math.abs(restored.x - after.x) < 1 && Math.abs(restored.y - after.y) < 1);
        const graphRevision = api.document().revision;
        const viewportSaved = page.waitForResponse(response => response.url().endsWith("/viewport") && response.status() === 200);
        await page.mouse.move(900, 550);
        await page.keyboard.down("Control");
        await page.mouse.wheel(0, -250);
        await page.keyboard.up("Control");
        await viewportSaved;
        assert.equal(api.document().revision, graphRevision);
        assert.ok(api.viewportWrites.length > 0);
        const movedViewport = structuredClone(api.document().viewport);
        await page.reload();
        await node.waitFor({ state: "visible" });
        assert.deepEqual(api.document().viewport, movedViewport);
        const beforeAppearance = api.document().revision;
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        const lightSaved = page.waitForResponse(response => response.url().endsWith("/view-preferences")
            && response.request().postDataJSON()?.preferences?.appearance?.mode === "light" && response.ok());
        await page.getByRole("button", { name: "切换到浅色主题", exact: true }).click();
        await lightSaved;
        const linesSaved = page.waitForResponse(response => response.url().endsWith("/view-preferences")
            && response.request().postDataJSON()?.preferences?.backgroundMode === "lines" && response.ok());
        await page.getByRole("dialog", { name: "画布外观" }).locator("label.ant-segmented-item").filter({ hasText: /^线$/ }).click();
        await linesSaved;
        assert.equal(api.document().revision, beforeAppearance);
        await page.reload();
        await node.waitFor({ state: "visible" });
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        assert.equal(await page.getByRole("button", { name: "切换到浅色主题", exact: true }).getAttribute("aria-pressed"), "true");
        assert.equal(await page.getByRole("dialog", { name: "画布外观" }).getByRole("radio", { name: "线", exact: true }).isChecked(), true);
        await page.keyboard.press("Escape");
        const commitsBeforeRevoke = api.commits.length;
        api.revoke();
        await page.getByRole("alert").filter({ hasText: "访问权限已变化" }).waitFor({ state: "visible", timeout: 15000 });
        assert.equal(await node.isVisible(), false);
        assert.equal(api.commits.length, commitsBeforeRevoke);
        await page.route("**/projects", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<main>宿主项目列表</main>" }));
        await page.getByRole("button", { name: "返回工作台", exact: true }).click();
        await page.waitForURL(new URL("/projects", browserBaseUrl).href);
        await page.getByText("宿主项目列表").waitFor({ state: "visible" });
        diagnostics.unimplemented = [...api.unimplemented];
        assert.deepEqual(diagnostics.errors, []);
        assert.deepEqual(diagnostics.unimplemented, []);
    } catch (error) {
        diagnostics.unimplemented = [...(api?.unimplemented ?? [])];
        if (page) {
            await page.screenshot({ path: resolve(".runtime/browser/canvas-failure.png") }).catch(() => {});
            diagnostics.body = await page.locator("body").innerText().catch(() => "");
        }
        throw new Error(`${error.message}\n${JSON.stringify(diagnostics)}`, { cause: error });
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("助手首次加载中关闭后再次打开可恢复对话", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const width of [1440, 1280]) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.stack ?? error.message));
            const api = await installApi(page);
            let holdInitial = true;
            let resolveRequests = 0;
            let releaseInitial;
            const pendingInitial = new Promise(resolve => { releaseInitial = resolve; });
            await page.route(/\/api\/v1\/assistant\/global\/conversations(?:\?|$)/, async route => {
                resolveRequests += 1;
                if (holdInitial) await pendingInitial;
                await route.fallback();
            });
            try {
                await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
                const initialStarted = page.waitForRequest(/\/api\/v1\/assistant\/global\/conversations(?:\?|$)/, { timeout: 15000 });
                await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
                await initialStarted;
                await page.getByRole("button", { name: "关闭助手", exact: true }).click();
                const input = page.getByRole("textbox", { name: "给助手的消息" });
                await input.waitFor({ state: "hidden" });
                const beforeReopen = resolveRequests;
                holdInitial = false;
                await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
                await input.waitFor({ state: "visible", timeout: 10000 });
                assert.ok(resolveRequests > beforeReopen);
                await input.fill("重新打开后仍可编辑");
                releaseInitial();
                assert.equal(await input.inputValue(), "重新打开后仍可编辑");
                assert.deepEqual([...api.unimplemented], []);
                assert.deepEqual(errors, []);
            } finally {
                releaseInitial();
                await context.close();
            }
        }
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("设置与工作台导航等待画布保存，409保留草稿", { timeout: 180000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    let privatePreferenceServer;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const direct = await browser.newPage();
        await installApi(direct);
        await direct.route("**/settings/models*", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<main>宿主模型配置</main>" }));
        for (const [suffix, expected] of [["?section=channels", "/settings/models"], ["?return_to=https%3A%2F%2Fevil.test", "/settings/models"], ["?return_to=%2Fcanvas-app%2Fcanvas%2Fparity-canvas", "/settings/models?return_to=%2Fcanvas-app%2Fcanvas%2Fparity-canvas"]]) {
            await direct.goto(new URL(`/canvas-app/settings${suffix}`, baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
            await direct.waitForURL(new URL(expected, baseUrl).href, { timeout: 60000 });
            await direct.getByText("宿主模型配置").waitFor({ state: "visible" });
        }
        await direct.close();

        for (const [destination, rejectCommits, editDuringSave] of [["模型配置", false], ["模型配置", true], ["返回工作台", false], ["返回工作台", true], ["返回工作台", false, true]]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.stack ?? error.message));
            const api = await installApi(page, { holdCommits: true, rejectCommits });
            await page.route("**/settings/models*", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<main>宿主模型配置</main>" }));
            await page.route("**/projects", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<main>宿主项目列表</main>" }));
            await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
            const node = page.locator('[data-node-id="text-one"]');
            await node.waitFor({ state: "visible", timeout: 60000 });
            const before = await node.boundingBox();
            await page.mouse.move(before.x + 20, before.y + 8);
            await page.mouse.down();
            await page.mouse.move(before.x + 130, before.y + 68, { steps: 12 });
            await page.mouse.up();
            for (let attempt = 0; api.waitingCommits() === 0 && attempt < 100; attempt++) await new Promise(resolve => setTimeout(resolve, 50));
            assert.equal(api.waitingCommits(), 1);
            if (destination === "返回工作台") await page.getByRole("button", { name: destination, exact: true }).press("Enter");
            else { await page.getByRole("button", { name: "更多画布操作" }).click(); await page.getByRole("menuitem", { name: destination, exact: true }).press("Enter"); }
            assert.equal(new URL(page.url()).pathname, "/canvas-app/canvas/parity-canvas");
            await page.getByRole("status", { name: "画布保存状态：保存中", exact: true }).waitFor({ state: "visible" });
            if (editDuringSave) {
                await page.getByRole("button", { name: "编辑节点名称：文字节点", exact: true }).click();
                const title = page.getByRole("textbox", { name: "节点名称", exact: true });
                await title.fill("保存期间的新节点名称");
                await title.press("Enter");
                await page.getByRole("button", { name: "编辑节点名称：保存期间的新节点名称", exact: true }).waitFor({ state: "visible" });
            }
            api.releaseCommits();
            if (editDuringSave) {
                await page.getByRole("alert").filter({ hasText: "保存期间内容再次变化" }).waitFor({ state: "visible" }).catch(async error => {
                    throw new Error(`${error.message}\n${JSON.stringify({ url: page.url(), commits: api.commits, body: await page.locator("body").innerText() })}`, { cause: error });
                });
                assert.equal(new URL(page.url()).pathname, "/canvas-app/canvas/parity-canvas");
                assert.equal(await page.getByRole("button", { name: "编辑节点名称：保存期间的新节点名称", exact: true }).isVisible(), true);
            } else if (rejectCommits) {
                await page.getByRole("button", { name: "画布保存状态：版本冲突 · 未同步", exact: true }).waitFor({ state: "visible" });
                await page.getByRole("alert").waitFor({ state: "visible" });
                await page.getByText("此画布的自动提交已暂停。加载最新版前会保留本地草稿，可下载后从画布列表导入为副本。", { exact: true }).waitFor({ state: "visible" });
                assert.equal(new URL(page.url()).pathname, "/canvas-app/canvas/parity-canvas");
                const draft = await node.boundingBox();
                assert.ok(draft.x > before.x + 80);
                assert.equal(api.commits.length, 0);
            } else {
                await page.waitForURL(new URL(destination === "模型配置" ? "/settings/models?return_to=%2Fcanvas-app%2Fcanvas%2Fparity-canvas" : "/projects", baseUrl).href);
                assert.ok(api.commits.length > 0);
                assert.ok(api.document().nodes[0].position.x > initial.nodes[0].position.x);
                await page.getByText(destination === "模型配置" ? "宿主模型配置" : "宿主项目列表").waitFor({ state: "visible" });
            }
            assert.deepEqual(errors, []);
            await context.close();
        }

        // This section injects an existing private preference through the real development store.
        // The API remains a fixture; this does not verify a user model-selection UI or providers.
        privatePreferenceServer = await createServer({ cacheDir: resolve(".runtime/vite-e2e-private-preferences"), server: { host: "127.0.0.1", port: 4183, strictPort: true }, logLevel: "error" });
        await privatePreferenceServer.listen();
        const preferencesBaseUrl = "http://127.0.0.1:4183";
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: preferencesBaseUrl }]);
        const page = await context.newPage();
        const models = [
            { id: "91", name: "第一文本模型", model_key: "first", provider: "fixture", service_type: "text", enabled: true, has_api_key: true, is_default: true },
            { id: "92", name: "第二文本模型", model_key: "second", provider: "fixture", service_type: "text", enabled: true, has_api_key: true },
        ];
        const api = await installApi(page, { models, rejectModelPreferences: true });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", preferencesBaseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.locator('[data-node-id="text-one"]').waitFor({ state: "visible", timeout: 60000 });
        const preferencesFailed = page.waitForResponse(response => response.url().endsWith("/workspace/model-config") && response.status() === 409);
        await page.evaluate(async () => {
            const { useConfigStore } = await import("/canvas-app/src/stores/use-config-store.ts");
            useConfigStore.getState().updateConfig("textModel", "host-92::second");
        });
        await preferencesFailed;
        await page.getByRole("button", { name: "更多画布操作", exact: true }).click();
        await page.getByRole("menuitem", { name: "模型配置", exact: true }).click();
        await page.getByRole("button", { name: "画布保存状态：离开画布未完成", exact: true }).waitFor({ state: "visible" });
        await page.getByRole("alert").filter({ hasText: "数据已被修改，请重新加载最新内容后再操作。" }).waitFor({ state: "visible" });
        assert.equal(new URL(page.url()).pathname, "/canvas-app/canvas/parity-canvas");
        assert.equal(api.modelWrites.length, 1);
        assert.equal(api.modelWrites[0].preferences.textModel, "host-92::second");
        assert.equal(api.commits.length, 0);
        assert.equal(await page.evaluate(async () => {
            const { useConfigStore } = await import("/canvas-app/src/stores/use-config-store.ts");
            return useConfigStore.getState().config.textModel;
        }), "host-92::second");
        await context.close();
    } finally {
        await browser?.close();
        await server?.close();
        await privatePreferenceServer?.close();
    }
});


test("导演候选可在画布刚更新后定位，不提交画布改动", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage(), errors = [];
        page.on("pageerror", error => errors.push(error.message));
        const target = { mode: "infinite_canvas", project_id: initial.workspaceProjectId, canvas_id: initial.id };
        const candidate = { id: "take-2-b", type: "video", title: "女主抬头", position: { x: 5800, y: 4200 }, width: 320, height: 220,
            metadata: { status: "success", versionOfNodeId: "take-2-a", versionLabel: "B", versionPrimary: false } };
        const video = take => `${baseUrl}/director-take.mp4?take=${take}`;
        await page.route("**/director-take.mp4?*", route => route.fulfill({ path: resolve("../e2e/media/fixtures/asset-preview.mp4"), contentType: "video/mp4" }));
        const adopted = { ...candidate, id: "take-2-a", position: { x: 5800, y: 3930 },
            metadata: { ...candidate.metadata, versionLabel: "A", versionPrimary: true } };
        const anchor = { ...initial.nodes[0], id: "take-4", title: "钥匙特写", position: { x: 420, y: 520 } };
        const material = { id: "unbound", type: "image", title: "女主参考图", position: { x: 80, y: 260 }, width: 200, height: 180, metadata: {} };
        const shot = (id, title, target_id, results = [], adopted_video = null) => ({ id, revision: "1", title, shot_size: "close_up", duration_seconds: 5,
            action: "女主回头", camera: "固定", image_prompt: "站台", video_prompt: "女主回头", reference_ids: [], inherit_scene_references: true, first_frame_id: null,
            built: true, target_id, pending: false, steps: [], error: null, results, adopted_video });
        const plan = { revision: "1", mode: "manual", pending: false, skill: { id: "director_reaction.v1", name: "对白反应", content_version: "1" }, references: [],
            scene: { revision: "1", reference_ids: [], direction: "" }, proposal: null,
            models: [{ id: "80", name: "测试视频模型", kind: "video", revision: "1", reference_images: true, first_frame: true }],
            shots: [shot("22", "女主抬头", "text-one", [{ generation_id: "881", kind: "video", version: 2, revision: "1", status: "succeeded",
                adopted: false, can_redo: true, destination_id: candidate.id, media_id: "330", preview_url: video(330), duration_ms: 2000 }],
                { destination_id: adopted.id, media_id: "320", preview_url: video(320), duration_ms: 2000 }), shot("24", "钥匙特写", anchor.id)] };
        const api = await installApi(page, {
            nodes: [...initial.nodes, anchor, material, adopted],
            assistantTasks: [{ id: "501", conversation_id: "301", goal: "拆镜", director: true, status: "succeeded", phase: "terminal",
                row_version: "1", plan_revision: "1", plan: { revision: "1", steps: [] }, input_revision: "1", applied_input_revision: "1", control_seq: "0", applied_control_seq: "0",
                control_state: "none", execution_target: target, selected_subjects: [], skills: [] }],
            assistantMessages: [{ id: "1001", task_id: "501", seq: 1, role: "user", content: "拍下女主发现钥匙。", references: [], artifacts: [], created_at: initial.createdAt }],
            route: async (route, path) => {
                if (path !== "/assistant/tasks/501/director") return false;
                await route.fulfill({ json: plan });
                return true;
            },
        });
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 60000 });
        await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
        const panel = page.getByRole("region", { name: "拍摄计划", exact: true });
        await page.getByText("拍下女主发现钥匙。", { exact: true }).waitFor();
        for (const [index, id] of ["text-one", anchor.id, material.id].entries()) {
            await page.locator(`[data-node-id="${id}"]`).click({ modifiers: index ? ["Shift"] : [], position: { x: 80, y: 8 } });
        }
        await panel.getByRole("button", { name: "修改工作区已选 2 镜", exact: true }).click();
        const selection = page.getByRole("group", { name: "定点修改" });
        assert.match(await selection.innerText(), /01[\s\S]*02/);
        await page.locator('[data-node-id="unbound"]').click({ position: { x: 80, y: 8 } });
        assert.match(await selection.innerText(), /01[\s\S]*02/);
        await page.getByRole("textbox", { name: "给助手的消息" }).fill("放慢这两镜的运镜。");
        const received = page.waitForResponse(response => response.url().endsWith("/assistant/global/conversations/301/messages") && response.request().method() === "POST");
        await page.getByRole("button", { name: "发送", exact: true }).click();
        assert.ok((await received).ok());
        await selection.waitFor({ state: "hidden" });
        const sends = api.assistantCalls.filter(call => call.method === "POST" && call.path.endsWith("/messages"));
        assert.equal(sends.length, 1);
        assert.equal(sends[0].body.task_id, "501");
        assert.deepEqual(sends[0].body.director_edit, { prompts_only: false, shots: [{ shot_id: "22", revision: "1" }, { shot_id: "24", revision: "1" }] });
        assert.equal(sends[0].body.source_context, undefined);
        const launch = panel.getByRole("button", { name: "连播", exact: true });
        await launch.click();
        const review = page.getByRole("dialog", { name: "拍摄计划 · 连播" });
        await review.locator('video.is-active[src*="take=320"]').waitFor();
        await review.getByRole("button", { name: "B 候选" }).click();
        await review.locator('video.is-active[src*="take=330"]').waitFor();
        await page.keyboard.press("Escape");
        assert.equal(await launch.evaluate(button => button === document.activeElement), true);
        const saved = api.document();
        Object.assign(saved, { revision: "2", nodes: [...saved.nodes, candidate] });
        await launch.click();
        await review.getByRole("button", { name: "定位", exact: true }).click();
        await page.locator('[data-node-id="take-2-a"][data-node-selected="true"]').waitFor();
        await launch.click();
        await review.getByRole("button", { name: "B 候选" }).click();
        await review.getByRole("button", { name: "定位", exact: true }).click();
        await page.waitForFunction(() => {
            const node = document.querySelector('[data-node-id="take-2-b"][data-node-selected="true"]');
            if (!node) return false;
            const { x, y, width, height } = node.getBoundingClientRect();
            return x + width / 2 >= 0 && x + width / 2 < innerWidth && y + height / 2 >= 0 && y + height / 2 < innerHeight;
        }, undefined, { timeout: 10000 });
        assert.equal(api.commits.length, 0);
        assert.deepEqual(errors, []);
        await mkdir(resolve(".runtime/browser"), { recursive: true });
        for (const width of [1280, 1600]) {
            await page.setViewportSize({ width, height: 900 });
            await page.screenshot({ path: resolve(`.runtime/browser/director-workbench-${width}.png`), animations: "disabled" });
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("共用创作助手保存后引用画布、保留草稿并只读打开旧记录", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4182";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server?.listen();
    let browser;
    let page;
    const errors = [];
    const legacyRequests = [];
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        page = await context.newPage();
        page.on("pageerror", error => errors.push(error.stack ?? error.message));
        page.on("request", request => {
            if (request.url().includes("/agent/conversations/")) legacyRequests.push(request.url());
        });
        const api = await installApi(page, { holdCommits: true });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const node = page.locator('[data-node-id="text-one"]');
        await node.waitFor({ state: "visible", timeout: 60000 });
        await page.evaluate(() => document.fonts.ready);
        await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
        const input = page.getByRole("textbox", { name: "给助手的消息" });
        await input.waitFor({ state: "visible" });
        await input.fill("@文字");
        await page.getByRole("menuitemcheckbox", { name: "文字节点 节点", exact: true }).click();
        await page.getByRole("button", { name: "移除素材文字节点", exact: true }).waitFor({ state: "visible" });
        const before = await node.boundingBox();
        assert.ok(before);
        const startedCommit = page.waitForRequest(request => request.url().endsWith("/commits"));
        await page.mouse.move(before.x + 20, before.y + 8);
        await page.mouse.down();
        await page.mouse.move(before.x + 130, before.y + 68, { steps: 12 });
        await page.mouse.up();
        await startedCommit;
        await api.heldCommit;
        assert.equal(api.waitingCommits(), 1);
        assert.equal(await page.locator(".ai-assistant-composer .ant-sender textarea").count(), 1);
        await input.fill("一起分析这个文字节点");
        await page.getByRole("button", { name: "发送", exact: true }).click();
        await page.locator('.ai-assistant-send[aria-busy="true"]').waitFor({ state: "visible" });
        assert.equal(api.assistantCalls.filter(call => call.method === "POST" && call.path.endsWith("/messages")).length, 0);
        const received = page.waitForResponse(response => response.url().endsWith("/assistant/global/conversations/301/messages") && response.request().method() === "POST");
        api.releaseCommits();
        await received;
        await page.waitForFunction(() => document.querySelector('.ai-assistant-mention-input textarea')?.value === "");
        let sends = api.assistantCalls.filter(call => call.method === "POST" && call.path.endsWith("/messages"));
        assert.equal(sends.length, 1);
        assert.deepEqual(sends[0].body.execution_target, { mode: "infinite_canvas", project_id: initial.workspaceProjectId, canvas_id: "parity-canvas" });
        assert.equal(sends[0].body.new_task, true);
        assert.equal(api.document().revision, "2");
        await input.fill("@文字");
        await page.getByRole("menuitemcheckbox", { name: "文字节点 节点", exact: true }).click();
        await page.getByRole("button", { name: "移除素材文字节点", exact: true }).waitFor({ state: "visible" });
        await input.fill("仅讨论手工引用的节点");
        const selectedReceived = page.waitForResponse(response => response.url().endsWith("/assistant/global/conversations/301/messages") && response.request().method() === "POST");
        await page.getByRole("button", { name: "发送", exact: true }).click();
        await selectedReceived;
        await page.waitForFunction(() => document.querySelector('.ai-assistant-mention-input textarea')?.value === "");
        sends = api.assistantCalls.filter(call => call.method === "POST" && call.path.endsWith("/messages"));
        assert.equal(sends.length, 2);
        assert.deepEqual(sends[1].body.subject_selection.subjects, [{ project_id: initial.workspaceProjectId, source_kind: "canvas", source_id: "parity-canvas", kind: "node", id: "text-one", revision: api.document().revision, content_revision: api.document().revision, checksum: "a".repeat(64) }]);
        assert.notEqual(sends[0].key, sends[1].key);
        await input.fill("保留的画布对话草稿");
        await page.getByRole("button", { name: "关闭助手", exact: true }).click();
        await input.waitFor({ state: "hidden" });
        await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
        await input.waitFor({ state: "visible" });
        assert.equal(await input.inputValue(), "保留的画布对话草稿");
        const docked = await page.locator("aside.creative-assistant-canvas").boundingBox();
        assert.ok(docked && docked.width === 380 && docked.x + docked.width <= 1440);
        await page.locator(".ai-assistant-bubbles .ant-bubble").first().waitFor({ state: "visible" });
        assert.equal(await page.evaluate(() => document.documentElement.classList.contains("dark")), true);
        const darkPanelBackground = await page.locator(".ai-assistant-panel").evaluate(element => getComputedStyle(element).backgroundColor);
        assert.notEqual(darkPanelBackground, "rgba(0, 0, 0, 0)");
        await page.mouse.move(500, 100);
        await page.getByRole("tooltip", { name: "新对话", exact: true }).waitFor({ state: "hidden" });
        await page.screenshot({ path: resolve(".runtime/browser/shared-canvas-assistant-1440.png") });
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        const lightSaved = page.waitForResponse(response => response.url().endsWith("/view-preferences")
            && response.request().postDataJSON()?.preferences?.appearance?.mode === "light" && response.ok());
        await page.getByRole("button", { name: "切换到浅色主题", exact: true }).click();
        await lightSaved;
        await page.getByRole("button", { name: "画布外观", exact: true }).click();
        await page.waitForFunction(() => !document.documentElement.classList.contains("dark"));
        const lightPanelBackground = await page.locator(".ai-assistant-panel").evaluate(element => getComputedStyle(element).backgroundColor);
        assert.notEqual(lightPanelBackground, "rgba(0, 0, 0, 0)");
        assert.notEqual(lightPanelBackground, darkPanelBackground);
        assert.equal(await input.inputValue(), "保留的画布对话草稿");
        await page.screenshot({ path: resolve(".runtime/browser/shared-canvas-assistant-1440-light.png") });
        await page.setViewportSize({ width: 1280, height: 900 });
        await input.waitFor({ state: "visible" });
        assert.equal(await input.inputValue(), "保留的画布对话草稿");
        await page.waitForFunction(() => {
            const panel = document.querySelector(".canvas-assistant-sidebar .ai-assistant-panel");
            const bounds = panel?.getBoundingClientRect();
            return bounds && bounds.x >= 0 && bounds.right <= window.innerWidth + 1;
        });
        const desktop = await page.locator(".canvas-assistant-sidebar .ai-assistant-panel").boundingBox();
        assert.ok(desktop && desktop.x >= 0 && desktop.x + desktop.width <= 1281);
        await page.locator(".canvas-assistant-sidebar .ai-assistant-bubbles .ant-bubble").first().waitFor({ state: "visible" });
        await page.waitForFunction(() => document.querySelector('.canvas-assistant-sidebar .ai-assistant-send')?.disabled === false);
        await page.screenshot({ path: resolve(".runtime/browser/shared-canvas-assistant-1280.png") });
        await page.goto(new URL("/canvas-app/canvas/parity-canvas?agent=1&conversation=401", baseUrl).href, { waitUntil: "domcontentloaded", timeout: 60000 });
        const legacy = page.getByRole("dialog", { name: "历史画布讨论", exact: true });
        await legacy.waitFor({ state: "visible" });
        await legacy.getByText("已保存的旧助手消息", { exact: true }).waitFor({ state: "visible" });
        assert.equal(await legacy.getByRole("button", { name: "发送", exact: true }).count(), 0);
        const params = new URL(page.url()).searchParams;
        assert.equal(params.get("assistant"), "1");
        assert.equal(params.get("legacy_conversation"), "401");
        assert.equal(params.has("agent"), false);
        assert.notEqual(params.get("conversation"), "401");
        assert.equal(api.assistantCalls.filter(call => call.method === "POST" && call.path.endsWith("/messages")).length, 2);
        assert.deepEqual([...api.unimplemented], []);
        assert.deepEqual(errors, []);
        await context.close();
    } catch (error) {
        if (page) await page.screenshot({ path: resolve(".runtime/browser/shared-canvas-assistant-failure.png") }).catch(() => {});
        throw new Error(`${error.message}\n${JSON.stringify({ errors, url: page?.url(), legacyRequests, body: await page?.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally {
        await browser?.close();
        await server?.close();
    }
});

test("补齐方案：上传确认、音视频字幕、兼容预览、历史刷新及底部快捷键", { timeout: 180000 }, async () => {
    const baseUrl = "http://127.0.0.1:4182";
    const server = await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server.listen();
    // 0.5 秒蓝色视频和正弦波音轨；只验证浏览器解码及字幕交互，不验证语音模型。
    const preview = Buffer.from("AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAAIZnJlZQAAFYJtZGF0AAACrgYF//+q3EXpvebZSLeWLNgg2SPu73gyNjQgLSBjb3JlIDE2NSByMzIyMyAwNDgwY2IwIC0gSC4yNjQvTVBFRy00IEFWQyBjb2RlYyAtIENvcHlsZWZ0IDIwMDMtMjAyNSAtIGh0dHA6Ly93d3cudmlkZW9sYW4ub3JnL3gyNjQuaHRtbCAtIG9wdGlvbnM6IGNhYmFjPTEgcmVmPTMgZGVibG9jaz0xOjA6MCBhbmFseXNlPTB4MzoweDExMyBtZT1oZXggc3VibWU9NyBwc3k9MSBwc3lfcmQ9MS4wMDowLjAwIG1peGVkX3JlZj0xIG1lX3JhbmdlPTE2IGNocm9tYV9tZT0xIHRyZWxsaXM9MSA4eDhkY3Q9MSBjcW09MCBkZWFkem9uZT0yMSwxMSBmYXN0X3Bza2lwPTEgY2hyb21hX3FwX29mZnNldD0tMiB0aHJlYWRzPTEgbG9va2FoZWFkX3RocmVhZHM9MSBzbGljZWRfdGhyZWFkcz0wIG5yPTAgZGVjaW1hdGU9MSBpbnRlcmxhY2VkPTAgYmx1cmF5X2NvbXBhdD0wIGNvbnN0cmFpbmVkX2ludHJhPTAgYmZyYW1lcz0zIGJfcHlyYW1pZD0yIGJfYWRhcHQ9MSBiX2JpYXM9MCBkaXJlY3Q9MSB3ZWlnaHRiPTEgb3Blbl9nb3A9MCB3ZWlnaHRwPTIga2V5aW50PTI1MCBrZXlpbnRfbWluPTEwIHNjZW5lY3V0PTQwIGludHJhX3JlZnJlc2g9MCByY19sb29rYWhlYWQ9NDAgcmM9Y3JmIG1idHJlZT0xIGNyZj0yMy4wIHFjb21wPTAuNjAgcXBtaW49MCBxcG1heD02OSBxcHN0ZXA9NCBpcF9yYXRpbz0xLjQwIGFxPTE6MS4wMACAAAAAGmWIhAAQ//7mwPmWWiHjgFCHa4ZOtItjn3d9AAAACEGaJGxDf/6r3gIATGF2YzYyLjExLjEwMAACYKxbqVByJqV49eP3rriW1UlqlpUkyTuDoQEGFXLxdxrpLWvaXmPBu2PO6vk8UtgzPkvnnTXSPN3Nu4tg5S4jr7VNtWzZVO1Vn3VWI4VjcVcbNoNmxtixNystyznXsTjsbirjZrjPVmOjX5q/NX5rHPrZ9bUs9Sx0a/NaZq/NX59bPrZ9bPqp9fmsM1hps6LOitRWopU2MzGZjMxorUVqK1FjTYzMZmMTGizorUVqLGixmYzMYkokp4p4okol8L5L5JRJTxTxTxRL5L5L5L7xTxTxTxRL5L8UUUUUUUUUUUUUUUUUUUUUUUUUUUUUUUXAAAAACEGeQniHf0bBATSa2tJNwGzFTCbMVKJ03U2p5+tXw2+NXdf+nH6/VwXep//S8/r8cBq5v/+31+/tIavjOhJdBBf4mjAw8eXAfZNO7BYpfDaiYXXBmtILtidzjSIfCxdrjYIcbFqaqa1BCpdVNnM/8bQ127+s6JBga7kEhIMDA2TuEhISDAwM7uEhJwGHMu7hJxoGZBrzu+QSE5L8/MDZGaE2Eu/whVhpq4jpBkpRSqSNzKzZ2VRuaWttttk0WkUps5kqqotM6mBvkwN/WQkGJAwMEhJK84MbNhISVBs3BgY2EhJW9jmixlCSt2Aggy8OFmOXiPtdf3h9NlWVflOiQk5NNMlWcmmCUt3gARb2LPS2MRde7z3+c/xr6zXC2LpJJuSHhIiSLpdCA8Y59859Z/04jzDEZND8I5ruBzV9VlXyzOy7T978Dxmwwr1nXVurcayqOcsbLnO04mwqThmTZs2NFRCsWrVrg4NjjjjMwPXhhg4g02OOLID14YSO4NTjjMyA/v7wn+PhtPv7kf4+G0+/uT/j8GT7+8ozfBuAAOg2LND6LoYFoYDrVZ4//tfb+f/L78Xc3kq9Fy96f1ctUvNbVqpkE9SC/pBjZ+jdBHOLKFC8XnPvdPQed3v99Hv6Hpc3RVuda3TL5J4j5L5hEFAOSIznBUJH+FTHbSWhJYDAUOESyKtm47TVz4VMCbMKDimDYdKysfPVWfLkbsd8WHqVwcT9CMLubYQVDODNKIHX+yXewTOmnptm+2PD9W3HMCS+GGZCZyhhkEF2Zy2/91tWw/oMSZF4AOY2LPE9DAtGw9CgdCwdK/Px3//F+3/7/j11x1uKdZoUt/t3lKjJpUUKduZCijmBKG5vfTpgNcm9covj/5DBhlWODDK2N1LuoUkxJqwwQwI4FiMIlSxojk0mbjyYTumiReotLjwikF0aijO/w9JoKJIn7yQKVF5B42VQOEAwzU4RCpFwIRy6EeF8AhDnXfastUx0I8vti2nQkmcF0bCwJUDdLA8InN4OjrsQHeieVId7pweUHunlSJbc3XhX6KLSlxvoj9t7Vftd6sH95fNEdFPDOeeWvust4ADqNizxPQwLQsPVvHHj/+lX/5/eWuMnXekIPxUSqqZAoJ5ppZWphkIrigawpXTNaHqKna9tzc7teda20WdFjTZ02dRjMlExnhhEEokQgGLMpFTn/9tEpAOtJM5LTwlpMx4Y3rECCozw0zngCBwI8rEQcWSsgQSyRKnpNgaoiSQUQtfx3zVYlLXJ7zLLIZ14D76KZIG02TKUIzqvAC8t6239tl98v1ofrGg314+y8gqi/HjyibTCuUiW8OAAAAAIAZ5hdEN/TEAA3DYtTIokF0LB0sB1L549//73v/8/83dTLLamcZbMghKqWqZdQFPbxbjfviR3vuFvyevmo90EVYFh3JN8iTf/Xf2b79+u5YsupFcrxBRdGQgkZglfu88EhSX12CaVSijYR6cYN8YSfo/nLwrgWEdC+oRdZGk3dHGoYiUk1T2s2BmbcV55v+mItcS2cISp3XpKU8SQ/OFedLKbRHh7/ByefrPN4liogqun8ueSq74lR5PAAOI2LXCqCw9FAdFAdEwdEwtMrn5//t/P/z/3X5reaLvNbmqgJVzc2kyUUHr3avNXdOFUyPhajPo+ILvIC8WxWmorFoLxdo3FsV+bg7ra0qmNNEFomNC0ikyUjSJaNGwlVrSHk1LREpF+TAEz8pmBmfPGH9eOIOETitITFUnPv/x/r9h2j3c58egBr9/f0gxIoXwj+9VCZJ17DQ2rFGa9/3LRlTLGwtqd+412jio7AxmkULqtNPYcvZ1SNl31PwquvvgR02SHedO2/gDmNizwdCUGDsPRMHRMHRwHSuXf/97v/z/zqe1UzjGpKlVFH/SSmXFTAPuBbWHW4GXJSCfBUSNV71Lx8TX4mPM8Pca+0t7SvvDIlklsJMFwz/ZwPr4phpgd5chDBGUUkb0IixMyLzXM3kNx54b8kUWWSSKzkMlHot5LJIgSeICxLIvlnrj05wAhaOKqsv9pYz5yeSXeHLqiyo85w/toCsK8NVet/9ULR18oD9TUSXDdyxUt3KLEDlOj1Ub8jTbaM8lF4Yr7RReaKAaOBnDwAOY2LPDSDQWHAWSg9CgtCQdC8dfn/+7P+v6+18DnVaTfFSpmsVdVNzH/FVBpHSTtd2fcSEmx6nYRMgVvU4IpbHK2OV5Oy2uVwaqi1JpEwUWqLQUgnRgJEQJYoqQABR1iRklCCktpGMer+iOtwTCy0XRI7JChuKW7AAGCMHhGvGqd9BNpYhjCDSAHEAigKTBAty4tQev8yYwvz2KFVpYvcN2FbsKHsvZJQcgQAJkK8yGQmGLqYF5rE73PrTTPyph7ibDFUl4VI4XCPEqRG++ItMMYaGRRO1692MXQd76I8JmTXFmgdaM9WDBG4DSGfTM1wTEbRNNNNVINzJ7STHC5wCcxfzluv9V8AAAACAGeY2pDf0xBAOQ2LO1UEwUFoULpX5vP/7P7f/j/Mdb4mcTtxuRUy8l7j/ZLxSoKZwpcveHkXeqf9XvpfwpSvT6/Ts4UenZw0SoKPQ6VTVw8OksPOs0k4oJjT3ELOiXz0ChGUDUx0aSZ4O9CC2DFa7cGY2KVgBhRmqCDM2cBp1uBIgiaMBQ5IYpHF2AEM6MI0jgl6cAizDzjU7mdpgfgkyRNWdHJcM1KrXHJGgr0WSt56acr5M6PpkmVkoet1XKFoFSYte+DLLnthi8vlHRbEPKulwqF+ADgNizstysVBsTQoHREHSP4v1//Zn/8EviZHG0l7ay93hJiBQ5Kg7i7dRIVJCbOXvjpJQGy7Ie/d5/du17vd5+vdju110131nWtZyHWduLqSVs98IX0sUa0VvY5zOO5rZNH3fJzshN5XMaxl3HME7WhIaqdK0jVhcyuokPXKlTAloVkTNSsrTHd/cSUKMFi/HRA/YttpcG0ZOWUSayNXoAkv+2ZOVWhowvei+hUR7rLbhq1ZgxJVznN0ekxE5TodwWYzSxCrmFTIwn7kBR97o4f7+nZfyTakr28AOA2LQ0kboSGIX6X3/+H6f/v63pd5pfLWLumSVS8lVEBpVDurulMquJwl3us51FLBppQmZfb+jXRq0atEk0k0k1U0mLs7BSKO0jLSDOhsAW9DA0ArVECAjEZEeSdBEktMgFCR7t1iDa1ykBKUxVoIGaOzu1v4cDsDGHKSS/gZn0UM1xqCHaRGQHZm5zid0gqzHwQGiAhPuZTpF2JaxOr5HR/UyCc4efDJvGOmlwHc7C2thTLoRQKtVneffRGVAVfto21+qscrdegGeOzHTnQeaNiPNqdZkJFJg+15u/WIgPS4ADiNi0MpVIHQoPQqHUv047//s+P+/+0XudXrnHFYulJASMqAoJtpZmyb6gguaESZE/ypatCBuT57e+zfZbfBkZGQVmlJE7vfWtrFSSFQV/15hkpjn2Wud9mN/s7EoCqiJzjnnSt6urGa5tc71IY6sTqVyzN5yWzl4b1W97Qp9V0021N22A3KKSuTGb46r0IDpbXZ5OnLnm5Z8Y3Sqy6kd/YXcr4AOo2LPDGLoYCw9EgtCgdGwdKzmv/6W//f+fMa5nHM0xd0/ZzqptV1e5L3KgpmmorFmlqE5IRcfUGNXtcBVTVeDutzjYuNNnbWdRnEiJKCUF02kiUsQVGKMkEYWgj/Ea0ExDfAOgITA9x+bTVLIcnORpLFsWae3F0CS4QCBIwGKhK5LQG6GyxWBHa9COj7RgDotvtWW9RptI1IP+4VqrW6bTyKoDwnv//IEDCInMQXmJV+rWcSa1X7yEgMy4A6jYtbKgLH0TH0zuvf/+z4/9//LJ7eK4cVlalAun5WEMBQMToE6Q+a6Ufn/XR7dwWxTcEa2hPTE9uh35wsCRpUiWrQLsVlE6DOoRMlv9uoMBw1ETG18zeDL/Z1qjKFQzkd5hFVtdFQO91aGCAyWUHPXaCCCP5wS9wrvNZopnrCl+ubb/PfTnYopNfO3bIdnPtPUhtFN40SlPPdYYqD3TkyVQRqoxUtQkzw9cHc0FEtM9Vgtu+iBjS6ixjMx3SRZbZqA5H0C0I3Ge4gpqhUI1qRjYL3Yxu4ADiNizwVo6FgoLQoHRoHSvl3//c3/1/zxnWszTWb4ZxVKuoDMKmSTJlj1rtVqdruaR6fUZRJYgFSrApUcrJaZqqNJmqyZ1HF6JGdgmkmdq2rZJqwIhbOsDdCatSImEHmrgO6hnUL7ZhGxiIZn2Kd6XMqVpESUILqAxAwkuwngGtRUcDWioCJtkAJ2yWoIsCVoQCKKTMI37jg2kkK7gXCbCHL4auKYXruweEQgLj0qS62dPoQzi/4+5hd4AA4DYs8FQ0EZ+nd/N//3Pt/8/7R1MgtWl1hFVMSVAgmDCqpv8eL1yLnZJ906tXcIAvPzM+sjxNHaccQu9fe6pIGBgZ6XZHtk73RoZ0f0hLWktzwQHOoMLwpyD/kaJo6TpJJisDtksrtk70ai3lJcQjg1scHpK1HAgks8DGcXne6oqbbwkjnPb2WaVNkCU+N34Yns7rrBGAiy0oVCdQvgjB1UKFYDhEMqkpOWTvticuomMDMQFJYAEYrgRCJFFmAynqQ6qbkuRbdhBIpKpCS0nJiowvQAorYSqEcYcAGEs4AOA2LS00PoWDoUDoSDoSDoXref/28/+fbjvqXBMvXMkyUm4q4CrFTKHcPp0YyM5WJBrDGTtGwdDHzuY3W9AYFXfu11010101s9j0kjoVL3k2FJIB2q4fUSiAK8grO1HhbQo+4mgtBibs4m96987vFyM80gW2VihVIZmUJ7BOZDaooN3QxoAiDUJgeDcgDQ3W2orZGf8UPfCvn+eDEL8CkJGpPPZPLrXQ6KIL5PxOdrxARmYGwPYtVDF24A78OMbaJuGUDWd4T2QSghoHxPT4x2OMplFCCHM4qoFwAOY2LO0VIhNEgdCg9K/RP/T9P/b9eLkxxxuq4wuqSqh/VSkALZwo6eOnit2OKxiUO2/8KMrVo9uj26NWjVNhNVMLOzsKCbm9FRVHVeLCoX9wIhgMzCUxAZPjYXfwGYCFBMSFraLbEndYt5SY7zXsjr0uiZ43ekzGeNqxquh16ejWlQj87/U2M5m3StrWY5rlrxL6PTs6ucLsz7RflSqilME+nxJ3CzrGTO3Zji220PXTGkG+U9SeJdlwANw2LS0dCwtCw9W/O8//b5/+frzvi5Wpx43XGakQNTLVV5eXSg7i79Um69M0dg5Hn+v9WTdHCqCnAG/tt28rLee++2yNt1JGLT3hfdYO+VFC1pGn9SASCBGBAAIC2m/ngUUHKAIhQYzsZGuG2aGloG2nOJWkmnK2AjH63TyjD8tbTTJp6rZ5q7pDwLFigzAWNjzKGG2ozeyseQvXbJTzpclRMOFI53UC42ME3AEYNi3UhjbBJn/Tv/5lai6Za1CpD4kSSEIAgtZBaiDWEFpILQQKHUl1lgddglQKoQtzyEuOQkxiEOAQScgUZBBiAwf1NaLNz9x/c/1/9MmIRMISYAf+f5PuvR8xq3UhiMRnG0bR6J1Tqm0YicUEBs5/F7Xte17XteV4ufbmzwDDBpOTk5OTjRooMKMXZd/l8vl8vl6ssp4BVszzzzzzzllUQiIyyyyyyyyiABVXPPPPPPNVEAiIjgEeNi10pkErQkHRudz7X99Y+/Oq1khFNZJNoiB3oCA8w6R85419Z/0kQjz7xbqlQ5qhynGM82zbNskTGIlIRGMiIHwPWcpnY0BlZsVtW1bV99996N1rFTyopEVrI4nE4nE4nE2GdamQUBjTZtJT09PTzZsamYnww8nk8nk8mGGEjiDNjjjjjj5vDGZkJ68MMMMMMJHcQBmbHHHHGZmZAJ3fDDDDCR3cQNmbHHHHGZswT7+/v76AMnx8fHwAn39/f3hAyfHx8ZgHff39/cgMnx8fDYCff39/cgPj4+PgwDvv7++gAZPj4+AAn39zABPv7w8AAAZRbW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAAD6AAAAfQAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAwAAArd0cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAAfQAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAACAAAAAgAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAH0AAAIAAABAAAAAAIvbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAAoAAAAFABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAAB2m1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAZpzdGJsAAAAvnN0c2QAAAAAAAAAAQAAAK5hdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAACAAIABIAAAASAAAAAAAAAABFUxhdmM2Mi4xMS4xMDAgbGlieDI2NAAAAAAAAAAAAAAAGP//AAAANGF2Y0MBZAAK/+EAF2dkAAqs2UlsBEAAAAMAQAAABQPEiWWAAQAGaOvjyyLA/fj4AAAAABBwYXNwAAAAAQAAAAEAAAAUYnRydAAAAAAAADAAAAAAAAAAABhzdHRzAAAAAAAAAAEAAAAFAAAEAAAAABRzdHNzAAAAAAAAAAEAAAABAAAAOGN0dHMAAAAAAAAABQAAAAEAAAgAAAAAAQAAFAAAAAABAAAIAAAAAAEAAAAAAAAAAQAABAAAAAAoc3RzYwAAAAAAAAACAAAAAQAAAAIAAAABAAAAAgAAAAEAAAABAAAAKHN0c3oAAAAAAAAAAAAAAAUAAALQAAAADAAAAAwAAAAMAAAADAAAACBzdGNvAAAAAAAAAAQAAAAwAAAEDgAAB/0AAAtbAAACxXRyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAIAAAAAAAAB9AAAAAAAAAAAAAAAAQEAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAAfQAAAQAAAEAAAAAAj1tZGlhAAAAIG1kaGQAAAAAAAAAAAAAAAAAAKxEAABaIlXEAAAAAAAtaGRscgAAAAAAAAAAc291bgAAAAAAAAAAAAAAAFNvdW5kSGFuZGxlcgAAAAHobWluZgAAABBzbWhkAAAAAAAAAAAAAAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAAGsc3RibAAAAH5zdHNkAAAAAAAAAAEAAABubXA0YQAAAAAAAAABAAAAAAAAAAAAAQAQAAAAAKxEAAAAAAA2ZXNkcwAAAAADgICAJQACAASAgIAXQBUAAAAAARqBAAEagQWAgIAFEghW5QAGgICAAQIAAAAUYnRydAAAAAAAARqBAAEagQAAACBzdHRzAAAAAAAAAAIAAAAWAAAEAAAAAAEAAAIiAAAAQHN0c2MAAAAAAAAABAAAAAEAAAABAAAAAQAAAAIAAAAFAAAAAQAAAAMAAAAEAAAAAQAAAAQAAAANAAAAAQAAAHBzdHN6AAAAAAAAAAAAAAAXAAABAgAAAQIAAACTAAAAugAAANkAAAC7AAAAsgAAAMoAAADOAAABCAAAAM0AAADaAAAA4gAAAKQAAAC8AAAA1wAAALsAAADfAAAA2wAAALoAAACsAAAAtwAAAPEAAAAgc3RjbwAAAAAAAAAEAAADDAAABBoAAAgJAAALZwAAABpzZ3BkAQAAAHJvbGwAAAACAAAAAf//AAAAHHNiZ3AAAAAAcm9sbAAAAAEAAAAXAAAAAQAAAGF1ZHRhAAAAWW1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAG1kaXJhcHBsAAAAAAAAAAAAAAAALGlsc3QAAAAkqXRvbwAAABxkYXRhAAAAAQAAAABMYXZmNjIuMy4xMDA=", "base64");
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const viewport of [{ width: 1440, height: 900 }, { width: 1280, height: 720 }]) {
            const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
            try {
                await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
                const page = await context.newPage();
                const errors = [];
                page.on("pageerror", error => errors.push(error.message));
                let prepared = false;
                let prepareCalls = 0;
                let historyReads = 0;
                let detailReads = 0;
                let transcriptions = 0;
                let holdHistoryAsset = false;
                let historyAssetAttempts = 0;
                let releaseHistoryAsset;
                let signalHistoryAsset;
                const historyAssetRequest = new Promise(resolve => { signalHistoryAsset = resolve; });
                const historyAssetResponse = new Promise(resolve => { releaseHistoryAsset = resolve; });
                let holdHistoryCommit = false;
                let releaseHistoryCommit;
                let signalHistoryCommit;
                const historyCommitRequest = new Promise(resolve => { signalHistoryCommit = resolve; });
                const historyCommitResponse = new Promise(resolve => { releaseHistoryCommit = resolve; });
                const savedAssets = new Map();
                const resourceCalls = [];
                const urlImportKeys = [];
                const task = { id: "811", projectId: "parity-canvas", type: "canvas_video", operation: "text_to_video",
                    status: "succeeded", progress: 100, prompt: "历史测试视频", provider: "fixture", model: "fixture",
                    previewKind: "video", previewUrl: "/api/v1/canvas-runtime/resources/501/file",
                    createdAt: initial.createdAt, updatedAt: initial.updatedAt, resultState: "READY",
                    resultJson: JSON.stringify({ videos: [{ outputIndex: 0, storageKey: "resource:501", url: "/api/v1/canvas-runtime/resources/501/file", durationMs: 500, width: 160, height: 90 }] }) };
                const resource = id => ({ id, userId: "111", kind: id === "502" ? "audio" : "video", status: "ready", provider: "minio",
                    endpoint: "", bucket: "", objectKey: "", publicUrl: `/api/v1/canvas-runtime/resources/${id}/file`,
                    mimeType: "video/mp4", size: preview.length, width: 160, height: 90, durationMs: 500,
                    createdAt: initial.createdAt, updatedAt: initial.updatedAt, ...(prepared ? { playbackStatus: "ready", playbackTaskId: "821" } : {}) });
                const nodes = [
                    { id: "video-one", type: "video", title: "测试视频", position: { x: 320, y: 240 }, width: 280, height: 180, metadata: { content: "/api/v1/canvas-runtime/resources/501/file", storageKey: "resource:501", durationMs: 500, status: "success" } },
                    { id: "audio-one", type: "audio", title: "测试音频", position: { x: 650, y: 240 }, width: 280, height: 180, metadata: { content: "/api/v1/canvas-runtime/resources/502/file", storageKey: "resource:502", durationMs: 500, status: "success" } },
                ];
                const api = await installApi(page, { nodes, route: async (route, path) => {
                    const request = route.request();
                    if (path.includes("/resources/")) resourceCalls.push(request.method() + " " + request.url());
                    if (path === "/canvas-runtime/resources/import") {
                        urlImportKeys.push(request.headers()["x-idempotency-key"]);
                        await route.fulfill({ status: 503, json: { error: { code: "fixture_import_failed", message: "测试链接暂不可读取" } } });
                    } else if (path === "/canvas-runtime/resources" && request.method() === "POST") {
                        assert.ok(request.headers()["x-idempotency-key"]);
                        await route.fulfill({ json: { resource: { ...resource("503"), kind: "file", mimeType: "text/plain", size: Buffer.byteLength("确认后插入文本") } } });
                    } else if (path === "/canvas-runtime/resources/normalize") {
                        const input = request.postDataJSON();
                        await route.fulfill({ json: { resource_map: Object.fromEntries(input.resource_ids.map(id => [id, id])), resource_aliases: {} } });
                    } else if (/^\/canvas-runtime\/assets\/[^/]+$/.test(path) && request.method() === "PUT") {
                        const { asset } = request.postDataJSON();
                        if (asset.kind === "video") historyAssetAttempts++;
                        if (holdHistoryAsset && asset.kind === "video") {
                            holdHistoryAsset = false;
                            signalHistoryAsset();
                            await historyAssetResponse;
                            await route.fulfill({ status: 503, json: { error: { code: "fixture_history_asset_failed", message: "历史素材保存暂不可用" } } });
                            return true;
                        }
                        savedAssets.set(asset.id, asset);
                        await route.fulfill({ json: { asset } });
                    } else if (path.endsWith("/commits") && holdHistoryCommit) {
                        holdHistoryCommit = false;
                        signalHistoryCommit();
                        await historyCommitResponse;
                        return false;
                    } else if (/^\/canvas-runtime\/projects\/[^/]+\/assets$/.test(path) && request.method() === "POST") {
                        const input = request.postDataJSON();
                        const asset = savedAssets.get(input.assetId);
                        assert.ok(asset, "项目关联必须使用已保存的素材");
                        await route.fulfill({ json: { asset: { ...asset, category: input.category } } });
                    } else if (/^\/canvas-runtime\/resources\/50[12]\/file$/.test(path)) {
                        const variant = new URL(request.url()).searchParams.get("variant");
                        await route.fulfill({ contentType: "video/mp4", headers: { ETag: variant ? '"501:pb"' : '"501"' }, body: path.includes("501") && !prepared && !variant ? Buffer.from("decode-error-fixture") : preview });
                    } else if (/^\/canvas-runtime\/resources\/50[12]\/playback$/.test(path)) {
                        prepareCalls++; prepared = true;
                        assert.equal(request.headers()["x-canvas-key"], "parity-canvas");
                        await route.fulfill({ json: { resource: resource(path.includes("502") ? "502" : "501") } });
                    } else if (/^\/canvas-runtime\/resources\/50[12]$/.test(path)) {
                        await route.fulfill({ json: { resource: resource(path.endsWith("502") ? "502" : "501") } });
                    } else if (path === "/canvas-runtime/timeline/transcription-models") {
                        await route.fulfill({ json: { models: [{ id: "71", displayName: "测试转写渠道" }] } });
                    } else if (path === "/canvas-runtime/timeline/transcriptions") {
                        transcriptions++;
                        assert.equal(request.postDataJSON().resourceId, "502");
                        assert.equal(request.postDataJSON().model_config_id, "71");
                        await route.fulfill({ status: 202, json: { ...task, id: "831", type: "timeline_transcription", status: "succeeded", resultJson: JSON.stringify({ segments: [{ startMs: 0, endMs: 450, text: "转写字幕" }], srt: "", language: "zh" }) } });
                    } else if (path === "/canvas-runtime/tasks/831") {
                        await route.fulfill({ json: { ...task, id: "831", type: "timeline_transcription", status: "succeeded", resultJson: JSON.stringify({ segments: [{ startMs: 0, endMs: 450, text: "转写字幕" }], srt: "", language: "zh" }) } });
                    } else if (path === "/canvas-runtime/tasks" && !new URL(request.url()).searchParams.get("activeOnly")) {
                        historyReads++;
                        const { resultJson, previewUrl, ...summary } = task;
                        await route.fulfill({ json: [summary] });
                    } else if (path === "/canvas-runtime/tasks/811") {
                        detailReads++;
                        await new Promise(resolve => setTimeout(resolve, 300));
                        if (detailReads === 1) await route.fulfill({ status: 503, json: { error: { code: "fixture_preview_failed", message: "预览暂不可用" } } });
                        else await route.fulfill({ json: task });
                    } else if (path === "/canvas-runtime/style-profiles") {
                        await route.fulfill({ json: { profiles: [] } });
                    } else if (path === "/canvas-runtime/style-profiles/preferences") {
                        await route.fulfill({ json: { favorites: [], recent: [] } });
                    } else return false;
                    return true;
                } });
                await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas?libtvChrome=1`);
                await page.locator('[data-node-id="video-one"]').waitFor({ state: "visible", timeout: 60000 });
                const exitFocus = page.getByRole("button", { name: "退出专注模式", exact: true });
                if (await exitFocus.isVisible()) await exitFocus.click();
                await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                await page.locator('[data-node-id="video-one"]').getByRole("button", { name: "播放 测试视频", exact: true }).click();
                await page.locator('[data-node-id="video-one"]').getByRole("button", { name: "播放 测试视频", exact: true }).waitFor({ state: "hidden" });
                await page.waitForFunction(() => { const video = document.querySelector('[data-node-id="video-one"] video'); return video && video.readyState >= 2; }, undefined, { timeout: 15000 }).catch(async error => {
                    throw new Error(`${error.message}\n${JSON.stringify({ prepareCalls, prepared, resourceCalls, errors, unimplemented: [...api.unimplemented], media: await page.locator('[data-node-id="video-one"]').evaluate(element => ({ text: element.innerText, player: element.querySelector("[data-media-player]")?.outerHTML.slice(0, 4000), videos: [...element.querySelectorAll("video")].map(video => ({ src: video.src, ready: video.readyState, error: video.error?.message })) })) })}`, { cause: error });
                });
                assert.ok(prepareCalls >= 1, "解码失败应准备兼容预览");
                const shortcutsButton = page.getByRole("button", { name: "画布快捷键", exact: true });
                await shortcutsButton.click();
                const shortcuts = page.getByRole("dialog", { name: "画布快捷键", exact: true });
                await shortcuts.waitFor();
                const bounds = await shortcuts.boundingBox();
                assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= viewport.width + 1);
                assert.ok(bounds.y >= 0 && bounds.y + bounds.height < viewport.height);
                await page.keyboard.press("Escape");
                await shortcuts.waitFor({ state: "hidden" });
                await page.waitForFunction(element => element === document.activeElement, await shortcutsButton.elementHandle(), { timeout: 3000 });

                await page.getByRole("button", { name: "添加节点", exact: true }).click();
                await page.getByRole("button", { name: "上传", exact: true }).click();
                let dialog = page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: "添加素材", exact: true }) });
                await dialog.waitFor();
                const before = structuredClone(api.document().nodes);
                await dialog.locator('input[type="file"]').setInputFiles([{ name: "one.txt", mimeType: "text/plain", buffer: Buffer.from("第一个文本") }, { name: "two.md", mimeType: "text/markdown", buffer: Buffer.from("第二个文本") }]);
                await dialog.getByRole("button", { name: "移除 two.md", exact: true }).click();
                assert.equal(await dialog.getByRole("button", { name: "添加到画布（1）", exact: true }).isEnabled(), true);
                assert.deepEqual(api.document().nodes, before, "确认前不插入节点");
                await dialog.locator("#canvas-media-url").fill("http://media.example.test/video.mp4");
                assert.equal(await dialog.getByRole("button", { name: "添加链接", exact: true }).isEnabled(), false);
                await dialog.locator("#canvas-media-url").fill("https://media.example.test/video.mp4");
                for (let attempt = 0; attempt < 2; attempt++) {
                    const importButton = dialog.getByRole("button", { name: "添加链接", exact: true });
                    await Promise.all([
                        page.waitForResponse(response => new URL(response.url()).pathname.endsWith("/resources/import")),
                        importButton.click(),
                    ]);
                    await dialog.getByRole("alert").getByText("服务暂时不可用，请稍后重试。", { exact: true }).waitFor();
                    await page.waitForFunction(button => button.getAttribute("aria-busy") === "false", await importButton.elementHandle());
                }
                assert.equal(urlImportKeys.length, 2);
                assert.ok(urlImportKeys[0]);
                assert.equal(urlImportKeys[0], urlImportKeys[1], "相同链接失败重试沿用幂等身份");
                assert.deepEqual(api.document().nodes, before, "链接失败不插入节点");
                await dialog.getByRole("button", { name: /取\s*消/ }).click();
                assert.deepEqual(api.document().nodes, before);
                await page.getByRole("button", { name: "添加节点", exact: true }).click();
                await page.getByRole("button", { name: "上传", exact: true }).click();
                dialog = page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: "添加素材", exact: true }) });
                await dialog.locator('input[type="file"]').setInputFiles({ name: "confirmed.txt", mimeType: "text/plain", buffer: Buffer.from("确认后插入文本") });
                await dialog.getByRole("button", { name: "添加到画布（1）", exact: true }).click();
                await page.waitForFunction(() => [...document.querySelectorAll('[data-node-id]')].length === 3);
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                await waitForSavedDocument(api, doc => doc.nodes.some(node => node.type === "text" && node.metadata?.content === "确认后插入文本"));
                assert.equal(api.document().nodes.find(node => node.type === "text").metadata.content, "确认后插入文本");
                await page.keyboard.press("Delete");
                await page.waitForFunction(() => document.querySelectorAll('[data-node-id]').length === 2);
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                await waitForSavedDocument(api, doc => doc.nodes.length === 2);

                await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                const audio = page.locator('[data-node-id="audio-one"]');
                await audio.hover();
                await audio.click({ position: { x: 70, y: 8 } });
                await page.getByRole("button", { name: "字幕", exact: true }).click();
                const subtitles = page.getByRole("dialog").filter({ hasText: "字幕编辑" });
                await subtitles.waitFor();
                await subtitles.getByRole("button", { name: "导入字幕", exact: true }).click();
                await page.getByRole("menuitem", { name: "导入 SRT", exact: true }).waitFor({ state: "visible" });
                await page.keyboard.press("Escape");
                const textFile = { name: "captions.txt", mimeType: "text/plain", buffer: Buffer.from("第一句\n第二句") };
                await subtitles.locator('input[accept=".txt,text/plain"]').setInputFiles(textFile);
                await page.waitForFunction(() => document.querySelector('.canvas-subtitle-dialog textarea[placeholder="字幕文本"]')?.value === "第一句");
                await subtitles.locator('input[accept=".srt"]').setInputFiles({ name: "invalid.srt", mimeType: "text/plain", buffer: Buffer.from("不是有效字幕") });
                await page.getByText("未解析到有效字幕", { exact: false }).waitFor();
                assert.equal(await subtitles.getByPlaceholder("字幕文本").first().inputValue(), "第一句", "无效导入保留原草稿");
                for (let repeat = 0; repeat < 2; repeat++) {
                    await subtitles.locator('input[accept=".srt"]').setInputFiles({ name: "valid.srt", mimeType: "text/plain", buffer: Buffer.from("1\n00:00:00,000 --> 00:00:00,450\n导入字幕\n") });
                    await page.waitForFunction(() => document.querySelector('.canvas-subtitle-dialog textarea[placeholder="字幕文本"]')?.value === "导入字幕");
                }
                await subtitles.getByRole("button", { name: "刷新转写模型", exact: true }).click();
                await subtitles.getByText("宿主 Whisper 服务", { exact: true }).click();
                await page.locator('.ant-select-dropdown .ant-select-item-option').filter({ hasText: "测试转写渠道" }).click();
                await subtitles.getByRole("button", { name: "自动转写字幕", exact: true }).click();
                await page.waitForFunction(() => document.querySelector('.canvas-subtitle-dialog textarea[placeholder="字幕文本"]')?.value === "转写字幕");
                assert.equal(await subtitles.getByPlaceholder("字幕文本").first().inputValue(), "转写字幕");
                assert.equal(transcriptions, 1);
                await subtitles.getByRole("button", { name: /保\s*存/ }).click();
                await subtitles.waitFor({ state: "hidden" });
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                await waitForSavedDocument(api, doc => doc.nodes.find(node => node.id === "audio-one")?.metadata?.subtitleEntries?.[0]?.text === "转写字幕");
                assert.equal(api.document().nodes.find(node => node.id === "audio-one").metadata.subtitleEntries[0].text, "转写字幕");

                await page.getByRole("button", { name: "添加节点", exact: true }).click();
                await page.getByRole("button", { name: "从生成历史选择", exact: true }).click();
                const history = page.getByRole("dialog", { name: "从生成历史选择", exact: true });
                const card = history.getByRole("button", { name: "插入视频：历史测试视频", exact: true });
                await card.waitFor();
                const firstRead = historyReads;
                await history.evaluate(dialog => Promise.all(dialog.getAnimations({ subtree: true })
                    .filter(animation => animation.effect?.getTiming().iterations !== Infinity)
                    .map(animation => animation.finished.catch(() => {}))));
                await card.focus();
                await card.hover();
                await card.getByRole("status").filter({ hasText: "服务暂时不可用，请稍后重试。" }).waitFor();
                await card.getByRole("button", { name: "重新加载", exact: true }).press("Enter", { timeout: 5000 });
                await card.locator("video").waitFor({ timeout: 10000 }).catch(async error => {
                    const key = await page.evaluate(async task => {
                        const { generationHistoryVideoStorageKey } = await import("/canvas-app/src/components/canvas/canvas-generation-history-picker.tsx");
                        return generationHistoryVideoStorageKey(task);
                    }, task);
                    const element = await card.evaluate(card => {
                        const box = card.getBoundingClientRect();
                        return { html: card.outerHTML, hovered: card.matches(":hover"), focused: card === document.activeElement,
                            hit: document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)?.outerHTML };
                    });
                    throw new Error(`${error.message}\n${JSON.stringify({ key, element, resourceCalls, errors })}`, { cause: error });
                });
                await page.waitForFunction(() => { const video = document.querySelector('.ant-modal-content [aria-label="生成视频预览"]'); return video && !video.paused && video.readyState >= 2; });
                assert.equal(api.document().nodes.length, 2, "键盘重试预览不得触发卡片插入");
                await card.focus();
                await page.mouse.move(viewport.width - 4, viewport.height - 4);
                await card.locator("video").waitFor();
                await new Promise(resolve => setTimeout(resolve, 5300));
                assert.ok(historyReads > firstRead, "打开历史时应自动刷新");
                const detailsBeforeSelect = detailReads;
                holdHistoryAsset = true;
                await card.click();
                await historyAssetRequest;
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                assert.equal(await card.getAttribute("aria-busy"), "true", "素材保存期间仍显示插入中");
                await card.press("Enter");
                releaseHistoryAsset();
                await history.getByRole("alert").filter({ hasText: "服务暂时不可用，请稍后重试。" }).waitFor();
                assert.equal(historyAssetAttempts, 1, "保存等待中重复确认不得重复创建素材");
                assert.equal(api.document().nodes.length, 2, "素材保存失败不插入节点");
                assert.equal(await card.getAttribute("aria-busy"), "false");
                holdHistoryCommit = true;
                await card.click();
                await historyCommitRequest;
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                assert.equal(await card.getAttribute("aria-busy"), "true", "画布提交期间仍显示插入中");
                await card.press("Enter");
                assert.equal(await card.getAttribute("aria-busy"), "true");
                releaseHistoryCommit();
                await history.waitFor({ state: "hidden" });
                assert.equal(detailReads, detailsBeforeSelect + 2, "首次失败和明确重试各只读取一次详情");
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                await waitForSavedDocument(api, doc => doc.nodes.filter(node => node.type === "video").length === 2);
                assert.equal(api.document().nodes.filter(node => node.type === "video").length, 2);
                assert.deepEqual([...api.unimplemented], []);
                await page.screenshot({ path: resolve(`.runtime/browser/canvas-alignment-${viewport.width}.png`) });
                assert.deepEqual(errors, []);
            } catch (error) {
                const pages = context.pages();
                const page = pages[0];
                await page?.screenshot({ path: resolve(`.runtime/browser/canvas-alignment-failure-${viewport.width}.png`) }).catch(() => {});
                const diagnostics = await page?.evaluate(() => ({ dialogs: [...document.querySelectorAll('[role="dialog"]')].map(dialog => ({
                    buttons: [...dialog.querySelectorAll("button")].map(button => button.outerHTML),
                    html: dialog.outerHTML.slice(0, 1500),
                    ancestors: [...(function* () { let parent = dialog.parentElement; while (parent) { yield parent; parent = parent.parentElement; } })()].map(parent => ({ tag: parent.tagName, class: parent.className, ariaHidden: parent.getAttribute("aria-hidden"), inert: parent.inert })),
                })) })).catch(() => null);
                throw new Error(`${error.stack}\nViewport: ${viewport.width}\n${JSON.stringify(diagnostics)}\n${await page?.locator("body").innerText().catch(() => "")}`, { cause: error });
            } finally { await context.close(); }
        }
    } finally { await browser?.close(); await server.close(); }
});



test("独立画布角色直接读取本图设定，重命名保存后恢复且不请求来源目录", { timeout: 120000 }, async () => {
    const baseUrl = "http://127.0.0.1:4182";
    const server = await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4182, strictPort: true }, logLevel: "error" });
    await server.listen(); let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage(), requests = [], errors = [];
        page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) requests.push(request.url()); });
        page.on("pageerror", error => errors.push(error.message));
        const api = await installApi(page, { nodes: [{ ...initial.nodes[0], title: "阿青", metadata: { workflowKind: "character", characterName: "阿青", characterDefinition: { role: "主角", appearance: "青衣", voiceTimbre: "低沉" } } }] });
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        const node = page.locator('[data-node-id="text-one"]');
        await node.waitFor({ timeout: 60000 });
        await node.dblclick();
        await page.getByRole("heading", { name: "阿青", exact: true }).waitFor();
        assert.ok(await page.getByText("青衣", { exact: true }).isVisible());
        assert.ok(await page.getByText("低沉", { exact: true }).isVisible());
        const details = page.getByRole("dialog");
        await details.locator(".ant-modal-close").click();
        await details.waitFor({ state: "hidden" });
        await page.getByRole("button", { name: "编辑节点名称：阿青", exact: true }).click();
        const title = page.getByRole("textbox", { name: "节点名称", exact: true });
        await title.fill("阿青的角色卡"); await title.press("Enter");
        await waitForSavedDocument(api, document => document.nodes[0].title === "阿青的角色卡");
        assert.equal(Object.hasOwn(api.document(), "projectId"), false);
        assert.equal(api.document().nodes[0].metadata.characterDefinition.appearance, "青衣");
        await page.reload();
        await page.getByRole("button", { name: "编辑节点名称：阿青的角色卡", exact: true }).waitFor();
        assert.equal(requests.some(url => /source-project|character-catalog|character-images|\/episodes/.test(url)), false);
        assert.deepEqual(errors, []);
        await context.close();
    } finally { await browser?.close(); await server.close(); }
});

test("多选画布媒体可通过右键菜单按视觉顺序发起批量下载", { timeout: 240000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4197";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? null : await createServer({ cacheDir: resolve(".runtime/vite-e2e-batch-download"), server: { host: "127.0.0.1", port: 4197, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const [width, theme] of [[1280, "light"], [1440, "dark"]]) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce", acceptDownloads: true });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.message));
            const api = await installApi(page, {
                nodes: [
                    { id: "image-one", type: "image", title: "场景", position: { x: 200, y: 260 }, width: 320, height: 220, metadata: { content: "/api/v1/canvas-runtime/resources/1001/file", storageKey: "resource:1001", mimeType: "image/png" } },
                    { id: "audio-one", type: "audio", title: "对白", position: { x: 600, y: 260 }, width: 320, height: 220, metadata: { content: "/api/v1/canvas-runtime/resources/1002/file", storageKey: "resource:1002", mimeType: "audio/wav" } },
                ],
                route: async (route, path) => {
                    if (path === "/canvas-runtime/resources/normalize") {
                        const ids = route.request().postDataJSON().resource_ids;
                        await route.fulfill({ json: { resource_map: Object.fromEntries(ids.map(id => [id, id])), resource_aliases: {} } });
                        return true;
                    }
                    if (/^\/canvas-runtime\/resources\/100[12]$/.test(path)) {
                        const id = path.split("/").at(-1);
                        await route.fulfill({ json: { resource: { id, userId: "111", kind: id === "1001" ? "image" : "audio", status: "ready", provider: "minio", publicUrl: `${path}/file`, mimeType: id === "1001" ? "image/png" : "audio/wav", size: 68 } } });
                        return true;
                    }
                    if (!/^\/canvas-runtime\/resources\/100[12]\/file$/.test(path)) return false;
                    const imageFile = path.includes("1001");
                    await route.fulfill({ status: 200, contentType: imageFile ? "image/png" : "audio/wav", body: Buffer.from(imageFile ? "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=" : "UklGRg==", "base64") });
                    return true;
                },
            });
            api.document().appearance = { mode: theme };
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "commit" });
            const image = page.locator('[data-node-id="image-one"]');
            const audio = page.locator('[data-node-id="audio-one"]');
            await image.waitFor({ state: "visible", timeout: 45000 }).catch(async error => {
                await page.screenshot({ path: resolve(`.runtime/browser/canvas-batch-download-load-failure-${width}-${theme}.png`) });
                throw new Error(`${error.message}\n${JSON.stringify({ errors, unimplemented: [...api.unimplemented], body: (await page.locator("body").innerText()).slice(0, 2000) })}`, { cause: error });
            });
            await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            await image.click({ position: { x: 80, y: 8 } });
            await audio.click({ modifiers: ["Shift"], position: { x: 80, y: 8 } });
            await page.locator("[data-canvas-selection-bounds]").waitFor();
            await page.mouse.click(80, 200, { button: "right" });
            await page.locator("[data-canvas-context-menu]").getByRole("button", { name: "批量下载素材 (2)", exact: true }).waitFor({ state: "visible" });
            await image.click({ button: "right", position: { x: 80, y: 8 } });
            const batch = page.locator("[data-canvas-context-menu]").getByRole("button", { name: "批量下载素材 (2)", exact: true });
            await batch.waitFor({ state: "visible", timeout: 8000 });
            await page.screenshot({ path: resolve(`.runtime/browser/canvas-batch-download-${width}-${theme}.png`) });
            const first = page.waitForEvent("download", { timeout: 10000 });
            const notice = page.getByText("已发起 2 个素材下载", { exact: true }).waitFor({ state: "visible" });
            await batch.focus();
            await batch.press("Enter");
            assert.equal((await first).suggestedFilename(), "01_场景.png");
            await notice;
            await page.waitForFunction(() => {
                const text = Array.from(document.querySelectorAll('[aria-live="polite"]')).find(element => element.textContent.includes("已发起 2 个素材下载"));
                return text && Number.parseFloat(getComputedStyle(text).opacity) >= 0.98;
            });
            await page.screenshot({ path: resolve(`.runtime/browser/canvas-batch-download-feedback-${width}-${theme}.png`) });
            assert.deepEqual([...api.unimplemented], []);
            assert.deepEqual(errors, []);
            await context.close();
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("关联节点视口保持可见并只做必要平移", { timeout: 180000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4196";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? null : await createServer({ cacheDir: resolve(".runtime/vite-e2e-connected-viewport"), server: { host: "127.0.0.1", port: 4196, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        for (const scenario of [
            { name: "visible", width: 1440, sourceX: 140, sidebar: false, moves: false },
            { name: "overflow", width: 1440, sourceX: 700, sidebar: false, moves: true },
            { name: "sidebar", width: 1280, sourceX: 630, sidebar: true, moves: true },
        ]) {
            const context = await browser.newContext({ viewport: { width: scenario.width, height: 900 }, reducedMotion: "reduce" });
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.message));
            try {
                await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
                const api = await installApi(page, { nodes: [{ ...initial.nodes[0], position: { x: scenario.sourceX, y: 260 } }] });
                api.document().viewport = { x: 1, y: 1, k: 1 };
                await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "domcontentloaded", timeout: 60000 });
                const source = page.locator('[data-node-id="text-one"]');
                await source.waitFor({ state: "visible", timeout: 60000 });
                await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
                if (scenario.sidebar) {
                    await page.getByRole("button", { name: "AI 创作助手", exact: true }).click();
                    await page.getByRole("textbox", { name: "给助手的消息" }).waitFor({ state: "visible" });
                }
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                const read = () => page.evaluate(() => {
                    const viewport = document.querySelector("[data-canvas-viewport]");
                    const source = document.querySelector('[data-node-id="text-one"]');
                    const node = document.querySelector('[data-node-id]:not([data-node-id="text-one"])');
                    const box = element => {
                        const rect = element.getBoundingClientRect();
                        return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom, width: rect.width, height: rect.height };
                    };
                    return {
                        viewport: box(viewport), source: box(source), target: node ? box(node) : null,
                        transform: { x: Number.parseFloat(viewport.style.getPropertyValue("--canvas-live-x")), y: Number.parseFloat(viewport.style.getPropertyValue("--canvas-live-y")), k: Number.parseFloat(viewport.style.getPropertyValue("--canvas-live-scale")) },
                    };
                });
                const before = await read();
                const predictedRight = before.source.right + (96 + 350) * before.transform.k;
                const safeRight = before.viewport.right - 24;
                const expectedDx = Math.min(0, safeRight - predictedRight);
                assert.equal(expectedDx < -1, scenario.moves, JSON.stringify({ scenario, before, predictedRight, safeRight }));
                if (scenario.sidebar) assert.ok(before.viewport.width < scenario.width - 200, JSON.stringify(before));
                await source.hover();
                await source.getByRole("button", { name: /^输出连接点，/ }).click();
                await page.locator("[data-connection-create-menu]").getByRole("button", { name: "文本", exact: true }).click();
                await page.locator('[data-node-id]:not([data-node-id="text-one"])').waitFor({ state: "visible" });
                await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
                const after = await read();
                console.log(JSON.stringify({ scenario: scenario.name, before, after, expectedDx }));
                await page.screenshot({ path: resolve(`.runtime/browser/canvas-connected-viewport-${scenario.name}.png`) });
                assert.ok(Math.abs(after.transform.x - before.transform.x - expectedDx) < 1, JSON.stringify({ scenario, before, after, expectedDx }));
                assert.ok(Math.abs(after.transform.y - before.transform.y) < 1, JSON.stringify({ scenario, before, after }));
                assert.equal(after.transform.k, before.transform.k);
                assert.ok(after.target.left >= after.viewport.left + 23 && after.target.right <= after.viewport.right - 23, JSON.stringify({ scenario, after }));
                assert.ok(after.target.top >= after.viewport.top + 63 && after.target.bottom <= after.viewport.bottom - 71, JSON.stringify({ scenario, after }));
                await waitForSavedDocument(api, document => document.nodes.length === 2 && document.connections.length === 1);
                assert.deepEqual([...api.unimplemented], []);
                assert.deepEqual(errors, []);
            } catch (error) {
                await page.screenshot({ path: resolve(`.runtime/browser/canvas-connected-viewport-failure-${scenario.name}.png`) }).catch(() => {});
                throw error;
            } finally { await context.close(); }
        }
    } finally { await browser?.close(); await server?.close(); }
});

test("批量下载展示失败素材并仅重试失败项", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4195";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? null : await createServer({ cacheDir: resolve(".runtime/vite-e2e-batch-download-retry"), server: { host: "127.0.0.1", port: 4195, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const page = await context.newPage();
        const errors = [];
        page.on("pageerror", error => errors.push(error.message));
        try {
            const image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=";
            const nodes = ["成功", "失败", "取消"].map((title, index) => ({
                id: `image-${index + 1}`, type: "image", title, position: { x: 160 + index * 400, y: 260 }, width: 320, height: 220,
                metadata: { content: image, storageKey: `resource:${index + 1}`, mimeType: "image/png" },
            }));
            const api = await installApi(page, { nodes, route: async (route, path) => {
                if (/^\/canvas-runtime\/resources\/[123]\/file$/.test(path)) {
                    await route.fulfill({ contentType: "image/png", body: Buffer.from(image.split(",")[1], "base64") });
                    return true;
                }
                if (path !== "/canvas-runtime/resources/normalize") return false;
                const ids = route.request().postDataJSON().resource_ids;
                await route.fulfill({ json: { resource_map: Object.fromEntries(ids.map(id => [id, id])), resource_aliases: {} } });
                return true;
            } });
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "domcontentloaded", timeout: 60000 });
            await page.locator('[data-node-id="image-1"]').waitFor({ state: "visible", timeout: 60000 });
            await page.evaluate(() => {
                window.batchSaveCalls = [];
                window.go = { main: { DesktopApp: { SaveOwnedMedia: async (fileName, resourceId) => {
                    window.batchSaveCalls.push({ fileName, resourceId });
                    if (resourceId === "2" && window.batchSaveCalls.filter(call => call.resourceId === "2").length === 1) throw new Error("测试失败");
                    return resourceId !== "3";
                } } } };
            });
            await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
            for (const [index, id] of ["image-1", "image-2", "image-3"].entries()) {
                await page.locator(`[data-node-id="${id}"]`).click({ modifiers: index ? ["Shift"] : [], position: { x: 80, y: 8 } });
            }
            await page.locator('[data-node-id="image-1"]').click({ button: "right", position: { x: 80, y: 8 } });
            await page.locator("[data-canvas-context-menu]").getByRole("button", { name: "批量下载素材 (3)", exact: true }).click();
            await page.getByText("02_失败.png", { exact: true }).waitFor({ state: "visible", timeout: 10000 });
            await page.screenshot({ path: resolve(".runtime/browser/canvas-batch-download-retry-failed.png") });
            await page.getByRole("button", { name: "重试失败项", exact: true }).click();
            await page.waitForFunction(() => window.batchSaveCalls.length === 4);
            assert.deepEqual(await page.evaluate(() => window.batchSaveCalls), [
                { fileName: "01_成功.png", resourceId: "1" },
                { fileName: "02_失败.png", resourceId: "2" },
                { fileName: "03_取消.png", resourceId: "3" },
                { fileName: "02_失败.png", resourceId: "2" },
            ]);
            await page.getByText("已发起 1 个素材下载", { exact: true }).waitFor({ state: "visible" });
            assert.equal(await page.getByRole("button", { name: "重试失败项", exact: true }).count(), 0);
            assert.deepEqual([...api.unimplemented], []);
            assert.deepEqual(errors, []);
        } finally { await context.close(); }
    } finally { await browser?.close(); await server?.close(); }
});


test("首页图片节点直达提示词，画布选材仍读取画布资产库", { timeout: 120000 }, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4197";
    const server = process.env.CANVAS_BROWSER_BASE_URL ? null : await createServer({ cacheDir: testCacheDir, server: { host: "127.0.0.1", port: 4197, strictPort: true }, logLevel: "error" });
    await server?.listen();
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        for (const viewport of [{ width: 1280, height: 720 }, { width: 1440, height: 900 }]) {
            const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const page = await context.newPage();
            const prompt = "窗边植物，侧光从左进入。";
            const img = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAGklEQVR4nGPoWHXmPyWYYdSAUQNGDRguBgAAg4/9H3pBC7cAAAAASUVORK5CYII=";
            const asset = {
                id: "canvas-picture", userId: "111", kind: "image", title: "仅画布图库可见的场景", category: "environment",
                status: "confirmed", tags: [], coverUrl: img, createdAt: initial.createdAt, updatedAt: initial.updatedAt,
                data: { dataUrl: img, width: 16, height: 16, bytes: Buffer.from(img.split(",")[1], "base64").length, mimeType: "image/png" },
            };
            let reads = 0;
            const api = await installApi(page, {
                nodes: [{ id: "home-generation", type: "image", title: "图片生成", position: { x: 240, y: 200 }, width: 320, height: 220, metadata: { nodeRole: "generator", prompt } }],
                route: async (route, path) => {
                    const query = new URL(route.request().url()).searchParams;
                    if (path !== "/canvas-runtime/assets" || !query.has("page")) return false;
                    reads++;
                    const assets = query.has("q") && !asset.title.includes(query.get("q")) ? [] : [asset];
                    await route.fulfill({ json: { assets, categoryCounts: { environment: 1 }, page: 1, pageSize: 40, total: assets.length, hasMore: false } });
                    return true;
                },
            });
            await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas?node=home-generation`);
            const editor = page.getByRole("textbox", { name: "图片提示词" });
            await editor.waitFor({ state: "visible", timeout: 45000 });
            assert.equal(await editor.evaluate(element => element.isContentEditable ? element.innerText : element.value), prompt);
            await page.mouse.click(85, 200, { button: "right" });
            await page.getByRole("button", { name: "从素材库插入", exact: true }).click();
            const picker = page.getByRole("dialog").filter({ has: page.getByRole("textbox", { name: "搜索素材" }) });
            const item = picker.getByRole("button", { name: asset.title, exact: true });
            await item.click();
            assert.equal(await item.getAttribute("aria-pressed"), "true");
            const details = picker.getByRole("button", { name: `查看素材详情：${asset.title}` });
            assert.equal(await details.evaluate(button => button.offsetParent === button.closest("article")), true);
            await page.screenshot({ path: resolve(`.runtime/browser/canvas-library-${viewport.width}.png`), animations: "disabled" });
            await picker.getByRole("textbox", { name: "搜索素材" }).fill("找不到的素材");
            await picker.getByText("这个分类还没有素材", { exact: true }).waitFor();
            await picker.getByRole("button", { name: "取消", exact: true }).click();
            await picker.waitFor({ state: "hidden" });
            assert.ok(reads >= 2);
            assert.ok(![...api.unimplemented].some((key) => key.includes("/media-library/items")));
            await context.close();
        }
    } finally { await browser.close(); await server?.close(); }
});

test('组容器：快捷键、拖动、拓扑回执、复制重映射和循环拦截', {timeout:150000}, async () => {
    const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || 'http://127.0.0.1:4189';
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({ cacheDir:testCacheDir,server:{host:'127.0.0.1',port:4189,strictPort:true},logLevel:'error' });
    await server?.listen(); const browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try { for (const cycle of [false,true]) {
        const context = await browser.newContext({viewport:{width:1440,height:900},reducedMotion:'reduce',permissions:['clipboard-read','clipboard-write']});
        await context.addCookies([{name:'sd_csrf',value:'browser-fixture',url:baseUrl}]);
        const page = await context.newPage(), calls=[], tasks=new Map();
        let resume; const secondRequest = new Promise(resolve => { resume=resolve; });
        const nodes=['a','b','c'].map((id,i)=>({id,type:'text',title:'镜头 '+id,position:{x:260+i*260,y:300},width:210,height:148,metadata:{prompt:'写镜头 '+id,model:'host-71::fixture-text'}}));
        const api=await installApi(page,{nodes,models:[{id:'71',name:'测试文字',model_key:'fixture-text',provider:'fixture',service_type:'text',enabled:true,has_api_key:true,is_default:true}],route: async (route,path)=>{
            const req=route.request();
            if(path==='/canvas-runtime/tasks' && req.method()==='POST') {
                const input=req.postDataJSON(), source=input.input.metadata.sourceNodeId; calls.push(source);
                if (source === 'b') await secondRequest;
                const id=String(881+calls.length); const task={id,projectId:initial.id,type:'canvas_text',operation:'text',status:'succeeded',attempts:1,createdAt:initial.createdAt,updatedAt:initial.updatedAt,resultJson:JSON.stringify({mode:'text',text:'完成 '+source})}; tasks.set(id,task);
                await route.fulfill({status:202,json:task});
            } else if(path.endsWith('/text-events')) await route.fulfill({contentType:'text/event-stream',body:'event: terminal\ndata: {}\n\n'});
            else if(tasks.has(path.split('/').at(-1))) await route.fulfill({json:tasks.get(path.split('/').at(-1))});
            else if(path==='/canvas-runtime/ops/canvas.task.bind') {
                const {taskId,nodeId}=req.postDataJSON().params, doc=api.document();
                const node=doc.nodes.find(n=>n.id===nodeId); node.metadata={...node.metadata,taskId,status:'success',content:'完成 '+nodeId,generationEffectKeys:['attach-node:'+taskId+':'+nodeId+':0']};
                doc.revision=String(BigInt(doc.revision)+1n); await route.fulfill({json:{op:'canvas.task.bind',result:{bindingStatus:'bound',revision:doc.revision,canvas:doc}}});
            } else return false; return true;
        }});
        api.document().connections=[{id:'ab',fromNodeId:'a',toNodeId:'b'},{id:'bc',fromNodeId:'b',toNodeId:'c'},...(cycle?[{id:'ca',fromNodeId:'c',toNodeId:'a'}]:[])];
        await page.goto(baseUrl+'/canvas-app/canvas/parity-canvas'); await page.locator('[data-node-id="a"]').first().waitFor({timeout:60000});
        await page.keyboard.press('Control+k'); const search=page.getByRole('combobox',{name:'搜索命令'}); await search.fill('镜c'); await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter');
        await page.keyboard.press('Control+a'); await page.keyboard.press('Control+g');
        const group=page.locator('[data-canvas-frame-kind="group"]').first(); await group.waitFor();
        await waitForSavedDocument(api,doc=>doc.nodes.some(n=>n.metadata?.group));
        if(cycle) { await group.getByRole('button',{name:'执行'}).click(); await page.getByText('组内存在循环依赖，未执行任何节点').waitFor(); assert.equal(calls.length,0); await context.close(); continue; }
        await page.keyboard.press('Control+2'); await page.waitForTimeout(350);
        const before=structuredClone(api.document().nodes); const header=await group.locator('button[title=组]').boundingBox();
        const x=header.x+header.width*.5,y=header.y+header.height*.5;
        const hit=await page.evaluate(({x,y})=>document.elementFromPoint(x,y)?.outerHTML.slice(0,480),{x,y});
        assert.ok(await page.evaluate(({x,y})=>!!document.elementFromPoint(x,y)?.closest('[data-canvas-frame-kind="group"]'),{x,y}),JSON.stringify({header,x,y,hit}));
        await page.mouse.move(x,y);await page.mouse.down();
        assert.ok(await page.locator('[data-canvas-node-dragging="true"]').count(), '没有开始组拖动: '+hit);
        await page.mouse.move(x+48,y+48,{steps:5});await page.mouse.up();
        await waitForSavedDocument(api,doc=>doc.nodes.find(n=>n.id==='a').position.x!==before.find(n=>n.id==='a').position.x);
        const dx=api.document().nodes.find(n=>n.id==='a').position.x-before.find(n=>n.id==='a').position.x;
        for(const n of before) assert.equal(api.document().nodes.find(v=>v.id===n.id).position.x-n.position.x,dx);
        await page.keyboard.press('Control+c'); await page.keyboard.press('Control+v');
        await waitForSavedDocument(api,doc=>doc.nodes.filter(n=>n.metadata?.group).length===2);
        const copies=new Set(api.document().nodes.filter(n=>!before.some(v=>v.id===n.id)).map(n=>n.id));
        assert.equal(copies.size,4); assert.equal(api.document().connections.filter(e=>copies.has(e.fromNodeId)&&copies.has(e.toNodeId)).length,2);
        await page.keyboard.press('Control+Shift+g'); await waitForSavedDocument(api,doc=>doc.nodes.filter(n=>n.metadata?.group).length===1);
        await page.keyboard.press('Delete'); await waitForSavedDocument(api,doc=>doc.nodes.length===before.length);
        await group.getByRole('button',{name:'执行'}).click();
        try {
            await group.getByRole('button',{name:'1/3 停止'}).waitFor({timeout:15000});
            if(process.env.PLAYWRIGHT_OUTPUT_DIR) await page.screenshot({path:resolve(process.env.PLAYWRIGHT_OUTPUT_DIR,'group-progress.png')});
        } finally {resume();}
        await page.getByText('成功 3，失败 0，跳过 0').waitFor({timeout:30000}).catch(async error=>{throw Error(error.message+'; calls='+JSON.stringify(calls)+'; missing='+JSON.stringify([...api.unimplemented])+'; '+(await page.locator('body').innerText()).slice(-1300));});
        assert.deepEqual(calls,['a','b','c']); await context.close();
    }} finally {await browser.close();await server?.close();}
});
