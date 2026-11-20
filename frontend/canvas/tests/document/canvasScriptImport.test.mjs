import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { build } from "esbuild";
import { scriptDocx } from "../fixtures/scriptDocument.mjs";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));

async function loadModule(path) {
    const result = await build({
        entryPoints: [fileURLToPath(new URL(`../../src/${path}`, import.meta.url))],
        tsconfig: `${canvasRoot}/tsconfig.json`,
        bundle: true,
        write: false,
        format: "esm",
        platform: "browser",
        target: "es2022",
    });
    return import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString("base64")}`);
}

test("DOCX、TXT 和 Markdown 文档都进入文本节点上传链", async () => {
    const { uploadNodeType } = await loadModule("lib/canvas/canvas-file-upload.ts");
    for (const file of [
        { name: "第一集.DOCX", type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" },
        { name: "剧情.txt", type: "text/plain" },
        { name: "剧情.md", type: "text/markdown" },
        { name: "剧情.markdown", type: "" },
    ]) assert.equal(uploadNodeType(file), "text", file.name);
    assert.equal(uploadNodeType({ name: "旧版.doc", type: "application/msword" }), null);
    assert.equal(uploadNodeType({ name: "图片.txt", type: "image/png" }), "image");
    assert.equal(uploadNodeType({ name: "音频.docx", type: "audio/wav" }), "audio");
});

test("普通画布创建入口开放 Script 和导演台，仍保留开发中节点的限制", async () => {
    const { isCanvasNodeCreationEnabled } = await loadModule("lib/canvas/canvas-feature-availability.ts");
    assert.equal(isCanvasNodeCreationEnabled("script"), true);
    assert.equal(isCanvasNodeCreationEnabled("director"), true);
    assert.equal(isCanvasNodeCreationEnabled("frame"), false);
    assert.equal(isCanvasNodeCreationEnabled("media-conversion"), false);
});

test("从真实 DOCX 提取段落、转义字符和表格文字，TXT/Markdown 保留正文", async () => {
    const { readTextUploadFile } = await loadModule("lib/canvas/canvas-file-upload.ts");
    assert.equal(typeof readTextUploadFile, "function", "文档导入必须读取可编辑的文本");
    const docx = new File([scriptDocx()], "剧情.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" });
    const text = await readTextUploadFile(docx);
    for (const expected of ["第一场：雨夜", "主角走进咖啡馆 & 等待。", "镜头一", "镜头推进"]) assert.ok(text.includes(expected), expected);
    assert.equal(await readTextUploadFile(new File(["第一幕\n第二幕"], "剧情.txt", { type: "text/plain" })), "第一幕\n第二幕");
    assert.equal(await readTextUploadFile(new File(["# 剧情\n- 对白"], "剧情.md", { type: "text/markdown" })), "# 剧情\n- 对白");
    await assert.rejects(readTextUploadFile(new File(["不是 Word 文件"], "损坏.docx")));
});
