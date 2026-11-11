import { ScriptWorkspace } from '@host/features/creation/writing/editor/ScriptWorkspace';
import {
  parseBeats,
  plotMessages,
  scriptMessages,
} from '@host/features/creation/writing/ai/writingAi';
import { useWritingAi } from '@host/features/creation/writing/ai/useWritingAi';
import { newId } from '@host/features/creation/writing/brief/briefStore';
import { EpisodeBeats } from '@host/features/creation/writing/modules/episodeBeats';
import { RhythmPanel } from '@host/features/creation/writing/modules/rhythmPanel';
import type { WritingSession } from '@host/features/creation/writing/sessions/writing-session';
import type {
  BeatDraft,
  EpisodeOutline,
  ProjectBrief,
  WritingDraft,
} from '@host/types/creation/writing/brief/ProjectBrief';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { WritingSnapshot } from '@host/types/creation/writing/sessions/writing-session';
import { ChevronDown, ChevronLeft, Sparkles } from 'lucide-react';
import { useState } from 'react';

const blankEpisode: EpisodeOutline = { title: '', summary: '', hook: '', beats: [] };
/** 1 分钟戏约 600 字，把字数换算成可演时长。 */
const wordsPerSecond = 10;

function duration(seconds: number): string {
  const total = Math.max(1, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  return minutes > 0 ? `${minutes}′${String(total % 60).padStart(2, '0')}″` : `${total}″`;
}

/** 一集的工作台：集信息 → 本集情节 → 正文，情节和正文都由 AI 起草。 */
export function ScriptPage({
  projectId,
  accountId,
  episode,
  series,
  brief,
  writing,
  session,
  readOnly,
  model,
  onModel,
  registerBarrier,
  draft,
  onChangeDraft,
  onBack,
}: {
  projectId: string;
  accountId?: string;
  episode: number;
  series: boolean;
  brief: ProjectBrief;
  writing: WritingSnapshot;
  session: WritingSession;
  readOnly: boolean;
  model: string;
  onModel: (model: string) => void;
  registerBarrier?: (barrier: NavigationBarrier | null) => void;
  draft: WritingDraft;
  onChangeDraft: (draft: WritingDraft) => void;
  onBack: () => void;
}) {
  const [rhythm, setRhythm] = useState(false);
  const [plotOpen, setPlotOpen] = useState(true);
  const plotAi = useWritingAi(projectId, model);
  const scriptAi = useWritingAi(projectId, model);
  const index = episode - 1;
  const outline = draft.episodes[index] ?? blankEpisode;
  const written = episode <= 1;
  const showRhythm = series && rhythm;
  const scenes = writing.script.match(/^\s*\d+-\d+(?!\d)/gm)?.length ?? 0;
  const words = writing.script.replace(/\s/g, '').length;

  function editOutline(patch: Partial<EpisodeOutline>) {
    const episodes = draft.episodes.map((item, position) =>
      position === index ? { ...item, ...patch } : item,
    );
    onChangeDraft({ ...draft, episodes });
  }

  function editBeats(beats: BeatDraft[]) {
    editOutline({ beats });
  }

  async function generatePlot() {
    const text = await plotAi.run(plotMessages(brief, draft, episode));
    if (!text) return;
    try {
      const beats = parseBeats(text, newId);
      if (beats.length) editOutline({ beats });
    } catch (cause) {
      plotAi.fail(cause);
    }
  }

  async function generateScript() {
    const text = await scriptAi.run(scriptMessages(brief, draft, episode));
    if (text) session.edit('script', text);
  }

  function insertScene() {
    const pattern = new RegExp(`^\\s*${episode}-(\\d+)`, 'gm');
    let last = 0;
    for (const match of writing.script.matchAll(pattern)) last = Math.max(last, Number(match[1]));
    const head = `${episode}-${last + 1} 内 地点 夜`;
    const body = writing.script.replace(/\s*$/, '');
    session.edit('script', body ? `${body}\n\n${head}\n` : `${head}\n`);
  }

  const error = plotAi.error || scriptAi.error;

  return (
    <ScriptWorkspace
      projectId={projectId}
      accountId={accountId}
      writing={writing}
      session={session}
      readOnly={readOnly}
      model={model}
      onModel={onModel}
      registerBarrier={registerBarrier}
      showScript={!showRhythm && written}
      views={
        <>
          <div className="wbEpisodeBar">
            {series && (
              <button type="button" className="wbBack" onClick={onBack} aria-label="返回分集">
                <ChevronLeft size={16} aria-hidden="true" />
              </button>
            )}
            {series && (
              <span className="wbEpisodeBarNo">第 {String(episode).padStart(2, '0')} 集</span>
            )}
            <input
              className="wbEpisodeTitle"
              aria-label="本集标题"
              readOnly={readOnly}
              placeholder="本集标题"
              value={outline.title}
              onChange={(event) => editOutline({ title: event.target.value })}
            />
            {series && (
              <button
                type="button"
                className="wbRhythm"
                aria-expanded={rhythm}
                onClick={() => setRhythm(!rhythm)}
              >
                节奏
                <ChevronDown size={14} className="wbRhythmIcon" aria-hidden="true" />
              </button>
            )}
          </div>
          <div className="wbEpisodeStrip">
            <textarea
              className="wbEpisodeSummary"
              aria-label="本集概要"
              rows={2}
              spellCheck={false}
              readOnly={readOnly}
              placeholder="这一集发生什么"
              value={outline.summary}
              onChange={(event) => editOutline({ summary: event.target.value })}
            />
            <label className="wbEpisodeHook">
              <span>钩子</span>
              <input
                aria-label="本集钩子"
                readOnly={readOnly}
                placeholder="结尾停在哪一帧，或者哪一句"
                value={outline.hook}
                onChange={(event) => editOutline({ hook: event.target.value })}
              />
            </label>
          </div>
          {error && (
            <p className="wbAiError" role="status">
              {error}
            </p>
          )}
          {!showRhythm && (
            <>
              <div className="wbPlot">
                <div className="wbPlotHead">
                  <button
                    type="button"
                    className="wbPlotToggle"
                    aria-expanded={plotOpen}
                    onClick={() => setPlotOpen(!plotOpen)}
                  >
                    <ChevronDown size={14} className="wbPlotIcon" aria-hidden="true" />
                    本集情节
                  </button>
                  <span className="wbPlotCount">{outline.beats.length} 条</span>
                  <button
                    type="button"
                    className="wbAi"
                    disabled={readOnly || plotAi.busy}
                    onClick={() => void generatePlot()}
                  >
                    <Sparkles size={14} aria-hidden="true" />
                    {plotAi.busy ? '生成中' : outline.beats.length ? '重新生成' : '生成'}
                  </button>
                </div>
                {plotOpen && (
                  <div className="wbPlotBody">
                    <EpisodeBeats
                      beats={outline.beats}
                      readOnly={readOnly}
                      onChange={editBeats}
                    />
                  </div>
                )}
              </div>
              {written && (
                <div className="wbEpisodeStatus">
                  {!readOnly && (
                    <button type="button" className="wbStatusAction" onClick={insertScene}>
                      插入场头
                    </button>
                  )}
                  <button
                    type="button"
                    className="wbStatusAction"
                    disabled={readOnly || scriptAi.busy}
                    onClick={() => void generateScript()}
                  >
                    {scriptAi.busy ? '生成中' : words ? '重新生成正文' : '生成正文'}
                  </button>
                  <span className="wbScriptMeta">
                    {[
                      scenes ? `${scenes} 场` : '',
                      `${words} 字`,
                      words ? `约 ${duration(words / wordsPerSecond)}` : '',
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </div>
              )}
            </>
          )}
        </>
      }
      panel={
        showRhythm ? (
          <RhythmPanel draft={draft} readOnly={readOnly} onChangeDraft={onChangeDraft} />
        ) : (
          <div className="wbView">
            <div className="wbEmpty">
              <p>第 {String(episode).padStart(2, '0')} 集还没有正文</p>
              <p className="wbEmptyNote">正文按集存储的接口还没接通，当前只有第 01 集能写。</p>
            </div>
          </div>
        )
      }
    />
  );
}
