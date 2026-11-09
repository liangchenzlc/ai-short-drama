import assert from "node:assert/strict";
import test from "node:test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../..", import.meta.url));
const bundled = await build({ entryPoints: [fileURLToPath(new URL("../../src/lib/generation-task-display.ts", import.meta.url))], tsconfig: `${root}/tsconfig.json`, bundle: true, write: false, format: "esm", platform: "node", target: "node22" });
const display = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`);
const { generationTaskStageLabel, generationTaskShowsProgress, generationTaskStallHint } = display;

test("展示真实槽位的取回与保存字节，未知总长不显示百分比", () => {
    assert.equal(typeof display.generationTaskDeliveryLabel, "function");
    assert.equal(display.generationTaskDeliveryLabel({ outputIndex: 2, phase: "download", downloadedBytes: 8 * 1024 * 1024, uploadedBytes: 4 * 1024 * 1024, totalBytes: 16 * 1024 * 1024 }), "输出 3 · 取回中 · 取回 8.0 MB / 16 MB · 保存 4.0 MB");
    const unknown = display.generationTaskDeliveryLabel({ outputIndex: 7, phase: "upload", downloadedBytes: 1024, uploadedBytes: 0, totalBytes: null });
    assert.equal(unknown, "输出 8 · 保存中 · 取回 1.0 KB · 保存 0 B");
    assert.doesNotMatch(unknown, /%|\//);
});

test("交付阶段不伪造百分比，只有真实停滞状态提示检查详情", () => {
    const now = Date.UTC(2026, 9, 16);
    for (const stage of ["saving", "downloading", "materializing", "processing"]) {
        const task = { status: "running", stage, updatedAt: new Date(now - 91_000).toISOString() };
        assert.equal(generationTaskShowsProgress(task), false);
        assert.notEqual(generationTaskStageLabel(task), stage);
        assert.match(generationTaskStallHint(task, now), /请勿重复生成/);
        assert.equal(generationTaskStallHint({ ...task, status: "succeeded" }, now), "");
        assert.equal(generationTaskStallHint({ ...task, updatedAt: new Date(now).toISOString() }, now), "");
    }
    assert.equal(generationTaskStallHint({ status: "running", stage: "saving", updatedAt: "invalid" }, now), "");
});
