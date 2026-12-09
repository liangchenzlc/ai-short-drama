import { useCallback, useId, useLayoutEffect, useSyncExternalStore } from "react";

let owner = "";
const subscribers = new Set<() => void>();
function claim(key: string) {
    if (key === owner) return;
    owner = key;
    subscribers.forEach(notify => notify());
}
function subscribe(notify: () => void) {
    subscribers.add(notify);
    return () => { subscribers.delete(notify); };
}

/** Editors take the decoder when opened; world nodes take it only on explicit play. */
export function useCanvasVideoSlot(open = false) {
    const prefix = useId() + "/";
    const activate = useCallback((id: string | null) => {
        if (id) claim(prefix + id);
        else if (owner.startsWith(prefix)) claim("");
    }, [prefix]);
    const active = useSyncExternalStore(subscribe, () => owner.startsWith(prefix) ? owner.slice(prefix.length) : null, () => null);
    useLayoutEffect(() => {
        if (open) activate("preview");
        return () => activate(null);
    }, [activate, open]);
    return [active, activate] as const;
}
