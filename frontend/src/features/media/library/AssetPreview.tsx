import { generations } from '@host/api/generations/tasks/requests';
import { mediaInfo } from './mediaInfo';
import { mediaLibrary } from '@host/api/media/library';
import { generationError } from '@host/features/generations/presentation/presentation';
import { isServerId } from '@host/features/shared/async/request-receipt';
import type { MediaAsset } from '@host/types/generations/api';
import { Button, Image, Modal, Spin } from 'antd';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
export function AssetPreview({ id, projectId, previous, next, onClose }: { id: string; projectId?: string; previous?: () => void; next?: () => void; onClose: () => void }) {
  const [asset, setAsset] = useState<MediaAsset | null>(null);
  const [origin, setOrigin] = useState<{ project?: string | null; model?: string }>();
  const [zoomed, setZoomed] = useState(false);
  const [error, setError] = useState('');
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  const player = useRef<HTMLMediaElement | null>(null);
  const trigger = useRef(document.activeElement);
  const currentId = useRef(id);
  useEffect(() => { currentId.current = id; }, [id]);
  useEffect(() => {
    return () => {
      const target = trigger.current instanceof HTMLElement && trigger.current.isConnected && trigger.current !== document.body
        ? trigger.current : document.querySelector<HTMLElement>(`[data-asset-id="${CSS.escape(currentId.current)}"]`);
      target?.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setAsset(null); setOrigin(undefined);
    setError('');
    setFailed(false);
    if (!isServerId(id)) {
      setError('无法找到该资产，请返回资产库重新选择。');
      return;
    }
    void mediaLibrary
      .detail(id, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          if (projectId && value.project_id !== projectId) setError('文件不属于当前项目。');
          else {
            setAsset(value);
            if (value.generation_id) void generations.detail(value.generation_id, controller.signal).then(detail => {
              if (!controller.signal.aborted) setOrigin({ project: detail.display_context?.project, model: detail.config?.name || detail.config?.model_key });
            }, () => { /* Task details may be unavailable independently of the media. */ });
          }
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(generationError(cause));
      });
    return () => controller.abort();
  }, [id, projectId, revision]);
  useEffect(() => {
    const media = player.current;
    return () => {
      if (media) {
        media.pause();
        media.removeAttribute('src');
        media.load();
      }
    };
  }, [asset?.url, failed]);

  useEffect(() => {
    function move(event: KeyboardEvent) {
      if (zoomed || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !(event.target instanceof Element) ||
          event.target.closest('audio, video, input, textarea, [contenteditable=true]') ||
          (event.target.closest('[role=dialog], dialog') && !event.target.closest('.media-asset-preview'))) return;
      const step = event.key === 'ArrowLeft' ? previous : event.key === 'ArrowRight' ? next : undefined;
      if (step) { event.preventDefault(); step(); }
    }
    window.addEventListener('keydown', move);
    return () => window.removeEventListener('keydown', move);
  }, [previous, next, zoomed]);
  const unavailable =
    error || (failed ? '预览暂时无法加载，链接可能已过期。' : asset && !asset.url ? '暂时没有可用的预览链接。' : '');
  return (
    <Modal
      open
      centered
      keyboard={!zoomed}
      title={asset?.media_type === 'video' ? '视频预览' : asset?.media_type === 'audio' ? '音频预览' : asset?.media_type === 'document' ? '文档' : '资产预览'}
      rootClassName="media-asset-preview"
      width={asset?.media_type === 'video' ? 'min(1200px, calc(100vw - 64px))' : 'min(880px, calc(100vw - 64px))'}
      footer={<>
        {asset && (projectId || asset.media_type === 'document') && <Button href={mediaLibrary.originalUrl(asset.asset_id)} target="_blank" rel="noopener noreferrer">下载原件</Button>}
        <Button icon={<ChevronLeft size={16} />} disabled={!previous} onClick={previous} aria-label="上一个资产" />
        <Button icon={<ChevronRight size={16} />} disabled={!next} onClick={next} aria-label="下一个资产" />
      </>}
      onCancel={onClose}
      focusTriggerAfterClose={false}
    >
      {unavailable ? (
        <div className="media-asset-preview-state" role="alert">
          <p>{unavailable}</p>
          <Button onClick={() => setRevision((value) => value + 1)}>重新加载</Button>
        </div>
      ) : !asset ? (
        <div className="media-asset-preview-state" role="status" aria-label="正在加载资产预览">
          <Spin />
          <span>正在加载资产预览…</span>
        </div>
      ) : (
        <div className="assetPreviewMedia" key={asset.asset_id}>
          {asset.media_type === 'image' && <Image preview={{ onVisibleChange: setZoomed, minScale: .5, maxScale: 12 }} src={asset.url!} alt={asset.name} onError={() => setFailed(true)} />}
          {asset.media_type === 'video' && (
            <video
              ref={(element) => {
                player.current = element;
              }}
              src={asset.url!}
              controls
              controlsList="nodownload"
              playsInline
              preload="metadata"
              aria-label={asset.name}
              onError={() => setFailed(true)}
            />
          )}
          {asset.media_type === 'audio' && (
            <audio
              ref={(element) => {
                player.current = element;
              }}
              src={asset.url!}
              controls
              controlsList="nodownload"
              preload="metadata"
              aria-label={asset.name}
              onError={() => setFailed(true)}
            />
          )}
        </div>
      )}
      {asset && <dl className="assetPreviewFacts">
        <dt>名称</dt><dd aria-live="polite">{asset.name}</dd><dt>类型</dt><dd>{{ image: '图片', video: '视频', audio: '音频', document: '文档' }[asset.media_type]}</dd>
        {asset.media_type === 'video' && asset.width && asset.height ? <><dt>尺寸</dt><dd>{asset.width} × {asset.height}</dd></> : null}
        <dt>{asset.media_type === 'document' ? '格式' : asset.media_type === 'image' ? '尺寸' : '时长'}</dt><dd>{mediaInfo(asset)}</dd>
        <dt>文件大小</dt><dd>{asset.byte_size == null ? '—' : `${Number(asset.byte_size).toLocaleString()} B`}</dd>
        <dt>创建时间</dt><dd>{asset.created_at ? new Date(asset.created_at).toLocaleString('zh-CN') : '—'}</dd>
        <dt>来源项目</dt><dd>{origin?.project || asset.project_id || '—'}</dd><dt>生成模型</dt><dd>{origin?.model || '—'}</dd>
      </dl>}
    </Modal>
  );
}
