import { BusyButton } from '@host/shared/ui/busyButton';
import { storyboardResultsApi } from '@host/api/creation/storyboard/shots';
import { errorMessage } from '@host/api/http';
import { shotSizeLabels } from '@host/features/creation/storyboard/editor/ShotInformation';
import { LazyLoadMore } from '@host/shared/ui/LazyLoadMore';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { StoryboardResultPage } from '@host/types/creation/storyboard/shots';
import { Skeleton } from 'antd';
import { useEffect, useRef, useState } from 'react';
export function StoryboardResultPreview({
  projectId,
  generationId,
  busy,
  disabled = false,
  error,
  onApply,
}: {
  projectId: string;
  generationId: string;
  busy: boolean;
  disabled?: boolean;
  error?: string;
  onApply: (mode: 'append' | 'replace') => void;
}) {
  const [page, setPage] = useState<StoryboardResultPage | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState('');
  const lock = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  async function load(append = false) {
    if (lock.current) return;
    lock.current = true;
    setLoading(true);
    setFailure('');
    try {
      const next = await storyboardResultsApi(projectId).resultShots(generationId, append ? page?.items.length : 0);
      if (alive.current)
        setPage((previous) => ({
          ...next,
          items: append ? [...(previous?.items ?? []), ...next.items] : next.items,
        }));
    } catch (cause) {
      if (alive.current) setFailure(errorMessage(cause));
    } finally {
      lock.current = false;
      if (alive.current) setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  return (
    <section className="storyboard-result-preview">
      <header className="storyboard-result-heading">
        <h3>{page ? `${page.total} 个镜头` : '分镜预览'}</h3>
        {page && <span>共 {page.total_duration_ms / 1000} 秒{page.applied ? ` · 已${page.applied.mode === 'append' ? '追加' : '替换'}` : ''}</span>}
      </header>
      {loading && !page && <Skeleton active paragraph={{ rows: 5 }} />}
      <div className="lazy-scroll storyboard-result-scroll">
        <ol className="compact-shot-list">
          {page?.items.map((shot) => (
            <li key={shot.position}>
              <header><strong><span>{String(shot.position).padStart(2, '0')}</span>{shot.title || '未命名镜头'}</strong><span>{shot.duration_ms / 1000} 秒</span></header>
              <p>{shot.script}</p>
              {(shot.shot_size || shot.details?.camera_angle || shot.details?.camera_movement) && <p className="storyboardResultAssets">
                {[shot.shot_size && shotSizeLabels[shot.shot_size], shot.details?.camera_angle, shot.details?.camera_movement]
                  .filter(Boolean).join(' · ')}
              </p>}
              {!!shot.assets.length && <p className="storyboardResultAssets">
                {shot.assets.length
                  ? shot.assets
                      .map(
                        (asset) =>
                          `${asset.kind ? { character: '角色', prop: '道具', scene: '场景' }[asset.kind] + ' · ' : ''}${asset.name || '素材 ' + asset.id}${asset.snapshot_missing ? '（生成记录未保存名称）' : ''}${asset.available ? '' : '（已脱离本集，需重新核对）'}`,
                      )
                      .join('；')
                  : '无'}
              </p>}
              {(shot.source_excerpt || shot.story_beat) && <details><summary>来源与情节</summary>
                {shot.source_excerpt && <p>{shot.source_excerpt}</p>}{shot.story_beat && <p>{shot.story_beat}</p>}
              </details>}
            </li>
          ))}
        </ol>
        <LazyLoadMore
          hasMore={!page || page.items.length < page.total}
          loading={loading}
          error={failure}
          onLoad={() => void load(!!page)}
        />
      </div>
      {error && (
        <StudioFeedback type="error" title="采用分镜" noticeKey={`storyboard-apply:${generationId}`} message={error} />
      )}
      <div className="dialog-actions storyboard-apply-actions">
        <BusyButton
          type="primary"
          loading={busy}
          disabled={disabled || !page || !!page.applied}
          onClick={() => onApply('append')}
        >
          追加到本集
        </BusyButton>
        <BusyButton danger loading={busy} disabled={disabled || !page || !!page.applied} onClick={() => onApply('replace')}>
          替换本集分镜
        </BusyButton>
      </div>
    </section>
  );
}
