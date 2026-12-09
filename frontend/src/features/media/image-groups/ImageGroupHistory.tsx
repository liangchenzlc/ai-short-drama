import { BusyButton } from '@host/shared/ui/busyButton';
import { errorMessage } from '@host/api/http';
import { serverDate } from '@host/shared/dates';
import { imageGroups } from '@host/api/media/image-groups';
import { ImageGroupPreview } from '@host/features/media/image-groups/ImageGroupPreview';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { ImageGroup, ImageTargetKind } from '@host/types/media/image-groups';
import { Button, Spin } from 'antd';
import { Images } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
export function ImageGroupHistory({
  kind,
  targetId,
  disabled,
  onBeforeChange,
  onChanged,
  presentation,
  onBusyChange,
}: {
  kind: ImageTargetKind;
  targetId: string;
  disabled: boolean;
  onBeforeChange: () => Promise<boolean>;
  onChanged: () => void | Promise<void>;
  presentation?: 'asset-creation';
  onBusyChange?: (busy: boolean) => void;
}) {
  const [groups, setGroups] = useState<ImageGroup[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const moreRequest = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    moreRequest.current?.abort();
    setLoading(true);
    setGroups([]);
    void imageGroups
      .history(kind, targetId, 0, controller.signal)
      .then((page) => {
        if (!controller.signal.aborted) {
          setGroups(page.items);
          setTotal(page.total);
          setError('');
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorMessage(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
      moreRequest.current?.abort();
    };
  }, [kind, targetId, revision]);
  async function more() {
    if (loading) return;
    const controller = new AbortController();
    moreRequest.current?.abort();
    moreRequest.current = controller;
    setLoading(true);
    try {
      const page = await imageGroups.history(kind, targetId, groups.length, controller.signal);
      if (!controller.signal.aborted) {
        setGroups((current) => [
          ...current,
          ...page.items.filter((item) => !current.some((prior) => prior.id === item.id)),
        ]);
        setTotal(page.total);
        setError('');
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  const refresh = () => setRevision((value) => value + 1);
  return (
    <section className="image-group-history">
      {!presentation && <div className="image-group-history-heading">
        <h4>图片历史</h4>
        <BusyButton size="small" loading={loading} onClick={refresh}>
          刷新图片历史
        </BusyButton>
      </div>}
      {error && <StudioFeedback type="error" title="图片历史" noticeKey={`image-history:${kind}:${targetId}`}
        message={error} actions={<Button onClick={refresh}>重新读取图片历史</Button>} />}
      {loading && !groups.length ? (
        <div className={presentation ? 'assetHistoryEmpty' : undefined} role="status">
          <Spin />
          <span>正在读取图片历史…</span>
        </div>
      ) : !groups.length && !error ? (
        presentation ? <div className="assetHistoryEmpty"><Images size={24} strokeWidth={1.5} aria-hidden="true" /><span>暂无图片记录</span></div>
          : <p className="creation-help">生成或处理过的图片组会保留在这里。</p>
      ) : (
        groups.map((group) => (
          <section className="image-history-group" key={group.id}>
            <div className="image-history-group-title">
              <time>
                {serverDate(group.created_at).toLocaleString('zh-CN')}
              </time>
              <span>
                {group.is_current
                  ? '当前图片组'
                  : group.kind === 'split'
                    ? '宫格切分'
                    : group.kind === 'edit'
                      ? '图片处理'
                      : '历史图片组'}
              </span>
            </div>
            <ImageGroupPreview
              group={group}
              label="历史图片"
              historical
              hideRefresh={!!presentation}
              disabled={disabled}
              onBeforeChange={onBeforeChange}
              onBusyChange={onBusyChange}
              onRefresh={refresh}
              onChanged={() => { onChanged(); refresh(); }}
            />
          </section>
        ))
      )}
      {groups.length < total && (
        <BusyButton loading={loading} onClick={() => void more()}>
          加载更多图片组
        </BusyButton>
      )}
    </section>
  );
}
