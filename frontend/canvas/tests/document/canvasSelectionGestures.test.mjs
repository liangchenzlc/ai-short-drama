import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const path = "../../src/pages/canvas/use-canvas-selection-controller.ts";
const parsed = ts.createSourceFile(path, readFileSync(new URL(path, import.meta.url), "utf8"), ts.ScriptTarget.ES2022, true);
const declarations = parsed.statements.filter((statement) =>
    statement.name?.text === "useCanvasSelectionController"
    || statement.name?.text === "snapCanvasOffsetToGrid"
    || statement.declarationList?.declarations.some((declaration) => declaration.name?.text === "EMPTY_DRAG_STATE")
).map((statement) => statement.getText(parsed).replace(/^export /, "")).join("\n");
const code = ts.transpileModule(declarations, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText;

function setup({ locked = false } = {}) {
    const listeners = new Map();
    const clicks = [];
    const duplicates = [];
    const nodes = [
        { id: "source", type: "image", position: { x: 50, y: 80 }, width: 100, height: 100, metadata: { locked } },
        { id: "target", type: "video", position: { x: 300, y: 80 }, width: 100, height: 100, metadata: {} },
    ];
    const nodesRef = { current: nodes };
    const selection = { current: new Set(["source"]) };
    const context = vm.createContext({
        useRef: (current) => ({ current }),
        useState: (value) => [value, () => {}],
        useCallback: (fn) => fn,
        useEffect: (fn) => fn(),
        window: { addEventListener: (name, fn) => listeners.set(name, fn), removeEventListener() {} },
        requestAnimationFrame: () => 1,
        cancelAnimationFrame() {},
        performance: { now: () => 0 },
        applyCanvasNodeDragPreview() {}, applyCanvasNodeSelectionPreview() {}, applyCanvasSelectionPreview() {},
        createNodeAlignmentContext: () => ({}), calculateNodeAlignment: (_context, offset) => ({ offset, guides: {} }),
        sameStringSet: () => false, createCanvasSelectionSpatialIndexCache: () => ({ get: () => ({ query: () => [] }) }),
        buildCanvasFrameDropIndex: () => ({}), findFrameDropTargetFromIndex: () => undefined,
        isFrameNode: () => false, getFrameChildIds: () => [], applyFrameDrop: (current) => current,
    });
    vm.runInContext(code, context);
    const controller = context.useCanvasSelectionController({
        containerRef: { current: { dataset: {} } }, nodesRef, viewportRef: { current: { x: 0, y: 0, k: 1 } },
        selectedNodeIdsRef: selection, historyPausedRef: { current: false }, screenToCanvas: (x, y) => ({ x, y }),
        setNodes: (next) => { nodesRef.current = next; }, setSelectedNodeIds: () => {}, setSelectedConnectionId: () => {},
        cancelPendingConnectionCreate() {}, onCanvasSelectionStart() {}, onNodeInteractionStart() {}, onDeselect() {},
        onNodeClick: (node, event) => clicks.push([node.id, Boolean(event?.altKey)]),
        onAltDragDuplicate: (ids, delta) => duplicates.push([Array.from(ids), { x: delta.x, y: delta.y }]),
    });
    const down = (id, extra = {}) => controller.handleNodeMouseDown({ button: 0, clientX: 50, clientY: 80, stopPropagation() {}, altKey: true, shiftKey: false, metaKey: false, ctrlKey: false, ...extra }, id);
    const up = (x, y) => listeners.get("pointerup")({ clientX: x, clientY: y });
    const move = (x, y) => listeners.get("pointermove")({ clientX: x, clientY: y });
    return { clicks, duplicates, nodesRef, down, move, up };
}

test("Alt 单击传递引用手势，不触发复制", () => {
    const h = setup();
    h.down("source");
    h.up(50, 80);
    assert.deepEqual(h.clicks, [["source", true]]);
    assert.deepEqual(h.duplicates, []);
});

test("Alt 拖动复制选中节点但不移动原节点，也不触发引用点击", () => {
    const h = setup();
    h.down("source");
    h.move(90, 105);
    h.up(90, 105);
    assert.deepEqual(h.duplicates, [[["source"], { x: 40, y: 25 }]]);
    assert.deepEqual(h.clicks, []);
    assert.deepEqual(h.nodesRef.current[0].position, { x: 50, y: 80 });
});

test("Alt 单击锁定素材仍可引用", () => {
    const h = setup({ locked: true });
    h.down("source");
    h.up(50, 80);
    assert.deepEqual(h.clicks, [["source", true]]);
    assert.deepEqual(h.duplicates, []);
});

test("Alt 拖动锁定素材不复制、不移动，也不触发引用", () => {
    const h = setup({ locked: true });
    h.down("source");
    h.move(90, 105);
    h.up(90, 105);
    assert.deepEqual(h.clicks, []);
    assert.deepEqual(h.duplicates, []);
    assert.deepEqual(h.nodesRef.current[0].position, { x: 50, y: 80 });
});
