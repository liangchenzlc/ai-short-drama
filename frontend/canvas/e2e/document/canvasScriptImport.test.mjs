import assert from "node:assert/strict";
import { realpathSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";
import { scriptDocx } from "../../tests/fixtures/scriptDocument.mjs";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const frontendRoot = resolve(canvasRoot, "..");
const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4176";
const timestamp = "2026-01-01T00:00:00Z";
const initial = {
    id: "script-import", workspaceProjectId: "9007199254740995", revision: "1",
    title: "剧本导入", canvasTitle: "主画布", createdAt: timestamp, updatedAt: timestamp,
    nodes: [{ id: "script", type: "script", title: "分镜脚本", position: { x: 100, y: 80 }, width: 920, height: 360,
        metadata: { prompt: "原始剧情", composerContent: "原始剧情", storyboard: { rows: [] } } }],
    connections: [], chatSessions: [], activeChatId: null, directorScenes: [],
    viewport: { x: 0, y: 0, k: 1 }, backgroundMode: "dots", showImageInfo: false,
};

async function installApi(page, nodes = initial.nodes, generation = false, connections = initial.connections) {
    let document = structuredClone({ ...initial, nodes, connections });
    let commits = 0;
    const uploads = [];
    const prepared = [];
    const missing = [];
    const assets = new Map();
    const row = { id: "shot:801:1", shotNumber: 1, durationSeconds: 5, plotDescription: "雨夜开场", videoMotionPrompt: "镜头推进", dialogue: "来了。", characters: [], assetBindings: [], status: "idle" };
    const model = { id: "71", name: "测试文本模型", model_key: "fixture-text", provider: "fixture", service_type: "text", enabled: true, has_api_key: true, is_default: true };
    const run = { id: "601", userId: "111", canvasId: initial.id, revision: "1", executionEpoch: "1", executionOwner: "fixture", status: "running", state: {}, createdAt: timestamp, updatedAt: timestamp };
    const submission = { id: "701", runId: "601", itemKey: "storyboard", requestHash: "fixture", execution: { model: "fixture-text", configHash: "fixture" } };
    const task = () => ({ id: "801", projectId: initial.id, type: "canvas_text", operation: "storyboard", status: "succeeded", prompt: prepared[0]?.prompt || "", attempts: 1, createdAt: timestamp, updatedAt: timestamp, resultJson: JSON.stringify({ title: "雨夜", rows: [row] }) });
    const summary = () => ({ id: "9007199254740993", source_key: document.id, project_id: document.workspaceProjectId,
        title: document.title, row_version: document.revision, schema_version: 1, created_at: timestamp, updated_at: timestamp });
    await page.route("**/api/v1/**", async route => {
        const request = route.request();
        const path = new URL(request.url()).pathname.replace("/api/v1", "");
        let body;
        if (path === "/auth/me") body = { user: { id: "111", username: "canvas-test", display_name: "画布测试", email: "canvas@example.test" } };
        else if (path === "/agent/status") body = { enabled: true, schema_ready: true };
        else if (path === "/agent/models") body = { items: [], preferred_id: null };
        else if (path === "/agent/skills") body = { items: [], total: 0, offset: 0, limit: 50 };
        else if (path === "/canvas-runtime/assets" || path === "/canvas-runtime/tasks") body = [];
        else if (path === `/projects/${initial.workspaceProjectId}/assets`) body = { items: [], total: 0, offset: 0, limit: 20 };
        else if (path === "/canvas-runtime/workspace/model-config") body = { row_version: "1", preferences: {}, models: generation ? [model] : [] };
        else if (generation && path === "/canvas-runtime/creation-runs" && request.method() === "POST") body = { run, submissions: [] };
        else if (generation && path === "/canvas-runtime/creation-runs/601/claim") body = { ...run, executionOwner: request.postDataJSON().owner };
        else if (generation && path === "/canvas-runtime/creation-runs/601/submissions/prepare") {
            prepared.push(request.postDataJSON().request);
            body = submission;
        }
        else if (generation && path === "/canvas-runtime/creation-runs/601/submissions/approve") body = { submissions: [{ ...submission, approvedAt: timestamp }] };
        else if (generation && path === "/canvas-runtime/creation-runs/601/execute") body = task();
        else if (generation && path === "/canvas-runtime/creation-runs/601/release") body = { released: true };
        else if (generation && path === "/canvas-runtime/tasks/801/text-events") {
            await route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: terminal\ndata: {}\n\n" });
            return;
        }
        else if (generation && path === "/canvas-runtime/tasks/801") body = task();
        else if (generation && path === "/canvas-runtime/ops/canvas.task.bind") {
            document = { ...document, revision: String(BigInt(document.revision) + 1n), nodes: document.nodes.map(node => node.id === "script"
                ? { ...node, title: "雨夜", metadata: { ...node.metadata, status: "success", taskId: "801", generationEffectKeys: ["attach-node:801:script:0"], storyboard: { rows: [row], visibleColumns: ["shotNumber", "durationSeconds", "videoMotionPrompt", "dialogue", "assets"], referenceNodeIds: [] } } }
                : node) };
            body = { op: "canvas.task.bind", replayed: false, result: { bindingStatus: "bound", revision: document.revision, canvas: document } };
        }
        else if (path === "/canvas-runtime/resources/normalize") body = { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} };
        else if (path === "/canvas-runtime/resources" && request.method() === "POST") {
            const raw = request.postDataBuffer().toString("latin1");
            const kind = /name="kind"\r\n\r\n([^\r]+)\r\n/.exec(raw)?.[1];
            assert.ok(kind === "file" || kind === "image");
            uploads.push({ raw, kind });
            const id = String(500 + uploads.length);
            body = { resource: { id, userId: "111", kind, status: "ready", provider: "minio", endpoint: "", bucket: "", objectKey: "", publicUrl: "", mimeType: kind === "image" ? "image/png" : "application/octet-stream", size: request.postDataBuffer().length, width: kind === "image" ? 1 : 0, height: kind === "image" ? 1 : 0, durationMs: 0, createdAt: timestamp, updatedAt: timestamp } };
        }
        else if (/^\/canvas-runtime\/assets\/[^/]+$/.test(path) && request.method() === "PUT") {
            const { asset } = request.postDataJSON();
            assets.set(asset.id, asset);
            body = { asset };
        }
        else if (/^\/canvas-runtime\/projects\/[^/]+\/assets$/.test(path) && request.method() === "POST") {
            const input = request.postDataJSON();
            body = { asset: { ...assets.get(input.assetId), category: input.category } };
        }
        else if (path === `/canvas-runtime/canvas-projects/${initial.id}/events`) {
            await route.fulfill({ status: 200, contentType: "text/event-stream", body: ": connected\n\n" });
            return;
        }
        else if (path === "/canvas-workspace") body = { items: [{ ...summary(), canvas_title: document.canvasTitle, node_count: document.nodes.length, preview_nodes: [], source_document: document }], page: 1, page_size: 50, total: 1, has_more: false };
        else if (path === `/canvas-workspace/resolve/${initial.id}`) body = summary();
        else if (path.endsWith("/my-document")) body = { ...summary(), source_document: document };
        else if (path.endsWith("/viewport")) {
            document.viewport = request.postDataJSON().viewport;
            body = { viewport: document.viewport, preferences: {}, row_version: "1" };
        }
        else if (path.endsWith("/view-preferences")) {
            document = { ...document, ...request.postDataJSON().preferences };
            body = { preferences: request.postDataJSON().preferences, row_version: "1" };
        }
        else if (path.endsWith("/commits")) {
            const input = request.postDataJSON();
            assert.equal(input.expected_row_version, document.revision);
            commits++;
            document = { ...input.source_document, viewport: document.viewport, revision: String(BigInt(document.revision) + 1n) };
            body = summary();
        } else {
            missing.push(`${request.method()} ${path}`);
            await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Fixture does not implement this feature" } } });
            return;
        }
        await route.fulfill({ json: body });
    });
    return { getDocument: () => document, getCommits: () => commits, uploads, prepared, missing };
}

