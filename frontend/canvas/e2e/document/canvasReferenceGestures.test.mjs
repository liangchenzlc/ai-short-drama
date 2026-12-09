import assert from "node:assert/strict";
import { realpathSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const baseUrl = process.env.CANVAS_BROWSER_BASE_URL || "http://127.0.0.1:4197";
const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const frontendRoot = resolve(canvasRoot, "..");
const initial = {
    id: "parity-canvas", workspaceProjectId: "9007199254740995", revision: "1",
    title: "引用与复制", canvasTitle: "主画布", createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
    nodes: [
        { id: "source", type: "image", title: "参考图", position: { x: 340, y: 200 }, width: 220, height: 180, metadata: { content: "/api/v1/canvas-runtime/resources/501/file", storageKey: "resource:501", mimeType: "image/png", status: "success" } },
        { id: "target", type: "video", title: "视频节点", position: { x: 760, y: 200 }, width: 260, height: 180, metadata: { prompt: "镜头缓慢推进", composerContent: "镜头缓慢推进" } },
    ],
    connections: [], chatSessions: [], activeChatId: null, directorScenes: [],
    viewport: { x: 0, y: 0, k: 1 }, backgroundMode: "dots", showImageInfo: false,
};

async function installApi(page, overrides = {}) {
    let document = structuredClone({ ...initial, ...overrides });
    const missing = [];
    const summary = () => ({ id: "9007199254740993", source_key: document.id, project_id: document.workspaceProjectId,
        title: document.title, row_version: document.revision, schema_version: 1, created_at: document.createdAt, updated_at: document.updatedAt });
    await page.route("**/api/v1/**", async route => {
        const request = route.request();
        const path = new URL(request.url()).pathname.replace("/api/v1", "");
        let body;
        if (path === "/canvas-runtime/resources/501/file") {
            await route.fulfill({ contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64") });
            return;
        }
        if (path === "/auth/me") body = { user: { id: "111", username: "canvas-test", display_name: "画布测试", email: "canvas@example.test" } };
        else if (path === "/canvas-runtime/resources/normalize") body = { resource_map: Object.fromEntries(request.postDataJSON().resource_ids.map(id => [id, id])), resource_aliases: {} };
        else if (path === "/agent/status") body = { enabled: true, schema_ready: true };
        else if (path === "/agent/models") body = { items: [], preferred_id: null };
        else if (path === "/agent/skills") body = { items: [], total: 0, offset: 0, limit: 50 };
        else if (path === "/canvas-runtime/assets" || path === "/canvas-runtime/tasks") body = [];
        else if (path === `/projects/${initial.workspaceProjectId}/assets`) body = { items: [], total: 0, offset: 0, limit: 20 };
        else if (path === "/canvas-runtime/workspace/model-config") body = { row_version: "1", preferences: {}, models: [] };
        else if (path === "/canvas-runtime/canvas-projects/parity-canvas/events") {
            await route.fulfill({ status: 200, contentType: "text/event-stream", body: ": connected\n\n" });
            return;
        }
        else if (path === "/canvas-workspace") body = { items: [{ ...summary(), canvas_title: document.canvasTitle, node_count: document.nodes.length, preview_nodes: [], source_document: document }], page: 1, page_size: 50, total: 1, has_more: false };
        else if (path === "/canvas-workspace/resolve/parity-canvas") body = summary();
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
            document = { ...input.source_document, viewport: document.viewport, revision: String(BigInt(document.revision) + 1n) };
            body = summary();
        } else {
            missing.push(`${request.method()} ${path}`);
            await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Fixture does not implement this feature" } } });
            return;
        }
        await route.fulfill({ json: body });
    });
    return { getDocument: () => document, missing };
}

async function waitForSavedDocument(getDocument, predicate) {
    const deadline = Date.now() + 10000;
    while (!predicate(getDocument())) {
        assert.ok(Date.now() < deadline, "画布保存回执应包含最新内容");
        await new Promise(resolve => setTimeout(resolve, 50));
    }
}

async function startReferenceServer() {
    await mkdir(resolve(".runtime/browser"), { recursive: true });
    const server = process.env.CANVAS_BROWSER_BASE_URL ? undefined : await createServer({
        root: canvasRoot,
        configFile: resolve(canvasRoot, "vite.config.ts"),
        cacheDir: resolve(canvasRoot, ".runtime/vite-e2e-reference-gestures"),
        server: { host: "127.0.0.1", port: 4197, strictPort: true, fs: { allow: [canvasRoot, frontendRoot, realpathSync(resolve(frontendRoot, "node_modules"))] } },
        logLevel: "error",
    });
    await server?.listen();
    return server;
}

async function openReferenceCanvas(browser, overrides) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
    const page = await context.newPage();
    const api = await installApi(page, overrides);
    await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "domcontentloaded", timeout: 90000 });
    await page.locator('[data-node-id="source"]').waitFor({ state: "visible", timeout: 60000 });
    await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
    await page.locator('[data-node-id="target"]').click({ position: { x: 65, y: 8 } });
    const composer = page.locator(".canvas-node-composer");
    const prompt = composer.getByRole("textbox", { name: "视频提示词", exact: true });
    await prompt.waitFor();
    return { context, page, api, composer, prompt };
}

