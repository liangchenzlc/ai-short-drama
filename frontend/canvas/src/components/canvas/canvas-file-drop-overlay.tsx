import { AnimatePresence, motion } from "motion/react";
import { UploadCloud } from "lucide-react";

import type { CanvasTheme } from "@/lib/canvas-theme";
import { aceternityMotion } from "@/lib/aceternity-motion";

export function CanvasFileDropOverlay({ active, theme }: { active: boolean; theme: CanvasTheme }) {
    return (
        <AnimatePresence>
            {active ? (
                <motion.div
                    data-canvas-no-zoom
                    aria-live="polite"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: aceternityMotion.duration.state }}
                    className="pointer-events-none absolute inset-3 z-[var(--z-modal-overlay)] rounded-[var(--r-5xl)] border"
                    style={{ borderColor: theme.spatial.glowStrong, color: theme.node.text }}
                >
                    <div className="absolute left-1/2 top-4 flex -translate-x-1/2 items-center gap-2 rounded-full border px-3 py-2 text-xs font-medium shadow-lg" style={{ background: theme.node.panel, borderColor: theme.toolbar.border }}>
                        <UploadCloud className="size-4" style={{ color: theme.accent.primary }} />
                        <span>释放以导入</span>
                        <span style={{ color: theme.node.muted }}>文档、图片、视频或音频</span>
                    </div>
                </motion.div>
            ) : null}
        </AnimatePresence>
    );
}
