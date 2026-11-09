import assert from "node:assert/strict";
import { realpathSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const frontendRoot = resolve(canvasRoot, "..");

test("表情编辑用同一原图冻结资源并制作裁片", { timeout: 180000 }, async t => {
    const server = await createServer({
        root: canvasRoot,
        cacheDir: resolve(canvasRoot, ".runtime/vite-e2e-emotion-source"),
        plugins: [{ name: "blank-emotion-source-test", configureServer(vite) {
            vite.middlewares.use("/blank-emotion-test", async (_req, res) => {
                res.setHeader("Content-Type", "text/html");
                res.end(await vite.transformIndexHtml("/canvas-app/blank-emotion-test", "<!doctype html><html><head><title>emotion source test</title></head><body></body></html>"));
            });
        } }],
        server: { host: "127.0.0.1", port: 0, strictPort: true, warmup: { clientFiles: [] },
            fs: { allow: [canvasRoot, frontendRoot, realpathSync(resolve(frontendRoot, "node_modules"))] } },
        logLevel: "error",
    });
    let browser;
    try {
        await new Promise((done, reject) => {
            server.httpServer.once("error", reject);
            server.httpServer.listen(0, "127.0.0.1", done);
        });
        const baseUrl = `http://127.0.0.1:${server.httpServer.address().port}`;
        browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
        const fixturePage = await browser.newPage();
        await fixturePage.goto(`${baseUrl}/blank-emotion-test`);
        const images = await fixturePage.evaluate(() => {
            const draw = (background, face) => {
                const canvas = document.createElement("canvas");
                canvas.width = 160;
                canvas.height = 120;
                const context = canvas.getContext("2d");
                context.fillStyle = background;
                context.fillRect(0, 0, 160, 120);
                context.fillStyle = face;
                context.fillRect(60, 40, 20, 20);
                return canvas.toDataURL("image/png");
            };
            return {
                stored: draw("rgb(230,20,40)", "rgb(20,230,40)"),
                changed: draw("rgb(40,20,230)", "rgb(230,230,20)"),
            };
        });
        await fixturePage.close();
        const storedBytes = Buffer.from(images.stored.split(",")[1], "base64");
        const changedBytes = Buffer.from(images.changed.split(",")[1], "base64");

        for (const scenario of [
            { name: "字节一致时复用永久资源", content: images.stored, sourceKey: "resource:101", background: [230, 20, 40, 255], face: [20, 230, 40, 255], upload: false },
            { name: "图片内容与原资源不一致时上传新原图", content: images.changed, sourceKey: "resource:202", background: [40, 20, 230, 255], face: [230, 230, 20, 255], upload: true },
        ]) await t.test(scenario.name, async () => {
            const context = await browser.newContext();
            const requests = [];
            const missing = [];
            try {
                await context.route("**/*", async route => {
                    const request = route.request();
                    const url = new URL(request.url());
                    if (url.origin !== baseUrl) {
                        missing.push(`${request.method()} ${url.origin}${url.pathname}`);
                        await route.abort();
                        return;
                    }
                    if (!url.pathname.startsWith("/api/")) return route.continue();
                    requests.push({ method: request.method(), path: url.pathname, query: url.search, headers: request.headers(), body: request.postDataBuffer() });
                    if (request.method() === "GET" && url.pathname === "/api/v1/canvas-runtime/resources/101/file") {
                        await route.fulfill({ contentType: "image/png", body: storedBytes });
                        return;
                    }
                    if (request.method() === "GET" && url.pathname === "/api/v1/canvas-runtime/resources/101") {
                        await route.fulfill({ json: { resource: { id: "101", status: "ready", provider: "minio", kind: "image" } } });
                        return;
                    }
                    if (request.method() === "POST" && url.pathname === "/api/v1/canvas-runtime/resources") {
                        await route.fulfill({ json: { resource: { id: "202", status: "ready", provider: "minio", kind: "image" } } });
                        return;
                    }
                    missing.push(`${request.method()} ${url.pathname}`);
                    await route.fulfill({ status: 404 });
                });
                const page = await context.newPage();
                await page.goto(`${baseUrl}/blank-emotion-test`);
                const result = await page.evaluate(async content => {
                    const { prepareEmotionGenerationSource } = await import("/canvas-app/src/lib/canvas/canvas-generation-task-sync.ts");
                    const { setActiveUserScope } = await import("/canvas-app/src/lib/user-scope.ts");
                    const { captureUserScope } = await import("/canvas-app/src/lib/user-scope-guard.ts");
                    setActiveUserScope("101");
                    const artifacts = await prepareEmotionGenerationSource({
                        content, storageKey: "resource:101", canvasId: "canvas-emotion-test", expectedScope: captureUserScope(),
                        faceBox: { id: "face", source: "manual", x: 60, y: 40, width: 20, height: 20 }, imageWidth: 160, imageHeight: 120,
                    });
                    const bitmap = await createImageBitmap(await (await fetch(artifacts.sourceDataUrl)).blob());
                    const canvas = document.createElement("canvas");
                    canvas.width = bitmap.width;
                    canvas.height = bitmap.height;
                    const context = canvas.getContext("2d");
                    context.drawImage(bitmap, 0, 0);
                    bitmap.close();
                    return {
                        sourceKey: artifacts.sourceStorageKey, imageWidth: artifacts.imageWidth, imageHeight: artifacts.imageHeight,
                        region: artifacts.editRegion, cropWidth: canvas.width, cropHeight: canvas.height,
                        background: [...context.getImageData(0, 0, 1, 1).data], face: [...context.getImageData(20, 20, 1, 1).data],
                    };
                }, scenario.content);
                assert.deepEqual(result, {
                    sourceKey: scenario.sourceKey, imageWidth: 160, imageHeight: 120,
                    region: { x: 43, y: 25, width: 54, height: 55 }, cropWidth: 54, cropHeight: 55,
                    background: scenario.background, face: scenario.face,
                });
                assert.deepEqual(missing, []);
                const reads = requests.filter(request => request.method === "GET");
                assert.equal(reads.length, 2);
                assert.ok(reads.every(request => request.headers["x-canvas-actor"] === "101"));
                assert.ok(reads.some(request => request.path.endsWith("/file") && request.query === "?proxy=1"));
                const uploads = requests.filter(request => request.method === "POST");
                assert.equal(uploads.length, Number(scenario.upload));
                if (scenario.upload) {
                    const upload = uploads[0];
                    assert.equal(upload.headers["x-canvas-actor"], "101");
                    assert.equal(upload.headers["x-canvas-key"], "canvas-emotion-test");
                    const form = await new Request("http://localhost", { method: "POST", headers: { "content-type": upload.headers["content-type"] }, body: upload.body }).formData();
                    assert.equal(form.get("kind"), "image");
                    assert.deepEqual(Buffer.from(await form.get("file").arrayBuffer()), changedBytes);
                }
            } finally { await context.close(); }
        });
    } finally { await browser?.close(); await server.close(); }
});