test("点选和 Alt 引用、拖拽复制和撤销保留原节点与参考连线", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    const errors = [];
    const page = await context.newPage();
    let api;
    page.on("pageerror", error => errors.push(error.message));
    try {
        await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
        api = await installApi(page);
        const { getDocument } = api;
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "domcontentloaded", timeout: 90000 });
        const source = page.locator('[data-node-id="source"]');
        const target = page.locator('[data-node-id="target"]');
        await source.waitFor({ state: "visible", timeout: 60000 });
        await page.getByRole("button", { name: "适合屏幕", exact: true }).click();
        await target.click({ position: { x: 65, y: 8 } });
        const composer = page.locator(".canvas-node-composer");
        const prompt = composer.getByRole("textbox", { name: "视频提示词", exact: true });
        await prompt.waitFor();
        await composer.getByRole("button", { name: "AutoLink", exact: true }).click();
        const pickConnect = page.getByRole("button", { name: "点选连线引用", exact: true });
        await pickConnect.waitFor({ state: "visible", timeout: 3000 });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-pick-connect-menu.png") });
        await pickConnect.click();
        await source.click({ position: { x: 65, y: 8 } });
        await page.waitForFunction(() => document.querySelector('.canvas-node-composer [role="textbox"]')?.textContent?.includes("@图片1"));
        await waitForSavedDocument(getDocument, doc => doc.connections.some(edge => edge.fromNodeId === "source" && edge.toNodeId === "target"));
        const thumbnail = composer.getByRole("button", { name: "点击插入 @图片1（双击预览）", exact: true });
        await prompt.focus();
        await page.keyboard.press("End");
        await page.keyboard.insertText(" 接着");
        const beforePreview = await prompt.innerText();
        await thumbnail.dblclick();
        await page.locator(".ant-image-preview-wrap").waitFor({ state: "visible" });
        assert.equal(await prompt.innerText(), beforePreview);
        await page.keyboard.press("Escape");
        await page.locator(".ant-image-preview-wrap").waitFor({ state: "hidden" });
        await thumbnail.click();
        await waitForSavedDocument(getDocument, doc => (doc.nodes.find(node => node.id === "target").metadata.composerContent.match(/@图片1/g) || []).length === 2);
        await prompt.focus();
        await page.keyboard.press("End");
        await page.keyboard.insertText(" 再次");
        await thumbnail.focus();
        await page.keyboard.press("Enter");
        await waitForSavedDocument(getDocument, doc => (doc.nodes.find(node => node.id === "target").metadata.composerContent.match(/@图片1/g) || []).length === 3);
        await page.keyboard.press("Escape");
        await composer.getByRole("button", { name: "AutoLink", exact: true }).click();
        assert.equal(await pickConnect.getAttribute("aria-pressed"), "false");
        await composer.getByRole("button", { name: "AutoLink", exact: true }).click();
        await page.keyboard.down("Alt");
        await source.click({ position: { x: 65, y: 8 } });
        await page.keyboard.up("Alt");
        await prompt.waitFor({ state: "visible" });
        await waitForSavedDocument(getDocument, doc => (doc.nodes.find(node => node.id === "target").metadata.composerContent.match(/@图片1/g) || []).length === 4);
        assert.equal(getDocument().connections.length, 1);
        assert.match(getDocument().nodes.find(node => node.id === "target").metadata.composerContent, /@图片1/);
        const originalPosition = { ...getDocument().nodes.find(node => node.id === "source").position };
        await page.screenshot({ path: resolve(".runtime/browser/canvas-alt-reference.png") });

        const bounds = await source.boundingBox();
        assert.ok(bounds);
        await page.keyboard.down("Alt");
        await page.mouse.move(bounds.x + 65, bounds.y + 8);
        await page.mouse.down();
        await page.mouse.move(bounds.x + 180, bounds.y + 155, { steps: 8 });
        await page.mouse.up();
        await page.keyboard.up("Alt");
        await waitForSavedDocument(getDocument, doc => doc.nodes.length === 3);
        assert.deepEqual(getDocument().nodes.find(node => node.id === "source").position, originalPosition);
        const copy = getDocument().nodes.find(node => node.id !== "source" && node.id !== "target");
        assert.ok(copy.position.x > originalPosition.x);
        assert.ok(copy.position.y > originalPosition.y);
        await page.keyboard.press("Control+z");
        await waitForSavedDocument(getDocument, doc => doc.nodes.length === 2);
        assert.deepEqual(getDocument().connections.map(edge => [edge.fromNodeId, edge.toNodeId]), [["source", "target"]]);
        assert.deepEqual(errors, []);
    } catch (error) {
        await page.screenshot({ path: resolve(".runtime/browser/canvas-alt-gesture-failure.png") }).catch(() => {});
        throw new Error(`${error.message}\n${JSON.stringify({ errors, missing: api?.missing, body: await page.locator("body").innerText().catch(() => "") })}`, { cause: error });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("快速点选多个缩略图及紧接着输入，不丢失已完成引用和文字", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const second = { ...initial.nodes[0], id: "source-two", title: "另一张参考图", position: { x: 340, y: 480 } };
    const connections = ["source", "source-two"].map((id, index) => ({ id: `edge-${index}`, fromNodeId: id, toNodeId: "target" }));
    try {
        const { api, composer, page, prompt } = await openReferenceCanvas(browser, { nodes: [...initial.nodes, second], connections });
        const first = composer.getByRole("button", { name: "点击插入 @图片1（双击预览）", exact: true });
        const other = composer.getByRole("button", { name: "点击插入 @图片2（双击预览）", exact: true });
        await first.click();
        await other.click();
        await waitForSavedDocument(api.getDocument, doc => {
            const text = doc.nodes.find(node => node.id === "target").metadata.composerContent;
            return text.includes("@图片1") && text.includes("@图片2");
        });
        const ordered = api.getDocument().nodes.find(node => node.id === "target").metadata.composerContent;
        assert.ok(ordered.indexOf("@图片1") < ordered.indexOf("@图片2"));
        await prompt.fill("已有 @图片1");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes.find(node => node.id === "target").metadata.composerContent === "已有 @图片1");
        await other.click();
        await waitForSavedDocument(api.getDocument, doc => doc.nodes.find(node => node.id === "target").metadata.composerContent.trim() === "已有 @图片1 @图片2");
        await prompt.fill("紧接输入测试");
        await first.click();
        await prompt.focus();
        await page.keyboard.press("End");
        await page.keyboard.insertText(" 不应丢失");
        await waitForSavedDocument(api.getDocument, doc => {
            const text = doc.nodes.find(node => node.id === "target").metadata.composerContent;
            return text.includes("@图片1") && text.includes("不应丢失");
        });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("缩略图点击后立即输入不会丢失文字", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const connections = [{ id: "edge", fromNodeId: "source", toNodeId: "target" }];
        const { api, composer, page, prompt } = await openReferenceCanvas(browser, { connections });
        await composer.getByRole("button", { name: "点击插入 @图片1（双击预览）", exact: true }).click();
        await prompt.focus();
        await page.keyboard.press("End");
        await page.keyboard.insertText(" 不应丢失");
        await waitForSavedDocument(api.getDocument, doc => {
            const text = doc.nodes.find(node => node.id === "target").metadata.composerContent;
            return text.includes("@图片1") && text.includes("不应丢失");
        });
    } finally {
        await browser.close();
        await server?.close();
    }
});

