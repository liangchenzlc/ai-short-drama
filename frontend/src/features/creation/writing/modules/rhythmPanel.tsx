import type {
  EpisodeOutline,
  WritingDraft,
} from '@host/types/creation/writing/brief/ProjectBrief';

const actNames = ['第一幕', '第二幕', '第三幕'];

/** “节奏”：全剧的三幕、每集峰值和爽点分布。默认收起，写正文时不占位置。 */
export function RhythmPanel({
  draft,
  readOnly,
  onChangeDraft,
}: {
  draft: WritingDraft;
  readOnly: boolean;
  onChangeDraft: (draft: WritingDraft) => void;
}) {
  return (
    <div className="wbView">
      <section className="wbRhythmGroup">
        <h2>全剧</h2>
        <StructureRows draft={draft} readOnly={readOnly} onChangeDraft={onChangeDraft} />
        <EpisodeCurve draft={draft} />
        <PayoffCells draft={draft} />
      </section>
    </div>
  );
}

/** 三幕只存结束集，第一幕从 1 开始，最后一幕收在总集数。 */
function StructureRows({
  draft,
  readOnly,
  onChangeDraft,
}: {
  draft: WritingDraft;
  readOnly: boolean;
  onChangeDraft: (draft: WritingDraft) => void;
}) {
  const total = draft.episodes.length;
  if (total < 3) return null;

  function setBreak(index: number, value: number) {
    const lower = index === 0 ? 1 : draft.acts[index - 1].to + 1;
    const upper = draft.acts[index + 1].to - 1;
    const next = Math.min(upper, Math.max(lower, value));
    onChangeDraft({
      ...draft,
      acts: draft.acts.map((act, position) => (position === index ? { ...act, to: next } : act)),
    });
  }

  function setTurn(index: number, turn: string) {
    onChangeDraft({
      ...draft,
      acts: draft.acts.map((act, position) => (position === index ? { ...act, turn } : act)),
    });
  }

  return (
    <div className="wbStructure">
      {draft.acts.map((act, index) => {
        const from = index === 0 ? 1 : draft.acts[index - 1].to + 1;
        const last = index === draft.acts.length - 1;
        return (
          <div key={index} className="wbActRow">
            <span className="wbActName">{actNames[index]}</span>
            <span className="wbActRange">
              第 {from} –{' '}
              {last ? (
                total
              ) : (
                <input
                  className="wbActBreak"
                  type="number"
                  min={from}
                  max={total}
                  readOnly={readOnly}
                  aria-label={`${actNames[index]}结束于第几集`}
                  value={act.to}
                  onChange={(event) => {
                    const next = Number(event.target.value);
                    if (next) setBreak(index, next);
                  }}
                />
              )}{' '}
              集
            </span>
            <textarea
              className="wbActTurn"
              aria-label={`${actNames[index]}的转折`}
              rows={1}
              spellCheck={false}
              readOnly={readOnly}
              placeholder="这一幕把主角推到哪"
              value={act.turn}
              onChange={(event) => setTurn(index, event.target.value)}
            />
          </div>
        );
      })}
    </div>
  );
}

function peak(episode: EpisodeOutline): number {
  return episode.beats.reduce((max, beat) => Math.max(max, beat.intensity), 0);
}

/** 每集一个点：纵轴是这一集的峰值强度，实心点表示这一集有爽点。 */
function EpisodeCurve({ draft }: { draft: WritingDraft }) {
  const total = draft.episodes.length;
  if (total < 2) return null;
  const left = (index: number) => (index / (total - 1)) * 100;
  const top = (value: number) => (value ? 94 - ((value - 1) / 4) * 88 : 96);
  const separators = draft.acts.slice(0, -1).map((act) => left(act.to - 0.5));

  return (
    <div className="wbCurve" role="img" aria-label={`${total} 集的峰值强度曲线`}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {separators.map((x) => (
          <line
            key={x}
            className="wbCurveSep"
            x1={x}
            y1="0"
            x2={x}
            y2="100"
            strokeWidth="1"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <polyline
          points={draft.episodes.map((episode, index) => `${left(index)},${top(peak(episode))}`).join(' ')}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.2"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <div className="wbCurveDots" aria-hidden="true">
        {draft.episodes.map((episode, index) => {
          const value = peak(episode);
          const payoff = episode.beats.some((beat) => beat.kind === 'payoff');
          return (
            <span
              key={index}
              className={`wbCurveDot${payoff ? ' isPayoff' : ''}${value ? '' : ' isEmpty'}`}
              style={{ left: `${left(index)}%`, top: `${top(value)}%` }}
            />
          );
        })}
      </div>
    </div>
  );
}

function PayoffCells({ draft }: { draft: WritingDraft }) {
  const counts = draft.episodes.map(
    (episode) => episode.beats.filter((beat) => beat.kind === 'payoff').length,
  );
  return (
    <div className="wbPayoff">
      <span className="wbPayoffLabel">爽点</span>
      <div
        className="wbPayoffCells"
        role="img"
        aria-label={`爽点在 ${counts.length} 集中的分布`}
        style={{ gridTemplateColumns: `repeat(${counts.length}, minmax(0, 1fr))` }}
      >
        {counts.map((count, index) => (
          <span
            key={index}
            className={`wbPayoffCell${count ? ' isOn' : ''}`}
            title={`第 ${index + 1} 集 · ${count} 个爽点`}
          />
        ))}
      </div>
    </div>
  );
}
