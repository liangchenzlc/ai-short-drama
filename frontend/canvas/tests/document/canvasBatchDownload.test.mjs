import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { build } from "esbuild";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const modulePath = fileURLToPath(new URL("../../src/lib/canvas/canvasBatchDownload.ts", import.meta.url));
const boundaries = {
    "@/services/desktop-media-save": "export async function downloadOwnedOrBrowserMedia() { throw new Error('unexpected download'); }",
    "@/lib/user-scope-guard": "export function captureUserScope() { return {}; } export function assertUserScope() {} export function isUserScopeAbandonedError() { return false; } export class UserScopeAbandonedError extends Error {} export async function waitForRetryDelay() {}",
    "@/lib/runtime-mode": "export function isLocalRuntimeMode() { return false; }",
    "@/services/api/request": "export const apiBaseURL = '/api/v1/canvas-runtime'; export const http = {}; export class ApiError extends Error {}",
    "@/services/host-resource-upload": "export function canvasKeyFromPath() {} export function resourceUploadHeaders() {} export function resourceUploadIdentity() {}",
};

async function loadBatchDownload() {
    assert.ok(existsSync(modulePath), "画布批量下载功能尚未实现");
    const result = await build({
        entryPoints: [modulePath], tsconfig: `${canvasRoot}/tsconfig.json`,
        bundle: true, write: false, format: "esm", platform: "node", target: "node22",
        plugins: [{ name: "download-boundaries", setup(builder) {
            builder.onResolve({ filter: /^@\// }, args => args.path in boundaries ? { path: args.path, namespace: "boundary" } : undefined);
            builder.onLoad({ filter: /.*/, namespace: "boundary" }, args => ({ contents: boundaries[args.path], loader: "js" }));
        } }],
    });
    return import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString("base64")}`);
}

function node(id, type, x, y, metadata = {}, title = id) {
    return { id, type, title, position: { x, y }, width: 320, height: 200, metadata };
}

test("多选只收集有原始内容的图片、视频和音频，并按画布行列排序", async () => {
    const { collectDownloadableMediaNodes, buildBatchDownloadFilename } = await loadBatchDownload();
    const nodes = [
        node("video", "video", 400, 10, { storageKey: "resource:29", mimeType: "video/mp4" }, "镜头.mp4"),
        node("audio", "audio", 10, 150, { content: "data:audio/wav;base64,AA==" }, "对白"),
        node("image", "image", 0, 0, { content: "/image.png" }, "场景"),
        node("empty", "image", 0, 200),
        node("text", "text", 0, 300, { content: "文本不是媒体" }),
        node("unselected", "image", 0, -100, { content: "/other.png" }),
    ];
    const selected = collectDownloadableMediaNodes(nodes, new Set(["video", "audio", "image", "empty", "text"]));
    assert.deepEqual(selected.map(item => item.id), ["image", "video", "audio"]);
    assert.deepEqual(selected.map((item, index) => buildBatchDownloadFilename(item, index, selected.length)), ["01_场景.png", "02_镜头.mp4", "03_对白.wav"]);
    assert.equal(buildBatchDownloadFilename(selected[0], 0, 100), "001_场景.png");
});

test("同一批素材的行列顺序不受节点输入顺序影响", async () => {
    const { collectDownloadableMediaNodes } = await loadBatchDownload();
    const nodes = [
        node("A", "image", 100, 0, { content: "/a.png" }),
        node("B", "image", 0, 40, { content: "/b.png" }),
        node("C", "image", -100, 80, { content: "/c.png" }),
    ];
    for (const order of [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]]) {
        const selected = collectDownloadableMediaNodes(order.map(index => nodes[index]), ["A", "B", "C"]);
        assert.deepEqual(selected.map(item => item.id), ["B", "A", "C"], `输入顺序：${order}`);
    }
});

test("批量下载使用本人原始资源，不把已发起误报为已落盘并统计可观察失败", async () => {
    const { batchDownloadCanvasMediaNodes, buildBatchDownloadFilename } = await loadBatchDownload();
    const seen = [];
    const nodes = [
        node("video", "video", 0, 0, { storageKey: "resource:29", content: "/api/v1/canvas-runtime/resources/29/file?variant=playback", mimeType: "video/mp4" }),
        node("image", "image", 0, 200, { content: "https://example.test/original.png" }),
        node("audio", "audio", 0, 400, { storageKey: "resource:30", mimeType: "audio/wav" }),
    ];
    const items = nodes.map((node, index) => ({ node, fileName: buildBatchDownloadFilename(node, index, nodes.length) }));
    const result = await batchDownloadCanvasMediaNodes(items, {
        delayMs: 0,
        download: async options => {
            seen.push(options);
            if (options.resourceId === "30") throw new Error("网络错误");
            return "saved";
        },
    });
    assert.deepEqual(result, { initiated: 2, failed: 1, cancelled: 0, failedItems: [items[2]] });
    assert.equal(seen[0].resourceId, "29");
    assert.equal(seen[0].browserUrl, "/api/v1/canvas-runtime/resources/29/file");
    assert.equal(seen[1].browserUrl, "https://example.test/original.png");
    assert.deepEqual(seen.map(item => item.fileName), ["01_video.mp4", "02_image.png", "03_audio.wav"]);
});

test("失败项可单独重试并保留原编号，取消项不参与重试", async () => {
    const { batchDownloadCanvasMediaNodes } = await loadBatchDownload();
    const items = [
        { node: node("ok", "image", 0, 0, { storageKey: "resource:1", mimeType: "image/png" }), fileName: "01_成功.png" },
        { node: node("failed", "image", 100, 0, { storageKey: "resource:2", mimeType: "image/png" }), fileName: "02_失败.png" },
        { node: node("cancelled", "image", 200, 0, { storageKey: "resource:3", mimeType: "image/png" }), fileName: "03_取消.png" },
    ];
    const calls = [];
    const download = async options => {
        calls.push({ fileName: options.fileName, resourceId: options.resourceId });
        if (options.resourceId === "2" && calls.filter(call => call.resourceId === "2").length === 1) throw new Error("网络错误");
        return options.resourceId === "3" ? "cancelled" : "saved";
    };
    const first = await batchDownloadCanvasMediaNodes(items, { delayMs: 0, download });
    assert.equal(first.initiated, 1);
    assert.equal(first.failed, 1);
    assert.equal(first.cancelled, 1);
    assert.deepEqual(first.failedItems.map(item => item.fileName), ["02_失败.png"]);
    const retry = await batchDownloadCanvasMediaNodes(first.failedItems, { delayMs: 0, download });
    assert.equal(retry.initiated, 1);
    assert.equal(retry.failed, 0);
    assert.deepEqual(calls, [
        { fileName: "01_成功.png", resourceId: "1" },
        { fileName: "02_失败.png", resourceId: "2" },
        { fileName: "03_取消.png", resourceId: "3" },
        { fileName: "02_失败.png", resourceId: "2" },
    ]);
});
