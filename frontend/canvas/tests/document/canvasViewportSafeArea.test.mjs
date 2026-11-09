import assert from "node:assert/strict";
import test from "node:test";

import { connectedNodeVisibleViewport } from "../../src/pages/canvas/canvas-viewport-safe-area.ts";

const box = (id, x, y, width = 300, height = 200) => ({
    id, type: "image", title: id, position: { x, y }, width, height,
});
const edge = (fromNodeId, toNodeId) => ({ id: `${fromNodeId}-${toNodeId}`, fromNodeId, toNodeId });
const view = (node, source, overrides = {}) => ({
    node,
    sourceNodeId: source.id,
    nodes: [source, node],
    connections: [edge(source.id, node.id)],
    viewport: { x: 0, y: 0, k: 1 },
    canvasWidth: 1200,
    canvasHeight: 720,
    ...overrides,
});

test("新节点已经位于安全区时保持视口，即使来源节点不在视口内", () => {
    const source = box("source", -1200, 120);
    const target = box("target", 500, 120);
    assert.equal(connectedNodeVisibleViewport(view(target, source)), null);
});

test("右下越界时只平移刚好让新节点进入安全区，不改变节点位置", () => {
    const source = box("source", 100, 100);
    const target = box("target", 950, 480);
    const before = structuredClone([source, target]);
    assert.deepEqual(connectedNodeVisibleViewport(view(target, source)), { x: -74, y: -32, k: 1 });
    assert.deepEqual([source, target], before);
});

test("左上越界时按缺口最小平移", () => {
    const source = box("source", 250, 100);
    const target = box("target", -15, -10);
    assert.deepEqual(connectedNodeVisibleViewport(view(target, source)), { x: 39, y: 74, k: 1 });
});

test("来源的其他远处关联节点不触发缩放", () => {
    const source = box("source", 100, 100);
    const target = box("target", 950, 480);
    const other = box("other", 6000, 2000);
    const input = view(target, source, {
        nodes: [source, target, other],
        connections: [edge("source", "target"), edge("source", "other")],
    });
    assert.deepEqual(connectedNodeVisibleViewport(input), { x: -74, y: -32, k: 1 });
});

test("来源与新节点无法同时放入缩窄的画布时缩小到可见，不自动放大", () => {
    const source = box("source", 0, 100, 300, 200);
    const target = box("target", 1200, 100, 300, 200);
    const result = connectedNodeVisibleViewport(view(target, source, { canvasWidth: 800 }));
    assert.ok(result);
    assert.ok(result.k < 1);
    assert.ok(Math.abs(result.k - 752 / 1500) < 1e-9);
    assert.ok(result.x + source.position.x * result.k >= 24 - 1e-9);
    assert.ok(result.x + (target.position.x + target.width) * result.k <= 776 + 1e-9);
});

test("已经缩小的视口移动到新节点时保持当前倍率", () => {
    const source = box("source", 1000, 1000, 720, 405);
    const target = box("target", 5800, 1000, 720, 405);
    const result = connectedNodeVisibleViewport(view(target, source, { viewport: { x: 0, y: 0, k: 0.2 } }));
    assert.ok(result);
    assert.deepEqual(result, { x: -128, y: 0, k: 0.2 });
});

test("关联节点相距过远触及最小倍率时仍优先显示新节点", () => {
    const source = box("source", 100, 100, 320, 200);
    const target = box("target", 12000, 10000, 320, 200);
    const result = connectedNodeVisibleViewport(view(target, source, { canvasHeight: 900 }));
    assert.ok(result);
    assert.equal(result.k, 0.1);
    assert.ok(result.x + target.position.x * result.k >= 24);
    assert.ok(result.x + (target.position.x + target.width) * result.k <= 1176);
    assert.ok(result.y + target.position.y * result.k >= 64);
    assert.ok(result.y + (target.position.y + target.height) * result.k <= 828);
});

test("画布尺寸未测量时不移动视口", () => {
    const source = box("source", 100, 100);
    const target = box("target", 950, 480);
    assert.equal(connectedNodeVisibleViewport(view(target, source, { canvasWidth: 0 })), null);
    assert.equal(connectedNodeVisibleViewport(view(target, source, { canvasHeight: 0 })), null);
});
