import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "antd/dist/reset.css";
import "../../src/styles/globals.css";
import "../../src/styles/beeftv-local-overrides.css";
import { CanvasAudioSettingsPopover } from "../../src/components/canvas/canvas-audio-settings-popover";
import { sourceModelConfig } from "../../src/services/host-model-config";
import { setActiveUserScope } from "../../src/lib/user-scope";

setActiveUserScope("111");
const selected = "host-31::gpt-4o-mini-tts";
const initial = sourceModelConfig({
    row_version: "1", preferences: { model: selected, audioModel: selected },
    models: [{ id: "31", name: "我的音频模型", model_key: "gpt-4o-mini-tts", provider: "test", service_type: "audio",
        enabled: true, has_api_key: true, runtime_profile: { version: 1, api_format: "openai", protocol: "openai-audio" } }],
});

function Fixture() {
    const [config, setConfig] = useState(initial);
    return <main style={{ padding: 64, minHeight: "100vh", background: "#101011" }}>
        <CanvasAudioSettingsPopover config={config} placement="bottomLeft" onConfigChange={(key, value) => setConfig(current => ({ ...current, [key]: value }))} />
    </main>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><Fixture /></StrictMode>);
