import { useEffect, useState } from "react";
import { Button, Popconfirm } from "antd";

import { canvasThemes } from "@/lib/canvas-theme";
import { discardAndReloadModelConfig, flushModelConfig, getModelConfigPersistenceState, subscribeModelConfigPersistence } from "@/services/model-config-repository";
import { useActiveTheme } from "@/stores/canvas/use-canvas-theme-store";
import { useConfigStore } from "@/stores/use-config-store";

export function CanvasCreationFeedback({ readOnly = false }: { readOnly?: boolean }) {
    const theme = canvasThemes[useActiveTheme()];
    const [persistence, setPersistence] = useState(getModelConfigPersistenceState);
    useEffect(() => subscribeModelConfigPersistence(setPersistence), []);
    if (persistence.status !== "error") return null;
    const message = persistence.failure === "invalid" ? "内容无效或超过 64 KiB，请缩短或删除部分预设后重试" : persistence.error;
    return <div role="alert" className="flex flex-wrap items-center gap-1 px-2 py-1 text-xs" style={{ color: theme.accent.danger }}>
        <span>偏好未保存：{message}</span>
        {!readOnly && persistence.failure === "conflict" ? <Popconfirm title="重新读取服务端设置？" description="将丢弃尚未保存的本地更改。" okText="确认重读" cancelText="取消" onConfirm={() => discardAndReloadModelConfig().catch(() => undefined)}>
            <Button size="small" type="link">重新读取服务端设置</Button>
        </Popconfirm> : !readOnly && persistence.failure === "retryable" ? <Button size="small" type="link" onClick={() => { void flushModelConfig(); }}>重新保存</Button> : null}
    </div>;
}

export function CanvasCreationDefaultsFooter({ mode, readOnly = false }: { mode: "image" | "video"; readOnly?: boolean }) {
    const remembered = useConfigStore((state) => state.config.creation[mode]);
    const reset = () => {
        const store = useConfigStore.getState();
        const creation = { ...store.config.creation };
        delete creation[mode];
        store.updateConfig("creation", creation);
    };
    return <div className="mt-3 border-t border-current/10 pt-2">
        <Button size="small" type="text" disabled={readOnly || !remembered} title="仅重置之后新建节点的默认参数，已有节点和个人预设不变" onClick={reset}>恢复新建默认</Button>
        <CanvasCreationFeedback readOnly={readOnly} />
    </div>;
}
