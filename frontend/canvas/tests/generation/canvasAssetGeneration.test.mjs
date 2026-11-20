import assert from "node:assert/strict";
import test from "node:test";
import { canvasAssetGenerationInfo, canvasAssetGenerationSource } from "../../src/lib/canvas/canvasAssetGeneration.ts";

test("素材详情只显示与本人任务的输出槽、素材和资源一致的冻结生成信息", () => {
    const asset = { id: "asset-a", kind: "video", data: { storageKey: "resource:7" }, metadata: { taskId: "42", outputIndex: 1, prompt: "edited" } };
    const source = canvasAssetGenerationSource(asset);
    const task = {
        id: "42", prompt: "original", model: "seedance", inputJson: JSON.stringify({ config: { size: "16:9" } }),
        outputs: [{ outputIndex: 1, mediaType: "video", materializedAssetId: "asset-a" }],
        resultJson: JSON.stringify({ videos: [{ outputIndex: 0, storageKey: "resource:6" }, { outputIndex: 1, storageKey: "resource:7" }] }),
    };
    assert.deepEqual(canvasAssetGenerationInfo(source, task), { prompt: "original", model: "seedance", ratio: "16:9" });
    for (const change of [{ assetId: "asset-b" }, { outputIndex: 0 }, { kind: "image" }, { storageKey: "resource:6" }, { taskId: "43" }]) {
        assert.equal(canvasAssetGenerationInfo({ ...source, ...change }, task), null);
    }
    assert.equal(canvasAssetGenerationSource({ ...asset, metadata: { prompt: "imported" } }), null);
});
