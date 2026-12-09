import { Tooltip } from "antd";
import { CircleAlert } from "lucide-react";

export function CanvasNotice({ text, warning = false }: { text: string; warning?: boolean }) {
    return <span className={warning ? "canvasNotice isWarning" : "canvasNotice"} role={warning ? "status" : "alert"}>
        <Tooltip title={text} trigger={["hover", "focus"]}><span tabIndex={0} data-canvas-no-drag><CircleAlert size={14} aria-hidden /><span className="sr-only">{text}</span></span></Tooltip>
    </span>;
}
