import './assetView.css';
import { assetImagesApi, projectAssetsApi } from '@host/api/creation/assets/management';
import { ApiError, errorMessage } from '@host/api/http';
import { AssetInfoPanel } from '@host/features/creation/assets/editor/assetInfoPanel';
import { ConfigSelect } from '@host/features/ai-config/selection/ModelSelect';
import { AssetPromptInput } from '@host/features/creation/assets/images/AssetPromptInput';
import { PrivateAssetReferences } from '@host/features/creation/assets/images/PrivateAssetReferences';
import {
  AssetGenerationParameters,
  emptyAssetGeneration,
  StandardAssetGeneration,
} from '@host/features/creation/assets/images/StandardAssetGeneration';
import {
  AssetEditingSession,
  assetRecoveryKey,
  assetRecoveryStorage,
} from '@host/features/creation/assets/sessions/asset-editing-session';
import { GenerationComposer } from '@host/features/creation/shared/generation/GenerationComposer';
import { releaseStandardSession, retainStandardSession } from '@host/features/creation/shared/sessions/registry';
import { useCreationDraft } from '@host/features/creation/shared/sessions/useCreationDraft';
import { useCreationControls } from '@host/features/creation/workspace/layout/CreationWorkspace';
import { ImageGroupHistory } from '@host/features/media/image-groups/ImageGroupHistory';
import { ImageGroupPreview } from '@host/features/media/image-groups/ImageGroupPreview';
import { useImageGroup } from '@host/features/media/image-groups/useImageGroup';
import { ImagePicker } from '@host/features/media/selection/ImagePicker';
import { Dialog } from '@host/shared/ui/Dialog';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AssetReferenceChange } from '@host/types/creation/assets/images/PrivateAssetReferences';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetRead, AssetScope, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { LocalAssetDraft } from '@host/types/creation/assets/sessions/local-asset-draft-model';
import type { CreationDraftValue } from '@host/types/creation/drafts/requests';
import type { MediaAsset } from '@host/types/generations/api';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, Input, Popover, Select, Skeleton, Upload } from 'antd';
import { Check, History, ImageUp, MoreHorizontal, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
const labels = { character: '角色', scene: '场景', prop: '道具' };

export function LocalAssetEditor({
  draft,
  readOnly,
  onChange,
  onRetry,
  registerBarrier,
  onUploadBusyChange,
  onReferencesChange,
}: {
  draft: LocalAssetDraft;
  readOnly: boolean;
  onChange: (value: Partial<LocalAssetDraft>) => void;
  onRetry: () => void;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  onUploadBusyChange: (busy: boolean) => void;
  onReferencesChange: (ids: string[], references: AssetReferenceChange) => void;
}) {
  const controls = useCreationControls();
  const [modelFeedback, setModelFeedback] = useState<HTMLDivElement | null>(null);
  const [referenceImages, setReferenceImages] = useState<AssetPromptReference[]>([]);
  const editor = useRef<HTMLElement>(null);
  const value = draft.generation ?? emptyAssetGeneration;
  const ignoredReferenceState = useCallback(() => {}, []);
  const uploading = useRef(false);
  const handleUploadBusy = useCallback(
    (busy: boolean) => {
      uploading.current = busy;
      onUploadBusyChange(busy);
    },
    [onUploadBusyChange],
  );
  useEffect(() => {
    registerBarrier({
      hasUnsettled: () => uploading.current,
      flush: async () => !uploading.current,
    });
    return () => registerBarrier(null);
  }, [registerBarrier]);
  useEffect(() => {
    controls.revealPanel?.();
    const frame = requestAnimationFrame(() =>
      editor.current?.querySelector<HTMLInputElement>('input[aria-label="素材名称"]')?.focus(),
    );
    return () => cancelAnimationFrame(frame);
  }, [draft.id]);
  const editPrivate = (patch: Partial<CreationDraftValue>) => onChange({ generation: { ...value, ...patch } });
  return (
    <section ref={editor} className="assetView creation-asset-detail productionAssetView" aria-label={`素材 ${draft.name || '未命名素材'}`}>
      <header className="assetViewHeader">
        <Input className="assetDraftName" aria-label="素材名称" placeholder="素材名称"
          value={draft.name} disabled={readOnly || draft.status === 'saving'}
          onChange={(event) => onChange({ name: event.target.value })} />
        <Select className="assetDraftKind" aria-label="素材类型" placeholder="选择类型"
          value={draft.kind ?? undefined} disabled={readOnly || draft.status === 'saving'}
          options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
          onChange={(kind: LocalAssetDraft['kind']) => onChange({ kind })} />
      </header>
      <div className="assetResultBody">
        <div className="assetResultMain">
          <section className="productionAssetPreview" aria-label="素材图片预览">
            <ImageGroupPreview
              presentation="asset-creation"
              group={null}
              label={draft.name || '素材'}
              disabled
              onRefresh={() => {}}
              onBeforeChange={async () => false}
              onChanged={() => {}}
            />
          </section>
          {draft.message && (
            <StudioFeedback
              type={draft.status === 'error' ? 'error' : 'warning'}
              title={`新素材 · ${draft.name || '未命名素材'}`}
              noticeKey={`asset-create:${draft.id}`}
              message={draft.message}
              actions={
                draft.status === 'unknown' || draft.status === 'error' ? (
                  <Button onClick={onRetry}>{draft.status === 'unknown' ? '核对原创建请求' : '重试创建'}</Button>
                ) : undefined
              }
            />
          )}
          <div className="standard-object-settings productionAssetSettings" aria-label="素材生成设置">
            <GenerationComposer
              header={<div className="assetGenerationHeading">
                <PrivateAssetReferences
                  presentation="composer"
                  assetId={draft.id}
                  projectId=""
                  workspaceId=""
                  privateIds={value.reference_media_ids}
                  saved={null}
                  disabled={readOnly || draft.status === 'saving'}
                  onChange={onReferencesChange}
                  onState={ignoredReferenceState}
                  onImagesChange={setReferenceImages}
                  onBusyChange={handleUploadBusy}
                />
              </div>}
              feedbackRef={setModelFeedback}
              prompt={value.input_text}
              onPrompt={(input_text) => editPrivate({ input_text })}
              promptInput={(id) => (
                <AssetPromptInput
                  id={id}
                  ariaLabel="资产图片提示词"
                  value={value.input_text}
                  onChange={(input_text) => editPrivate({ input_text })}
                  references={referenceImages}
                  disabled={readOnly}
                />
              )}
              disabled={readOnly}
              model={
                <ConfigSelect
                  presentation="standard-creation"
                  optionLayout="compact"
                  feedbackContainer={modelFeedback}
                  kind="image"
                  value={value.model_config_id ?? undefined}
                  onChange={(id) => editPrivate({ model_config_id: id ?? null })}
                  onResolvedChange={(id) => {
                    if (id && id !== value.model_config_id && !readOnly) editPrivate({ model_config_id: id });
                  }}
                  disabled={readOnly}
                  label="生图模型"
                />
              }
              parameters={
                <AssetGenerationParameters
                  countPlacement="inline"
                  value={value}
                  disabled={readOnly}
                  onChange={editPrivate}
                />
              }
              sendDisabled
              sendTitle={draft.status === 'saving' ? '正在创建素材…' : '填写素材名称和类型后即可生成'}
              sendLabel="生成"
              busy={false}
              onSend={() => {}}
            />
          </div>
        </div>
        <AssetInfoPanel />
      </div>
    </section>
  );
}

export function ProjectAssetEditor({
  asset,
  scope,
  actor,
  readOnly,
  initialGeneration,
  registerBarrier,
  onArtwork,
  onRemove,
}: {
  asset: LibraryAssetRead;
  scope: Extract<AssetScope, { kind: 'project' }>;
  actor: string;
  readOnly: boolean;
  initialGeneration?: CreationDraftValue;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  onArtwork: (asset: LibraryAssetRead) => void;
  onRemove: () => void;
}) {
  const resourceKey = `asset:${scope.projectId}:${scope.workspaceId}:${asset.id}`;
  const session = useMemo(
    () =>
      retainStandardSession(
        actor,
        resourceKey,
        () =>
          new AssetEditingSession(
            asset,
            (id, body) => projectAssetsApi.update(scope, id, body),
            assetRecoveryStorage(
              assetRecoveryKey(actor, scope.projectId, scope.workspaceId, asset.id),
            ),
            1000,
            (id) => projectAssetsApi.detail(scope, id),
          ),
        { label: `素材 · ${asset.name}`, projectId: scope.projectId, workspaceId: scope.workspaceId },
      ),
    [asset.id, actor, scope.projectId, scope.workspaceId, resourceKey],
  );
  const state = useSyncExternalStore(session.subscribe, session.getSnapshot);
  useEffect(() => () => releaseStandardSession(actor, resourceKey), [session, actor, resourceKey]);
  useEffect(() => {
    session.observe(asset);
  }, [session, asset]);
  const barriers = useRef<{ private: NavigationBarrier | null }>({
    private: null,
  });
  const registerPrivate = useCallback((barrier: NavigationBarrier | null) => {
    barriers.current.private = barrier;
  }, []);
  const draft = useCreationDraft({
    projectId: scope.projectId,
                      workspaceId: scope.workspaceId,
    objectId: asset.id,
    purpose: 'asset_image',
    sourceVersion: state.saved.row_version,
    initialValue: initialGeneration ?? emptyAssetGeneration,
    readOnly,
    registerBarrier: registerPrivate,
  });
  const initialGenerationKey = initialGeneration ? JSON.stringify(initialGeneration) : '';
  const currentGenerationKey = JSON.stringify(draft.value);
  useEffect(() => {
    if (!initialGeneration || !draft.loaded || readOnly || draft.saved) return;
    if (draft.status === 'saved' && currentGenerationKey !== initialGenerationKey) draft.edit(initialGeneration);
    if (draft.status === 'idle' || draft.status === 'local' || draft.status === 'unsaved') void draft.flush();
  }, [
    initialGeneration,
    initialGenerationKey,
    currentGenerationKey,
    draft.loaded,
    draft.status,
    draft.saved,
    draft.flush,
    draft.edit,
    readOnly,
  ]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toolBusy, setToolBusy] = useState(false);
  const [artworkError, setArtworkError] = useState('');
  const [generationBusy, setGenerationBusy] = useState(false);
  const [showImages, setShowImages] = useState(false);
  const [toolsOrigin, setToolsOrigin] = useState<'main' | 'history' | null>(null);
  const toolsTrigger = useRef<HTMLButtonElement | null>(null);
  const toolsMenus = useRef<Record<'main' | 'history', HTMLDivElement | null>>({
    main: null,
    history: null,
  });
  const closeHistory = () => {
    setToolsOrigin(null);
    setHistoryOpen(false);
  };

  const [reviewOpen, setReviewOpen] = useState(false);
  const [latest, setLatest] = useState<AssetRead | null>(null);
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const reviewRequest = useRef<AbortController | null>(null);
  const operation = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      reviewRequest.current?.abort();
    };
  }, []);
  const busyRef = useRef(false);
  busyRef.current = busy || toolBusy || generationBusy;
  useEffect(() => {
    registerBarrier({
      hasUnsettled: () => session.hasUnsettled() || !!barriers.current.private?.hasUnsettled() || busyRef.current,
      hasMemoryOnlyChanges: () =>
        session.hasMemoryOnlyChanges() || !!barriers.current.private?.hasMemoryOnlyChanges?.(),
      flush: async () => {
        if (busyRef.current || !(await session.flush())) return false;
        if (barriers.current.private?.hasUnsettled() && !(await barriers.current.private.flush())) return false;
        return !session.hasUnsettled();
      },
    });
    return () => registerBarrier(null);
  }, [registerBarrier, session]);
  useEffect(() => {
    onArtwork(state.asset);
  }, [state.asset, onArtwork]);
  useEffect(() => {
    const key = `asset:${scope.projectId}:${scope.workspaceId}:${asset.id}`;
    window.dispatchEvent(
      new CustomEvent('creation-save-state', {
        detail: {
          key,
          status: state.status === 'dirty' ? 'unsaved' : state.status,
          message: state.message,
        },
      }),
    );
    return () => {
      window.dispatchEvent(
        new CustomEvent('creation-save-state', {
          detail: { key, status: null },
        }),
      );
    };
  }, [state.status, state.message, scope.projectId, asset.id]);
  const blocked = ['conflict', 'error'].includes(state.status);
  const artworkChanged = useCallback(() => {
    void projectAssetsApi
      .detail(scope, asset.id)
      .then((next) => {
        if (!alive.current) return;
        const current = session.getSnapshot();
        if (next.row_version === current.saved.row_version) return;
        if (session.hasUnsettled()) session.conflict('素材主图已更新，本页输入已保留，请核对最新版本。');
        else session.accept(next);
      })
      .catch((cause) => {
        if (alive.current) setArtworkError(errorMessage(cause));
      });
  }, [asset.id, scope.projectId, scope.workspaceId, session]);
  const images = useImageGroup('asset', asset.id, artworkChanged);
  useEffect(() => {
    void images.refresh();
  }, [asset, images.refresh]);
  const candidatesChanged = useCallback(() => {
    void images.refresh();
  }, [images.refresh]);
  const saveBeforeGenerate = useCallback(async () => {
    if (operation.current) return null;
    return session.flush();
  }, [session]);
  const versionConflict = useCallback(
    (cause: unknown) => {
      if (
        cause instanceof ApiError &&
        (cause.code === 'asset_version_conflict' || (cause.status === 409 && cause.code === 'HTTP_409'))
      )
        session.conflict();
    },
    [session],
  );

  function downloadDraft() {
    let content = JSON.stringify(
      {
        asset_id: asset.id,
        scope,
        row_version: state.saved.row_version,
        draft: state.asset,
      },
      null,
      2,
    );
    if (state.recoveryBlocked) {
      try {
        content =
          localStorage.getItem(assetRecoveryKey(actor, scope.projectId, scope.workspaceId, asset.id)) ??
          content;
      } catch {
        setArtworkError('浏览器无法读取原恢复记录，下载中仅包含当前可读取的素材。');
      }
    }
    const url = URL.createObjectURL(new Blob([content], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `asset-${asset.id}-draft.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  async function reviewConflict() {
    reviewRequest.current?.abort();
    const controller = new AbortController();
    reviewRequest.current = controller;
    setReviewOpen(true);
    setReviewLoading(true);
    setReviewError('');
    setLatest(null);
    try {
      const remote = await projectAssetsApi.detail(scope, asset.id, controller.signal);
      if (!controller.signal.aborted) setLatest(remote);
    } catch (cause) {
      if (!controller.signal.aborted) setReviewError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted) setReviewLoading(false);
    }
  }
  async function uploadArtwork(input: File | MediaAsset) {
    if (operation.current || readOnly || blocked || generationBusy || toolBusy) return false;
    operation.current = true;
    setBusy(true);
    setArtworkError('');
    try {
      const saved = await session.flush();
      if (!saved) return false;
      let file: File;
      if (input instanceof File) file = input;
      else {
        if (!input.url) throw new Error('图片下载地址暂不可用，请刷新资产库。');
        const response = await fetch(input.url, { credentials: 'omit' });
        if (!response.ok) throw new Error('图片下载失败，请刷新资产库后重试。');
        const blob = await response.blob();
        file = new File([blob], input.name || 'artwork', { type: blob.type });
      }
      if (file.size > 20 * 1024 * 1024) throw new Error('图片不能超过 20 MiB。');
      const group = await assetImagesApi.upload(scope, asset.id, [file]);
      const item = group.items[0];
      await assetImagesApi.select(scope, asset.id, {
        group_id: group.id, item_id: item.id,
        expected_target_version: saved.row_version,
        expected_primary_version: group.primary_version,
        expected_item_version: item.item_version,
      });
      session.accept(await projectAssetsApi.detail(scope, asset.id));
      await images.refresh();
      return true;
    } catch (cause) {
      if (alive.current) { versionConflict(cause); setArtworkError(errorMessage(cause)); }
      await images.refresh();
      return false;
    } finally {
      operation.current = false;
      if (alive.current) setBusy(false);
    }
  }
  function upload(file: File) { void uploadArtwork(file); return false; }
  async function withdrawArtwork() {
    if (operation.current || readOnly || blocked || generationBusy || toolBusy) return;
    if (!(await confirmAction('撤下当前作品图片？图片仍保留在历史中，可以重新采用。', { className: 'standard-creation-dialog' }))) return;
    operation.current = true; setBusy(true); setArtworkError('');
    try {
      const saved = await session.flush();
      if (!saved) return;
      await assetImagesApi.withdraw(scope, asset.id, saved.row_version);
      session.accept(await projectAssetsApi.detail(scope, asset.id));
      await images.refresh();
    } catch (cause) { versionConflict(cause); if (alive.current) setArtworkError(errorMessage(cause)); }
    finally { operation.current = false; if (alive.current) setBusy(false); }
  }
  async function bindSubject(subjectId: string | null) {
    if (operation.current || readOnly || blocked) return;
    operation.current = true; setBusy(true); setArtworkError('');
    try {
      const saved = await session.flush();
      if (!saved) return;
      session.reconcile(await projectAssetsApi.update(scope, asset.id, { row_version: saved.row_version, subject_id: subjectId }), false);
    } catch (cause) { versionConflict(cause); if (alive.current) setArtworkError(errorMessage(cause)); }
    finally { operation.current = false; if (alive.current) setBusy(false); }
  }
  const beforeImageChange = useCallback(async () => !!(await session.flush()), [session]);
  const addReference = useCallback(
    async (mediaId: string) => {
      if (!draft.loaded) throw new Error('个人生成设置仍在载入');
      const reference_media_ids = [...new Set([...draft.value.reference_media_ids, mediaId])];
      if (reference_media_ids.length > 16) throw new Error('私人参考图最多 16 张');
      draft.edit({ reference_media_ids });
      if (!(await draft.flush())) throw new Error('私人参考图未能保存，请核对生成设置');
    },
    [draft.loaded, draft.value.reference_media_ids, draft.edit, draft.flush],
  );
  const preview = (
    <>
      <ImageGroupPreview
        presentation="asset-creation"
        group={images.group}
        loading={images.loading}
        error={images.error}
        label={state.asset.name || '素材'}
        currentImage={state.saved.image}
        emptyCount={draft.value.image_settings?.count}
        disabled={readOnly || generationBusy || busy || blocked}
        imageModelId={draft.value.model_config_id ?? undefined}
        onRefresh={() => void images.refresh()}
        onBeforeChange={beforeImageChange}
        onChanged={artworkChanged}
        onAddReference={addReference}
        onBusyChange={setToolBusy}
        emptyAction={!readOnly && <Upload accept="image/png,image/jpeg,image/webp" showUploadList={false}
          disabled={busy || generationBusy || blocked} beforeUpload={upload}>
          <Button type="text" icon={<ImageUp size={15} />} disabled={busy || generationBusy || blocked}>上传图片</Button>
        </Upload>}
      />
      {artworkError && (
        <StudioFeedback
          type="error"
          title={`素材图片 · ${state.asset.name}`}
          noticeKey={`asset-artwork:${asset.id}`}
          message={artworkError}
          actions={
            <Button
              onClick={() => {
                artworkChanged();
                void images.refresh();
              }}
            >
              重新读取图片
            </Button>
          }
        />
      )}
    </>
  );
  const status = (
    <span className={`standard-asset-status${state.saved.media_id ? ' is-success' : ''}`}>
      {state.saved.media_id && <Check size={12} />} {state.saved.media_id ? '已生图' : '缺图'}
    </span>
  );
  const candidateHistory = (
    <ImageGroupHistory
      presentation="asset-creation"
      kind="asset"
      targetId={asset.id}
      disabled={readOnly || busy || generationBusy || blocked}
      onBeforeChange={beforeImageChange}
      onChanged={() => {
        artworkChanged();
        void images.refresh();
      }}
    />
  );
  const renderActions = (origin: 'main' | 'history') =>
    !readOnly && (
      <Popover
        trigger="click"
        placement={origin === 'history' ? 'topLeft' : 'bottomRight'}
        overlayClassName="standard-creation-popup"
        open={toolsOrigin === origin}
        onOpenChange={(open) => setToolsOrigin(open ? origin : null)}
        afterOpenChange={(open) => {
          if (open) toolsMenus.current[origin]?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus();
        }}
        content={
          <div
            ref={(element) => {
              toolsMenus.current[origin] = element;
            }}
            className="standard-asset-more-tools"
            onKeyDown={(event) => {
              if (event.key !== 'Escape') return;
              event.preventDefault();
              event.stopPropagation();
              setToolsOrigin(null);
              requestAnimationFrame(() => toolsTrigger.current?.focus());
            }}
          >
            <Upload
              accept="image/png,image/jpeg,image/webp"
              showUploadList={false}
              disabled={busy || generationBusy || blocked}
              beforeUpload={(file) => {
                closeHistory();
                return upload(file);
              }}
            >
              <Button type="text" disabled={busy || generationBusy || blocked}>
                上传作品图片
              </Button>
            </Upload>
            <Button
              type="text"
              disabled={busy || generationBusy || blocked}
              onClick={() => {
                closeHistory();
                setShowImages(true);
              }}
            >
              从资产库选择
            </Button>
            <Button type="text" disabled={busy || generationBusy || blocked || !state.saved.media_id}
              onClick={() => { closeHistory(); void withdrawArtwork(); }}>撤下当前作品图片</Button>
            <div className="standard-action-divider" role="separator" />
            <Button
              type="text"
              danger
              aria-label="删除素材"
              icon={<Trash2 size={15} />}
              disabled={busy || generationBusy || blocked}
              onClick={() => {
                closeHistory();
                onRemove();
              }}
            >
              删除素材
            </Button>
          </div>
        }
      >
        <Button
          type="text"
          aria-label="素材更多操作"
          title="更多操作"
          aria-haspopup="true"
          aria-expanded={toolsOrigin === origin}
          icon={origin === 'main' ? <MoreHorizontal size={17} /> : undefined}
          onClick={(event) => {
            if (event.currentTarget instanceof HTMLButtonElement) toolsTrigger.current = event.currentTarget;
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && toolsOrigin === origin) {
              event.preventDefault();
              event.stopPropagation();
              setToolsOrigin(null);
            }
          }}
        >
          {origin === 'history' ? '素材操作' : null}
        </Button>
      </Popover>
    );
  const historyActions = <div className="standard-asset-history-actions">{renderActions('history')}</div>;
  return (
    <>
      <section className="assetView creation-asset-detail productionAssetView" aria-label={`素材 ${state.asset.name || '未命名素材'}`}>
        <header className="assetViewHeader">
          <h2>{state.asset.name || '未命名素材'}</h2>
          <span>{labels[state.asset.kind]}</span>
          <div className="standard-asset-object-actions">
            {status}
            {readOnly && <span>只读</span>}
            <Button type="text" className="assetHistoryButton" aria-label="生成记录" icon={<History size={15} />}
              onClick={() => { setToolsOrigin(null); setHistoryOpen(true); }}>生成记录</Button>
            {renderActions('main')}
          </div>
        </header>
        <div className="assetResultBody">
          <div className="assetResultMain">
            <section className="productionAssetPreview" aria-label="素材图片预览">{preview}</section>
            {state.status === 'error' && (
              <StudioFeedback
                type="error"
                title={`素材保存 · ${state.asset.name}`}
                noticeKey={`asset-save:${asset.id}`}
                message={state.message}
                actions={
                  state.recoveryBlocked ? (
                    <>
                      <Button onClick={downloadDraft}>下载本机恢复记录</Button>
                      <Button
                        onClick={async () => {
                          if (
                            await confirmAction('明确清除本机素材恢复记录？请先下载原记录备份。服务端素材会保留。', {
                              className: 'standard-creation-dialog',
                            })
                          )
                            session.discardRecovery();
                        }}
                      >
                        清除本机恢复记录
                      </Button>
                    </>
                  ) : (
                    <Button disabled={readOnly} onClick={() => void session.retry()}>
                      重试保存
                    </Button>
                  )
                }
              />
            )}
            {state.status === 'conflict' && (
              <StudioFeedback
                type="warning"
                title={`素材保存 · ${state.asset.name}`}
                noticeKey={`asset-save:${asset.id}`}
                message={state.message}
                actions={
                  <>
                    <Button onClick={() => void reviewConflict()}>核对最新版本</Button>
                    <Button onClick={downloadDraft}>下载素材草稿</Button>
                  </>
                }
              />
            )}
            <div className="standard-object-settings productionAssetSettings" aria-label="素材生成设置">
              <StandardAssetGeneration
                asset={state.asset}
                scope={scope}
                draft={draft}
                readOnly={readOnly}
                disabled={blocked || busy || toolBusy}
                currentGroupTaskId={images.group?.task_id ?? null}
                historyOpen={historyOpen}
                onCloseHistory={closeHistory}
                onSaveBeforeGenerate={saveBeforeGenerate}
                onCandidatesChanged={candidatesChanged}
                onSubmissionBusyChange={setGenerationBusy}
                onVersionConflict={versionConflict}
                candidateHistory={candidateHistory}
                historyActions={historyActions}
              />
            </div>
          </div>
          <AssetInfoPanel asset={state.saved} scope={scope} disabled={readOnly || busy || blocked}
            onBind={(subjectId) => void bindSubject(subjectId)} />
        </div>
      </section>
      {showImages && (
        <ImagePicker
          purpose="artwork"
          presentation="standard-creation"
          busy={busy}
          projectId={scope.projectId}
          onClose={() => setShowImages(false)}
          onSelect={async (_mediaId, media) => uploadArtwork(media)}
        />
      )}
      {reviewOpen && (
        <Dialog
          title="核对素材版本"
          className="asset-import-dialog standard-creation-dialog"
          onClose={() => {
            reviewRequest.current?.abort();
            setReviewOpen(false);
          }}
        >
          <div className="asset-import-body">
            {reviewLoading ? (
              <Skeleton active paragraph={{ rows: 3 }} />
            ) : reviewError ? (
              <StudioFeedback
                type="error"
                title="核对素材版本"
                noticeKey={`asset-review:${asset.id}`}
                message={reviewError}
                actions={<Button onClick={() => void reviewConflict()}>重试读取最新版本</Button>}
              />
            ) : (
              latest && (
                <>
                  <h4>本页草稿</h4>
                  <p>
                    {state.asset.name} · {labels[state.asset.kind]}
                  </p>
                  <p>{state.asset.subject?.summary}</p>
                  <h4>服务端最新版本</h4>
                  <p>
                    {latest.name} · {labels[latest.kind]}
                  </p>
                  <p>{latest.subject?.summary}</p>
                  {latest.image?.url && (
                    <PreviewImage presentation="standard-creation" src={latest.image.url} alt="服务端当前图片" />
                  )}
                </>
              )
            )}
          </div>
          <div className="production-dialog-footer">
            <Button onClick={downloadDraft}>下载素材草稿</Button>
            <Button
              danger
              disabled={!latest || reviewLoading}
              onClick={() => {
                if (latest) {
                  session.reconcile(latest, false);
                  setReviewOpen(false);
                }
              }}
            >
              放弃草稿并载入最新版本
            </Button>
            <Button
              type="primary"
              disabled={!latest || reviewLoading}
              onClick={() => {
                if (latest) {
                  session.reconcile(latest, true);
                  setReviewOpen(false);
                }
              }}
            >
              已核对，保留草稿继续编辑
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
