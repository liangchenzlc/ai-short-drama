import { flushSync } from "react-dom";
import { useEffect, useRef, useCallback } from "react";

export function useCanvasEditorKeys(open: boolean, save: () => void, close: () => void) {
    const actions = useRef({ save, close });
    actions.current = { save, close };
    useEffect(() => {
        if (!open) return;
        const keydown = (event: KeyboardEvent) => {
            const isSave = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s";
            if (!isSave && event.key !== "Escape") return;
            event.preventDefault();
            event.stopPropagation();
            if (isSave) actions.current.save();
            else actions.current.close();
        };
        window.addEventListener("keydown", keydown, true);
        return () => window.removeEventListener("keydown", keydown, true);
    }, [open]);
}

const pendingWrites = new Set<() => void>();

export function flushPendingNodeWrites() {
    if (pendingWrites.size) flushSync(() => pendingWrites.forEach(write => write()));
}

/** Capture the edit for its original node; closing or switching nodes flushes it. */
export function usePendingNodeWrite(nodeId?: string) {
    const pending = useRef<{ write: () => void; timer: number } | null>(null);
    const flush = useCallback(() => {
        const edit = pending.current;
        if (!edit) return;
        window.clearTimeout(edit.timer);
        pending.current = null;
        pendingWrites.delete(flush);
        edit.write();
    }, []);
    useEffect(() => flush, [nodeId, flush]);
    const schedule = (write: () => void) => {
        window.clearTimeout(pending.current?.timer);
        pendingWrites.add(flush);
        pending.current = { write, timer: window.setTimeout(flush, 320) };
    };
    return { schedule, flush };
}
