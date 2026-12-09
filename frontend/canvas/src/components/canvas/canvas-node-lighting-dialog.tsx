import { useEditorActions } from "@/hooks/useEditorActions";
import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { Slider } from "antd";

import { motion, useReducedMotion } from "motion/react";
import { RotateCcw, Send, Sun, X } from "lucide-react";

import { SpotlightSurface } from "@/components/ui/aceternity/spotlight-surface";
import { Tooltip } from "@/components/ui/base/tooltip";
import { aceternityMotion } from "@/lib/aceternity-motion";
import { canvasThemes } from "@/lib/canvas-theme";
import { useCopyText } from "@/hooks/use-copy-text";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";

import { defaultLightingOptions, LIGHT_POSITIONS, LIGHTING_PREVIEW_COLUMN_WIDTH, LIGHTING_SPHERE_SIZE, STYLE_PRESETS, DEFAULT_LIGHTING_PROMPT_TEMPLATE, LIGHTING_PROMPT_PLACEHOLDERS, buildImageLightingPrompt, type CanvasImageLightingOptions } from "@host/integrations/canvas/image-tools/lighting";
export { buildLightingLabel, type CanvasImageLightingOptions } from "@host/integrations/canvas/image-tools/lighting";

export function CanvasNodeLightingPanel({ dataUrl, onClose, onConfirm }: { dataUrl: string; onClose: () => void; onConfirm: (options: CanvasImageLightingOptions, prompt: string) => void }) {
    const theme = canvasThemes[useActiveTheme()];
    const reducedMotion = useReducedMotion();
    const copyText = useCopyText();
    const [options, setOptions] = useState(defaultLightingOptions);
    const [smartDesc, setSmartDesc] = useState("");
    const [viewMode, setViewMode] = useState<"perspective" | "front">("perspective");
    const [isTemplateDialogOpen, setIsTemplateDialogOpen] = useState(false);
    const [promptTemplate, setPromptTemplate] = useState(DEFAULT_LIGHTING_PROMPT_TEMPLATE);

    const updateOption = <Key extends keyof CanvasImageLightingOptions>(key: Key, value: CanvasImageLightingOptions[Key]) => setOptions((current) => ({ ...current, [key]: value }));

    const buildPrompt = useCallback(() => buildImageLightingPrompt(options, smartDesc, promptTemplate), [options, promptTemplate, smartDesc]);

    const handleApply = () => onConfirm(options, buildPrompt());
    const handleReset = () => {
        setOptions(defaultLightingOptions);
        setSmartDesc("");
        setViewMode("perspective");
    };
    const isPositionActive = (position: { azimuth: number; elevation: number }) => position.azimuth === options.azimuth && position.elevation === options.elevation;

    const secondaryButtonClass = "flex h-8 items-center gap-1.5 rounded-[var(--dock-item-radius)] px-3 text-[length:var(--fs-label)] font-medium studioFeedbackMotion hover:bg-black/5 dark:hover:bg-white/10";

    const requestClose = useEditorActions({ open: !isTemplateDialogOpen, scope: ".canvasLightingEditor", dirty: () => JSON.stringify(options) !== JSON.stringify(defaultLightingOptions) || !!smartDesc || promptTemplate !== DEFAULT_LIGHTING_PROMPT_TEMPLATE, confirm: () => handleApply(), close: onClose, busy: false });
    return (
        <SpotlightSurface
            data-canvas-no-zoom
            spotlightColor={theme.toolbar.itemHover}
            initial={reducedMotion ? { opacity: 0 } : { opacity: 0, y: 8, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={reducedMotion ? { duration: 0 } : aceternityMotion.spring.panel}
            className="canvasLightingEditor canvasPanelEditor w-full max-w-full overflow-hidden rounded-[var(--r-2xl)] border"
            style={{ background: theme.spatial.elevated, borderColor: theme.toolbar.border, color: theme.node.text, boxShadow: `0 28px 80px ${theme.spatial.shadow}` }}
            onMouseDown={(event) => event.stopPropagation()}
            onPointerDown={(event) => event.stopPropagation()}
        >
            <div className="flex h-14 items-center justify-between border-b px-5" style={{ borderColor: theme.toolbar.border }}>
                <h2 className="text-[length:var(--fs-title)] font-semibold leading-none">打光效果</h2>
                <button
                    type="button"
                    aria-label="关闭打光效果"
                    className="grid size-8 place-items-center rounded-[var(--r-md)] studioFeedbackMotion hover:bg-black/5 dark:hover:bg-white/10"
                    style={{ color: theme.node.muted }}
                    onClick={requestClose}
                >
                    <X className="size-4" />
                </button>
            </div>
            <div className="grid items-stretch" style={{ gridTemplateColumns: `${LIGHTING_PREVIEW_COLUMN_WIDTH}px minmax(0, 1fr)` }}>
                <div className="flex shrink-0 flex-col items-center gap-2 border-r px-3 py-3" style={{ width: LIGHTING_PREVIEW_COLUMN_WIDTH, borderColor: theme.toolbar.border }}>
                    <div className="flex w-full gap-1 rounded-[var(--r-md)] p-1" style={{ background: theme.toolbar.itemHover }}>
                        {(["perspective", "front"] as const).map((mode) => (
                            <button
                                key={mode}
                                type="button"
                                aria-pressed={viewMode === mode}
                                onClick={() => setViewMode(mode)}
                                className="flex-1 rounded-[var(--r-md)] py-1 text-[length:var(--text-small)] font-medium studioFeedbackMotion"
                                style={viewMode === mode ? { background: theme.toolbar.activeBg, color: theme.toolbar.activeText } : { color: theme.node.muted }}
                            >
                                {mode === "perspective" ? "透视" : "正面"}
                            </button>
                        ))}
                    </div>
                    <LightingSphereControl
                        azimuth={options.azimuth}
                        elevation={options.elevation}
                        onAngleChange={(azimuthValue, elevationValue) => setOptions((current) => ({ ...current, azimuth: azimuthValue, elevation: elevationValue }))}
                        previewImageUrl={dataUrl}
                        viewMode={viewMode}
                    />
                </div>

                <div className="flex min-w-0 flex-1 flex-col justify-between gap-2.5 px-4 py-3">
                    <div className="flex items-center justify-between">
                        <span className="text-[length:var(--fs-tiny)] font-medium" style={{ color: theme.node.muted }}>全局</span>
                        <PanelToggle label="智能模式" checked={options.smartMode} onChange={(checked) => updateOption("smartMode", checked)} theme={theme} />
                    </div>

                    <div className="flex items-center gap-2">
                        <span className="w-8 shrink-0 text-[length:var(--fs-tiny)]" style={{ color: theme.node.muted }}>亮度</span>
                        <div className="min-w-0 flex-1"><Slider min={0} max={100} value={options.brightness} onChange={(value) => updateOption("brightness", value)} tooltip={{ formatter: (value) => `${value}%` }} /></div>
                        <div className="flex h-6 items-center gap-1 rounded-[var(--r-md)] border px-1.5 text-[length:var(--text-small)]" style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover, color: theme.node.muted }}>
                            <Sun className="size-3.5" />
                            <span className="w-7 text-right tabular-nums">{options.brightness}%</span>
                        </div>
                    </div>

                    <div className="flex items-center justify-between gap-3">
                        <div className="flex items-center gap-2">
                            <span className="w-8 shrink-0 text-[length:var(--fs-tiny)]" style={{ color: theme.node.muted }}>颜色</span>
                            <LightColorSwatch value={options.lightColor} theme={theme} onChange={(value) => updateOption("lightColor", value)} />
                        </div>
                        <PanelToggle label="轮廓光" checked={options.rimLight} onChange={(checked) => updateOption("rimLight", checked)} theme={theme} />
                    </div>

                    <div className="space-y-1.5">
                        <span className="text-[length:var(--fs-tiny)] font-medium" style={{ color: theme.node.muted }}>主光源</span>
                        <div className="grid grid-cols-3 gap-1">
                            {LIGHT_POSITIONS.map((position) => (
                                <button
                                    key={position.label}
                                    type="button"
                                    aria-pressed={isPositionActive(position)}
                                    onClick={() => setOptions((current) => ({ ...current, azimuth: position.azimuth, elevation: position.elevation }))}
                                    className="rounded-[var(--r-md)] py-1.5 text-xs font-medium studioFeedbackMotion"
                                    style={isPositionActive(position) ? { background: theme.node.activeStroke, color: theme.node.panel } : { background: theme.toolbar.itemHover, color: theme.node.text }}
                                >
                                    {position.label}
                                </button>
                            ))}
                        </div>
                    </div>
                </div>
            </div>

            <div className="flex flex-col gap-3 border-t px-4 py-3" style={{ borderColor: theme.toolbar.border }}>
                <span className="text-[length:var(--fs-tiny)] font-medium" style={{ color: theme.node.muted }}>智能模式</span>
                <textarea
                    value={smartDesc}
                    onChange={(event) => setSmartDesc(event.target.value)}
                    placeholder="简单描述你想要实现的打光效果，或者情绪风格"
                    disabled={!options.smartMode}
                    className="h-16 w-full resize-none rounded-[var(--r-lg)] border px-3 py-2 text-xs outline-none studioFeedbackMotion"
                    style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover, color: theme.node.text, opacity: options.smartMode ? 1 : 0.55 }}
                />
                <span className="text-[length:var(--fs-tiny)] font-medium" style={{ color: theme.node.muted }}>预设</span>
                <div className="grid grid-cols-4 gap-1.5">
                    {STYLE_PRESETS.map((preset) => (
                        <button
                            key={preset.id}
                            type="button"
                            aria-pressed={options.stylePreset === preset.id}
                            onClick={() => updateOption("stylePreset", options.stylePreset === preset.id ? "" : preset.id)}
                            className={`relative h-[60px] overflow-hidden rounded-[var(--r-lg)] text-left studioFeedbackMotion ${options.stylePreset === preset.id ? "ring-2 ring-white/60 shadow-[0_0_0_1px_rgba(255,255,255,0.15)]" : "hover:ring-1 hover:ring-white/30"}`}
                            style={{
                                backgroundImage: `linear-gradient(to top, rgba(0,0,0,0.78), rgba(0,0,0,0.08)), url(${preset.image})`,
                                backgroundSize: "cover",
                                backgroundPosition: "center",
                                backgroundColor: preset.color,
                            }}
                        >
                            <div className="absolute inset-0 bg-[radial-gradient(circle_at_70%_30%,rgba(255,255,255,0.22),transparent_36%)]" />
                            <span className="absolute bottom-1.5 left-2 right-2 text-[length:var(--text-small)] font-medium leading-tight text-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.55)]">{preset.name}</span>
                        </button>
                    ))}
                </div>
            </div>

            <div className="flex h-12 items-center gap-2 border-t px-3" style={{ borderColor: theme.toolbar.border }}>
                <button type="button" className={secondaryButtonClass} style={{ color: theme.node.muted }} onClick={handleReset}><RotateCcw className="size-3.5" />重置参数</button>
                <span className="flex-1" />
                <Tooltip title="复制当前生成的打光提示词">
                    <button type="button" className={secondaryButtonClass} onClick={() => copyText(buildPrompt(), "打光提示词已复制")}>复制提示词</button>
                </Tooltip>
                <button type="button" className={secondaryButtonClass} onClick={() => setIsTemplateDialogOpen(true)}>设置提示词</button>
                <button type="button" className="canvasEditorCancel" onClick={requestClose}>取消</button>
                <motion.button
                    type="button"
                    whileHover={reducedMotion ? undefined : { y: -1 }}
                    whileTap={reducedMotion ? undefined : { scale: 0.97 }}
                    className="flex h-8 items-center gap-1.5 rounded-[var(--dock-item-radius)] border px-3 text-[length:var(--fs-label)] font-semibold studioFeedbackMotion"
                    style={{ borderColor: theme.node.activeStroke, color: theme.node.activeStroke, background: "transparent" }}
                    onClick={handleApply}
                >
                    <Send className="size-3.5" />生成打光效果
                </motion.button>
            </div>

            <PromptTemplateDialog
                isOpen={isTemplateDialogOpen}
                title="设置打光默认提示词"
                description="这里修改的是系统自动附加的默认打光描述骨架，不包含你当前选择的亮度、方向、颜色等参数值。面板参数会自动替换进去；智能模式里输入的文字会单独叠加。"
                value={promptTemplate}
                defaultValue={DEFAULT_LIGHTING_PROMPT_TEMPLATE}
                placeholders={LIGHTING_PROMPT_PLACEHOLDERS}
                theme={theme}
                onClose={() => setIsTemplateDialogOpen(false)}
                onChange={setPromptTemplate}
            />
        </SpotlightSurface>
    );
}

