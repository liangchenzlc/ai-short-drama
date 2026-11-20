import type { AiConfig } from "@/stores/use-config-store";

const topazModels = {
    image: { precision: "Standard V2", generative: "Wonder 3.5" },
    video: { precision: "Proteus", generative: "Starlight Fast 2" },
} as const;

export type CanvasUpscaleKind = keyof typeof topazModels;
export type CanvasUpscaleSettings = {
    modelIds: Partial<Record<CanvasUpscaleKind, string>>;
    scale: number;
    imageFormat: "png" | "jpeg";
};

export function isCanvasTopazModel(model: string) {
    return /^topaz\/upscale\/(image|video)\/(precision|generative)$/.test(model);
}

export function canvasTopazOptions(config: AiConfig, kind: CanvasUpscaleKind) {
    return Object.entries(topazModels[kind]).flatMap(([mode, label]) => {
        const key = `topaz/upscale/${kind}/${mode}`;
        return config.channels.flatMap((channel) => {
            if (channel.enabled === false || !channel.hasApiKey) return [];
            return (channel.modelProfiles ?? []).flatMap((profile) =>
                profile.model === key && profile.logicalModelId && profile.protocol === `fal-topaz-${kind}`
                    ? [{ value: profile.logicalModelId, label: `${mode === "precision" ? "精细" : "生成式"} · ${label}（${channel.name}）` }]
                    : [],
            );
        });
    });
}
