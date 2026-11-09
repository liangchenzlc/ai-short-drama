import { useMemo, useState } from "react";
import { Input, Popconfirm } from "antd";
import { nanoid } from "nanoid";
import { AppPopover as Popover } from "@/components/ui/product/app-popover";
import { LayoutTemplate, Plus, Search, Trash2, WandSparkles } from "lucide-react";

import { canvasThemes } from "@/lib/canvas-theme";
import { CANVAS_BUILTIN_PRESETS, type CanvasPromptPreset } from "@/lib/prompts";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";
import { useConfigStore } from "@/stores/use-config-store";
import { CanvasCreationFeedback } from "./canvasCreationFeedback";
import type { CanvasGenerationMode } from "@/types/canvas";
import type { CanvasResourceReference } from "@/lib/canvas/canvas-resource-references";

export type { CanvasPromptPreset };

export function CanvasPresetPicker({
    mode,
    skillReferences = [],
    open,
    onOpenChange,
    onSelect,
    currentPrompt = "",
    compact = false,
    dense = false,
    appearance = "default",
}: {
    mode: CanvasGenerationMode;
    skillReferences?: CanvasResourceReference[];
    open?: boolean;
    onOpenChange?: (open: boolean) => void;
    onSelect: (preset: CanvasPromptPreset) => void;
    currentPrompt?: string;
    compact?: boolean;
    dense?: boolean;
    appearance?: "default" | "quiet";
}) {
    const theme = canvasThemes[useActiveTheme()];
    const creation = useConfigStore((state) => state.config.creation);
    const [internalOpen, setInternalOpen] = useState(false);
    const [query, setQuery] = useState("");
    const actualOpen = open ?? internalOpen;
    const setOpen = (next: boolean) => {
        if (!next) setQuery("");
        setInternalOpen(next);
        onOpenChange?.(next);
    };
    const presets = useMemo(() => {
        const skills = skillReferences.flatMap((reference): CanvasPromptPreset[] => {
            if (!reference.skill) return [];
            return [
                {
                    id: `skill:${reference.skill.skillId}`,
                    name: reference.skill.skillName,
                    description: reference.skill.description || reference.skill.instruction || "已加入技能",
                    prompt: `@${reference.skill.skillName} `,
                    modes: ["text", "image", "video", "audio"],
                    source: "skill",
                },
            ];
        });
        const normalized = query.trim().toLowerCase();
        const personal: CanvasPromptPreset[] = (creation.customPresets || []).filter((preset) => preset.modes.includes(mode)).map((preset) => ({ ...preset, description: preset.prompt, source: "personal" }));
        return [...personal, ...CANVAS_BUILTIN_PRESETS.filter((preset) => preset.modes.includes(mode)), ...skills].filter((preset) => !normalized || `${preset.name} ${preset.description} ${preset.prompt}`.toLowerCase().includes(normalized));
    }, [creation.customPresets, mode, query, skillReferences]);

    const saveCurrent = () => {
        const prompt = currentPrompt.replace(/(^|\s)\/[\p{L}\p{N}_-]*$/u, "$1").trim();
        if (!prompt) return;
        const store = useConfigStore.getState();
        const previous = store.config.creation;
        const preset = { id: nanoid(), name: query.trim() || prompt.slice(0, 24), prompt, modes: [mode] };
        store.updateConfig("creation", { ...previous, customPresets: [preset, ...(previous.customPresets || [])] });
        setQuery("");
    };

    const removePreset = (id: string) => {
        const store = useConfigStore.getState();
        const previous = store.config.creation;
        store.updateConfig("creation", { ...previous, customPresets: (previous.customPresets || []).filter((item) => item.id !== id) });
    };

    const content = (
        <div data-canvas-no-zoom className="canvas-preset-picker-menu w-[var(--panel-width-compact)] max-w-[calc(100vw-24px)]" onMouseDown={(event) => event.stopPropagation()} onPointerDown={(event) => event.stopPropagation()}>
            <Input
                className="canvas-preset-picker-search"
                variant="borderless"
                autoFocus
                allowClear
                size="small"
                prefix={<Search className="size-3.5" />}
                placeholder="搜索预设或已加入技能"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
            />
            {currentPrompt.trim() ? (
                <button type="button" aria-label="保存当前提示词为预设" className="mt-1 flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs font-medium" style={{ background: theme.accent.primarySoft, color: theme.accent.primary }} onClick={saveCurrent}>
                    <Plus className="size-3.5 shrink-0" />保存当前提示词为预设
                </button>
            ) : null}
            <CanvasCreationFeedback />
            <div className="thin-scrollbar mt-1 max-h-72 space-y-0.5 overflow-y-auto">
                {presets.length ? (
                    presets.map((preset) => (
                        <div key={preset.id} className="flex items-center">
                        <button
                            type="button"
                            className="canvas-preset-picker-option"
                            onClick={() => {
                                onSelect(preset);
                                setOpen(false);
                            }}
                        >
                            <span className="canvas-preset-picker-option-icon" style={{ background: theme.accent.primarySoft, color: theme.accent.primary }}>
                                <WandSparkles className="size-3.5" />
                            </span>
                            <span className="min-w-0 flex-1">
                                <span className="flex items-center gap-1.5 text-xs font-semibold" style={{ color: theme.node.text }}>
                                    <span className="truncate">{preset.name}</span>
                                    <span className="shrink-0 text-[var(--fs-micro)] font-medium" style={{ color: theme.accent.primary }}>
                                        {preset.source === "skill" ? "技能" : preset.source === "personal" ? "我的预设" : "预设"}
                                    </span>
                                </span>
                                <span className="mt-0.5 block truncate text-[var(--fs-tiny)] leading-4" style={{ color: theme.node.muted }}>
                                    {preset.description}
                                </span>
                            </span>
                        </button>
                        {preset.source === "personal" ? (
                            <Popconfirm title="删除这个预设？" description="删除后无法恢复。" okText="确认删除" cancelText="取消" onConfirm={() => removePreset(preset.id)}>
                                <button type="button" aria-label={`删除预设 ${preset.name}`} title="删除预设" className="mr-1 grid size-7 shrink-0 place-items-center rounded-md opacity-70 hover:opacity-100 focus-visible:outline" style={{ color: theme.node.muted }}><Trash2 className="size-3.5" /></button>
                            </Popconfirm>
                        ) : null}
                        </div>
                    ))
                ) : (
                    <div className="py-8 text-center text-xs" style={{ color: theme.node.muted }}>
                        没有匹配的预设
                    </div>
                )}
            </div>
        </div>
    );

    return (
        <Popover
            open={actualOpen}
            onOpenChange={setOpen}
            trigger="click"
            placement="topLeft"
            arrow={false}
            content={content}
            classNames={{ root: "canvas-preset-picker-popover", container: "canvas-composer-popover-surface", content: "canvas-composer-popover-content" }}
        >
            <button
                type="button"
                className={`canvas-preset-picker-trigger ${appearance === "quiet" ? "canvas-node-composer-header-action" : ""} inline-flex shrink-0 items-center justify-center gap-1 rounded-lg transition focus-visible:outline-none ${compact ? "size-6" : dense ? "h-6 px-1.5" : "h-7 px-2"}`}
                style={appearance === "quiet" ? undefined : { background: theme.accent.primarySoft, color: theme.accent.primary }}
                title={appearance === "quiet" ? "预设" : "打开提示词预设"}
                aria-label={appearance === "quiet" ? "预设" : "打开提示词预设"}
                aria-expanded={actualOpen}
            >
                {appearance === "quiet" ? <LayoutTemplate className="size-3" /> : <WandSparkles className={dense ? "size-3" : "size-3.5"} />}
                {compact ? null : <span className="text-[var(--fs-tiny)] font-medium">预设</span>}
            </button>
        </Popover>
    );
}
