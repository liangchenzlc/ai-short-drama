import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { AssemblyPlayer } from '@host/features/creation/assembly/player/AssemblyPlayer';
import { buildTimeline } from '@host/features/creation/assembly/sessions/assembly-editing';
import { loadLoadedShots } from '@host/features/creation/storyboard/sessions/collection';
import { Dialog } from '@host/shared/ui/Dialog';
import type { AssemblyClip } from '@host/types/creation/assembly/document';
import type { AssemblyPlayerHandle } from '@host/types/creation/assembly/player/AssemblyPlayer';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import { Clapperboard } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { StoryboardPreviewTrack } from './storyboardPreviewTrack';
import './storyboardPreview.css';

type StoryboardPreviewDialogProps = {
  projectId: string;
  workspaceId: string;
  episodeId: string;
  episodePosition: number;
  initialShots: ShotRead[];
  onClose: () => void;
};

export function StoryboardPreviewDialog({ projectId, workspaceId, episodeId, episodePosition, initialShots, onClose }: StoryboardPreviewDialogProps) {
  const [shots, setShots] = useState(initialShots);
  const [frame, setFrame] = useState(0);
  const player = useRef<AssemblyPlayerHandle>(null);
  const refreshRequest = useRef<AbortController | null>(null);
  useEffect(() => () => refreshRequest.current?.abort(), []);

  const previewClips = useMemo<AssemblyClip[]>(() => shots
    .filter((shot) => !shot.deleted_at)
    .sort((a, b) => a.position - b.position)
    .map((shot) => ({
      id: shot.id,
      shot_id: shot.id,
      media_id: shot.video?.media_id ?? null,
      position: shot.position,
      shot_position: shot.position,
      included: true,
      muted: false,
      trim_in_ms: 0,
      trim_out_ms: shot.video?.duration_ms ?? shot.duration_ms,
      duration_ms: shot.video?.duration_ms ?? shot.duration_ms,
      script: shot.script,
      url: shot.video?.url ?? null,
      poster: shot.image?.url ?? null,
      is_stale: shot.video?.is_stale ?? false,
      archived: false,
      issue: null,
    })), [shots]);
  const clips = useMemo(() => previewClips.filter((clip) => clip.url && clip.duration_ms! > 0), [previewClips]);
  const entries = useMemo(() => buildTimeline(clips.length ? clips : previewClips), [clips, previewClips]);

  async function refreshVideos() {
    const controller = new AbortController();
    refreshRequest.current = controller;
    const page = await loadLoadedShots(storyboardApi(projectId, workspaceId, episodeId), controller.signal, Number.POSITIVE_INFINITY);
    setShots(page.items);
  }

  return <Dialog title={`第 ${String(episodePosition).padStart(2, '0')} 集 · 分镜预览`} className="storyboardPreviewDialog" onClose={onClose}>
    <div className="storyboardPreviewBody" tabIndex={-1} data-dialog-autofocus onKeyDown={(event) => {
      if (event.code !== 'Space' || event.target instanceof Element && event.target.closest('button, input, [role="slider"]')) return;
      event.preventDefault();
      player.current?.toggle();
    }}>
      <AssemblyPlayer ref={player} clips={clips} aspect="16:9" ariaLabel="分镜视频预览"
        emptyContent={<><Clapperboard size={40} strokeWidth={1.25} /><span>本集暂无可预览的视频</span></>}
        onFrame={setFrame} onPlaying={() => {}} onRefresh={refreshVideos} />
      {entries.length ? <StoryboardPreviewTrack entries={entries} frame={frame} disabled={!clips.length}
        onSeek={(at) => player.current?.seek(at)} /> : <div className="storyboardPreviewTrack isEmpty" aria-label="分镜视频轨道">暂无分镜</div>}
    </div>
  </Dialog>;
}
