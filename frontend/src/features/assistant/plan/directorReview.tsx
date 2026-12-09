import { BusyButton } from '@host/shared/ui/busyButton';
import { AssemblyPlayer } from '@host/features/creation/assembly/player/AssemblyPlayer';
import { buildTimeline, locateFrame } from '@host/features/creation/assembly/sessions/assembly-editing';
import { Dialog } from '@host/shared/ui/Dialog';
import type { DirectorPlan, DirectorResult, DirectorShot } from '@host/types/assistant/director';
import type { AssemblyClip } from '@host/types/creation/assembly/document';
import type { AssemblyPlayerHandle } from '@host/types/creation/assembly/player/AssemblyPlayer';
import { Button } from 'antd';
import { Clapperboard, MapPin } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { shotNumber } from './directorPresentation';
import '@host/features/creation/storyboard/preview/storyboardPreview.css';

export type DirectorReviewStart = { shotId?: string; generationId?: string };

type DirectorReviewProps = {
  plan: DirectorPlan;
  initial: DirectorReviewStart;
  disabled: boolean;
  onRefresh: () => Promise<void>;
  onClose: () => void;
  onLocate?: (id: string, take?: { kind: 'video'; mediaId: string | null }) => Promise<boolean>;
  onAdopt: (shot: DirectorShot, result: DirectorResult) => Promise<boolean>;
};

export function DirectorReview({ plan, initial, disabled, onRefresh, onClose, onLocate, onAdopt }: DirectorReviewProps) {
  const player = useRef<AssemblyPlayerHandle>(null);
  const [frame, setFrame] = useState(0);
  const [jump, setJump] = useState(initial.shotId ? { id: initial.shotId } : undefined);
  const [missing, setMissing] = useState<string>();
  const [comparison, setComparison] = useState(initial.generationId && initial.shotId
    ? { shotId: initial.shotId, generationId: initial.generationId } : undefined);
  const [confirm, setConfirm] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState('');
  const clips = plan.shots.flatMap<AssemblyClip>((shot, index) => {
    const alternative = comparison?.shotId === shot.id && shot.results.find(result => result.generation_id === comparison.generationId);
    const take = alternative || shot.adopted_video;
    if (!take?.preview_url) return [];
    return [{ id: shot.id, shot_id: shot.target_id, media_id: take.media_id, position: index + 1, shot_position: index + 1,
      included: true, muted: false, trim_in_ms: 0, trim_out_ms: null, duration_ms: take.duration_ms ?? shot.duration_seconds * 1000,
      script: shot.action, url: take.preview_url, poster: null, is_stale: false, archived: false, issue: null }];
  });
  const entries = buildTimeline(clips);
  const current = plan.shots.find(shot => shot.id === (jump?.id ?? missing ?? locateFrame(entries, frame)?.clip.id));
  const alternatives = current?.results.filter(result => result.kind === 'video' && result.status === 'succeeded' && result.preview_url && !result.adopted) ?? [];
  const candidate = alternatives.find(result => result.generation_id === comparison?.generationId) ?? alternatives.at(-1);
  const showingCandidate = !!candidate && comparison?.generationId === candidate.generation_id;
  const destination = (showingCandidate ? candidate : current?.adopted_video)?.destination_id ?? current?.target_id;
  const number = current ? shotNumber(plan.shots.indexOf(current)) : '';
  const activeClips = missing ? [] : clips;

  useEffect(() => {
    if (!jump) return;
    const entry = entries.find(item => item.clip.id === jump.id);
    setMissing(entry ? undefined : jump.id);
    if (entry) player.current?.seek(entry.start);
    setJump(undefined);
  }, [jump]);

  function select(id: string, generationId?: string) {
    player.current?.pause();
    setError('');
    setConfirm(false);
    setMissing(undefined);
    setComparison(generationId ? { shotId: id, generationId } : undefined);
    setJump({ id });
  }
  async function adopt() {
    if (!current || !candidate) return;
    setError('');
    if (await onAdopt(current, candidate)) select(current.id);
    else setError('未能采用此版本，请核对镜头后重试。');
  }

  return <Dialog title="拍摄计划 · 连播" className="storyboardPreviewDialog directorReviewDialog" onClose={onClose} canClose={!locating && !(confirm && disabled)}>
    <div className="storyboardPreviewBody" tabIndex={-1} data-dialog-autofocus>
      <div className="directorReviewRail" role="group" aria-label="评片镜头">
        {plan.shots.map((shot, index) => <Button key={shot.id} size="small" type="text" aria-pressed={shot.id === current?.id}
          disabled={locating || confirm} onClick={() => select(shot.id)}>
          {shotNumber(index)}{!shot.adopted_video?.preview_url && <span>缺片</span>}
        </Button>)}
      </div>
      <AssemblyPlayer ref={player} clips={activeClips} aspect="16:9" ariaLabel="导演连播"
        emptyContent={<><Clapperboard size={24} aria-hidden /><span>{missing ? '此镜未采用视频' : '暂无已采用的视频'}</span></>}
        onFrame={setFrame} onPlaying={() => {}} onRefresh={onRefresh} />
      <div className="directorReviewActions">
        {current && <div className="directorCompare" role="group" aria-label={`第 ${number} 镜版本`}>
          <Button size="small" aria-pressed={!showingCandidate} disabled={!current.adopted_video?.preview_url || confirm}
            onClick={() => select(current.id)}>A 已采用</Button>
          {candidate && <Button size="small" aria-pressed={showingCandidate} disabled={confirm}
            onClick={() => select(current.id, candidate.generation_id)}>B 候选</Button>}
        </div>}
        {confirm ? <div className="directorReviewDecision">
          <span>只替换第 {number} 镜的当前版本，原作仍在历史中。</span>
          <Button size="small" disabled={disabled} onClick={() => { setConfirm(false); setError(''); }}>取消</Button>
          <BusyButton size="small" type="primary" loading={disabled} onClick={() => void adopt()}>确认采用</BusyButton>
        </div> : <div className="directorReviewDecision">
          {onLocate && destination && <BusyButton size="small" type="text" loading={locating} icon={<MapPin size={14} />}
            onClick={async () => {
              setLocating(true);
              try { if (await onLocate(destination, showingCandidate ? { kind: 'video', mediaId: candidate.media_id } : undefined)) onClose(); else setError('未能定位该镜头。'); }
              finally { setLocating(false); }
            }}>定位</BusyButton>}
          {showingCandidate && <Button size="small" type="primary" disabled={disabled || locating} onClick={() => {
            player.current?.pause(); setConfirm(true);
          }}>采用 B</Button>}
        </div>}
      </div>
      {error && <div role="alert" className="directorReviewError">{error}</div>}
    </div>
  </Dialog>;
}