function LightColorSwatch({ value, theme, onChange }: { value: string; theme: (typeof canvasThemes)[keyof typeof canvasThemes]; onChange: (value: string) => void }) {
    const isWhite = value.toLowerCase() === "#ffffff";
    return (
        <label
            className="relative h-6 w-10 shrink-0 cursor-pointer overflow-hidden rounded border"
            style={{
                borderColor: theme.toolbar.border,
                background: isWhite
                    ? "linear-gradient(45deg, #cfcfcf 25%, transparent 25%, transparent 75%, #cfcfcf 75%), linear-gradient(45deg, #cfcfcf 25%, #ffffff 25%, #ffffff 75%, #cfcfcf 75%)"
                    : value,
                backgroundSize: isWhite ? "8px 8px, 8px 8px" : undefined,
                backgroundPosition: isWhite ? "0 0, 4px 4px" : undefined,
            }}
        >
            <input
                type="color"
                aria-label="光线颜色"
                value={value}
                onChange={(event) => onChange(event.target.value)}
                className="absolute inset-0 cursor-pointer opacity-0"
            />
            {isWhite ? <span className="pointer-events-none absolute inset-[-20%] m-auto h-px w-[140%] rotate-45 bg-red-500" /> : null}
        </label>
    );
}

function PanelToggle({ label, checked, onChange, theme }: { label: string; checked: boolean; onChange: (checked: boolean) => void; theme: (typeof canvasThemes)[keyof typeof canvasThemes] }) {
    return (
        <div className="flex items-center gap-2">
            <span className="text-[length:var(--fs-tiny)]" style={{ color: theme.node.muted }}>{label}</span>
            <button
                type="button"
                role="switch"
                aria-checked={checked}
                aria-label={label}
                onClick={() => onChange(!checked)}
                className="relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full studioFeedbackMotion"
                style={{ background: checked ? theme.node.activeStroke : theme.toolbar.itemHover }}
            >
                <span className={`inline-block size-3.5 transform rounded-full shadow studioFeedbackMotion ${checked ? "translate-x-4" : "translate-x-0.5"}`} style={{ background: checked ? theme.node.panel : theme.node.muted }} />
            </button>
        </div>
    );
}