async function waitForSavedDocument(getDocument, predicate) {
    const deadline = Date.now() + 12000;
    while (!predicate(getDocument())) {
        assert.ok(Date.now() < deadline, "画布保存回执应包含最新内容");
        await new Promise(resolve => setTimeout(resolve, 50));
    }
}

async function chooseScriptFile(page, file, keyboard = false) {
    const chooser = page.waitForEvent("filechooser", { timeout: 5000 });
    if (keyboard) await page.getByRole("button", { name: "导入剧本", exact: true }).press("Enter");
    else await page.getByRole("button", { name: "导入剧本", exact: true }).click();
    await (await chooser).setFiles(file);
}

async function promptText(locator) {
    return locator.evaluate(element => element instanceof HTMLTextAreaElement ? element.value : element.innerText);
}

async function dropFile(page, target, file) {
    const box = await target.boundingBox();
    assert.ok(box);
    const dataTransfer = await page.evaluateHandle(({ name, mimeType, base64 }) => {
        const bytes = Uint8Array.from(atob(base64), character => character.charCodeAt(0));
        const transfer = new DataTransfer();
        transfer.items.add(new File([bytes], name, { type: mimeType }));
        return transfer;
    }, { name: file.name, mimeType: file.mimeType, base64: file.buffer.toString("base64") });
    await target.dispatchEvent("drop", { dataTransfer, clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 });
    await dataTransfer.dispose();
}

async function dropFileAt(page, point, file) {
    return page.evaluate(({ x, y, name, mimeType, base64 }) => {
        const target = document.elementFromPoint(x, y);
        const nodeId = target?.closest("[data-node-id]")?.getAttribute("data-node-id");
        const bytes = Uint8Array.from(atob(base64), character => character.charCodeAt(0));
        const transfer = new DataTransfer();
        transfer.items.add(new File([bytes], name, { type: mimeType }));
        target?.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: transfer }));
        return nodeId;
    }, { ...point, name: file.name, mimeType: file.mimeType, base64: file.buffer.toString("base64") });
}

async function dropFilesAt(page, point, files) {
    return page.evaluate(({ x, y, files }) => {
        const target = document.elementFromPoint(x, y);
        const transfer = new DataTransfer();
        for (const file of files) transfer.items.add(new File([file.content], file.name, { type: "text/plain" }));
        target?.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: transfer }));
    }, { ...point, files });
}

function overlapCenter(first, second) {
    return { x: (Math.max(first.x, second.x) + Math.min(first.x + first.width, second.x + second.width)) / 2,
        y: (Math.max(first.y, second.y) + Math.min(first.y + first.height, second.y + second.height)) / 2 };
}

async function startServer() {
    if (process.env.CANVAS_BROWSER_BASE_URL) return;
    const server = await createServer({
        root: canvasRoot, configFile: resolve(canvasRoot, "vite.config.ts"),
        cacheDir: resolve(canvasRoot, ".runtime/vite-e2e-script-import"),
        server: { host: "127.0.0.1", port: 4176, strictPort: true, fs: { allow: [canvasRoot, frontendRoot, realpathSync(resolve(frontendRoot, "node_modules"))] } },
        logLevel: "error",
    });
    await server.listen();
    return server;
}

