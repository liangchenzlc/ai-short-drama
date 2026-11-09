import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { build } from "esbuild";

const root = fileURLToPath(new URL("../..", import.meta.url));
const source = fileURLToPath(new URL("../../src/lib/voicePreviewPlayer.ts", import.meta.url));
let loaded;

async function moduleUnderTest() {
    assert.ok(existsSync(source), "当前画布尚未接入所选模型的音色试听");
    if (loaded) return loaded;
    const result = await build({
        stdin: { contents: 'export * from "./src/lib/voicePreviewPlayer.ts"; export { sourceModelConfig } from "./src/services/host-model-config.ts"; export { setActiveUserScope, getActiveUserScopeEpoch } from "./src/lib/user-scope.ts";', resolveDir: root },
        tsconfig: `${root}/tsconfig.json`, bundle: true, write: false, format: "esm", platform: "node", target: "node22",
        plugins: [{ name: "controlled-media-boundaries", setup(builder) {
            builder.onResolve({ filter: /^@\/services\/host-model-test$/ }, () => ({ path: "model", namespace: "controlled" }));
            builder.onResolve({ filter: /^@\/services\/api\/resources$/ }, () => ({ path: "resource", namespace: "controlled" }));
            builder.onResolve({ filter: /^@\/stores\/use-user-store$/ }, () => ({ path: "user", namespace: "controlled" }));
            builder.onLoad({ filter: /.*/, namespace: "controlled" }, args => ({ loader: "js", contents: {
                model: "export const runHostModelTest = (...args) => globalThis.voicePreviewBoundary.run(...args);",
                resource: "export const getResourceBlob = (...args) => globalThis.voicePreviewBoundary.read(...args);",
                user: "export const useUserStore = Object.assign(() => undefined, { getState: () => ({ user: null }) }); export const defaultFeatureAvailability = {};",
            }[args.path] }));
        } }],
    });
    loaded = await import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString("base64")}`);
    return loaded;
}

const defer = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const tick = () => new Promise(resolve => setImmediate(resolve));

function config(sourceModelConfig, model, options = {}) {
    const selected = `host-31::${model}`;
    const profile = {
        version: 1, api_format: "openai", protocol: options.protocol ?? "openai-audio",
        ...(options.voices ? { logical_capability_spec: { version: 1, capability: "audio", options: { audioVoice: { values: options.voices } } } } : {}),
    };
    const value = sourceModelConfig({
        row_version: "1", preferences: { model: selected, audioModel: selected },
        models: [{ id: "31", name: "我的音频模型", model_key: model, provider: "test", service_type: "audio",
            enabled: options.enabled !== false, has_api_key: options.hasKey !== false, runtime_profile: profile }],
    });
    return { ...value, audioVoice: options.voice ?? "alloy", audioSpeed: options.speed ?? "1" };
}

function boundary() {
    const events = [];
    const audio = [];
    let sequence = 0;
    const env = {
        run: async options => { events.push(["run", options]); return { mode: "audio", audio: { storageKey: "resource:801", mimeType: "audio/mpeg" } }; },
        read: async (...args) => { events.push(["read", ...args]); return new Blob(["sample"], { type: "audio/mpeg" }); },
    };
    globalThis.voicePreviewBoundary = env;
    globalThis.Audio = class {
        constructor(url) { this.url = url; this.paused = false; audio.push(this); }
        async play() { events.push(["play", this.url]); }
        pause() { this.paused = true; events.push(["pause", this.url]); }
    };
    URL.createObjectURL = () => `blob:sample-${++sequence}`;
    URL.revokeObjectURL = value => events.push(["revoke", value]);
    return { env, events, audio };
}

test("试听仅开放已知模型可用音色或模型明确声明的音色", async () => {
    const { sourceModelConfig, voicePreviewAvailable } = await moduleUnderTest();
    for (const [model, options, available] of [
        ["gpt-4o-mini-tts", { voice: "coral" }, true],
        ["gpt-4o-mini-tts-2025-12-15", { voice: "marin" }, true],
        ["tts-1", { voice: "ash" }, true],
        ["tts-1-hd", { voice: "marin" }, false],
        ["minimax-speech-2.8", { voice: "female-tianmei" }, true],
        ["minimax-music-2.5", { voice: "alloy", voices: ["alloy"] }, false],
        ["unknown-speech", { voice: "nova" }, false],
        ["unknown-speech", { voice: "nova", voices: ["nova"] }, true],
        ["unknown-speech", { voice: "nova", voices: ["alloy"] }, false],
        ["gpt-4o-mini-tts", { protocol: "dashscope-cosyvoice" }, false],
        ["gpt-4o-mini-tts", { protocol: "runninghub-workflow-audio" }, false],
        ["gpt-4o-mini-tts", { hasKey: false }, false],
        ["gpt-4o-mini-tts", { enabled: false }, false],
    ]) assert.equal(voicePreviewAvailable(config(sourceModelConfig, model, options)), available, `${model} ${JSON.stringify(options)}`);
});

test("试听调用所选模型和当前音色语速，使用本人鉴权资源播放", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-account-a");
    const { events } = boundary();
    const states = [];
    const session = createVoicePreviewSession(state => states.push(state.status));
    await session.start(config(sourceModelConfig, "gpt-4o-mini-tts", { voice: "nova", speed: "1.25" }));
    const [, request] = events.find(([kind]) => kind === "run");
    assert.equal(request.mode, "audio");
    assert.equal(request.config.model, "host-31::gpt-4o-mini-tts");
    assert.equal(request.config.audioVoice, "nova");
    assert.equal(request.config.audioSpeed, "1.25");
    assert.equal(request.config.audioFormat, "mp3");
    assert.equal(request.expectedScope.userScope, "voice-account-a");
    const [, storageKey, options] = events.find(([kind]) => kind === "read");
    assert.equal(storageKey, "resource:801");
    assert.equal(options.expectedScope.userScope, "voice-account-a");
    assert.ok(options.signal instanceof AbortSignal);
    assert.deepEqual(states.slice(-2), ["loading", "playing"]);
    session.dispose();
});

test("试听停止或切换账号后，迟到的模型结果不能读取或播放", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    for (const action of ["stop", "account"]) {
        setActiveUserScope(`voice-${action}-a`);
        const { env, events } = boundary();
        const held = defer();
        env.run = async () => held.promise;
        const session = createVoicePreviewSession(() => {});
        const running = session.start(config(sourceModelConfig, "gpt-4o-mini-tts"));
        await tick();
        if (action === "stop") session.stop();
        else setActiveUserScope("voice-account-b");
        held.resolve({ mode: "audio", audio: { storageKey: "resource:801" } });
        await running;
        assert.equal(events.some(([kind]) => kind === "read" || kind === "play"), false, action);
        session.dispose();
    }
});

test("切换音色会停止旧播放，结束后释放浏览器音频对象", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-change");
    const { events, audio } = boundary();
    const states = [];
    const session = createVoicePreviewSession(state => states.push(state.status));
    await session.start(config(sourceModelConfig, "gpt-4o-mini-tts", { voice: "alloy" }));
    await session.start(config(sourceModelConfig, "gpt-4o-mini-tts", { voice: "nova" }));
    assert.equal(audio[0].paused, true);
    assert.ok(events.some(([kind, value]) => kind === "revoke" && value === audio[0].url));
    audio[1].onended();
    assert.equal(states.at(-1), "idle");
    assert.ok(events.some(([kind, value]) => kind === "revoke" && value === audio[1].url));
    session.dispose();
});

test("无可播放的本人音频时显示失败，不播放供应商地址", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-invalid");
    const { env, events } = boundary();
    env.run = async () => ({ mode: "audio", audio: { url: "https://provider.example/private.mp3" } });
    const states = [];
    const session = createVoicePreviewSession(state => states.push(state));
    await session.start(config(sourceModelConfig, "gpt-4o-mini-tts"));
    assert.equal(states.at(-1).status, "error");
    assert.equal(events.some(([kind]) => kind === "read" || kind === "play"), false);
    session.dispose();
});

test("旧版 TTS 模型试听不发送其不支持的声音指令", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-legacy");
    const { events } = boundary();
    const session = createVoicePreviewSession(() => {});
    await session.start({ ...config(sourceModelConfig, "tts-1", { voice: "ash" }), audioInstructions: "温柔地说" });
    const [, request] = events.find(([kind]) => kind === "run");
    assert.equal(request.config.audioInstructions, "");
    session.dispose();
});

test("模型样音已生成但本人资源读取失败时，重试读取原样音不再生成", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-resource-retry");
    const { env, events } = boundary();
    const original = env.read;
    let reads = 0;
    env.read = async (...args) => ++reads === 1 ? null : original(...args);
    const session = createVoicePreviewSession(() => {});
    const selected = config(sourceModelConfig, "gpt-4o-mini-tts");
    await session.start(selected);
    await session.start(selected);
    assert.equal(events.filter(([kind]) => kind === "run").length, 1);
    assert.equal(reads, 2);
    session.dispose();
});

test("本人音频读取在途时切换账号不会播放旧结果", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-reading-a");
    const { env, events } = boundary();
    const held = defer();
    env.read = async () => held.promise;
    const session = createVoicePreviewSession(() => {});
    const running = session.start(config(sourceModelConfig, "gpt-4o-mini-tts"));
    await tick();
    setActiveUserScope("voice-reading-b");
    held.resolve(new Blob(["sample"], { type: "audio/mpeg" }));
    await running;
    assert.equal(events.some(([kind]) => kind === "play"), false);
    session.dispose();
});

test("另一个音频面板开始试听时停止并释放前一个面板", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-two-panels");
    const { events, audio } = boundary();
    const first = createVoicePreviewSession(() => {});
    const second = createVoicePreviewSession(() => {});
    await first.start(config(sourceModelConfig, "gpt-4o-mini-tts", { voice: "alloy" }));
    await second.start(config(sourceModelConfig, "gpt-4o-mini-tts", { voice: "nova" }));
    assert.equal(audio[0].paused, true);
    assert.ok(events.some(([kind, value]) => kind === "revoke" && value === audio[0].url));
    first.dispose();
    assert.equal(audio[1].paused, false, "旧面板卸载不得停止新面板");
    second.dispose();
});

test("只有音频能力声明能证明未知模型的所选音色", async () => {
    const { sourceModelConfig, voicePreviewAvailable } = await moduleUnderTest();
    const selected = config(sourceModelConfig, "unknown-speech", { voice: "nova", voices: ["nova"] });
    selected.channels[0].modelProfiles[0].logicalCapabilitySpec.capability = "image";
    assert.equal(voicePreviewAvailable(selected), false);
});

test("浏览器开始播放尚未完成就停止时，不发布迟到的播放状态", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-playing-race");
    const { audio } = boundary();
    const held = defer();
    globalThis.Audio = class {
        constructor(url) { this.url = url; this.pauses = 0; audio.push(this); }
        play() { return held.promise; }
        pause() { this.pauses++; }
    };
    const states = [];
    const session = createVoicePreviewSession(state => states.push(state.status));
    const running = session.start(config(sourceModelConfig, "gpt-4o-mini-tts"));
    await tick();
    session.stop();
    held.resolve();
    await running;
    assert.equal(states.at(-1), "idle");
    assert.equal(audio[0].pauses, 2);
    session.dispose();
});

test("浏览器阻止自动播放后再次试听复用原样音", async () => {
    const { sourceModelConfig, setActiveUserScope, createVoicePreviewSession } = await moduleUnderTest();
    setActiveUserScope("voice-autoplay");
    const { events } = boundary();
    let plays = 0;
    globalThis.Audio = class {
        constructor(url) { this.url = url; }
        async play() { if (++plays === 1) throw new DOMException("播放需要用户操作", "NotAllowedError"); }
        pause() {}
    };
    const states = [];
    const session = createVoicePreviewSession(state => states.push(state.status));
    const selected = config(sourceModelConfig, "gpt-4o-mini-tts");
    await session.start(selected);
    assert.equal(states.at(-1), "error");
    await session.start(selected);
    assert.equal(states.at(-1), "playing");
    assert.equal(events.filter(([kind]) => kind === "run").length, 1);
    session.dispose();
});
