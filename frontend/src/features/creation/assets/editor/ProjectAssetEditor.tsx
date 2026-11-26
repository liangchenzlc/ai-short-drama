import { WorkbenchTitle } from '@host/features/creation/shared/resource-view/workbenchTitle';
import { assetImagesApi, projectAssetsApi } from '@host/api/creation/assets/management';
import { ApiError, errorMessage } from '@host/api/http';
import { AssetInfoPanel } from '@host/features/creation/assets/editor/assetInfoPanel';
import { assetReferenceName } from '@host/features/creation/assets/images/asset-prompt-references';
import {
  emptyAssetGeneration,
  StandardAssetGeneration,
} from '@host/features/creation/assets/images/StandardAssetGeneration';
import {
  AssetEditingSession,
  assetRecoveryKey,
  assetRecoveryStorage,
} from '@host/features/creation/assets/sessions/asset-editing-session';
import { releaseStandardSession, retainStandardSession } from '@host/features/creation/shared/sessions/registry';
import { useCreationDraft } from '@host/features/creation/shared/sessions/useCreationDraft';
import { CharacterVoicePanel, useNativeVoiceEnabled } from '@host/features/creation/sound/voices/NativeVoicePanel';
import { ImageGroupHistory } from '@host/features/media/image-groups/ImageGroupHistory';
import { ImageGroupPreview } from '@host/features/media/image-groups/ImageGroupPreview';
import { useImageGroup } from '@host/features/media/image-groups/useImageGroup';
import { ImagePicker } from '@host/features/media/selection/ImagePicker';
import { Dialog } from '@host/shared/ui/Dialog';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AssetRead, AssetScope, LibraryAssetRead } from '@host/types/creation/assets/management';
import type { MediaAsset } from '@host/types/generations/api';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import { Button, Dropdown, Popover, Skeleton, Upload, type MenuProps } from 'antd';
import { Check, ChevronDown, History, ImageUp, Layers2, Link2, Mic, MoreHorizontal, Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
const labels = { character: '角色', scene: '场景', prop: '道具' };

export function ProjectAssetEditor({
  asset,
  assets,
  scope,
  actor,
  readOnly,
  registerBarrier,
  onArtwork,
  onRemove,
  onSelectForm,
  onCreateForm,
  back,
}: {
  asset: LibraryAssetRead;
  assets: LibraryAssetRead[];
  scope: Extract<AssetScope, { kind: 'project' }>;
  actor: string;
  readOnly: boolean;
  registerBarrier: (barrier: NavigationBarrier | null) => void;
  onArtwork: (asset: LibraryAssetRead) => void;
  onRemove: () => void;
  onSelectForm: (asset: LibraryAssetRead) => void;
  onCreateForm?: (subjectId: string) => void;
  back: ReactNode;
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
  const voiceEnabled = useNativeVoiceEnabled(state.saved.kind === 'character');
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [subjectPickerOpen, setSubjectPickerOpen] = useState(false);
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
    initialValue: emptyAssetGeneration,
    readOnly,
    registerBarrier: registerPrivate,
  });
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toolBusy, setToolBusy] = useState(false);
  const [artworkError, setArtworkError] = useState('');
  const [previewFeedback, setPreviewFeedback] = useState<HTMLDivElement | null>(null);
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
    const saved = draft.saved;
    onArtwork(saved ? { ...state.asset, generation_settings: {
      prompt_summary: saved.input_text.slice(0, 240), row_version: saved.row_version, settings_version: saved.draft_version,
    } } : state.asset);
  }, [state.asset, draft.saved, onArtwork]);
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
    return projectAssetsApi
      .detail(scope, asset.id)
      .then((next) => {
        if (!alive.current) return;
        const current = session.getSnapshot();
        if (BigInt(next.row_version) <= BigInt(current.saved.row_version)) return;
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
        hideGenerationStatus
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
  const candidateHistory = (
    <ImageGroupHistory
      presentation="asset-creation"
      kind="asset"
      targetId={asset.id}
      disabled={readOnly || busy || generationBusy || blocked}
      onBeforeChange={beforeImageChange}
      onBusyChange={setToolBusy}
      onChanged={async () => {
        await artworkChanged();
        await images.refresh();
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
      <section className="productionAssetView" aria-label={`素材 ${state.asset.name || '未命名素材'}`}>
        <header className="workbenchDetailHeader">
          {back}
          <WorkbenchTitle value={state.asset.name} label="修改资产名称" fallback="未命名资产" disabled={readOnly || busy || blocked}
            onCommit={(name) => { session.edit({ name }); void session.flush(); }} />
          {state.asset.kind === 'character' ? (
            <CharacterFormMenu asset={state.saved} assets={assets} onSelect={onSelectForm} onCreate={onCreateForm}
              onBind={readOnly ? undefined : () => setSubjectPickerOpen(true)} disabled={busy || toolBusy || generationBusy || blocked} />
          ) : <span>{labels[state.asset.kind]}</span>}
          <div className="standard-asset-object-actions">
            {readOnly && <span>只读</span>}
            {voiceEnabled && (
              <Button type="text" className="assetHeaderButton" aria-label="角色声音" icon={<Mic size={15} />}
                onClick={() => setVoiceOpen(true)}>角色声音</Button>
            )}
            <Button type="text" className="assetHeaderButton" aria-label="生成记录" icon={<History size={15} />}
              onClick={() => { setToolsOrigin(null); setHistoryOpen(true); }}>生成记录</Button>
            {renderActions('main')}
          </div>
        </header>
        <div className="workbenchBody">
          <div className="workbenchCompose" aria-label="素材生成设置">
            <StandardAssetGeneration
              asset={state.asset} assets={assets} scope={scope} draft={draft} readOnly={readOnly} disabled={blocked || busy || toolBusy}
              currentGroup={images.group} historyOpen={historyOpen} onCloseHistory={closeHistory}
              onSaveBeforeGenerate={saveBeforeGenerate} onCandidatesChanged={candidatesChanged} onSubmissionBusyChange={setGenerationBusy}
              onVersionConflict={versionConflict} candidateHistory={candidateHistory} historyActions={historyActions} feedbackTarget={previewFeedback} />
          </div>
          <div className="workbenchInspector">
            <section className="workbenchPreview" aria-label="素材图片预览">{preview}<div ref={setPreviewFeedback} className="workbenchPreviewFeedback" /></section>
            <div className="workbenchInfo">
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
              <AssetInfoPanel asset={state.saved} scope={scope} disabled={readOnly || busy || blocked}
                pickerOpen={subjectPickerOpen} onPickerOpenChange={setSubjectPickerOpen}
                onBind={(subjectId) => void bindSubject(subjectId)} />
            </div>
          </div>
        </div>
      </section>
      {voiceEnabled && voiceOpen && (
        <Dialog title={`角色声音 · ${state.saved.name}`} className="standard-creation-dialog native-dialogue-dialog" onClose={() => setVoiceOpen(false)}>
          <CharacterVoicePanel projectId={scope.projectId} workspaceId={scope.workspaceId} characterId={asset.id}
            disabled={readOnly || busy || blocked} />
        </Dialog>
      )}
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

function CharacterFormMenu({ asset, assets, disabled, onSelect, onCreate, onBind }: {
  asset: LibraryAssetRead;
  assets: LibraryAssetRead[];
  disabled: boolean;
  onSelect: (asset: LibraryAssetRead) => void;
  onCreate?: (subjectId: string) => void;
  onBind?: () => void;
}) {
  const subjectId = asset.subject_id;
  const forms = subjectId ? assets.filter(item => item.id !== asset.id && item.kind === 'character' && item.subject_id === subjectId)
    .concat(asset).sort((left, right) => left.position - right.position) : [];
  const items: MenuProps['items'] = subjectId ? [
    ...forms.map(form => ({ key: form.id, label: assetReferenceName(form),
      icon: <Check size={14} visibility={form.id === asset.id ? 'visible' : 'hidden'} aria-hidden="true" />,
      onClick: () => onSelect(form) })),
    { type: 'divider' },
    { key: 'create', icon: <Plus size={14} />, label: '新建形态', disabled: !onCreate || asset.subject?.archived,
      onClick: () => onCreate?.(subjectId) },
  ] : [{ key: 'bind', icon: <Link2 size={14} />, label: '绑定角色主体', onClick: onBind }];
  return (
    <Dropdown trigger={['click']} autoFocus overlayClassName="standard-creation-popup assetFormMenu"
      disabled={disabled || (!subjectId && !onBind)} menu={{ items, selectable: !!subjectId, selectedKeys: [asset.id] }}>
      <Button className="assetFormButton" type="text" size="small" aria-label="角色形态" aria-haspopup="menu"
        disabled={disabled || (!subjectId && !onBind)} icon={<Layers2 size={14} />}>
        <span>形态</span><ChevronDown size={12} aria-hidden="true" />
      </Button>
    </Dropdown>
  );
}
