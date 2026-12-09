import { BusyButton } from '@host/shared/ui/busyButton';
import { creationDraftsApi } from '@host/api/creation/drafts/requests';
import { uploadTaskReference } from '@host/api/generations/references/requests';
import { errorMessage } from '@host/api/http';
import { combineAssetPromptReferences } from '@host/features/creation/assets/images/asset-prompt-references';
import { AssetReferencePicker } from '@host/features/creation/shared/references/assetReferencePicker';
import { ImagePicker } from '@host/features/media/selection/ImagePicker';
import { getAttemptAccount } from '@host/features/shared/async/request-receipt';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetReferenceChange } from '@host/types/creation/assets/images/PrivateAssetReferences';
import type { AssetRead } from '@host/types/creation/assets/management';
import type { UserCreationDraft } from '@host/types/creation/drafts/requests';
import type { ReferenceImage } from '@host/types/generations/references/requests';
import { Button, Dropdown, Skeleton } from 'antd';
import { ImagePlus, Plus, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
export function PrivateAssetReferences({
  assetId,
  assets,
  projectId,
  workspaceId,
  privateIds,
  saved,
  disabled,
  onChange,
  onState,
  onBusyChange,
  onImagesChange,
  presentation,
}: {
  assetId: string;
  assets: AssetRead[];
  projectId: string;
  workspaceId: string;
  privateIds: string[];
  saved: UserCreationDraft | null;
  disabled: boolean;
  onChange: (ids: string[], references: AssetReferenceChange) => void;
  onState: (state: { blocked: boolean; sharedIds: string[] }) => void;
  onBusyChange?: (busy: boolean) => void;
  onImagesChange?: (images: AssetPromptReference[]) => void;
  presentation?: 'composer';
}) {
  const shared = useMemo<ReferenceImage[]>(() => [], []);
  const [privateImages, setPrivateImages] = useState<Record<string, NonNullable<UserCreationDraft['reference_images']>[number]>>({});
  const loading = false;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [picker, setPicker] = useState<'asset' | 'library' | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const alive = useRef(true);
  const lock = useRef(false);
  const ids = useRef(privateIds);
  ids.current = privateIds;
  const change = useRef(onChange);
  change.current = onChange;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (saved?.reference_images)
      setPrivateImages((current) => ({
        ...current,
        ...Object.fromEntries(saved.reference_images!.map((item) => [item.media_id, item])),
      }));
  }, [saved]);
  useEffect(() => {
    onState({
      blocked: loading || busy || !!error,
      sharedIds: shared.map((item) => item.media_id),
    });
  }, [loading, busy, error, shared, onState]);

  const sharedReferences = useMemo(
    () =>
      shared.map((item) => ({
        media_id: item.media_id,
        url: item.url,
        name: item.name || '作品参考',
      })),
    [shared],
  );
  const images = useMemo(
    () =>
      combineAssetPromptReferences(
        sharedReferences,
        privateIds.map((id) => ({
          media_id: id,
          url: privateImages[id]?.url ?? null,
          name: privateImages[id]?.name ?? '个人参考',
        })),
      ),
    [sharedReferences, privateIds, privateImages],
  );
  const currentReferences = useRef({ shared: sharedReferences, images });
  currentReferences.current = { shared: sharedReferences, images };
  useEffect(() => {
    if (!loading) onImagesChange?.(images);
  }, [images, loading, onImagesChange]);
  const sharedIds = new Set(shared.map((item) => item.media_id));
  const count = images.length;
  function updateReferences(nextIds: string[], added?: AssetPromptReference) {
    const current = currentReferences.current;
    const known = new Map(current.images.map((image) => [image.media_id, image]));
    if (added) known.set(added.media_id, added);
    const after = combineAssetPromptReferences(
      current.shared,
      nextIds.map((id) => known.get(id) ?? { media_id: id, url: null, name: '个人参考' }),
    );
    change.current(nextIds, { before: current.images, after });
  }
  function addImage(image: AssetPromptReference) {
    setPrivateImages((current) => ({ ...current, [image.media_id]: image }));
    updateReferences([...new Set([...ids.current, image.media_id])], image);
  }
  async function upload(file: File) {
    if (disabled || lock.current || count >= 16) return false;
    if (file.size > 20 * 1024 * 1024) {
      setError('参考图片不能超过 20 MiB。');
      return false;
    }
    lock.current = true;
    setBusy(true);
    onBusyChange?.(true);
    setError('');
    const actor = getAttemptAccount();
    try {
      const image = await uploadTaskReference(file);
      if (actor !== getAttemptAccount()) return false;
      if (alive.current) addImage({ ...image, name: '个人参考' });
    } catch (cause) {
      if (alive.current) setError(`上传参考图失败：${errorMessage(cause)}`);
    } finally {
      lock.current = false;
      if (alive.current) setBusy(false);
      onBusyChange?.(false);
    }
    return false;
  }
  async function refreshImages() {
    setError('');
    if (!privateIds.length) return;
    try {
      const remote = await creationDraftsApi(projectId, workspaceId, assetId, 'asset_image').get();
      if (remote?.reference_images)
        setPrivateImages((current) => ({
          ...current,
          ...Object.fromEntries(remote.reference_images!.map((item) => [item.media_id, item])),
        }));
    } catch (cause) {
      setError(`刷新个人参考图失败：${errorMessage(cause)}`);
    }
  }
  const canAdd = !disabled && !busy && !loading && count < 16;
  const addReference = (
    <Dropdown
      overlayClassName="standard-creation-popup"
      trigger={['click']}
      menu={{
        items: [
          { key: 'asset', label: '从作品素材选择', onClick: () => setPicker('asset') },
          {
            key: 'upload',
            label: '上传本地参考图片',
            onClick: () => fileInput.current?.click(),
          },
          {
            key: 'library',
            label: '从资产库选择参考图片',
            onClick: () => setPicker('library'),
          },
        ],
      }}
      disabled={!canAdd}
    >
      <BusyButton
        type="text"
        className={presentation === 'composer' ? 'assetReferenceTrigger' : 'standard-reference-add-tile'}
        aria-label="添加个人参考图片"
        title="添加参考图片"
        icon={presentation === 'composer' ? <ImagePlus size={16} /> : <Plus size={16} />}
        loading={busy}
        disabled={!canAdd}
      >{presentation === 'composer' && <><span>参考图</span>{count > 0 && <small>{count}</small>}</>}</BusyButton>
    </Dropdown>
  );
  return (
    <section className={'standard-asset-references' + (presentation === 'composer' ? ' assetComposerReferences' : '')} aria-label="参考图片">
      {presentation !== 'composer' && <header>
        <span>参考图片</span>
        <small>{count} / 16</small>
      </header>}
      <input
        ref={fileInput}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        hidden
        disabled={!canAdd}
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = '';
          if (file) void upload(file);
        }}
      />
      {loading ? (
        <div className="standard-reference-loading" role="status" aria-label="正在读取参考图片">
          <Skeleton active title={false} paragraph={{ rows: 1 }} />
        </div>
      ) : (
        <div className="standard-reference-strip">
          {images.map((item, index) => (
            <figure
              key={item.media_id}
              title={`图片${index + 1} · ${item.name}`}
            >
              {item.url ? (
                <PreviewImage presentation="standard-creation" src={item.url} alt={`图片${index + 1} · ${item.name}`} />
              ) : (
                <Button size="small" title={`媒体 ${item.media_id}`} onClick={() => void refreshImages()}>
                  刷新预览
                </Button>
              )}
              <figcaption>图片{index + 1}</figcaption>
              {!sharedIds.has(item.media_id) && (
                <Button
                  className="standard-reference-remove"
                  size="small"
                  type="text"
                  aria-label={`移除个人参考图片 ${item.media_id}`}
                  disabled={disabled || busy}
                  icon={<X size={14} />}
                  onClick={() => updateReferences(ids.current.filter((value) => value !== item.media_id))}
                />
              )}
            </figure>
          ))}
          {addReference}
        </div>
      )}
      {error && (
        <StudioFeedback
          type="error"
          title="素材参考图片"
          noticeKey={`asset-references:${assetId}`}
          message={error}
          actions={
            <Button size="small" onClick={() => void refreshImages()}>
              重试
            </Button>
          }
        />
      )}
      {picker === 'asset' && <AssetReferencePicker assets={assets.filter((asset) => asset.id !== assetId)}
        attached={privateIds} onClose={() => setPicker(null)} onSelect={(image) => {
          addImage(image); setPicker(null);
        }} />}
      {picker === 'library' && (
        <ImagePicker
          purpose="reference"
          presentation="standard-creation"
          busy={busy}
          projectId={projectId || undefined}
          onClose={() => setPicker(null)}
          onSelect={async (mediaId, media) => {
            if (!canAdd || lock.current) return false;
            addImage({ media_id: mediaId, url: media.url, name: media.name || '个人参考' });
            return true;
          }}
        />
      )}
    </section>
  );
}