function PromptTemplateDialog({ isOpen, title, description, value, defaultValue, placeholders, theme, onClose, onChange }: { isOpen: boolean; title: string; description?: string; value: string; defaultValue: string; placeholders: string[]; theme: (typeof canvasThemes)[keyof typeof canvasThemes]; onClose: () => void; onChange: (value: string) => void }) {
    const [draft, setDraft] = useState(value);

    useEffect(() => {
        if (isOpen) setDraft(value);
    }, [isOpen, value]);

    if (!isOpen) return null;

    return (
        <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/55" data-canvas-no-zoom onClick={onClose}>
            <div
                className="w-[560px] max-w-[calc(100vw-32px)] rounded-[var(--r-xl)] border shadow-2xl"
                style={{ background: theme.spatial.elevated, borderColor: theme.toolbar.border, color: theme.node.text }}
                onClick={(event) => event.stopPropagation()}
                onMouseDown={(event) => event.stopPropagation()}
                onPointerDown={(event) => event.stopPropagation()}
            >
                <div className="flex items-center justify-between border-b px-5 py-3.5" style={{ borderColor: theme.toolbar.border }}>
                    <span className="text-sm font-semibold">{title}</span>
                    <button type="button" aria-label="关闭提示词设置" className="grid size-6 place-items-center rounded-[var(--r-md)] studioFeedbackMotion hover:bg-black/5 dark:hover:bg-white/10" onClick={onClose}><X className="size-4" /></button>
                </div>
                <div className="space-y-3 px-5 py-4">
                    {description ? (
                        <div className="rounded-[var(--r-lg)] border px-3 py-2 text-xs leading-5" style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover, color: theme.node.muted }}>{description}</div>
                    ) : null}
                    <div className="rounded-[var(--r-lg)] border px-3 py-2" style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover }}>
                        <div className="text-[length:var(--text-small)] font-medium" style={{ color: theme.node.muted }}>可用占位符</div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                            {placeholders.map((placeholder) => (
                                <span key={placeholder} className="rounded-[var(--r-md)] px-2 py-1 text-[length:var(--text-small)]" style={{ background: theme.toolbar.activeBg, color: theme.node.text }}>{placeholder}</span>
                            ))}
                        </div>
                    </div>
                    <textarea
                        value={draft}
                        onChange={(event) => {
                            const nextValue = event.target.value;
                            setDraft(nextValue);
                            onChange(nextValue);
                        }}
                        className="h-48 w-full resize-none rounded-[var(--r-lg)] border px-3 py-2 text-sm leading-6 outline-none studioFeedbackMotion"
                        style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover, color: theme.node.text }}
                    />
                    <div className="rounded-[var(--r-lg)] border px-3 py-2 text-[length:var(--text-small)] leading-5" style={{ borderColor: theme.toolbar.border, background: theme.toolbar.itemHover, color: theme.node.muted }}>
                        默认模板：<span style={{ color: theme.node.text }}>{defaultValue}</span>
                    </div>
                </div>
                <div className="flex items-center justify-between border-t px-5 py-3" style={{ borderColor: theme.toolbar.border }}>
                    <button
                        type="button"
                        className="flex items-center gap-1.5 text-xs studioFeedbackMotion hover:opacity-80"
                        style={{ color: theme.node.muted }}
                        onClick={() => {
                            setDraft(defaultValue);
                            onChange(defaultValue);
                        }}
                    >
                        <RotateCcw className="size-3.5" />
                        恢复默认
                    </button>
                    <div className="flex items-center gap-2">
                        <button type="button" className="rounded-[var(--r-md)] px-3 py-1.5 text-xs studioFeedbackMotion hover:opacity-80" style={{ background: theme.toolbar.itemHover }} onClick={onClose}>关闭</button>
                        <button type="button" className="rounded-[var(--r-md)] px-3 py-1.5 text-xs font-medium studioFeedbackMotion hover:opacity-90" style={{ background: theme.node.activeStroke, color: theme.node.panel }} onClick={() => { onChange(draft); onClose(); }}>保存</button>
                    </div>
                </div>
            </div>
        </div>
    );
}