test("循环引用失败时显示错误，原有节点、连线和提示词保持不变", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const connections = [{ id: "cycle", fromNodeId: "target", toNodeId: "source" }];
    const nodes = [
        { ...initial.nodes[0], width: 420, height: 420, metadata: { ...initial.nodes[0].metadata, naturalWidth: 1, naturalHeight: 1, manualSize: true, nodeRole: "result", resultOrigin: "unknown" }, createdAt: initial.createdAt, updatedAt: initial.updatedAt },
        { ...initial.nodes[1], width: 420, height: 290, metadata: { ...initial.nodes[1].metadata, nodeRole: "generator" }, createdAt: initial.createdAt, updatedAt: initial.updatedAt },
    ];
    try {
        const { api, page, prompt } = await openReferenceCanvas(browser, { nodes, connections });
        const before = structuredClone(api.getDocument());
        const readPrompt = () => prompt.evaluate(element => element instanceof HTMLTextAreaElement ? element.value : element.textContent);
        const beforePrompt = await readPrompt();
        await page.keyboard.down("Alt");
        await page.locator('[data-node-id="source"]').click({ position: { x: 65, y: 8 } });
        await page.keyboard.up("Alt");
        const error = page.getByText("该引用会形成循环连线", { exact: true });
        await error.waitFor({ state: "visible", timeout: 3000 });
        assert.equal(await readPrompt(), beforePrompt);
        assert.deepEqual(api.getDocument().nodes, before.nodes);
        assert.deepEqual(api.getDocument().connections, before.connections);
        await page.waitForFunction(() => {
            const feedback = [...document.querySelectorAll('[aria-live]')].find(element => element.textContent?.includes("该引用会形成循环连线"));
            return feedback && Number(getComputedStyle(feedback).opacity) > 0.99;
        });
        await page.screenshot({ path: resolve(".runtime/browser/canvas-reference-error.png") });
        await error.waitFor({ state: "hidden", timeout: 7000 });
        await prompt.focus();
        await page.keyboard.press("End");
        await page.keyboard.insertText(" @图片");
        await waitForSavedDocument(api.getDocument, doc => doc.nodes.find(node => node.id === "target").metadata.composerContent.endsWith("@图片"));
        const typed = structuredClone(api.getDocument());
        const typedPrompt = await readPrompt();
        await page.locator(".canvas-resource-mention-item").filter({ hasText: "图片1" }).click();
        await error.waitFor({ state: "visible", timeout: 3000 });
        assert.equal(await readPrompt(), typedPrompt);
        assert.deepEqual(api.getDocument().nodes, typed.nodes);
        assert.deepEqual(api.getDocument().connections, typed.connections);
    } finally {
        await browser.close();
        await server?.close();
    }
});

