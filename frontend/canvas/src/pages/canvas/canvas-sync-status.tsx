import { BusyButton } from "@host/shared/ui/busyButton";
import { App, Button, Dropdown, Popover } from "antd";
import { CheckCircle2, CloudCheck, CloudOff, LoaderCircle, RefreshCw } from "lucide-react";
import { useEffect, useState, useSyncExternalStore } from "react";
import { exportCanvasProjects } from "@/lib/canvas/canvas-export";
import { readAllCanvasSyncDrafts, readCanvasSyncDrafts, type CanvasSyncDraft } from "@/services/canvas-sync-drafts";
import { getActiveUserScope } from "@/lib/user-scope";
import { acceptExternalCanvasRevision, pendingExternalCanvasRevision } from "@/services/local-workspace-repository";
import { canvasExternalRevisionVersion, subscribeCanvasExternalRevision, useCanvasStore } from "@/stores/canvas/use-canvas-store";
import { canvasSyncProgressKey, useSyncProgressStore } from "@/stores/use-sync-progress-store";
import { isHostedWorkspaceMode, workspaceCapabilities } from "@/services/workspace-mode";

export function CanvasSyncStatus({ projectId, onLoadLatest, onOpenVersions, personalSaveError = "", personalSavePending = false, navigationSaveError = "", navigationSavePending = false }: { projectId: string; onLoadLatest: () => Promise<void>; onOpenVersions?: () => void; personalSaveError?: string; personalSavePending?: boolean; navigationSaveError?: string; navigationSavePending?: boolean }) {
    const { message } = App.useApp();
    const progress = useSyncProgressStore((state) => state.syncingProjects[canvasSyncProgressKey(projectId)]);
    const hosted = isHostedWorkspaceMode();
    const localOnly = workspaceCapabilities().local && !hosted;
    const [busy, setBusy] = useState(false);
    const [statusOpen, setStatusOpen] = useState(false);
    const [operationError, setOperationError] = useState("");
    // 外部改动被本地编辑挡住时必须在顶栏一直看得见：它以前藏在侧边面板里，
    // 面板关着的时候用户根本不知道画布已经在别处变了。
    const externalRevision = useSyncExternalStore(subscribeCanvasExternalRevision, canvasExternalRevisionVersion);
    const externalConflict = pendingExternalCanvasRevision(projectId);
    const [adopting, setAdopting] = useState(false);
    const phase = progress?.phase ?? (hosted ? "done" : undefined);
    const conflict = phase === "conflict";
    const failed = Boolean(personalSaveError || navigationSaveError) || phase === "error" || conflict || (!phase && !personalSavePending && !navigationSavePending);
    const saving = navigationSavePending || personalSavePending || phase === "pending" || phase === "saving" || phase === "uploading";
    const statusError = (conflict ? progress?.message : "") || navigationSaveError || personalSaveError || operationError || (failed ? progress?.message : "");
    useEffect(() => { if (statusError) setStatusOpen(true); }, [statusError]);
    const label = navigationSavePending ? "正在保存" : personalSaveError ? "个人设置未保存" : personalSavePending ? "正在保存" : navigationSaveError ? conflict ? "版本冲突 · 未同步" : "离开画布未完成" : localOnly ? "已保存在本地" : conflict ? "版本冲突 · 未同步" : !phase ? "尚未同步" : failed ? "云端未保存" : saving ? "正在保存" : "已保存";
    const run = async (operation: () => Promise<unknown>) => {
        setBusy(true);
        setOperationError("");
        try {
            await operation();
        } catch (error) {
            setOperationError(error instanceof Error ? error.message : "操作失败，请重试");
        } finally {
            setBusy(false);
        }
    };

    return (
        <>
            {externalConflict ? (
                <BusyButton
                    size="small"
                    type="text"
                    data-canvas-external-revision={externalRevision}
                    className="canvas-sync-external-notice"
                    loading={adopting}
                    aria-label="画布已在别处更新，使用最新版本"
                    icon={<RefreshCw className="size-3.5" />}
                    onClick={() => {
                        setAdopting(true);
                        void acceptExternalCanvasRevision(projectId)
                            .catch(() => message.error("加载最新版本失败，请重试"))
                            .finally(() => setAdopting(false));
                    }}
                >
                    <span className="canvas-sync-status-label text-xs">画布已在别处更新 · 使用最新版本</span>
                </BusyButton>
            ) : null}
            <Popover
                trigger="click"
                placement="bottom"
                open={statusOpen}
                onOpenChange={setStatusOpen}
                content={
                    <div className="max-w-80 space-y-3" data-canvas-no-zoom>
                        <p role={statusError ? "alert" : "status"} className="text-sm">
                            {statusError || (navigationSavePending ? "正在保存画布与模型偏好，完成后离开画布" : personalSavePending ? "正在保存个人设置" : localOnly ? "画布已保存在本机。" : progress?.message || (phase === "done" ? "画布已保存到服务器" : "尚未确认服务端保存，请保留本地内容"))}
                        </p>
                        {!localOnly && conflict ? <p className="text-xs text-muted-foreground">此画布的自动提交已暂停。加载最新版前会保留本地草稿，可下载后从画布列表导入为副本。</p> : null}
                        <div className="flex flex-wrap gap-2">
                            {personalSaveError ? <Button size="small" onClick={() => window.location.reload()}>重新加载</Button> : !localOnly && !personalSavePending ? <BusyButton size="small" loading={busy} onClick={() => void run(onLoadLatest)}>加载云端最新版本</BusyButton> : null}
                            <Button
                                size="small"
                                disabled={busy}
                                onClick={() =>
                                    void run(async () => {
                                        const project = useCanvasStore.getState().openProject(projectId);
                                        if (project) {
                                            const result = await exportCanvasProjects([project], `${project.title}-本地草稿`);
                                            if (result === "cancelled") return;
                                        }
                                    })
                                }
                            >
                                下载当前内容
                            </Button>
                            {onOpenVersions ? (
                                <Button
                                    size="small"
                                    onClick={() => {
                                        setStatusOpen(false);
                                        onOpenVersions();
                                    }}
                                >
                                    版本记录{progress?.draftCount ? ` · ${progress.draftCount} 份草稿` : ""}
                                </Button>
                            ) : null}
                        </div>
                    </div>
                }
            >
                <Button
                    type="text"
                    size="small"
                    danger={!localOnly && failed}
                    aria-label={`画布保存状态：${label}`}
                    icon={localOnly || (hosted && !saving && !failed) ? <CheckCircle2 className="size-3.5 text-emerald-500" /> : saving ? <LoaderCircle className="size-3.5 animate-spin motion-reduce:animate-none" /> : failed ? <CloudOff className="size-3.5" /> : <CloudCheck className="size-3.5" />}
                >
                    <span className="canvas-sync-status-label text-xs">{label}</span>
                </Button>
            </Popover>
        </>
    );
}