function drawLightSphere(ctx: CanvasRenderingContext2D, width: number, height: number, azimuth: number, elevation: number, previewImageUrl: string | null | undefined, viewMode: "perspective" | "front") {
    ctx.clearRect(0, 0, width, height);

    const centerX = width / 2;
    const centerY = height / 2;
    const radius = Math.min(width, height) / 2 - 4;

    // Dark sphere background
    ctx.beginPath();
    ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
    ctx.fillStyle = "#111";
    ctx.fill();

    ctx.beginPath();
    ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(255,255,255,0.2)";
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.save();
    ctx.beginPath();
    ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
    ctx.clip();

    const azimuthRadians = (azimuth * Math.PI) / 180;
    const elevationRadians = (elevation * Math.PI) / 180;
    const lightX = viewMode === "front" ? centerX + radius * Math.sin(azimuthRadians) * 0.85 : centerX + radius * Math.sin(azimuthRadians) * Math.cos(elevationRadians);
    const lightY = viewMode === "front" ? centerY - radius * Math.sin(elevationRadians) * 0.85 : centerY - radius * Math.sin(elevationRadians);

    // Light glow around the light source
    const gradientRadius = radius * 1.4;
    const gradient = ctx.createRadialGradient(lightX, lightY, 0, lightX, lightY, gradientRadius);
    gradient.addColorStop(0, "rgba(255,255,240,0.55)");
    gradient.addColorStop(0.35, "rgba(255,230,180,0.18)");
    gradient.addColorStop(0.7, "rgba(255,200,100,0.05)");
    gradient.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, width, height);

    // Grid lines on sphere
    if (viewMode === "front") {
        for (let index = -2; index <= 2; index++) {
            const x = centerX + index * (radius / 3);
            ctx.beginPath();
            ctx.moveTo(x, centerY - radius);
            ctx.lineTo(x, centerY + radius);
            ctx.strokeStyle = "rgba(255,255,255,0.07)";
            ctx.lineWidth = 0.7;
            ctx.stroke();
        }
        for (let index = -2; index <= 2; index++) {
            const y = centerY + index * (radius / 3);
            ctx.beginPath();
            ctx.moveTo(centerX - radius, y);
            ctx.lineTo(centerX + radius, y);
            ctx.strokeStyle = "rgba(255,255,255,0.07)";
            ctx.lineWidth = 0.7;
            ctx.stroke();
        }
    } else {
        for (let latitude = -75; latitude <= 75; latitude += 15) {
            const latitudeRadians = (latitude * Math.PI) / 180;
            const ellipseRadius = radius * Math.cos(latitudeRadians);
            const baseY = centerY - radius * Math.sin(latitudeRadians);
            ctx.beginPath();
            ctx.ellipse(centerX, baseY, ellipseRadius, ellipseRadius * 0.22, 0, 0, Math.PI * 2);
            ctx.strokeStyle = "rgba(255,255,255,0.07)";
            ctx.lineWidth = 0.7;
            ctx.stroke();
        }
        for (let index = 0; index < 8; index++) {
            const angle = (index * Math.PI) / 4;
            ctx.beginPath();
            ctx.ellipse(centerX, centerY, radius * Math.abs(Math.cos(angle)), radius, 0, 0, Math.PI * 2);
            ctx.strokeStyle = "rgba(255,255,255,0.07)";
            ctx.lineWidth = 0.7;
            ctx.stroke();
        }
    }

    // Draw preview image as a rectangular subject in center
    if (previewImageUrl) {
        const image = new Image();
        image.onload = () => {
            const sourceWidth = image.naturalWidth || image.width;
            const sourceHeight = image.naturalHeight || image.height;
            const aspectRatio = sourceWidth > 0 && sourceHeight > 0 ? sourceWidth / sourceHeight : 2 / 3;
            const maxImageWidth = radius * 0.92;
            const maxImageHeight = radius * 0.96;
            const imageWidth = Math.min(maxImageWidth, maxImageHeight * aspectRatio);
            const imageHeight = Math.min(maxImageHeight, maxImageWidth / aspectRatio);
            ctx.save();
            ctx.shadowColor = "rgba(0,0,0,0.8)";
            ctx.shadowBlur = 12;
            ctx.drawImage(image, centerX - imageWidth / 2, centerY - imageHeight / 2, imageWidth, imageHeight);
            ctx.shadowBlur = 0;
            ctx.strokeStyle = "rgba(255,255,255,0.2)";
            ctx.lineWidth = 1;
            ctx.strokeRect(centerX - imageWidth / 2, centerY - imageHeight / 2, imageWidth, imageHeight);
            ctx.restore();
        };
        image.src = previewImageUrl;
    } else {
        const placeholderWidth = radius * 0.42;
        const placeholderHeight = radius * 0.65;
        ctx.fillStyle = "rgba(255,255,255,0.04)";
        ctx.strokeStyle = "rgba(255,255,255,0.15)";
        ctx.lineWidth = 1;
        ctx.fillRect(centerX - placeholderWidth / 2, centerY - placeholderHeight / 2, placeholderWidth, placeholderHeight);
        ctx.strokeRect(centerX - placeholderWidth / 2, centerY - placeholderHeight / 2, placeholderWidth, placeholderHeight);

        ctx.fillStyle = "rgba(255,255,255,0.2)";
        const headRadius = placeholderWidth * 0.18;
        ctx.beginPath();
        ctx.arc(centerX, centerY - placeholderHeight / 2 + headRadius + 4, headRadius, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillRect(centerX - placeholderWidth * 0.15, centerY - placeholderHeight / 2 + headRadius * 2 + 6, placeholderWidth * 0.3, placeholderHeight * 0.35);
    }

    ctx.restore();

    // Light source dot + glow
    const glowGradient = ctx.createRadialGradient(lightX, lightY, 0, lightX, lightY, 14);
    glowGradient.addColorStop(0, "rgba(255,245,200,0.95)");
    glowGradient.addColorStop(0.4, "rgba(255,220,120,0.5)");
    glowGradient.addColorStop(1, "rgba(255,200,50,0)");
    ctx.beginPath();
    ctx.fillStyle = glowGradient;
    ctx.arc(lightX, lightY, 14, 0, Math.PI * 2);
    ctx.fill();

    ctx.beginPath();
    ctx.arc(lightX, lightY, 5, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(255,255,255,0.95)";
    ctx.fill();
}

function LightingSphereControl({ azimuth, elevation, onAngleChange, previewImageUrl, viewMode = "perspective" }: { azimuth: number; elevation: number; onAngleChange: (azimuth: number, elevation: number) => void; previewImageUrl?: string | null; viewMode?: "perspective" | "front" }) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const isDraggingRef = useRef(false);
    const dragStartRef = useRef<{ x: number; y: number; azimuth: number; elevation: number } | null>(null);
    const size = LIGHTING_SPHERE_SIZE;

    const redraw = useCallback(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        drawLightSphere(ctx, size, size, azimuth, elevation, previewImageUrl, viewMode);
    }, [azimuth, elevation, previewImageUrl, viewMode]);

    useEffect(() => {
        redraw();
    }, [redraw]);

    const handlePointerDown = useCallback((event: ReactPointerEvent<HTMLCanvasElement>) => {
        event.preventDefault();
        event.stopPropagation();
        isDraggingRef.current = true;
        dragStartRef.current = { x: event.clientX, y: event.clientY, azimuth, elevation };
        event.currentTarget.setPointerCapture(event.pointerId);
    }, [azimuth, elevation]);

    const handlePointerMove = useCallback((event: ReactPointerEvent<HTMLCanvasElement>) => {
        if (!isDraggingRef.current || !dragStartRef.current) return;
        const deltaX = event.clientX - dragStartRef.current.x;
        const deltaY = event.clientY - dragStartRef.current.y;
        let nextAzimuth = (dragStartRef.current.azimuth + deltaX * 1.5) % 360;
        if (nextAzimuth < 0) nextAzimuth += 360;
        const nextElevation = Math.max(-90, Math.min(90, dragStartRef.current.elevation - deltaY));
        onAngleChange(Math.round(nextAzimuth), Math.round(nextElevation));
    }, [onAngleChange]);

    const handlePointerUp = useCallback((event: ReactPointerEvent<HTMLCanvasElement>) => {
        isDraggingRef.current = false;
        dragStartRef.current = null;
        event.currentTarget.releasePointerCapture(event.pointerId);
    }, []);

    return (
        <canvas
            ref={canvasRef}
            width={size}
            height={size}
            aria-label="拖动调整主光源方向"
            className="cursor-grab touch-none rounded-[var(--r-lg)] active:cursor-grabbing"
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
        />
    );
}
