import assert from "node:assert/strict";
import { resolve } from "node:path";
import test from "node:test";
import { chromium } from "playwright";
import { createServer } from "vite";

test("两个标签、刷新和账号切换使用 IndexedDB 原子去重真实输出", { timeout: 120000 }, async () => {
    const base = "http://127.0.0.1:4194";
    const server = await createServer({
        cacheDir: resolve(".runtime/vite-e2e-auto-download"),
        plugins: [{ name: "blank-auto-download-test", configureServer(vite) {
            vite.middlewares.use("/blank-test", (_req, res) => { res.setHeader("Content-Type", "text/html"); res.end("<!doctype html><title>test</title>"); });
        } }],
        server: { host: "127.0.0.1", port: 4194, strictPort: true }, logLevel: "error",
    });
    await server.listen();
    let browser;
    try {
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const context = await browser.newContext();
        const first = await context.newPage();
        const second = await context.newPage();
        await Promise.all([first.goto(`${base}/blank-test`), second.goto(`${base}/blank-test`)]);
        const claim = (page, account, index) => page.evaluate(async ({ account, index }) => {
            const module = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
            return Boolean(await module.claimCanvasAutoDownload(account, "task-one", index));
        }, { account, index });
        const result = await Promise.all([claim(first, "account-a", 7), claim(second, "account-a", 7)]);
        assert.deepEqual(result.sort(), [false, true]);
        await first.reload();
        assert.equal(await claim(first, "account-a", 7), false);
        assert.equal(await claim(second, "account-a", 8), true);
        assert.equal(await claim(first, "account-b", 7), true);
        assert.equal(await claim(first, "account-a", 7), false);
        const switched = await first.evaluate(async () => {
            const { autoDownloadCanvasTask, claimCanvasAutoDownload } = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
            const { setActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts");
            const { captureUserScope, userScopeMatches } = await import("/canvas-app/src/lib/user-scope-guard.ts");
            const task = { id: "scope-task", status: "running", outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "asset-2" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:102", mimeType: "image/png" }] }) };
            const downloads = [];
            setActiveUserScope("account-a");
            const oldScope = captureUserScope();
            const options = { title: "结果", scope: oldScope, eligible: true, enabled: () => true, isCurrent: () => userScopeMatches(oldScope), claim: claimCanvasAutoDownload,
                prepare: async () => setActiveUserScope("account-b"), download: async output => downloads.push(output.outputIndex), onError: () => {} };
            await autoDownloadCanvasTask(task, options);
            const oldClaimAvailable = Boolean(await claimCanvasAutoDownload("account-a", task.id, 2));
            const newScope = captureUserScope();
            await autoDownloadCanvasTask(task, { ...options, scope: newScope, isCurrent: () => userScopeMatches(newScope), prepare: async () => {} });
            return { downloads, oldClaimAvailable };
        });
        assert.deepEqual(switched, { downloads: [2], oldClaimAvailable: true });
        const retry = await first.evaluate(async () => {
            const { autoDownloadCanvasTask, claimCanvasAutoDownload } = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
            const { setActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts");
            const { captureUserScope, userScopeMatches } = await import("/canvas-app/src/lib/user-scope-guard.ts");
            const task = { id: "claim-race", status: "succeeded", outputs: [{ outputIndex: 2, mediaType: "image", materializedAssetId: "asset-2" }], resultJson: JSON.stringify({ images: [{ outputIndex: 2, storageKey: "resource:102", mimeType: "image/png" }] }) };
            const downloads = [];
            setActiveUserScope("account-a");
            const oldScope = captureUserScope();
            const options = { title: "结果", scope: oldScope, eligible: true, enabled: () => true, isCurrent: () => userScopeMatches(oldScope),
                claim: async (...args) => { const owner = await claimCanvasAutoDownload(...args); setActiveUserScope("account-b"); return owner; },
                prepare: async () => {}, download: async output => downloads.push(output.outputIndex), onError: () => {} };
            await autoDownloadCanvasTask(task, options);
            setActiveUserScope("account-a");
            const restored = captureUserScope();
            await autoDownloadCanvasTask(task, { ...options, scope: restored, isCurrent: () => userScopeMatches(restored), claim: claimCanvasAutoDownload });
            await autoDownloadCanvasTask(task, { ...options, scope: restored, isCurrent: () => userScopeMatches(restored), claim: claimCanvasAutoDownload });
            return downloads;
        });
        assert.deepEqual(retry, [2], "登记后切账号应释放本人未发起的记录，恢复后恰好下载一次");
        const nodeRetry = await first.evaluate(async () => {
            const { autoDownloadCanvasTask, claimCanvasAutoDownload } = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
            const { captureUserScope } = await import("/canvas-app/src/lib/user-scope-guard.ts");
            const task = { id: "node-race", status: "succeeded", outputs: [{ outputIndex: 3, mediaType: "image", materializedAssetId: "asset-3" }], resultJson: JSON.stringify({ images: [{ outputIndex: 3, storageKey: "resource:103", mimeType: "image/png" }] }) };
            const scope = captureUserScope(), downloads = [];
            let current = true;
            const options = { title: "结果", scope, eligible: true, enabled: () => true, isCurrent: () => current,
                claim: async (...args) => { const owner = await claimCanvasAutoDownload(...args); current = false; return owner; },
                prepare: async () => {}, download: async output => downloads.push(output.outputIndex), onError: () => {} };
            await autoDownloadCanvasTask(task, options);
            current = true;
            await autoDownloadCanvasTask(task, { ...options, claim: claimCanvasAutoDownload });
            await autoDownloadCanvasTask(task, { ...options, claim: claimCanvasAutoDownload });
            return downloads;
        });
        assert.deepEqual(nodeRetry, [3], "登记后节点失效应释放占位，恢复后恰好下载一次");
        const own = (page, name) => page.evaluate(async name => {
            const { claimCanvasAutoDownload } = await import("/canvas-app/src/lib/canvas/canvasAutoDownload.ts");
            window[name] = await claimCanvasAutoDownload("account-a", "token-test", 4);
            return Boolean(window[name]);
        }, name);
        assert.equal(await own(first, "oldOwner"), true);
        await second.evaluate(async () => {
            const db = await new Promise((resolve, reject) => { const request = indexedDB.open("canvas-auto-download", 1); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); });
            await new Promise((resolve, reject) => { const transaction = db.transaction("downloads", "readwrite"); transaction.objectStore("downloads").delete(["account-a", "token-test", 4]); transaction.oncomplete = resolve; transaction.onabort = () => reject(transaction.error); });
            db.close();
        });
        assert.equal(await own(second, "newOwner"), true);
        await first.evaluate(() => window.oldOwner.release());
        assert.equal(await own(first, "thirdOwner"), false, "旧 token 不能删除新持有者的登记");
        await second.evaluate(async () => { window.newOwner.start(); await window.newOwner.release(); });
        assert.equal(await own(first, "fourthOwner"), false, "已发起下载的登记不能释放");
        await context.close();
    } catch (error) {
        console.error(error);
        throw error;
    } finally { await browser?.close(); await server.close(); }
});
