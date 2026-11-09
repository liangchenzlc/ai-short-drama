import { audioModelId, audioSpeechProfile, audioVoiceOptions, minimaxSpeechVoiceOptions, normalizeAudioSpeedValue, normalizeAudioVoiceValue } from "@/lib/audio-generation";
import { captureUserScope, userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { subscribeUserScope } from "@/lib/user-scope";
import { getResourceBlob } from "@/services/api/resources";
import { runHostModelTest } from "@/services/host-model-test";
import { channelHasGenerationCredential, modelOptionName, resolveModelChannel, type AiConfig } from "@/stores/use-config-store";

export type VoicePreviewState = { status: "idle" | "loading" | "playing" | "error"; error?: string };

const legacyOpenAiVoices = new Set(["alloy", "ash", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer"]);
const openAiModels = new Set(["gpt-4o-mini-tts", "gpt-4o-mini-tts-2025-12-15"]);
const openAiVoices = new Set(audioVoiceOptions.map((item) => item.value));
const miniMaxVoices = new Set(minimaxSpeechVoiceOptions.map((item) => item.value));
const sampleText = "你好，这是当前音色的试听。";

export function voicePreviewAvailable(config: AiConfig) {
    if (!config.model || config.taskWorkflowProvider === "runninghub") return false;
    const channel = resolveModelChannel(config, config.model);
    const profile = channel.modelProfiles?.find((item) => item.model === modelOptionName(config.model));
    if (!profile || profile.capability !== "audio" || channel.enabled === false || !channelHasGenerationCredential(channel)) return false;
    if (!["openai-audio", "async-audio"].includes(profile.protocol || channel.interfaceType || "")) return false;
    const model = audioModelId(config.model);
    if (model.includes("music") || !audioSpeechProfile(model).showVoice) return false;
    const voice = normalizeAudioVoiceValue(config.audioVoice, model);
    if (openAiModels.has(model)) return openAiVoices.has(voice);
    if (model === "tts-1" || model === "tts-1-hd") return legacyOpenAiVoices.has(voice);
    if (model === "minimax-speech-2.8") return miniMaxVoices.has(voice);
    const spec = profile.logicalCapabilitySpec;
    return spec?.capability === "audio" && spec.options?.audioVoice?.values?.includes(voice) === true;
}

type Playback = {
    controller: AbortController;
    scope: CapturedUserScope;
    audio?: HTMLAudioElement;
    url?: string;
};

type PreviewSession = {
    start: (config: AiConfig) => Promise<void>;
    stop: () => void;
    dispose: () => void;
};

let activeSession: PreviewSession | undefined;

/** One active preview across node panels; stopping only ends observation and playback. */
export function createVoicePreviewSession(onChange: (state: VoicePreviewState) => void): PreviewSession {
    let disposed = false;
    let playback: Playback | undefined;
    let sample: { key: string; storageKey: string } | undefined;
    const notify = (state: VoicePreviewState) => { if (!disposed) onChange(state); };
    const current = (value: Playback) => playback === value && !value.controller.signal.aborted && userScopeMatches(value.scope);
    const stop = () => {
        const previous = playback;
        playback = undefined;
        previous?.controller.abort();
        if (previous?.audio) {
            previous.audio.onended = null;
            previous.audio.onerror = null;
            previous.audio.pause();
        }
        if (previous?.url) URL.revokeObjectURL(previous.url);
        if (activeSession === session) activeSession = undefined;
        notify({ status: "idle" });
    };
    const unsubscribe = subscribeUserScope(() => { sample = undefined; stop(); });
    const session: PreviewSession = {
        stop,
        dispose: () => { disposed = true; unsubscribe(); stop(); sample = undefined; },
        start: async (config) => {
            if (!voicePreviewAvailable(config)) {
                notify({ status: "error", error: "当前模型或音色暂无试听" });
                return;
            }
            if (activeSession && activeSession !== session) activeSession.stop();
            stop();
            const scope = captureUserScope();
            const operation: Playback = { controller: new AbortController(), scope };
            playback = operation;
            activeSession = session;
            notify({ status: "loading" });
            const voice = normalizeAudioVoiceValue(config.audioVoice, config.model);
            const speed = normalizeAudioSpeedValue(config.audioSpeed, config.model);
            const model = audioModelId(config.model);
            const instructions = model === "tts-1" || model === "tts-1-hd" ? "" : config.audioInstructions;
            const channel = resolveModelChannel(config, config.model);
            const key = JSON.stringify([scope.userScope, scope.epoch, channel.id, channel.baseUrl, config.model, voice, speed, instructions]);
            try {
                let storageKey = sample?.key === key ? sample.storageKey : undefined;
                if (!storageKey) {
                    const result = await runHostModelTest({
                        mode: "audio", prompt: sampleText, expectedScope: scope, signal: operation.controller.signal,
                        config: { ...config, audioVoice: voice, audioSpeed: speed, audioFormat: "mp3", audioInstructions: instructions },
                    });
                    if (!current(operation)) return;
                    storageKey = result.mode === "audio" ? result.audio?.storageKey : undefined;
                    if (!storageKey || !/^resource:[1-9]\d*$/.test(storageKey)) throw new Error("没有返回可播放的本人音频");
                    sample = { key, storageKey };
                }
                const blob = await getResourceBlob(storageKey, { expectedScope: scope, signal: operation.controller.signal });
                if (!current(operation)) return;
                if (!blob?.size) throw new Error("试听音频读取失败");
                operation.url = URL.createObjectURL(blob);
                operation.audio = new Audio(operation.url);
                operation.audio.onended = () => { if (current(operation)) stop(); };
                operation.audio.onerror = () => { if (current(operation)) fail("试听音频无法播放"); };
                await operation.audio.play();
                if (!current(operation)) {
                    operation.audio.pause();
                    return;
                }
                notify({ status: "playing" });
            } catch (error) {
                if (current(operation)) fail(error instanceof Error ? error.message : "试听失败");
            }
        },
    };

    function fail(message: string) {
        stop();
        notify({ status: "error", error: `${message}。已受理的试听任务可能仍在执行，可重试或在任务中心查看。` });
    }

    return session;
}
