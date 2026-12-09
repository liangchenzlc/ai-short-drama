import { X, ZoomIn, ZoomOut, RotateCcw, RotateCw, FlipHorizontal2, FlipVertical2 } from "lucide-react";
import { Image } from "antd";

type CanvasImagePreviewProps = {
    src: string;
    alt?: string;
    onClose: () => void;
};

export function CanvasImagePreview({ src, alt = "图片", onClose }: CanvasImagePreviewProps) {
    if (!src) return null;

    return (
        <Image
            src={src}
            alt={alt}
            style={{ display: "none" }}
            preview={{
                visible: true,
                movable: true, rootClassName: "canvasImagePreview", closeIcon: <X size={16} strokeWidth={1.5}/>,
                icons: { zoomIn: <ZoomIn/>, zoomOut: <ZoomOut/>, rotateLeft: <RotateCcw/>, rotateRight: <RotateCw/>, flipX: <FlipHorizontal2/>, flipY: <FlipVertical2/> },
                minScale: 0.5,
                maxScale: 12,
                scaleStep: 0.25,
                onVisibleChange: (open) => !open && onClose(),
            }}
        />
    );
}