export function CanvasSyncDraftMenu({ projectId }: { projectId?: string }) {
    const { message } = App.useApp();
    const [drafts, setDrafts] = useState<CanvasSyncDraft[]>([]);
    const [draftScope, setDraftScope] = useState("");
    const [loading, setLoading] = useState(false);
    const [exporting, setExporting] = useState(false);
    return (
        <Dropdown
            trigger={["click"]}
            onOpenChange={(open) => {
                if (!open) return;
                const scope = getActiveUserScope();
                setDraftScope(scope);
                setDrafts([]);
                setLoading(true);
                void (projectId ? readCanvasSyncDrafts(projectId, scope) : readAllCanvasSyncDrafts(scope))
                    .then((items) => {
                        if (getActiveUserScope() === scope) setDrafts(items.reverse());
                    })
                    .catch(() => message.error("读取本地草稿失败"))
                    .finally(() => setLoading(false));
            }}
            menu={{
                items: drafts.length
                    ? drafts.map((draft) => ({
                          key: draft.id,
                          label: `${draft.project.title} · ${new Date(draft.savedAt).toLocaleString()}`,
                          onClick: () => {
                              if (getActiveUserScope() !== draftScope) {
                                  setDrafts([]);
                                  message.error("账号已切换，请重新打开本地草稿");
                                  return;
                              }
                              setExporting(true);
                              void exportCanvasProjects([draft.project], `${draft.project.title}-本地草稿`, { includeLocalDrawings: false })
                                  .then((result) => {
                                      if (result === "saved") message.success("草稿已下载，可从画布列表导入为新画布");
                                  })
                                  .catch(() => message.error("草稿下载失败，请重试"))
                                  .finally(() => setExporting(false));
                          },
                      }))
                    : [{ key: "empty", label: loading ? "正在读取草稿…" : "暂无本地草稿", disabled: true }],
            }}
        >
            <BusyButton size={projectId ? "small" : "middle"} loading={exporting}>
                本地草稿
            </BusyButton>
        </Dropdown>
    );
}
