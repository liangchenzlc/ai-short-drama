import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

// 执行实际引用算法；只替换存储、HTTP和生成边界，不代表浏览器或供应商验收。
const stubs = {
    "@/services/file-storage": "export const getMediaBlob = async () => null; export const resolveMediaUrl = async () => '';",
    "@/services/image-storage": "export const getImageBlob = async () => null; export const resolveImageUrl = async () => ''; export const uploadImage = async () => { throw new Error('unexpected upload'); }; export const imageToDataUrl = uploadImage;",
    "@/lib/canvas/canvas-generation-task-sync": "export const imageMetadata = () => { throw new Error('unexpected sync'); };",
    "@/lib/canvas/canvas-file-upload": "export const interruptFileUpload = () => { throw new Error('unexpected upload'); };",
    "@/services/api/task-center": "export const createGenerationTask = async () => { throw new Error('unexpected generation'); }; export const waitForGenerationTask = createGenerationTask;",
    "@/services/api/image": "export const buildBackendToolRequests = () => [];",
    "@/services/api/request": "export class ApiError extends Error {} export const http = new Proxy({}, { get: () => () => { throw new Error('unexpected HTTP'); } });",
    "@/stores/use-user-store": "export const useUserStore = Object.assign(() => undefined, { getState: () => ({ user: null }) });",
    "@/lib/canvas/canvas-drawing-storage": `
        export let boundary;
        export function setDrawingBoundary(value) { boundary = { loads: [], uploads: [], publications: [], confirmed: true, ...value }; }
        export async function loadCanvasDrawingRender(...args) { boundary.loads.push(args); return boundary.render; }
        export async function saveCanvasDrawingRenderPublication(...args) { boundary.publications.push(args); return boundary.confirmed; }
    `,
    "@/services/api/resources": `
        import { boundary } from "@/lib/canvas/canvas-drawing-storage";
        export const resourceIdFromStorageKey = key => /^resource:([1-9]\\d*)$/.exec(key || '')?.[1];
        export const resourceStorageKey = id => 'resource:' + id;
        export const ownedResourceIdFromMediaRef = media => resourceIdFromStorageKey(media.storageKey);
        export const resourceFileUrl = id => '/api/v1/canvas-runtime/resources/' + id + '/file';
        export const getResource = async () => { throw new Error('unexpected lookup'); };
        export async function uploadResourceFile(...args) {
            boundary.uploads.push(args);
            if (boundary.uploadError) throw boundary.uploadError;
            return boundary.resource;
        }
    `,
};
const bundled = await build({
    stdin: {
        contents: 'export { hitConnectionTarget, normalizeConnection } from "./src/lib/canvas/canvas-project-domain"; export { canvasConnectionError } from "./src/lib/canvas/canvas-connection-policy"; export { planBatchConnections } from "./src/lib/canvas/canvas-batch-connection"; export { buildCanvasNodeMentionReferenceMap } from "./src/lib/canvas/canvas-resource-references"; export { defaultConfig } from "./src/stores/use-config-store"; export { buildNodeGenerationContext } from "./src/components/canvas/canvas-node-generation.ts"; export { getGenerationCount } from "./src/lib/canvas/canvas-project-generation.ts"; export { resolveCanvasDrawingReference } from "./src/lib/canvas/canvas-drawing-reference.ts"; export * from "./src/lib/canvas/canvas-text-mention.ts"; export { applyCanvasConnectionPromptSync } from "./src/lib/canvas/canvas-resource-references.ts"; export { setDrawingBoundary, boundary } from "@/lib/canvas/canvas-drawing-storage";',
        resolveDir: fileURLToPath(new URL("../..", import.meta.url)),
    },
    tsconfig: fileURLToPath(new URL("../../tsconfig.json", import.meta.url)),
    bundle: true, write: false, format: "esm", platform: "node", target: "node22",
    plugins: [{ name: "text-reference-boundaries", setup(builder) {
        builder.onResolve({ filter: /^@\// }, args => args.path in stubs ? { path: args.path, namespace: "controlled" } : undefined);
        builder.onLoad({ filter: /.*/, namespace: "controlled" }, args => ({ contents: stubs[args.path], loader: "js" }));
    } }],
});
const source = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`);

function node(id, type, metadata = {}) {
    return { id, type, title: id, position: { x: 0, y: 0 }, width: 320, height: 200, metadata };
}
const red = node("red", "image", { content: "/red.png", storageKey: "resource:101" });
const blue = node("blue", "image", { content: "/blue.png", storageKey: "resource:102" });
const target = node("text", "text");
const edges = [red, blue].map(item => ({ id: item.id + "-text", fromNodeId: item.id, toNodeId: target.id }));

test("选择未连接的各类画布素材会建立唯一引用连线并返回可用引用", () => {
    const resources = [
        node("picture", "image", { content: "/image.png" }),
        node("clip", "video", { content: "/clip.mp4" }),
        node("sound", "audio", { content: "/sound.mp3" }),
        node("words", "text", { content: "一段文本" }),
        node("character", "text", { workflowKind: "character", characterDefinition: { role: "主角" } }),
    ];
    const video = node("target", "video");
    let current = { nodes: [...resources, video], connections: [] };
    for (const [index, resource] of resources.entries()) {
        const linked = source.connectCanvasResourceMention(current.nodes, current.connections, video.id, resource.id, `edge-${index}`);
        assert.equal(linked.reference.nodeId, resource.id);
        assert.equal(linked.reference.active, true);
        assert.deepEqual(linked.connections.at(-1), { id: `edge-${index}`, fromNodeId: resource.id, toNodeId: video.id });
        current = linked;
    }
    assert.equal(current.connections.length, resources.length);
    const repeated = source.connectCanvasResourceMention(current.nodes, current.connections, video.id, resources[0].id, "duplicate");
    assert.equal(repeated.connections.length, resources.length);
});

test("素材引用拒绝锁定目标、自引用和成环连线", () => {
    const video = node("target", "video");
    const picture = node("picture", "image", { content: "/image.png" });
    assert.throws(() => source.connectCanvasResourceMention([picture, video], [], picture.id, picture.id, "edge"));
    assert.throws(() => source.connectCanvasResourceMention([picture, { ...video, metadata: { locked: true } }], [], video.id, picture.id, "edge"), /锁定|无法/);
    assert.throws(() => source.connectCanvasResourceMention([picture, video], [{ id: "back", fromNodeId: video.id, toNodeId: picture.id }], video.id, picture.id, "edge"), /循环/);
});

test("点选素材时同时创建连线并插入目标提示词", () => {
    const picture = node("picture", "image", { content: "/image.png" });
    const video = node("video", "video", { prompt: "镜头缓慢推进", composerContent: "镜头缓慢推进" });
    assert.equal(typeof source.connectAndAppendCanvasResourceMention, "function");
    const linked = source.connectAndAppendCanvasResourceMention([picture, video], [], video.id, picture.id, "edge");
    assert.equal(linked.connections[0].fromNodeId, picture.id);
    assert.equal(linked.nodes.find(item => item.id === video.id).metadata.composerContent, "镜头缓慢推进 @图片1 ");
});

test("调整参考连线顺序或删除引用后，不会把提示词静默绑定到其他素材", () => {
    const video = node("target", "video", { composerContent: "运镜参考 @图片1" });
    const nodes = [red, blue, video];
    const original = [red, blue].map(item => ({ id: item.id, fromNodeId: item.id, toNodeId: video.id }));
    const reordered = [...original].reverse();
    const reorderedNodes = source.applyCanvasConnectionPromptSync(nodes, original, nodes, reordered);
    const prompt = reorderedNodes.find(item => item.id === video.id).metadata.composerContent;
    assert.equal(prompt, "运镜参考 @图片2");
    const context = source.buildNodeGenerationContext(video.id, reorderedNodes, reordered, prompt, []);
    assert.deepEqual(context.referenceImages.map(item => item.id), [red.id]);
    const remaining = original.filter(edge => edge.fromNodeId === blue.id);
    const afterRemoval = source.applyCanvasConnectionPromptSync(nodes, original, nodes, remaining);
    const remainingPrompt = afterRemoval.find(item => item.id === video.id).metadata.composerContent;
    assert.doesNotMatch(remainingPrompt, /@图片1/);
});

test("普通文字自动引用保持连线顺序，显式反序和重复引用按首次出现去重及重新编号", () => {
    const nodes = [red, blue, target];
    const automatic = source.buildNodeGenerationContext(target.id, nodes, edges, "描述两张图", []);
    assert.deepEqual(automatic.referenceImages.map(image => image.storageKey), ["resource:101", "resource:102"]);
    const explicit = source.buildNodeGenerationContext(target.id, nodes, edges, "先 @图片2，再 @图片1，复核 @图片2。", []);
    assert.deepEqual(explicit.referenceImages.map(image => image.storageKey), ["resource:102", "resource:101"]);
    assert.equal(explicit.prompt, "先 @图片1，再 @图片2，复核 @图片1。");
    assert.equal(explicit.imageCount, 2);
});

test("缺失引用拒绝生成，单独显式引用不会自动补入另一条连线图片", () => {
    assert.throws(() => source.buildNodeGenerationContext(target.id, [red, blue, target], edges, "参考 @图片3。", []), /@图片3 没有对应的画布资源/);
    const selected = source.buildNodeGenerationContext(target.id, [red, blue, target], edges, "参考 @图片2。", []);
    assert.deepEqual(selected.referenceImages.map(image => image.id), [blue.id]);
    assert.equal(selected.prompt, "参考 @图片1。");
});

test("首页同名引用按素材标识定位、去重，不丢仅挂标签的图片", () => {
    const extra = node("extra", "image", { content: "/extra.png", storageKey: "resource:103" });
    const prompt = "先看 @雨夜 (2)，再看 @雨夜，回到 @雨夜 (2)。";
    const generator = node("home-generation", "image", {
        prompt,
        homeInputs: { references: { "@雨夜": red.id, "@雨夜 (2)": blue.id }, attachments: [red.id, extra.id] },
    });
    const inputs = [red, blue, extra];
    const wired = inputs.map(({ id }) => ({ id, fromNodeId: id, toNodeId: generator.id }));
    const build = (text, nodes = [...inputs, generator]) => source.buildNodeGenerationContext(generator.id, nodes, wired, text, []);
    const context = build(prompt);
    assert.equal(context.prompt, "先看 @图片1，再看 @图片2，回到 @图片1。");
    assert.deepEqual(context.referenceImages.map(item => item.id), [blue.id, red.id, extra.id]);
    assert.equal(generator.metadata.prompt, prompt);
    assert.deepEqual(build("请生成雨夜").referenceImages.map(item => item.id), [red.id, extra.id]);
    assert.throws(() => build(prompt, [red, extra, generator]), /没有对应的画布资源/);
});

test("绘图作为图片引用保留子文档、精确版本及笔画数量，提示词保留绘图标签", () => {
    const drawing = node("drawing-node", "drawing", { drawingId: "drawing-document", drawingRevision: "9007199254740993", drawingShapeCount: 2 });
    const context = source.buildNodeGenerationContext(target.id, [drawing, target], [{ id: "drawing-text", fromNodeId: drawing.id, toNodeId: target.id }], "描述 @绘图1。", []);
    assert.equal(context.prompt, "描述 @绘图1。");
    assert.equal(context.referenceImages.length, 1);
    assert.deepEqual(context.referenceImages[0].source, { kind: "drawing", drawingId: "drawing-document", revision: "9007199254740993", shapeCount: 2 });
});

test("文字份数沿源归一化为1到15，取绝对值并向下取整", () => {
    for (const [value, expected] of [["", 1], ["0", 1], ["0.5", 1], ["2.9", 2], ["-3", 3], ["15", 15], ["16", 15], ["invalid", 1]]) {
        assert.equal(source.getGenerationCount(value), expected, value);
    }
});

function drawingImage(shapeCount = 1) {
    return { id: "drawing-node", name: "参考绘图", type: "image/png", dataUrl: "", source: { kind: "drawing", drawingId: "drawing-document", revision: "9007199254740993", shapeCount } };
}

test("已归档绘图复用当前版本永久资源，无重复上传或发布", async () => {
    const image = drawingImage();
    const before = structuredClone(image);
    source.setDrawingBoundary({ render: { revision: image.source.revision, storageKey: "resource:9007199254740999", url: "/saved.png", mimeType: "image/png" } });
    const resolved = await source.resolveCanvasDrawingReference("canvas-key", image);
    assert.equal(resolved.storageKey, "resource:9007199254740999");
    assert.equal(resolved.url, "/saved.png");
    assert.deepEqual(image, before);
    assert.deepEqual(source.boundary.loads, [["canvas-key", "drawing-document"]]);
    assert.deepEqual(source.boundary.uploads, []);
    assert.deepEqual(source.boundary.publications, []);
});

test("空绘图、缺少当前生成图和旧版本生成图在上传前拒绝", async () => {
    source.setDrawingBoundary({});
    await assert.rejects(source.resolveCanvasDrawingReference("canvas-key", drawingImage(0)), /为空/);
    assert.deepEqual(source.boundary.loads, []);
    for (const render of [null, { revision: "9007199254740992", storageKey: "resource:101" }]) {
        source.setDrawingBoundary({ render });
        await assert.rejects(source.resolveCanvasDrawingReference("canvas-key", drawingImage()), /缺少当前版本/);
        assert.deepEqual(source.boundary.uploads, []);
        assert.deepEqual(source.boundary.publications, []);
    }
});

test("本机绘图先上传当前渲染再按精确版本发布，返回永久身份", async () => {
    const image = drawingImage();
    const blob = new Blob(["drawing-render"], { type: "image/png" });
    source.setDrawingBoundary({ render: { revision: image.source.revision, blob, storageKey: "drawing:local", width: 320, height: 200, mimeType: "image/png" }, resource: { id: "9007199254740999", mimeType: "image/png" } });
    const resolved = await source.resolveCanvasDrawingReference("canvas-key", image);
    assert.equal(resolved.storageKey, "resource:9007199254740999");
    assert.equal(resolved.url, "/api/v1/canvas-runtime/resources/9007199254740999/file");
    assert.deepEqual(source.boundary.uploads, [[blob, "image", { width: 320, height: 200, fileName: "drawing-drawing-document-r9007199254740993.png" }]]);
    assert.deepEqual(source.boundary.publications, [["canvas-key", "drawing-document", "9007199254740993", { storageKey: resolved.storageKey, url: resolved.url }]]);
});

test("绘图上传失败带上下文，上传期间版本变动拒绝返回引用", async () => {
    const render = { revision: drawingImage().source.revision, blob: new Blob(["render"]), storageKey: "drawing:local", width: 320, height: 200, mimeType: "image/png" };
    source.setDrawingBoundary({ render, uploadError: new Error("controlled upload failure") });
    await assert.rejects(source.resolveCanvasDrawingReference("canvas-key", drawingImage()), /绘图参考图上传失败：controlled upload failure/);
    assert.deepEqual(source.boundary.publications, []);
    source.setDrawingBoundary({ render, resource: { id: "101", mimeType: "image/png" }, confirmed: false });
    await assert.rejects(source.resolveCanvasDrawingReference("canvas-key", drawingImage()), /绘图在上传期间发生了修改，请重新生成/);
    assert.equal(source.boundary.publications.length, 1);
});


test("整卡优先于吸附圆；中线归输入，不因缩放和子像素抖动反转", () => {
    const a = {...node("a","image"), position:{x:-1000,y:0}}, b = {...node("b","image"),position:{x:400,y:0}}, c = {...node("c","audio"),position:{x:735,y:0}};
    for (const scale of [0.25, 0.68, 1, 3]) for (const handleType of ["source","target"]) {
        const hit = (x,y=100) => source.hitConnectionTarget([a,b,c],{nodeId:a.id,handleType},{x,y},scale,{});
        assert.equal(hit(560+0.00001).direction,"source"); assert.equal(hit(700).direction,"target");
        assert.equal(hit(719).nodeId,b.id); assert.equal(hit(400-54/scale).nodeId,b.id);
        assert.equal(hit(400-58/scale).nodeId,null);
        assert.deepEqual(source.normalizeConnection(a.id,b.id,[a,b],hit(410).direction),{fromNodeId:a.id,toNodeId:b.id});
        assert.deepEqual(source.normalizeConnection(a.id,b.id,[a,b],hit(710).direction),{fromNodeId:b.id,toNodeId:a.id});
    }
});

test("分镜表头和批量表尾也能整卡命中，保留具体输入端口", () => {
    for (const [type, y] of [["script", 2], ["batch-table", 390]]) {
        const target = {...node("target", type), height:400};
        const drop = source.hitConnectionTarget([target], {nodeId:"source",handleType:"target"}, {x:40,y}, 1, {});
        assert.equal(drop.nodeId,target.id);
        if (type === "script") assert.equal(drop.handleId,"storyboard:context");
        else assert.match(drop.handleId,/reference-3$/);
    }
});

test("音频素材接受图片边，音频生成拒绝；仅有 storageKey 的音频在引用与生成输入中都可用", () => {
    const asset=node("asset","audio",{storageKey:"resource:456",nodeRole:"result",resultOrigin:"upload"}), audio=node("audio","audio"), video=node("v","video");
    const nodes=[red,asset,audio,video];
    const error = toNodeId => source.canvasConnectionError(source.defaultConfig,nodes,[],{fromNodeId:red.id,toNodeId});
    assert.equal(error(asset.id),""); assert.match(error(audio.id),/只接受文本.*改连到视频/);
    const edges=[{id:"av",fromNodeId:asset.id,toNodeId:video.id}];
    assert.equal(source.buildCanvasNodeMentionReferenceMap(nodes,edges).get(video.id)[0].kind,"audio");
    assert.equal(source.buildNodeGenerationContext(video.id,nodes,edges,"",[]).referenceAudios[0].storageKey,"resource:456");
    const pictures=Array.from({length:4},(_,i)=>node(`p${i}`,"image",{storageKey:`resource:${i+1}`})), target=node("new","image");
    const plan=source.planBatchConnections({nodes:[...pictures,target],sourceNodeIds:pictures.map(p=>p.id),targetNodeId:target.id,connections:[],config:source.defaultConfig});
    assert.deepEqual(plan.connections.map(c=>c.fromNodeId),pictures.map(p=>p.id));
});
