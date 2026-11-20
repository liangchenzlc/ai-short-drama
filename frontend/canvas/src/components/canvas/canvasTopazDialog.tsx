import { useState } from "react";
import { Button, Radio, Select } from "antd";

import { AppModal } from "@/components/ui/product/app-modal";
import { navigateToSettings } from "@/lib/settings-navigation";
import { canvasTopazOptions, type CanvasUpscaleSettings } from "@/lib/canvas/canvasTopaz";
import { useEffectiveConfig } from "@/stores/use-config-store";
import type { CanvasNodeData } from "@/types/canvas";

export function CanvasTopazDialog({ nodes, onClose, onConfirm }: {
    nodes: CanvasNodeData[];
    onClose: () => void;
    onConfirm: (settings: CanvasUpscaleSettings) => void;
}) {
    const config = useEffectiveConfig();
    const [selection, setSelection] = useState<CanvasUpscaleSettings["modelIds"]>({});
    const [scale, setScale] = useState(2);
    const [imageFormat, setImageFormat] = useState<CanvasUpscaleSettings["imageFormat"]>("png");
    const groups = (["image", "video"] as const).flatMap((kind) => {
        const count = nodes.filter((node) => node.type === kind).length;
        if (!count) return [];
        const options = canvasTopazOptions(config, kind);
        const value = options.find((option) => option.value === selection[kind])?.value ?? options[0]?.value;
        return [{ kind, count, options, value }];
    });
    const missingModel = groups.some((group) => !group.value);
    if (!groups.length) return null;
    const configure = () => {
        onClose();
        void navigateToSettings({ section: "channels", continueCreation: true });
    };

    return (
        <AppModal title={nodes.length > 1 ? `批量 AI 超分（${nodes.length}）` : "AI 超分"} open centered onCancel={onClose} footer={[
            <Button key="cancel" onClick={onClose}>取消</Button>,
            missingModel ? <Button key="config" type="primary" onClick={configure}>配置超分模型</Button> :
                <Button key="start" type="primary" onClick={() => onConfirm({ scale, imageFormat, modelIds: Object.fromEntries(groups.map(({ kind, value }) => [kind, value])) })}>开始超分</Button>,
        ]}>
            <div className="space-y-4 py-2">
                {groups.map(({ kind, count, options, value }) => {
                    const label = kind === "image" ? "图片模型" : "视频模型";
                    return <div key={kind} className="space-y-1.5">
                        <div className="font-medium">{label}{nodes.length > 1 ? `（${count}）` : ""}</div>
                        <Select aria-label={label} className="w-full" options={options} value={value} disabled={!options.length} placeholder="未配置 fal Topaz 模型" onChange={(id: string) => setSelection((current) => ({ ...current, [kind]: id }))} />
                    </div>;
                })}
                <div className="flex items-center justify-between gap-3">
                    <span className="font-medium">倍率</span>
                    <Radio.Group aria-label="倍率" value={scale} onChange={(event) => setScale(event.target.value)} options={[1, 2, 3, 4].map((value) => ({ value, label: `${value}×` }))} optionType="button" />
                </div>
                {groups.some((group) => group.kind === "image") && <div className="flex items-center justify-between gap-3">
                    <span className="font-medium">图片格式</span>
                    <Radio.Group aria-label="图片格式" value={imageFormat} onChange={(event) => setImageFormat(event.target.value)} options={[{ value: "png", label: "PNG" }, { value: "jpeg", label: "JPEG" }]} optionType="button" />
                </div>}
                {!missingModel && <p className="mb-0 text-xs text-[var(--antd-color-text-secondary)]">使用你配置的 fal 渠道，可能产生费用。保留原素材，结果输出到新节点。</p>}
            </div>
        </AppModal>
    );
}
