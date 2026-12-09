import { useCanvasVideoSlot } from "@/hooks/useCanvasVideoSlot";
import { Button, Drawer, Spin, Tag } from "antd";
import { useQuery } from "@tanstack/react-query";
import { Copy } from "lucide-react";
import { useSyncExternalStore } from "react";

import { AssetMediaPreview } from "@/components/asset-media-preview";
import { useCopyText } from "@/hooks/use-copy-text";
import { canvasAssetGenerationInfo, canvasAssetGenerationSource } from "@/lib/canvas/canvasAssetGeneration";
import { getActiveUserScopeEpoch, subscribeUserScope } from "@/lib/user-scope";
import { userScopeMatches, type CapturedUserScope } from "@/lib/user-scope-guard";
import { queryGenerationTask } from "@/services/api/task-center";
import type { Asset } from "@/stores/use-asset-store";

export type CanvasAssetDetailTarget = { asset: Asset; scope: CapturedUserScope };

export function CanvasAssetDetailDrawer({ target, onClose }: { target: CanvasAssetDetailTarget | null; onClose: () => void }) {
    const epoch = useSyncExternalStore(subscribeUserScope, getActiveUserScopeEpoch);
    const copyText = useCopyText();
    const current = target && userScopeMatches(target.scope) ? target : null;
    const asset = current?.asset;
    const [videoSlot] = useCanvasVideoSlot(asset?.kind === "video");
    const source = asset && canvasAssetGenerationSource(asset);
    const { data: info, isPending, isError } = useQuery({
        queryKey: ["canvas-asset-generation", epoch, source],
        enabled: Boolean(source),
        retry: false,
        queryFn: async ({ signal }) => source && canvasAssetGenerationInfo(source, await queryGenerationTask(source.taskId, { signal, expectedScope: current?.scope })),
    });

    return (
        <Drawer title={asset?.title || "素材详情"} width={448} zIndex={1200} open={Boolean(asset)} onClose={onClose} destroyOnHidden>
            {asset && (asset.kind === "image" || (asset.kind === "video" && videoSlot)) && <AssetMediaPreview asset={asset} alt={asset.title} className="mb-5 max-h-56 w-full rounded-lg object-contain" />}
            {asset && (source && isPending ? <Spin size="small" /> : info ? (
                <section aria-label="生成信息">
                    <div className="mb-3 flex flex-wrap items-center gap-2">
                        <strong className="mr-auto">生成提示词</strong>
                        {info.model && <Tag className="m-0">{info.model}</Tag>}
                        {info.ratio && <Tag className="m-0">{info.ratio}</Tag>}
                    </div>
                    {info.prompt && <>
                        <p className="mb-3 max-h-72 overflow-auto whitespace-pre-wrap break-words select-text">{info.prompt}</p>
                        <Button size="small" icon={<Copy className="size-3.5" />} onClick={() => copyText(info.prompt, "已复制生成提示词")}>复制提示词</Button>
                    </>}
                </section>
            ) : <span>{isError ? "无法读取生成信息" : "没有生成信息"}</span>)}
        </Drawer>
    );
}
