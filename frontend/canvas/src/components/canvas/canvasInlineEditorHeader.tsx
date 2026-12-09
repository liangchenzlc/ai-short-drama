import { X } from "lucide-react";
import type { ReactNode } from "react";

export function CanvasInlineEditorHeader({ title, close, children }: { title: string; close: () => void; children?: ReactNode }) {
    return <header className="canvasInlineEditorHeader" data-canvas-no-zoom>
        <strong>{title}</strong>{children}
        <button type="button" aria-label={`关闭${title}`} title={`关闭${title}`} onClick={close}><X size={16} strokeWidth={1.5}/></button>
    </header>;
}