async function openConnectionPlacementCanvas(browser, nodes, k = 1) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    await context.addCookies([{ name: "sd_csrf", value: "browser-fixture", url: baseUrl }]);
    const page = await context.newPage();
    await page.addInitScript(() => performance.setResourceTimingBufferSize(12000));
    const api = await installApi(page, { nodes, viewport: { x: 1, y: 1, k } });
    await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`, { waitUntil: "domcontentloaded", timeout: 90000 });
    if (nodes.length) await page.locator('[data-node-id="source"]').waitFor({ state: "visible", timeout: 60000 });
    await page.getByRole("status", { name: "画布保存状态：已保存", exact: true }).waitFor();
    await page.waitForFunction(() => {
        const viewport = document.querySelector("[data-canvas-viewport]");
        return Number.parseFloat(viewport?.style.getPropertyValue("--canvas-live-x")) === 1
            && Number.parseFloat(viewport?.style.getPropertyValue("--canvas-live-y")) === 1;
    });
    return { context, page, api };
}

async function canvasViewport(page) {
    return page.locator("[data-canvas-viewport]").evaluate((element) => {
        const bounds = element.getBoundingClientRect();
        return { left: bounds.left, top: bounds.top, right: bounds.right, bottom: bounds.bottom,
            x: Number.parseFloat(element.style.getPropertyValue("--canvas-live-x")),
            y: Number.parseFloat(element.style.getPropertyValue("--canvas-live-y")),
            k: Number.parseFloat(element.style.getPropertyValue("--canvas-live-scale")) };
    });
}

const connectionSource = (id, x, y, content) => ({
    id, type: "text", title: id, position: { x, y }, width: 220, height: 140,
    metadata: { content, prompt: content, status: "success" },
});

test("关联节点单击输出点时贴近来源且视口无需移动", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const source = connectionSource("source", 120, 260, "第一场剧情");
        const { context, page, api } = await openConnectionPlacementCanvas(browser, [source]);
        const before = await canvasViewport(page);
        const sourceElement = page.locator('[data-node-id="source"]');
        await sourceElement.hover();
        await sourceElement.getByRole("button", { name: /^输出连接点，/ }).click();
        await page.locator("[data-connection-create-menu]").getByRole("button", { name: "脚本", exact: true }).click();
        await waitForSavedDocument(api.getDocument, (doc) => doc.nodes.some((node) => node.type === "script") && doc.connections.length === 1);
        const document = api.getDocument();
        const created = document.nodes.find((node) => node.type === "script");
        assert.equal(created.position.x, source.position.x + source.width + 96);
        assert.equal(created.metadata.composerContent, "第一场剧情");
        assert.equal(document.connections[0].toHandleId, "storyboard:context");
        assert.deepEqual(await canvasViewport(page), before);
        assert.deepEqual(api.missing, []);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("关联节点拖出输出连线时在落点创建并保持可见", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const source = connectionSource("source", 120, 260, "第一场剧情");
        const { context, page, api } = await openConnectionPlacementCanvas(browser, [source]);
        const before = await canvasViewport(page);
        const sourceElement = page.locator('[data-node-id="source"]');
        await sourceElement.hover();
        const pin = await sourceElement.getByRole("button", { name: /^输出连接点，/ }).boundingBox();
        assert.ok(pin);
        const drop = { x: 850, y: 480 };
        const world = { x: (drop.x - before.left - before.x) / before.k, y: (drop.y - before.top - before.y) / before.k };
        await page.mouse.move(pin.x + pin.width / 2, pin.y + pin.height / 2);
        await page.mouse.down();
        await page.mouse.move(drop.x, drop.y, { steps: 12 });
        await page.mouse.up();
        await page.locator("[data-connection-create-menu]").getByRole("button", { name: "脚本", exact: true }).click();
        await waitForSavedDocument(api.getDocument, (doc) => doc.nodes.some((node) => node.type === "script") && doc.connections.length === 1);
        const document = api.getDocument();
        const created = document.nodes.find((node) => node.type === "script");
        assert.ok(Math.abs(created.position.x - world.x) < 1, JSON.stringify({ created: created.position, world }));
        assert.ok(Math.abs(created.position.y + created.height / 2 - world.y) < 1);
        assert.equal(created.metadata.composerContent, "第一场剧情");
        assert.equal(document.connections[0].toHandleId, "storyboard:context");
        const target = page.locator(`[data-node-id="${created.id}"]`);
        await target.waitFor({ state: "visible" });
        const after = await canvasViewport(page);
        const box = await target.boundingBox();
        assert.ok(box && after.k <= before.k);
        assert.ok(box.x >= after.left + 23 && box.x + box.width <= after.right - 23);
        assert.ok(box.y >= after.top + 63 && box.y + box.height <= after.bottom - 71);
        assert.deepEqual(api.missing, []);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

test("关联节点批量拖线在落点创建并保留全部来源", { timeout: 180000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const nodes = [connectionSource("source", 100, 180, "第一场"), connectionSource("source-two", 100, 410, "第二场")];
        const { context, page, api } = await openConnectionPlacementCanvas(browser, nodes);
        await page.locator('[data-node-id="source"]').click({ position: { x: 80, y: 8 } });
        await page.locator('[data-node-id="source-two"]').click({ position: { x: 80, y: 8 }, modifiers: ["Shift"] });
        const pin = await page.getByRole("button", { name: "批量连接 2 个节点", exact: true }).boundingBox();
        assert.ok(pin);
        const before = await canvasViewport(page);
        const drop = { x: 940, y: 460 };
        const world = { x: (drop.x - before.left - before.x) / before.k, y: (drop.y - before.top - before.y) / before.k };
        await page.mouse.move(pin.x + pin.width / 2, pin.y + pin.height / 2);
        await page.mouse.down();
        await page.mouse.move(drop.x, drop.y, { steps: 12 });
        await page.mouse.up();
        await page.locator("[data-connection-create-menu]").getByRole("button", { name: "脚本", exact: true }).click();
        await waitForSavedDocument(api.getDocument, (doc) => doc.nodes.some((node) => node.type === "script") && doc.connections.length === 2);
        const document = api.getDocument();
        const created = document.nodes.find((node) => node.type === "script");
        assert.ok(Math.abs(created.position.x + created.width / 2 - world.x) < 1);
        assert.ok(Math.abs(created.position.y + created.height / 2 - world.y) < 1);
        assert.deepEqual(new Set(document.connections.map((edge) => edge.fromNodeId)), new Set(nodes.map((node) => node.id)));
        assert.ok(document.connections.every((edge) => edge.toNodeId === created.id && edge.toHandleId === "storyboard:context"));
        assert.match(created.metadata.composerContent, /第一场/);
        assert.match(created.metadata.composerContent, /第二场/);
        assert.deepEqual(api.missing, []);
        await context.close();
    } finally { await browser.close(); await server?.close(); }
});

const media = (id, type, x, y, metadata = {}) => ({id, type, title:id, position:{x,y}, width:420, height:240, metadata});
const card = (page, id) => page.locator(`[data-node-id="${id}"]`);
async function dragBetween(page, from, side, to, ratio, beforeRelease) {
    const src = card(page,from), dest = card(page,to);
    await src.hover();
    const pin = await src.locator(`[data-canvas-connection-rail="${side}"]`).boundingBox();
    const box = await dest.boundingBox();
    await page.mouse.move(pin.x + pin.width / 2, pin.y + pin.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * ratio, box.y + box.height / 2, {steps:8});
    if (beforeRelease) await beforeRelease();
    await page.mouse.up();
}

test("核心连线：整卡命中、落点方向、原位拒绝与 storageKey 音频引用", {timeout:150000}, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const picture = {content:"/reference.png", nodeRole:"generator"};
        const nodes = [media("source","image",650,160,picture),media("left","image",70,160,picture),media("right","image",1230,160,picture),media("asset","audio",70,620,{nodeRole:"result",resultOrigin:"upload",storageKey:"resource:501"}),media("generator","audio",650,620),media("video","video",1230,620)];
        const {page,api} = await openConnectionPlacementCanvas(browser,nodes,0.68);
        const edge = (a,b) => waitForSavedDocument(api.getDocument,d => d.connections.some(e => e.fromNodeId === a && e.toNodeId === b));
        await dragBetween(page,"source","right","asset",0.5);
        await edge("source","asset");
        await dragBetween(page,"source","left","right",0.8); await edge("right","source");
        await dragBetween(page,"source","left","left",0.8); await edge("left","source");
        await dragBetween(page,"source","left","right",0.2); await edge("source","right");
        const forward = api.getDocument().connections.find(e => e.fromNodeId === "source" && e.toNodeId === "right");
        const path = await page.locator(`[data-connection-id="${forward.id}"]`).getAttribute("d");
        assert.match(path, /^M 1070 280 C .*1230 280$/);
        await dragBetween(page,"source","right","generator",0.5,async () => {
            await page.locator(".canvasRejectedReason").waitFor();
            assert.match(await page.getByRole("tooltip").filter({hasText:"音频生成节点"}).innerText(),/可改连到视频/);
            for (const dest of nodes.slice(1)) for (const side of ["left","right"]) {
                const rail = card(page,dest.id).locator(`[data-canvas-connection-rail="${side}"]`);
                assert.equal(await rail.evaluate(el => getComputedStyle(el).opacity),"1");
            }
            assert.equal(await card(page,"generator").locator('[data-canvas-connection-rail="left"]').getAttribute("data-link-blocked"),"true");
        });
        assert.ok(await page.locator(".canvasRejectedPath").isVisible());
        await dragBetween(page,"asset","right","video",0.2); await edge("asset","video");
        assert.equal(api.getDocument().connections.length,5);
        await card(page,"video").click({position:{x:64,y:12}});
        await page.locator('[data-reference-chip][data-reference-node-id="asset"]').waitFor();
    } finally { await browser.close(); await server?.close(); }
});

test("核心编辑：未选中文本与音频直接打开，关闭前最后一次输入也保存", {timeout:120000}, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const {page,api} = await openConnectionPlacementCanvas(browser,[connectionSource("source",150,220,"原文"), media("audio","audio",560,220)]);
        const text = card(page,"source");
        assert.equal(await text.getAttribute("data-node-selected"),"false");
        await text.hover(); await text.getByRole("button",{name:"放大编辑文本"}).click();
        const editor = page.locator(".canvas-text-editor-modal .ProseMirror");
        await editor.fill("自动写回"); await page.keyboard.press("Escape");
        await waitForSavedDocument(api.getDocument,d => d.nodes[0].metadata.content === "自动写回");
        await editor.waitFor({state:"hidden"});
        await text.dblclick({position:{x:70,y:50}}); await editor.waitFor(); await page.keyboard.press("Escape");
        await card(page,"audio").getByRole("button",{name:"放大编辑提示词"}).click();
        const prompt = page.locator(".canvas-prompt-editor-modal").getByRole("textbox").last();
        await prompt.fill("低沉的旁白"); await page.keyboard.press("Control+s");
        await waitForSavedDocument(api.getDocument,d => d.nodes[1].metadata.composerContent === "低沉的旁白");
        await prompt.fill("低沉的旁白，慢速"); await page.keyboard.press("Escape");
        await waitForSavedDocument(api.getDocument,d => d.nodes[1].metadata.composerContent === "低沉的旁白，慢速");
    } finally { await browser.close(); await server?.close(); }
});

test("核心多选：四张图片创建一个图片节点，全部入边和引用一起出现", {timeout:120000}, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const nodes = ["source","b","c","d"].map((id,i) => media(id,"image",100+(i%2)*560,180+Math.floor(i/2)*380,{content:`/image${i}.png`}));
        const {page,api} = await openConnectionPlacementCanvas(browser,nodes,0.68);
        for (const [i,node] of nodes.entries()) await card(page,node.id).click({position:{x:70,y:12},modifiers:i ? ["Shift"] : []});
        await page.getByRole("button",{name:"创建并连接",exact:true}).click();
        const menu = page.locator("[data-connection-create-menu]");
        assert.ok(await menu.getByRole("button",{name:"音频",exact:true}).isDisabled());
        await menu.getByRole("button",{name:"批量创作表",exact:true}).waitFor();
        await menu.getByRole("button",{name:"图片",exact:true}).click();
        await waitForSavedDocument(api.getDocument,d => d.nodes.length === 5 && d.connections.length === 4);
        const doc = api.getDocument(), added = doc.nodes.find(n => !nodes.some(old => old.id === n.id));
        assert.equal(added.type,"image"); assert.ok(added.position.x > 560);
        assert.deepEqual(new Set(doc.connections.filter(e=>e.toNodeId===added.id).map(e=>e.fromNodeId)),new Set(nodes.map(n=>n.id)));
        await page.waitForFunction(() => document.querySelectorAll("[data-reference-chip]").length === 4);
    } finally { await browser.close(); await server?.close(); }
});


test("核心键盘：L、方向键和回车建边，空上游原位标记；斜杠打开快捷命令", {timeout:90000}, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const nodes = [media("source","audio",70,150), media("other","image",650,150), media("video","video",650,600)];
        const {page,api} = await openConnectionPlacementCanvas(browser,nodes,0.68);
        await card(page,"video").click({position:{x:80,y:12}});
        const panel = page.locator(".canvas-node-composer--libtv");
        const before = (await panel.boundingBox()).height;
        await card(page,"source").click({position:{x:65,y:12}});
        await page.keyboard.press("l"); await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter");
        await waitForSavedDocument(api.getDocument,d => d.connections.some(e => e.fromNodeId === "source" && e.toNodeId === "video"));
        await card(page,"video").click({position:{x:80,y:12}});
        await page.getByText("已连接 1 个节点，但其中 1 个暂无内容",{exact:true}).waitFor();
        assert.equal((await panel.boundingBox()).height, before);
        assert.equal(await card(page,"source").getAttribute("data-empty-reference"),"true");
        await page.keyboard.press("Enter"); await page.locator(".canvas-prompt-editor-modal").waitFor();
        await page.keyboard.press("Escape"); await page.locator(".canvas-prompt-editor-modal").waitFor({state:"hidden"});
        await page.keyboard.press("/"); await page.locator("[data-canvas-context-menu]").waitFor();
    } finally { await browser.close(); await server?.close(); }
});


test("核心空画布：三步引导不拦截双击，创建首个节点后淡出", { timeout: 90000 }, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const {page,api} = await openConnectionPlacementCanvas(browser, []);
        await page.locator('.canvasFirstGuide[data-visible="true"]').waitFor();
        await page.mouse.dblclick(520, 300);
        await page.locator(".canvas-create-menu-surface").getByRole("button", {name:"图片",exact:true}).click();
        await waitForSavedDocument(api.getDocument, doc => doc.nodes.length === 1);
        await page.waitForFunction(() => getComputedStyle(document.querySelector(".canvasFirstGuide")).opacity === "0");
    } finally { await browser.close(); await server?.close(); }
});

test("百节点千连线：视口裁剪、悬停、拖动邻边与单视频激活", { timeout: 150000 }, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const context = await browser.newContext({ viewport: {width:1440, height:900}, reducedMotion:"reduce" });
        const page = await context.newPage();
        const nodes = [media("source", "video", 32, 140, {content:`${baseUrl}/fixture-video.mp4?a`}), media("target", "video", 660, 140, {content:`${baseUrl}/fixture-video.mp4?b`}), media("text-a", "text", 32, 510), media("text-b", "text", 660, 510), ...Array.from({length:96}, (_,i) => media(`far-${i}`, "image", 6000+i*480, 1000))];
        const edge = (id, fromNodeId, toNodeId) => ({id, fromNodeId, toNodeId});
        const connections = [edge("one", "source", "target"), edge("two", "text-a", "text-b"), ...Array.from({length:998}, (_,i) => edge(`off-${i}`, `far-${i%96}`, `far-${(i%96+1+Math.floor(i/96))%96}`))];
        await installApi(page, {nodes, connections, viewport:{x:1,y:1,k:1}});
        await page.route("**/fixture-video.mp4?*", route => route.fulfill({path:resolve(frontendRoot,"e2e/media/fixtures/asset-preview.mp4"),contentType:"video/mp4"}));
        await page.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        const wire = id => page.locator(`g[data-canvas-connection-id="${id}"]`);
        await wire("one").waitFor({state:"attached"});
        assert.equal(await page.locator("g[data-canvas-connection-id]").count(),2);
        assert.equal(await page.locator("[data-node-id] video").count(),0);
        const midpoint = await wire("one").locator("[data-connection-id]").evaluate(path => { const point = path.getPointAtLength(path.getTotalLength()/2).matrixTransform(path.getScreenCTM()); return [point.x,point.y]; });
        await page.mouse.move(...midpoint);
        await wire("one").locator("circle").first().waitFor({state:"attached"});
        assert.equal(await wire("two").locator("circle").count(),0);
        assert.equal(await page.locator(".canvas-connection-flow").count(),0);
        const node = page.locator('[data-node-id="source"]');
        const rect = await node.boundingBox();
        await page.mouse.move(rect.x+40,rect.y+40); await page.mouse.down();
        const before = await Promise.all(["one","two"].map(id=>wire(id).locator("path").first().getAttribute("d")));
        await page.mouse.move(rect.x+80,rect.y+72,{steps:8});
        const after = await Promise.all(["one","two"].map(id=>wire(id).locator("path").first().getAttribute("d")));
        await page.mouse.up(); assert.notEqual(after[0],before[0]); assert.equal(after[1],before[1]);
        for (const id of ["source","target"]) {
            const card = page.locator(`[data-node-id="${id}"]`);
            await card.getByRole("button",{name:`播放 ${id}`,exact:true}).click();
            await card.locator("video").waitFor({state:"attached"});
            assert.equal(await page.locator("[data-node-id] video").count(),1);
            assert.equal(await card.locator("video").evaluate(video => getComputedStyle(video).filter),"none");
        }
        await page.getByRole("button",{name:"更多画布操作"}).click();
        await page.getByRole("menuitem",{name:"媒体性能模式"}).hover();
        await page.getByRole("menuitem",{name:"优先性能"}).click();
        await page.locator('#canvas-main[data-reduced-effects="true"]').waitFor();
        assert.equal(await page.locator('[data-node-id="target"] video').evaluate(video => getComputedStyle(video).filter),"none");
        if (process.env.CANVAS_SCREENSHOT_PATH) await page.screenshot({path:process.env.CANVAS_SCREENSHOT_PATH});
    } finally { await browser.close(); await server?.close(); }
});

test("精修验收：真实 Profiler 仅提交新旧悬停线；裁切与宫格退出不丢草稿", { timeout: 90000 }, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        const { page } = await openConnectionPlacementCanvas(browser, initial.nodes);
        const commits = await page.evaluate(async () => {
            const resources = performance.getEntriesByType("resource").map(entry => entry.name);
            const loaded = part => { const url = resources.find(url => new URL(url).pathname.endsWith(part)); if (!url) throw Error(`未加载 ${part}`); return import(url); };
            const [{ default: React }, { default: { createRoot } }, { ConnectionPath }, { createEdgeHover }] = await Promise.all([
                loaded("/react.js"), loaded("/react-dom_client.js"), loaded("/canvas-connections.tsx"), loaded("/edgeHover.ts"),
            ]);
            const container = document.body.appendChild(document.createElement("div")), root = createRoot(container);
            const hover = createEdgeHover(), log = [], from = { id: "a", type: "text", width: 10, height: 10, position: {x: 0, y: 0} }, to = {...from, id:"b", position:{x:100,y:0}};
            const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            try {
                root.render(React.createElement("svg", null, Array.from({length: 16}, (_, n) => React.createElement(React.Profiler, {key:n, id:String(n), onRender:id=>log.push(id)}, React.createElement(ConnectionPath,{connection:{id:String(n),fromNodeId:"a",toNodeId:"b"}, from,to,active:false,hover,onSelect:()=>{}})))));
                await frame(); log.length = 0; hover.enter("4"); await frame(); const first = log.splice(0);
                hover.enter("9"); await frame(); return [first,log.slice().sort()];
            } finally { root.unmount(); container.remove(); }
        });
        assert.deepEqual(commits, [["4"],["4","9"]]);
        const source = card(page, "source"); await source.click({position:{x:55,y:50}});
        const more = page.locator(".canvas-node-toolbar").getByRole("button", {name:"更多", exact:true});
        await more.click(); await page.getByRole("menuitem",{name:"裁切",exact:true}).click();
        const crop = page.locator("[data-image-crop-inline]"); await crop.waitFor();
        await page.keyboard.press("Escape"); await crop.waitFor({state:"hidden"});
        await more.click(); await page.getByRole("menuitem",{name:"宫格切分",exact:true}).click();
        const split = page.getByRole("dialog", {name:"宫格切分"});
        await split.getByRole("button",{name:/9宫格/}).click(); await split.getByRole("button",{name:"生成 9 个子节点"}).waitFor(); await page.keyboard.press("Escape");

        await page.getByRole("button",{name:"继续编辑"}).click(); await page.locator(".ant-modal-confirm").waitFor({state:"hidden",timeout:3500}); await split.getByRole("button",{name:"生成 9 个子节点"}).waitFor();
        if (process.env.CANVAS_EDITOR_SCREENSHOT) await page.screenshot({path:process.env.CANVAS_EDITOR_SCREENSHOT});
        await split.getByRole("button",{name:/^取\s*消$/}).click(); await page.getByRole("button",{name:"放弃修改"}).click(); await split.waitFor({state:"hidden"});
    } finally { await browser.close(); await server?.close(); }
});

test("音频进度可在暂停时点击跳转；可编辑画布低缩放只有单路径", {timeout:60000}, async () => {
    const server = await startReferenceServer(), browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
    try {
        const audio = media("source", "audio", 240, 200, {content:`${baseUrl}/fixture-silence.wav`, mimeType:"audio/wav", durationMs:4000});
        const { page, context } = await openConnectionPlacementCanvas(browser, [audio]);
        // Four seconds of 8-bit mono PCM; no decoder or remote media service in the fixture.
        const wav = Buffer.alloc(32044,128); wav.write("RIFF"); wav.writeUInt32LE(32036,4); wav.write("WAVEfmt ",8); wav.writeUInt32LE(16,16); wav.writeUInt16LE(1,20); wav.writeUInt16LE(1,22); wav.writeUInt32LE(8000,24); wav.writeUInt32LE(8000,28); wav.writeUInt16LE(1,32); wav.writeUInt16LE(8,34); wav.write("data",36); wav.writeUInt32LE(32000,40);
        await page.route("**/fixture-silence.wav", route=>route.fulfill({contentType:"audio/wav",body:wav}));
        const slider = card(page,"source").getByRole("slider"); const box = await slider.boundingBox();
        await slider.click({position:{x:box.width*0.65,y:box.height/2}});
        await page.waitForFunction(()=> Number(document.querySelector('[data-node-id="source"] input[type="range"]').value) > 2000);
        await card(page,"source").getByRole("button",{name:"播放source",exact:true}).waitFor();
        const zoomed = await context.newPage();
        await installApi(zoomed,{ nodes:[audio,media("target","text",850,300)], connections:[{id:"low",fromNodeId:"source",toNodeId:"target"}], viewport:{x:0,y:0,k:0.2} });
        await zoomed.goto(`${baseUrl}/canvas-app/canvas/parity-canvas`);
        await zoomed.getByRole("button",{name:"缩放画布",exact:true}).click(); const scale = zoomed.getByRole("textbox",{name:"输入画布缩放百分比"}); await scale.fill("20"); await scale.press("Enter");
        await zoomed.waitForFunction(()=>Number(document.querySelector("[data-canvas-viewport]")?.style.getPropertyValue("--canvas-live-scale")) === 0.2);
        const edge = zoomed.locator('[data-canvas-connection-id="low"]'); await edge.waitFor({state:"attached"});
        await edge.locator("[data-connection-id]").waitFor({state:"detached",timeout:4000}); assert.equal(await edge.locator("path").count(),1); assert.equal(await edge.locator("circle").count(),0);
    } finally { await browser.close(); await server?.close(); }
});

test('画布明暗主题：同一节点输入区使用对应前景、保留键盘焦点', { timeout: 120000 }, async () => {
    const server = await startReferenceServer();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        for (const mode of ['light', 'dark']) {
            const { page, context, prompt } = await openReferenceCanvas(browser, { appearance: { mode } });
            await prompt.focus();
            const colors = await prompt.evaluate(el => ({
                focused: el === document.activeElement,
                text: getComputedStyle(el).color,
                theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
            }));
            assert.equal(colors.theme, mode);
            assert.ok(colors.focused);
            const channels = colors.text.match(/\d+/g).slice(0, 3).map(Number);
            assert.ok(channels.every(value => mode === 'dark' ? value > 160 : value < 100), `${mode}: ${colors.text}`);
            await page.screenshot({ path: resolve('.runtime/browser', `canvas-composer-${mode}.png`) });
            await context.close();
        }
    } finally { await browser.close(); await server?.close(); }
});
