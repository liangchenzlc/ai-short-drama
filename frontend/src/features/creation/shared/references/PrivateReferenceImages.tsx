import { BusyButton } from '@host/shared/ui/busyButton';
import { uploadTaskReference } from '@host/api/generations/references/requests';
import { errorMessage } from '@host/api/http';
import { remapAssetPromptReferences } from '@host/features/creation/assets/images/asset-prompt-references';
import { AssetReferencePicker } from '@host/features/creation/shared/references/assetReferencePicker';
import type { useCreationDraft } from '@host/features/creation/shared/sessions/useCreationDraft';
import { ImagePicker } from '@host/features/media/selection/ImagePicker';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { AssetPromptReference } from '@host/types/creation/assets/images/asset-prompt-references';
import type { AssetRead } from '@host/types/creation/assets/management';
import { Button, Dropdown } from 'antd';
import { Plus, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';

export function PrivateReferenceImages({ projectId, assets, draft, disabled, references, onBusy, onImagesChange }: {
  projectId: string;
  assets: AssetRead[];
  draft: ReturnType<typeof useCreationDraft>;
  disabled: boolean;
  references: AssetPromptReference[];
  onBusy: (busy: boolean) => void;
  onImagesChange: (images: AssetPromptReference[]) => void;
}) {
  const [added, setAdded] = useState<AssetPromptReference[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [picker, setPicker] = useState<'asset' | 'library' | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const lock = useRef(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const known = useMemo(() => {
    const metadata = new Map(references.map((item) => [item.media_id, item]));
    for (const item of draft.saved?.reference_images ?? []) {
      const existing = metadata.get(item.media_id);
      metadata.set(item.media_id, { ...item, url: item.url ?? existing?.url ?? null, name: item.name ?? existing?.name ?? '参考图片' });
    }
    for (const item of added) metadata.set(item.media_id, item);
    return metadata;
  }, [references, draft.saved?.reference_images, added]);
  const images = useMemo(() => draft.value.reference_media_ids.map((id) =>
    known.get(id) ?? { media_id: id, url: null, name: '参考图片' }), [draft.value.reference_media_ids, known]);
  useEffect(() => { onImagesChange(images); }, [images, onImagesChange]);
  const unavailable = disabled || busy || !draft.loaded;
  function update(nextIds: string[], incoming?: AssetPromptReference) {
    const value = draft.session.getSnapshot().value;
    const metadata = new Map(known);
    if (incoming) metadata.set(incoming.media_id, incoming);
    const resolve = (ids: string[]) => ids.map((id) => metadata.get(id) ?? { media_id: id, url: null, name: '参考图片' });
    draft.edit({ reference_media_ids: nextIds,
      input_text: remapAssetPromptReferences(value.input_text, resolve(value.reference_media_ids), resolve(nextIds)) });
  }
  function addImage(image: AssetPromptReference) {
    setAdded((items) => [...items, image]);
    update([...new Set([...draft.session.getSnapshot().value.reference_media_ids, image.media_id])], image);
  }
  async function upload(file: File) {
    if (unavailable || lock.current || images.length >= 16) return;
    if (file.size > 20 * 1024 * 1024) { setError('参考图片不能超过 20 MiB。'); return; }
    lock.current = true; setBusy(true); onBusy(true); setError('');
    try {
      const image = await uploadTaskReference(file);
      if (!alive.current) return;
      addImage(image);
    } catch (cause) { if (alive.current) setError(errorMessage(cause)); }
    finally { lock.current = false; if (alive.current) { setBusy(false); onBusy(false); } }
  }
  return <section className="standard-private-references" aria-label="参考图片">
    {error && <StudioFeedback type="error" message={error} />}
    <div className="standard-reference-strip">
      {images.map((image, index) => <figure key={image.media_id} title={image.name}>
        {image.url ? <PreviewImage presentation="standard-creation" src={image.url} alt={`图片${index + 1} · ${image.name}`} /> :
          <span className="standard-reference-unavailable">待刷新</span>}
        <figcaption>图片{index + 1}</figcaption>
        <Button type="text" size="small" className="standard-reference-remove" disabled={unavailable}
          aria-label={`移除参考图片 ${index + 1}`} icon={<X size={14} />}
          onClick={() => update(draft.session.getSnapshot().value.reference_media_ids.filter((id) => id !== image.media_id))} />
      </figure>)}
      <Dropdown trigger={['click']} overlayClassName="standard-creation-popup" menu={{ items: [
        { key: 'asset', label: '从作品素材选择', onClick: () => setPicker('asset') },
        { key: 'library', label: '从素材库选择', onClick: () => setPicker('library') },
        { key: 'upload', label: '上传本地图片', onClick: () => fileInput.current?.click() },
      ] }}><BusyButton type="text" className="standard-reference-add-tile" aria-label="添加参考图片"
        title="添加参考图片" loading={busy} disabled={unavailable || images.length >= 16} icon={<Plus size={16} />}>参考图</BusyButton></Dropdown>
      <input ref={fileInput} type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(event) => {
        const file = event.target.files?.[0]; event.target.value = ''; if (file) void upload(file);
      }} />
    </div>
    {picker === 'asset' && <AssetReferencePicker assets={assets} attached={draft.value.reference_media_ids}
      onClose={() => setPicker(null)} onSelect={(image) => { addImage(image); setPicker(null); }} />}
    {picker === 'library' && <ImagePicker purpose="reference" presentation="standard-creation" projectId={projectId} busy={busy}
      onClose={() => setPicker(null)} onSelect={async (mediaId, media) => {
        addImage({ media_id: mediaId, url: media.url, name: media.name || '参考图片' });
        setPicker(null); return true;
      }} />}
  </section>;
}
