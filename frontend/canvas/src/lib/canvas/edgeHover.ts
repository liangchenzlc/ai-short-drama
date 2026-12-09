// One hover owner per mounted canvas; only the old and new SVG edges are notified.
export function createEdgeHover() {
    let hoveredEdgeId: string | null = null;
    const listeners = new Map<string, () => void>();
    function set(id: string | null) {
        if (hoveredEdgeId === id) return;
        const previous = hoveredEdgeId;
        hoveredEdgeId = id;
        if (previous) listeners.get(previous)?.();
        if (id) listeners.get(id)?.();
    }
    return {
        isHovered: (id: string) => hoveredEdgeId === id,
        enter: (id: string) => set(id),
        leave: (id: string) => { if (hoveredEdgeId === id) set(null); },
        subscribe(id: string, notify: () => void) {
            listeners.set(id, notify);
            return () => {
                listeners.delete(id);
                if (hoveredEdgeId === id) set(null);
            };
        },
    };
}