test("Script 节点选文件后同步编辑器、保存内容和撤销，失败保留原内容", { timeout: 180000 }, async () => {
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let api;
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        api = await installApi(page);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        const prompt = script.getByRole("textbox", { name: "分镜剧情与项目设定" });
        await prompt.fill("编辑中的旧剧情");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "编辑中的旧剧情");
        const importButton = page.getByRole("button", { name: "导入剧本", exact: true });
        await importButton.waitFor({ state: "visible", timeout: 5000 });
        await importButton.focus();
        await page.keyboard.press("Tab");
        assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "全屏编辑");
        await page.keyboard.press("Shift+Tab");
        assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("aria-label")), "导入剧本");
        await chooseScriptFile(page, { name: "第一集.docx", mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", buffer: scriptDocx() }, true);
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent?.includes("主角走进咖啡馆"));
        const imported = api.getDocument().nodes[0];
        assert.equal(imported.type, "script");
        assert.equal(imported.metadata.prompt, imported.metadata.composerContent);
        assert.match(await promptText(prompt), /主角走进咖啡馆/);
        const emptyAction = await script.getByRole("button", { name: /添加第一个镜头/ }).boundingBox();
        const list = await script.getByRole("region", { name: "分镜镜头列表" }).boundingBox();
        assert.ok(emptyAction && list);
        assert.ok(emptyAction.y + emptyAction.height <= list.y + list.height + 1, "空态操作必须完整可见");
        assert.equal(await script.getByRole("button", { name: "添加行", exact: true }).count(), 0, "空表只保留一个添加入口");
        const scroll = await prompt.evaluate(element => {
            element.scrollTop = element.scrollHeight;
            return { height: element.clientHeight, content: element.scrollHeight, top: element.scrollTop };
        });
        assert.ok(scroll.content > scroll.height && scroll.top > 0, "导入长剧本后编辑区可滚动");
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-import-1440.png") });
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-import-1280.png") });
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.locator("[data-canvas-viewport]").click({ position: { x: 35, y: 400 } });
        await page.keyboard.press("Control+z");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "编辑中的旧剧情");
        assert.equal(await promptText(prompt), "编辑中的旧剧情");
        await chooseScriptFile(page, { name: "损坏.docx", mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", buffer: Buffer.from("坏文件") });
        await page.getByText(/无法读取 DOCX/).waitFor({ state: "visible" });
        await page.waitForFunction(() => [...document.querySelectorAll('[aria-live="polite"]')].some(element => {
            if (!element.textContent?.includes("无法读取 DOCX")) return false;
            const style = getComputedStyle(element);
            const transform = new DOMMatrix(style.transform);
            return Number(style.opacity) >= 0.99 && Math.abs(transform.e) < 1 && transform.a > 0.99;
        }));
        const colors = await page.getByText(/无法读取 DOCX/).evaluate(element => ({
            text: getComputedStyle(element).color,
            background: getComputedStyle(element.closest('[aria-live="polite"]')).backgroundColor,
        }));
        const rgb = color => color.match(/[\d.]+/g).slice(0, 3).map(Number);
        const luminance = color => rgb(color).map(value => value / 255).map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
        assert.ok((luminance(colors.text) + 0.05) / (luminance(colors.background) + 0.05) >= 4.5, `错误提示对比度不足：${JSON.stringify(colors)}`);
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-import-error-1440.png") });
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-import-error-1280.png") });
        await page.setViewportSize({ width: 1440, height: 900 });
        assert.equal(await promptText(prompt), "编辑中的旧剧情");
        await chooseScriptFile(page, { name: "不支持.pdf", mimeType: "application/pdf", buffer: Buffer.from("pdf") });
        await page.getByText(/请选择.*文档/).waitFor({ state: "visible" });
        assert.equal(await promptText(prompt), "编辑中的旧剧情");
        await page.reload({ waitUntil: "domcontentloaded" });
        await page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" }).waitFor();
        assert.equal(await promptText(page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" })), "编辑中的旧剧情");
        await dropFile(page, page.locator('[data-node-id="script"]'), { name: "场景.md", mimeType: "text/markdown", buffer: Buffer.from("# 雨夜\n- 两人对话") });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "# 雨夜\n- 两人对话");
        assert.equal(api.getDocument().nodes[0].type, "script");
        assert.equal(api.getDocument().nodes[0].metadata.prompt, "# 雨夜\n- 两人对话");
        assert.equal(await promptText(page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" })), "# 雨夜\n- 两人对话");
        await chooseScriptFile(page, { name: "补充.txt", mimeType: "text/plain", buffer: Buffer.from("追加的剧本") });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "追加的剧本");
        assert.equal(await promptText(page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" })), "追加的剧本");
        await page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" }).press("Control+Enter");
        await page.locator('[data-node-id="script"]').getByText("请先设置项目画风，再生成分镜").waitFor({ state: "visible", timeout: 5000 });
        assert.equal(api.getDocument().nodes[0].metadata.composerContent, "追加的剧本");
        const firstShot = page.locator('[data-node-id="script"]').getByRole("button", { name: /添加第一个镜头/ });
        await firstShot.focus();
        await firstShot.press("Enter");
        await page.locator('[data-node-id="script"]').getByRole("button", { name: "添加行", exact: true }).waitFor({ state: "visible" });
        assert.deepEqual(errors, []);
    } catch (error) {
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-import-failure.png") }).catch(() => {});
        throw new Error(`${error.message}\n${JSON.stringify({ errors, missing: api?.missing, body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("三种文档拖到空白画布创建 Text，原文件走 file 上传并保存重开", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const files = [
            { name: "第一集.docx", mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", buffer: scriptDocx(), expected: "主角走进咖啡馆" },
            { name: "第一集.txt", mimeType: "text/plain", buffer: Buffer.from("文本剧情第一幕"), expected: "文本剧情第一幕" },
            { name: "第一集.md", mimeType: "text/markdown", buffer: Buffer.from("# 剧情\n- 第二幕"), expected: "# 剧情\n- 第二幕" },
        ];
        for (const file of files) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.message));
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const api = await installApi(page, []);
            try {
                await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
                const viewport = page.locator("[data-canvas-viewport]");
                await viewport.waitFor({ state: "visible", timeout: 60000 });
                await dropFile(page, viewport, file);
                await waitForSavedDocument(api.getDocument, doc => doc.nodes.some(node => node.type === "text" && node.metadata?.content?.includes(file.expected)));
                const node = api.getDocument().nodes.find(item => item.type === "text");
                assert.equal(node.metadata.storageKey, "resource:501");
                assert.equal(api.uploads.length, 1);
                assert.equal(api.uploads[0].kind, "file");
                if (file.name.endsWith(".docx")) await page.screenshot({ path: resolve(".runtime/browser/canvas-docx-text-import.png") });
                await page.reload({ waitUntil: "domcontentloaded" });
                await page.locator(`[data-node-id="${node.id}"]`).waitFor({ state: "visible", timeout: 60000 });
                assert.ok(api.getDocument().nodes.find(item => item.id === node.id).metadata.content.includes(file.expected));
                if (file.name.endsWith(".docx")) {
                    await page.getByRole("button", { name: "添加节点", exact: true }).click();
                    const entry = page.locator(".canvas-create-menu-surface").getByRole("button", { name: /^脚本/ });
                    await entry.waitFor({ state: "visible" });
                    assert.equal(await entry.isEnabled(), true);
                    assert.doesNotMatch(await entry.innerText(), /正在开发/);
                    await entry.click();
                    await waitForSavedDocument(api.getDocument, doc => doc.nodes.some(item => item.type === "script"));
                }
                assert.deepEqual(errors, []);
            } catch (error) {
                await page.screenshot({ path: resolve(".runtime/browser/canvas-docx-drop-failure.png") }).catch(() => {});
                throw new Error(`${file.name}: ${error.message}\n${JSON.stringify({ errors, missing: api.missing, body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
            } finally {
                await context.close();
            }
        }
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("导入内容进入分镜生成请求，模拟任务结果保存并重新打开", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let api;
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const style = { id: "style", type: "text", title: "项目画风", position: { x: -400, y: 80 }, width: 300, height: 300,
            metadata: { workflowKind: "styleboard", stylePresetId: "cinematic", content: "电影感，自然光" } };
        api = await installApi(page, [initial.nodes[0], style], true);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        const prompt = script.getByRole("textbox", { name: "分镜剧情与项目设定" });
        await chooseScriptFile(page, { name: "最终剧本.txt", mimeType: "text/plain", buffer: Buffer.from("雨夜车站，两人道别。") });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "雨夜车站，两人道别。");
        await prompt.press("Control+Enter");
        const deadline = Date.now() + 15000;
        while (!api.prepared.length) {
            assert.ok(Date.now() < deadline, "导入后的内容应发送到分镜任务准入");
            await new Promise(resolve => setTimeout(resolve, 50));
        }
        assert.equal(api.prepared[0].prompt, "雨夜车站，两人道别。");
        assert.equal(api.prepared[0].input.prompt, "雨夜车站，两人道别。");
        assert.equal(api.prepared[0].input.projectStyle.presetId, "cinematic");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.storyboard?.rows?.[0]?.videoMotionPrompt === "镜头推进");
        await page.reload({ waitUntil: "domcontentloaded" });
        const motion = page.locator('[data-node-id="script"]').getByPlaceholder("描述视频运动、镜头和动作");
        await motion.waitFor({ state: "visible", timeout: 60000 });
        assert.equal(await motion.inputValue(), "镜头推进");
        assert.equal(await promptText(page.locator('[data-node-id="script"]').getByRole("textbox", { name: "分镜剧情与项目设定" })), "雨夜车站，两人道别。");
        assert.deepEqual(errors, []);
    } catch (error) {
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-generation-failure.png") }).catch(() => {});
        throw new Error(`${error.message}\n${JSON.stringify({ errors, missing: api?.missing, prepared: api?.prepared, document: api?.getDocument(), body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("重叠节点拖文档只命中当前可见的最上层节点", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        for (const topType of ["text", "image"]) {
            const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.message));
            await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
            const top = { id: "top", type: topType, title: "前景", position: { x: 650, y: 110 }, width: 350, height: 300,
                metadata: topType === "text" ? { content: "原文本", prompt: "原文本", status: "success" } : { status: "idle" } };
            const api = await installApi(page, [initial.nodes[0], top]);
            try {
                await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
                const script = page.locator('[data-node-id="script"]');
                const front = page.locator('[data-node-id="top"]');
                await script.waitFor({ state: "visible", timeout: 60000 });
                await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
                if (topType === "text") await script.click({ position: { x: 35, y: 10 } });
                const point = overlapCenter(await script.boundingBox(), await front.boundingBox());
                const actualTop = await dropFileAt(page, point, { name: "叠放.txt", mimeType: "text/plain", buffer: Buffer.from("新剧情") });
                assert.equal(actualTop, topType === "text" ? "script" : "top");
                if (topType === "text") {
                    await waitForSavedDocument(api.getDocument, doc => doc.nodes.find(node => node.id === "script").metadata.composerContent === "新剧情");
                    assert.equal(api.getDocument().nodes.find(node => node.id === "top").metadata.content, "原文本");
                } else {
                    await waitForSavedDocument(api.getDocument, doc => doc.nodes.some(node => node.type === "text" && node.metadata?.content === "新剧情"));
                    assert.equal(api.getDocument().nodes.find(node => node.id === "script").metadata.composerContent, "原始剧情");
                }
                assert.deepEqual(errors, []);
            } catch (error) {
                throw new Error(`${topType}: ${error.message}\n${JSON.stringify({ errors, missing: api.missing, document: api.getDocument() })}`, { cause: error });
            } finally {
                await context.close();
            }
        }
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("慢速文档解析不会覆盖后续键入或更新的导入", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    let api;
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        api = await installApi(page);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        const prompt = script.getByRole("textbox", { name: "分镜剧情与项目设定" });
        await page.evaluate(() => {
            const read = File.prototype.arrayBuffer;
            window.releaseScriptRead = {};
            File.prototype.arrayBuffer = function () {
                if (!this.name.startsWith("慢速")) return read.call(this);
                return new Promise((resolve, reject) => { window.releaseScriptRead[this.name] = () => read.call(this).then(resolve, reject); });
            };
        });
        const slow = name => ({ name, mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", buffer: scriptDocx() });
        await chooseScriptFile(page, slow("慢速1.docx"));
        await page.waitForFunction(() => Boolean(window.releaseScriptRead["慢速1.docx"]));
        await prompt.fill("读取过程中修改");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "读取过程中修改");
        await page.evaluate(() => window.releaseScriptRead["慢速1.docx"]());
        await page.getByText(/剧本已更新.*未覆盖/).waitFor({ state: "visible", timeout: 5000 });
        assert.equal(await promptText(prompt), "读取过程中修改");
        await page.getByText(/剧本已更新.*未覆盖/).waitFor({ state: "hidden", timeout: 8000 });
        await chooseScriptFile(page, slow("慢速2.docx"));
        await page.waitForFunction(() => Boolean(window.releaseScriptRead["慢速2.docx"]));
        await chooseScriptFile(page, slow("慢速3.docx"));
        await page.waitForFunction(() => Boolean(window.releaseScriptRead["慢速3.docx"]));
        await page.evaluate(() => window.releaseScriptRead["慢速2.docx"]());
        await page.getByText(/剧本已更新.*未覆盖/).waitFor({ state: "visible", timeout: 5000 });
        assert.equal(await promptText(prompt), "读取过程中修改");
        await page.evaluate(() => window.releaseScriptRead["慢速3.docx"]());
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent?.includes("主角走进咖啡馆"));
        assert.match(await promptText(prompt), /主角走进咖啡馆/);
        await chooseScriptFile(page, { name: "初始.txt", mimeType: "text/plain", buffer: Buffer.from("选择前的剧情") });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "选择前的剧情");
        await chooseScriptFile(page, slow("慢速4.docx"));
        await page.waitForFunction(() => Boolean(window.releaseScriptRead["慢速4.docx"]));
        const nextChooser = page.waitForEvent("filechooser", { timeout: 5000 });
        await page.getByRole("button", { name: "导入剧本", exact: true }).click();
        const chooser = await nextChooser;
        await page.evaluate(() => window.releaseScriptRead["慢速4.docx"]());
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent?.includes("主角走进咖啡馆"));
        await chooser.setFiles({ name: "后续.txt", mimeType: "text/plain", buffer: Buffer.from("后续选择的剧情") });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "后续选择的剧情");
        assert.equal(api.getDocument().nodes.length, 1, "后续选择应更新原 Script，不创建 Text");
        assert.equal(api.uploads.length, 0);
    } catch (error) {
        throw new Error(`${error.message}\n${JSON.stringify({ missing: api?.missing, document: api?.getDocument(), body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读画布拒绝文件拖放与键盘导入，不更改页面和已保存文档", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const api = await installApi(page);
        const loadedDocument = structuredClone(api.getDocument());
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}?readonly=1`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        await page.waitForTimeout(1500);
        assert.equal(api.getCommits(), 0, "只读模式挂载 Script 不应保存文档");
        assert.deepEqual(api.getDocument().nodes, loadedDocument.nodes);
        assert.equal(api.getDocument().revision, loadedDocument.revision);
        const before = structuredClone(api.getDocument());
        const commits = api.getCommits();
        await dropFile(page, script, { name: "只读.txt", mimeType: "text/plain", buffer: Buffer.from("不应写入") });
        await page.waitForTimeout(1200);
        assert.equal(await promptText(script.getByRole("textbox", { name: "分镜剧情与项目设定" })), "原始剧情");
        assert.deepEqual(api.getDocument(), before);
        assert.equal(api.getCommits(), commits);
        assert.equal(api.uploads.length, 0);
        const button = script.getByRole("button", { name: "导入剧本", exact: true });
        assert.equal(await button.isDisabled(), true, "只读模式不能通过 Tab / Enter 导入");
        let choosers = 0;
        page.on("filechooser", () => { choosers++; });
        await button.evaluate(element => element.click());
        assert.equal(choosers, 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读 Script 的键盘操作不能新增镜头、修改剧情或生成", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const api = await installApi(page, initial.nodes, true);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}?readonly=1`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        const prompt = script.getByRole("textbox", { name: "分镜剧情与项目设定" });
        await prompt.waitFor({ state: "visible", timeout: 60000 });
        await page.waitForTimeout(1200);
        const before = structuredClone(api.getDocument());
        const commits = api.getCommits();
        await script.getByRole("region", { name: "分镜镜头列表" }).focus();
        for (let index = 0; index < 20; index++) {
            await page.keyboard.press("Tab");
            const focused = await page.evaluate(() => ({ label: document.activeElement?.getAttribute("aria-label"), text: document.activeElement?.textContent }));
            if (focused.text?.includes("添加第一个镜头")) await page.keyboard.press("Enter");
            if (focused.label === "分镜剧情与项目设定") break;
        }
        assert.equal(await prompt.evaluate(element => element === document.activeElement), true, "只读剧情仍可通过键盘浏览");
        await page.keyboard.press("Control+A");
        await page.keyboard.type("READONLY_KEYBOARD_EDIT");
        await page.keyboard.press("Control+Enter");
        await page.waitForTimeout(1200);
        assert.equal(await promptText(prompt), "原始剧情");
        assert.equal(await script.getByRole("button", { name: /添加第一个镜头/ }).isDisabled(), true);
        assert.deepEqual(api.getDocument(), before);
        assert.equal(api.getCommits(), commits);
        assert.equal(api.prepared.length, 0);
        assert.equal(await script.getByText("请先设置项目画风，再生成分镜").count(), 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读分镜和全屏弹窗可浏览，切换权限后写入状态同步更新", { timeout: 180000 }, async () => {
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const rows = [1, 2].map(shotNumber => ({ id: `shot-${shotNumber}`, shotNumber, durationSeconds: 5, plotDescription: `剧情 ${shotNumber}`, videoMotionPrompt: `运动 ${shotNumber}`, dialogue: `台词 ${shotNumber}`, characters: [], assetBindings: [], status: "idle" }));
        const batch = { id: "batch", projectId: initial.id, sourceNodeId: "script", mode: "storyboard_image", status: "partial_failed", createdAt: timestamp, updatedAt: timestamp, items: [{ id: "item", rowId: "shot-1", nodeId: "image-1", status: "failed", retryCount: 0 }] };
        const node = { ...initial.nodes[0], metadata: { ...initial.nodes[0].metadata, storyboard: { rows }, generationBatches: [batch] } };
        const api = await installApi(page, [node], true);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}?readonly=1`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        const motion = script.getByPlaceholder("描述视频运动、镜头和动作").first();
        await motion.waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await page.waitForTimeout(1200);
        const before = structuredClone(api.getDocument());
        const commits = api.getCommits();
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-readonly-node-1440.png") });
        await motion.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.type("READONLY_ROW_EDIT");
        assert.equal(await motion.inputValue(), "运动 1");
        const duration = script.getByRole("spinbutton", { name: "镜头时长（秒）" }).first();
        await duration.focus();
        await page.keyboard.press("ArrowUp");
        assert.equal(await duration.inputValue(), "5");
        assert.equal(await script.getByRole("button", { name: "添加行", exact: true }).isDisabled(), true);
        assert.equal(await script.getByRole("button", { name: "镜头 1 操作" }).isDisabled(), true);
        assert.equal(await script.getByRole("button", { name: "连接文本节点作为项目设定" }).isDisabled(), true);
        const modelDisabled = await script.locator(".canvas-composer-model-picker").isDisabled();
        assert.equal(await script.getByRole("combobox").first().isDisabled(), true);
        await script.getByRole("button", { name: "更多操作" }).click();
        assert.equal(await page.getByRole("menuitem", { name: "重试失败项" }).getAttribute("aria-disabled"), "true");
        assert.equal(await page.getByRole("menuitem", { name: "生成未完成分镜图" }).getAttribute("aria-disabled"), "true");
        assert.equal(await page.getByRole("menuitem", { name: "视频输入模式" }).getAttribute("aria-disabled"), "true");
        await page.getByRole("menuitem", { name: "查看批次详情" }).click();
        const batchDialog = page.getByRole("dialog", { name: "批次详情" });
        await batchDialog.waitFor({ state: "visible" });
        assert.equal(await batchDialog.getByRole("button", { name: "重试镜头 1" }).isDisabled(), true);
        await batchDialog.getByRole("button", { name: "Close" }).click();
        await script.getByRole("button", { name: "全屏查看" }).click();
        const editor = page.getByRole("dialog", { name: "分镜脚本" });
        await editor.waitFor({ state: "visible" });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-readonly-editor-1440.png") });
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-readonly-editor-1280.png") });
        await page.setViewportSize({ width: 1440, height: 900 });
        assert.equal(await editor.getByPlaceholder("填写视频提示词").first().inputValue(), "运动 1");
        assert.equal(await editor.getByPlaceholder("填写视频提示词").first().getAttribute("readonly"), "");
        assert.equal(await editor.getByRole("button", { name: "新增镜头" }).isDisabled(), true);
        assert.equal(await editor.getByRole("checkbox", { name: "画面描述" }).isDisabled(), false);
        await editor.getByText("画面描述", { exact: true }).click();
        assert.equal(await editor.getByRole("checkbox", { name: "画面描述" }).isChecked(), true);
        assert.equal(await editor.getByPlaceholder("填写画面描述").first().inputValue(), "剧情 1");
        assert.equal(modelDisabled, true);
        const editorDuration = editor.getByRole("spinbutton").first();
        await editorDuration.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.type("9");
        await page.keyboard.press("ArrowUp");
        await page.keyboard.press("ArrowDown");
        assert.equal(await editorDuration.inputValue(), "5");
        await editorDuration.locator("xpath=ancestor::div[contains(@class, 'ant-input-number')][1]").hover();
        assert.equal(await editor.locator(".ant-input-number-handler-up").first().isVisible(), false);
        assert.equal(await editor.locator(".ant-input-number-handler-down").first().isVisible(), false);
        assert.equal(await editorDuration.inputValue(), "5");
        const search = editor.getByPlaceholder("筛选画面、台词或提示词");
        await search.fill("台词 2");
        assert.equal(await editor.getByPlaceholder("填写视频提示词").count(), 1);
        assert.equal(await editor.getByPlaceholder("填写视频提示词").first().inputValue(), "运动 2");
        await search.fill("");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        assert.equal(api.getCommits(), commits);
        await page.evaluate(() => { history.pushState({}, "", location.pathname); window.dispatchEvent(new PopStateEvent("popstate")); });
        await page.locator('[data-canvas-readonly="false"]').waitFor();
        assert.equal(await editor.getByRole("checkbox", { name: "画面描述" }).isChecked(), false);
        const editorMotion = editor.getByPlaceholder("填写视频提示词").first();
        await editorMotion.fill("可写更新");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.storyboard.rows[0].videoMotionPrompt === "可写更新");
        await page.evaluate(() => { history.pushState({}, "", `${location.pathname}?readonly=1`); window.dispatchEvent(new PopStateEvent("popstate")); });
        await page.locator('[data-canvas-readonly="true"]').waitFor();
        await editorMotion.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.type("READONLY_AGAIN");
        assert.equal(await editorMotion.inputValue(), "可写更新");
        assert.equal(await editor.getByRole("button", { name: "新增镜头" }).isDisabled(), true);
        await page.waitForTimeout(1200);
        assert.equal(api.getDocument().nodes[0].metadata.storyboard.rows[0].videoMotionPrompt, "可写更新");
        assert.deepEqual(before.nodes[0].metadata.storyboard.rows, rows);
        assert.equal(commits, 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读 Script 的资源引用正文可浏览，键入和粘贴不会写入", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce", permissions: ["clipboard-read", "clipboard-write"] });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const contextNode = { id: "context", type: "text", title: "项目设定", position: { x: -300, y: 80 }, width: 220, height: 120, metadata: { content: "项目背景" } };
        const connections = [{ id: "link", fromNodeId: "context", toNodeId: "script", toHandleId: "storyboard:context" }];
        const api = await installApi(page, [initial.nodes[0], contextNode], false, connections);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}?readonly=1`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        const prompt = script.getByRole("textbox", { name: "分镜剧情与项目设定" });
        await prompt.waitFor({ state: "visible", timeout: 60000 });
        assert.equal(await prompt.getAttribute("contenteditable"), "false");
        await page.waitForTimeout(1200);
        const before = structuredClone(api.getDocument());
        await prompt.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.press("Control+C");
        assert.match(await page.evaluate(() => navigator.clipboard.readText()), /原始剧情/);
        await page.keyboard.type("READONLY_RICH_EDIT");
        await page.evaluate(() => navigator.clipboard.writeText("READONLY_PASTE"));
        await page.keyboard.press("Control+V");
        await page.keyboard.press("Control+Enter");
        await page.waitForTimeout(1200);
        assert.equal(await promptText(prompt), "原始剧情");
        assert.deepEqual(api.getDocument(), before);
        assert.equal(api.getCommits(), 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读画布阻止撤销、重做和保存快捷键", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const api = await installApi(page);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        await script.getByRole("button", { name: /添加第一个镜头/ }).focus();
        await page.keyboard.press("Enter");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.storyboard.rows.length === 1);
        await page.evaluate(() => { history.pushState({}, "", `${location.pathname}?readonly=1`); window.dispatchEvent(new PopStateEvent("popstate")); });
        const main = page.locator('[data-canvas-readonly="true"]');
        await main.waitFor();
        await page.waitForTimeout(1200);
        const before = structuredClone(api.getDocument());
        const commits = api.getCommits();
        await main.focus();
        await page.keyboard.press("Control+Z");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        assert.equal(api.getCommits(), commits);
        await page.evaluate(() => { history.pushState({}, "", location.pathname); window.dispatchEvent(new PopStateEvent("popstate")); });
        const editableMain = page.locator('[data-canvas-readonly="false"]');
        await editableMain.waitFor();
        await editableMain.focus();
        await page.keyboard.press("Control+Z");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.storyboard.rows.length === 0);
        await page.evaluate(() => { history.pushState({}, "", `${location.pathname}?readonly=1`); window.dispatchEvent(new PopStateEvent("popstate")); });
        await main.waitFor();
        await page.waitForTimeout(1200);
        const beforeRedo = structuredClone(api.getDocument());
        const commitsBeforeRedo = api.getCommits();
        await main.focus();
        await page.keyboard.press("Control+Y");
        await page.keyboard.press("Control+S");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, beforeRedo.nodes);
        assert.equal(api.getCommits(), commitsBeforeRedo);
        assert.equal(await script.getByRole("button", { name: /添加第一个镜头/ }).isVisible(), true);
        await page.keyboard.press("Control+F");
        await page.getByRole("dialog", { name: "搜索画布节点" }).waitFor({ state: "visible", timeout: 5000 });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("只读画布阻止快捷键删除、排列和粘贴节点", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce", permissions: ["clipboard-read", "clipboard-write"] });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const contextNode = { id: "context", type: "text", title: "项目设定", position: { x: 110, y: 90 }, width: 220, height: 120, metadata: { content: "项目背景" } };
        const api = await installApi(page, [initial.nodes[0], contextNode]);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}?readonly=1`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const main = page.locator('[data-canvas-readonly="true"]');
        await page.locator('[data-node-id="script"]').waitFor({ state: "visible", timeout: 60000 });
        await page.waitForTimeout(1200);
        const before = structuredClone(api.getDocument());
        await main.focus();
        await page.keyboard.press("Control+A");
        await page.keyboard.press("Alt+Shift+F");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        await page.keyboard.press("Alt+L");
        await page.keyboard.press("Delete");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        await page.evaluate(() => navigator.clipboard.writeText("READONLY_CANVAS_PASTE"));
        await page.keyboard.press("Control+V");
        await page.waitForTimeout(1200);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        assert.deepEqual(api.getDocument().connections, before.connections);
        assert.equal(api.getCommits(), 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("向 Script 同时拖入多份文档时明确拒绝并保留现有内容", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const api = await installApi(page);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        const box = await script.boundingBox();
        await dropFilesAt(page, { x: box.x + box.width / 2, y: box.y + box.height / 2 }, [{ name: "一.txt", content: "第一份" }, { name: "二.txt", content: "第二份" }]);
        await page.getByText(/一次只能导入一份/).waitFor({ state: "visible", timeout: 5000 });
        assert.equal(await promptText(script.getByRole("textbox", { name: "分镜剧情与项目设定" })), "原始剧情");
        assert.equal(api.getDocument().nodes.length, 1);
        assert.equal(await page.getByRole("dialog", { name: "添加素材" }).count(), 0);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("有旧批次时缺画风提示优先可见且保留批次摘要", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const batch = { id: "batch", projectId: initial.id, sourceNodeId: "script", mode: "storyboard_image", status: "completed", createdAt: timestamp, updatedAt: timestamp, items: [{ id: "item", rowId: "old", nodeId: "old-image", status: "succeeded", retryCount: 0 }] };
        const node = { ...initial.nodes[0], metadata: { ...initial.nodes[0].metadata, generationBatches: [batch] } };
        await installApi(page, [node]);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        await script.getByRole("textbox", { name: "分镜剧情与项目设定" }).press("Control+Enter");
        await script.getByText("请先设置项目画风，再生成分镜").waitFor({ state: "visible", timeout: 5000 });
        assert.equal(await script.getByText(/分镜图生成完成/).isVisible(), true);
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("文档拖放预览保留节点清晰可见并能命中 Script", { timeout: 180000 }, async () => {
    const server = await startServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        const api = await installApi(page);
        await page.goto(`${baseUrl}/canvas-app/canvas/${initial.id}`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const script = page.locator('[data-node-id="script"]');
        await script.waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        const box = await script.boundingBox();
        const x = box.x + box.width / 2;
        const y = box.y + box.height / 2;
        const transfer = await page.evaluateHandle(() => {
            const result = new DataTransfer();
            result.items.add(new File(["预览后导入"], "剧情.txt", { type: "text/plain" }));
            return result;
        });
        await script.dispatchEvent("dragenter", { dataTransfer: transfer, clientX: x, clientY: y });
        await script.dispatchEvent("dragover", { dataTransfer: transfer, clientX: x, clientY: y });
        const overlay = page.locator('[aria-live="polite"]').filter({ hasText: "释放" });
        await overlay.waitFor({ state: "visible" });
        await page.waitForFunction(() => [...document.querySelectorAll('[aria-live="polite"]')].some(element => element.textContent?.includes("释放") && Number(getComputedStyle(element).opacity) >= 0.99));
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-drag-1440.png") });
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-script-drag-1280.png") });
        assert.match(await overlay.innerText(), /文档/);
        assert.equal(await overlay.evaluate(element => getComputedStyle(element).backdropFilter), "none", "拖放预览不能模糊目标节点");
        const hit = await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.closest("[data-node-id]")?.getAttribute("data-node-id"), { x, y });
        assert.equal(hit, "script");
        await script.dispatchEvent("drop", { dataTransfer: transfer, clientX: x, clientY: y });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes[0].metadata.composerContent === "预览后导入");
        await transfer.dispose();
        const image = await page.evaluateHandle(() => {
            const bytes = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="), character => character.charCodeAt(0));
            const result = new DataTransfer();
            result.items.add(new File([bytes], "图片.png", { type: "image/png" }));
            return result;
        });
        const viewport = page.locator("[data-canvas-viewport]");
        await viewport.dispatchEvent("dragenter", { dataTransfer: image, clientX: 60, clientY: 700 });
        await viewport.dispatchEvent("dragover", { dataTransfer: image, clientX: 60, clientY: 700 });
        await overlay.waitFor({ state: "visible" });
        await viewport.dispatchEvent("drop", { dataTransfer: image, clientX: 60, clientY: 700 });
        await waitForSavedDocument(api.getDocument, doc => doc.nodes.some(node => node.type === "image" && node.metadata?.storageKey));
        assert.equal(api.uploads.at(-1).kind, "image");
        await image.dispose();
    } finally {
        await browser.close();
        await server?.close();
    }
});
