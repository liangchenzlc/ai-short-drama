import { studioPalette } from "@host/shared/ui/studioPalette";
export type CanvasColorTheme = "light" | "dark";
export type CanvasBackgroundMode = "dots" | "lines" | "blank";

function readTheme(mode: CanvasColorTheme) {
    const c = studioPalette(mode);
    return {
        canvas: {
            background: c("canvas"),
            dot: c("grid"),
            line: c("grid"),
            selectionFill: c("line"),
        },
        node: {
            label: c("sub"),
            agentUserMessage: c("selected"),
            fill: c("surface"),
            panel: c("raised"),
            stroke: c("control"),
            edge: c("control"),
            shadow: "none",
            hoverShadow: "none",
            activeStroke: c("fill"),
            placeholder: c("placeholder"),
            text: c("ink"),
            muted: c("sub"),
            faint: c("disabled"),
        },
        frame: {
            fill: c("line"),
            stroke: c("control"),
            activeFill: c("line"),
            activeStroke: c("fill"),
            preview: c("raised"),
        },
        toolbar: {
            panel: c("raised"),
            border: c("line"),
            item: c("sub"),
            itemHover: c("hover"),
            activeBg: c("selected"),
            activeText: c("ink"),
        },
        spatial: {
            surface: c("raised"),
            elevated: c("raised"),
            dropzone: c("inset"),
            glow: c("line"),
            glowStrong: c("control"),
            shadow: c("line"),
        },
        timeline: {
            trackFill: c("inset"),
            trackBorder: c("line"),
            clipVideo: c("selected"),
            clipAudio: c("hover"),
            clipSubtitle: c("raised"),
            clipSelectedBorder: c("focus"),
            handle: c("sub"),
            rulerTick: c("hover-line"),
            rulerLabel: c("sub"),
            playhead: c("fill"),
            entryActive: c("selected"),
            entryHover: c("hover"),
        },
        accent: {
            primary: c("fill"),
            primarySoft: c("line"),
            onPrimary: c("on-fill"),
            danger: c("danger"),
        },
    };
}
export type CanvasTheme = ReturnType<typeof readTheme>;
const cache: Partial<Record<CanvasColorTheme, CanvasTheme>> = {};
export const canvasThemes = {
    get light() { return cache.light ??= readTheme("light"); },
    get dark() { return cache.dark ??= readTheme("dark"); },
};
