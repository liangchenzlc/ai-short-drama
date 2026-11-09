import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";
import { chromium } from "playwright";
import { createServer } from "vite";

test("音色设置可试听本人模型，切换音色与关闭面板停止播放", { timeout: 120000 }, async () => {
    const baseUrl = "http://127.0.0.1:4198";
    const server = await createServer({
        cacheDir: resolve(".runtime/vite-e2e-voice-preview"),
        plugins: [{ name: "voice-preview-fixture", configureServer(vite) {
            vite.middlewares.use("/voice-preview-fixture", async (request, response) => {
                response.setHeader("Content-Type", "text/html");
                const html = '<!doctype html><html><head></head><body><div id="root"></div><script type="module" src="/e2e/fixtures/canvasVoicePreview.tsx"></script></body></html>';
                response.end(await vite.transformIndexHtml(request.url, html));
            });
        } }],
        server: { host: "127.0.0.1", port: 4198, strictPort: true }, logLevel: "error",
    });
    await server.listen();
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    try {
        await mkdir(resolve(".runtime/browser"), { recursive: true });
        const audioSample = await readFile(resolve("e2e/fixtures/canvasVoiceSample.mp3"));
        for (const width of [1280, 1440]) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
            await context.addCookies([{ name: "sd_csrf", value: "fixture", url: baseUrl }]);
            await context.addInitScript(() => {
                window.voicePlayback = [];
                window.voiceAudio = [];
                const NativeAudio = window.Audio;
                window.Audio = function (url) {
                    const audio = new NativeAudio(url);
                    window.voiceAudio.push(audio);
                    for (const kind of ["playing", "pause"]) {
                        audio.addEventListener(kind, () => window.voicePlayback.push({ kind, url }));
                    }
                    return audio;
                };
            });
            const page = await context.newPage();
            const submissions = [];
            const resources = [];
            await page.route("**/api/v1/canvas-runtime/**", async route => {
                const request = route.request(), path = new URL(request.url()).pathname;
                if (path.endsWith("/model-tests")) {
                    submissions.push(request.postDataJSON());
                    await route.fulfill({ status: 202, json: { id: "801", status: "succeeded", result: { mode: "audio", audio: { storageKey: "resource:801", dataUrl: "/api/v1/canvas-runtime/resources/801/file", mimeType: "audio/mpeg" } } } });
                } else if (path.endsWith("/resources/801/file")) {
                    resources.push(request.headers());
                    await route.fulfill({ contentType: "audio/mpeg", body: audioSample });
                } else await route.fulfill({ status: 404, json: { error: { code: "not_found", message: "fixture route missing" } } });
            });
            await page.goto(baseUrl + "/voice-preview-fixture", { waitUntil: "domcontentloaded", timeout: 60000 });
            await page.getByRole("button", { name: /^高级设置/ }).click();
            const preview = page.getByRole("button", { name: /试听当前音色/ });
            await preview.waitFor({ state: "visible", timeout: 10000 });
            assert.equal(await preview.count(), 1, "音色设置应提供试听当前音色按钮");
            assert.match(await preview.getAttribute("title"), /可能收费/);
            await page.screenshot({ path: resolve(`.runtime/browser/canvas-voice-idle-${width}.png`) });
            await preview.click();
            await page.getByRole("button", { name: "停止试听" }).waitFor();
            await page.waitForFunction(() => window.voiceAudio.length >= 1 && window.voiceAudio[0].currentTime > 0);
            assert.equal(submissions.length, 1);
            assert.equal(submissions[0].mode, "audio");
            assert.equal(submissions[0].model, "gpt-4o-mini-tts");
            assert.equal(submissions[0].config.audioVoice, "alloy");
            assert.equal(resources[0]["x-canvas-actor"], "111");
            await page.screenshot({ path: resolve(`.runtime/browser/canvas-voice-preview-${width}.png`) });
            await page.getByRole("button", { name: "Nova", exact: true }).click();
            await page.waitForFunction(() => window.voicePlayback.some(item => item.kind === "pause"));
            assert.equal((await page.evaluate(() => window.voicePlayback)).some(item => item.kind === "pause"), true);
            await page.getByRole("button", { name: /试听当前音色/ }).click();
            await page.getByRole("button", { name: "停止试听" }).waitFor();
            await page.waitForFunction(() => window.voiceAudio.length >= 2 && window.voiceAudio[1].currentTime > 0);
            assert.equal(submissions.at(-1).config.audioVoice, "nova");
            await page.getByRole("button", { name: /^高级设置/ }).click();
            assert.equal(await page.getByRole("button", { name: "停止试听" }).count(), 0);
            await page.waitForFunction(() => window.voicePlayback.filter(item => item.kind === "pause").length === 2);
            assert.equal((await page.evaluate(() => window.voicePlayback)).filter(item => item.kind === "pause").length, 2);
            await context.close();
        }
    } finally {
        await browser.close();
        await server.close();
    }
});
