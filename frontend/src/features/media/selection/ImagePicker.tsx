import { BusyButton } from '@host/shared/ui/busyButton';
import { errorMessage, http } from '@host/api/http';
import { mediaLibrary } from '@host/api/media/library';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { Dialog } from '@host/shared/ui/Dialog';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { MediaAsset } from '@host/types/generations/api';
import { Alert, Button, Input, Pagination, Skeleton } from 'antd';
import { useEffect, useState } from 'react';
export function ImagePicker({
  busy,
  onClose,
  onSelect,
  projectId,
  purpose = 'candidate',
  presentation,
}: {
  busy: boolean;
  onClose: () => void;
  onSelect: (mediaId: string, asset: MediaAsset) => Promise<boolean>;
  projectId?: string;
  purpose?: 'candidate' | 'artwork' | 'reference' | 'generation-input';
  presentation?: 'standard-creation';
}) {
  const auth = useAuth();
  const [items, setItems] = useState<MediaAsset[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [choosing, setChoosing] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    void mediaLibrary
      .list(
        {
          media_type: 'image',
          resource_scope: auth.enabled && !projectId ? 'personal' : 'all',
          name: query || undefined,
          offset,
          limit: 12,
        },
        controller.signal,
      )
      .then((page) => {
        if (!controller.signal.aborted) {
          setItems(page.items);
          setTotal(page.total);
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorMessage(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [query, offset, revision, auth.enabled, projectId]);
  async function choose(item: MediaAsset) {
    if (busy || choosing) return;
    setChoosing(item.asset_id);
    setError('');
    try {
      let mediaId = item.media_id;
      if (purpose !== 'artwork' && auth.enabled && projectId && item.project_id !== projectId) {
        const payload = { source_type: 'media', source_id: item.media_id };
        const slot = `media-import:${projectId}:${item.media_id}`;
        const key = await requestAttempt(slot, payload, attemptStorage());
        const job = (
          await http.post(`/projects/${projectId}/imports`, payload, {
            headers: { 'Idempotency-Key': key },
          })
        ).data;
        let result: string | null = null;
        for (let attempt = 0; attempt < 30; attempt += 1) {
          const state = (await http.get(`/projects/${projectId}/imports/${job.id}`)).data;
          if (state.status === 'succeeded') {
            result = state.result_id;
            clearAttempt(slot, attemptStorage());
            break;
          }
          if (state.status === 'failed' || state.status === 'cancelled') {
            clearAttempt(slot, attemptStorage());
            setError('图片复制未完成，请检查项目权限与存储服务后重试。');
            return;
          }
          await new Promise((resolve) => window.setTimeout(resolve, 1000));
        }
        if (!result) {
          setError('图片仍在复制。请稍后再次选择，此操作会核对同一次复制。');
          return;
        }
        mediaId = result;
      }
      if (await onSelect(mediaId, item)) onClose();
      else setError('图片未能添加，请关闭选择器查看错误详情，或重试。');
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setChoosing(null);
    }
  }
  const purposeText = {
    candidate: '加入候选后，采用才会更新素材。',
    artwork: '选择后更新当前素材主图。',
    reference: '仅用于你的生成参考，不会更换作品主图。',
    'generation-input': '选择后填入本次生成参数。',
  }[purpose];
  return (
    <Dialog
      title="从图片资产库选择"
      className={`media-picker-dialog${presentation ? ' standard-creation-dialog' : ''}`}
      canClose={!busy && !choosing}
      onClose={onClose}
    >
      <div className="media-picker-body">
        <p>{purposeText}</p>
        {purpose !== 'artwork' && auth.enabled && projectId && <p>其他范围的图片会先复制成独立项目文件；本项目内的图片可直接引用。</p>}
        <Input.Search
          aria-label="搜索图片名称"
          placeholder="搜索图片名称"
          allowClear
          disabled={busy || !!choosing}
          onSearch={(name) => {
            setQuery(name.trim());
            setOffset(0);
          }}
        />
        {error &&
          (presentation === 'standard-creation' && items.length ? (
            <StudioFeedback
              type="error"
              title="图片资产库"
              message={error}
              actions={<Button onClick={() => setRevision((value) => value + 1)}>重试</Button>}
            />
          ) : (
            <Alert
              type="error"
              showIcon
              message={error}
              action={<Button onClick={() => setRevision((value) => value + 1)}>重试</Button>}
            />
          ))}
        {loading ? (
          <Skeleton paragraph={{ rows: 4 }} />
        ) : items.length ? (
          <div className="media-picker-grid">
            {items.map((item) => (
              <article className="media-picker-item" key={item.asset_id}>
                {item.url ? (
                  <PreviewImage src={item.url} alt={item.name} presentation={presentation} />
                ) : (
                  <span className="media-picker-unavailable">预览暂不可用</span>
                )}
                <strong>{item.name}</strong>
                <div className="media-picker-actions">
                  <BusyButton
                    block
                    disabled={busy || !!choosing || !item.url}
                    loading={choosing === item.asset_id}
                    onClick={() => void choose(item)}
                  >
                    选择此图片
                  </BusyButton>
                </div>
              </article>
            ))}
          </div>
        ) : (
          !error && (
            <div className="studio-empty">
              <h3>{query ? '没有找到图片' : '图片资产库还是空的'}</h3>
              <p>{query ? '试试其他名称，或清空搜索。' : '可以关闭此窗口，直接上传本地图片。'}</p>
            </div>
          )
        )}
        <Pagination
          current={offset / 12 + 1}
          total={total}
          pageSize={12}
          hideOnSinglePage
          showSizeChanger={false}
          disabled={busy || !!choosing || loading}
          onChange={(page) => setOffset((page - 1) * 12)}
        />
      </div>
    </Dialog>
  );
}
