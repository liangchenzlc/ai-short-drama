import type { WritingDraft } from '@host/types/creation/writing/brief/ProjectBrief';

/** 分集：只有卡片。结构相关的图表都在某一集的“节奏”里，不占这一页。 */
export function EpisodeGridPage({
  draft,
  current,
  onOpen,
}: {
  draft: WritingDraft;
  current: number;
  onOpen: (episode: number) => void;
}) {
  return (
    <div className="wbDoc">
      <header className="wbDocHead">
        <h1>分集</h1>
        <span className="wbDocTag">{draft.episodes.length} 集</span>
      </header>
      <div className="wbDocScroll">
        <div className="wbEpisodeGrid">
          {draft.episodes.map((episode, index) => {
            const number = index + 1;
            return (
              <button
                key={index}
                type="button"
                className={`wbEpisodeCard${number === current ? ' isCurrent' : ''}`}
                onClick={() => onOpen(number)}
              >
                <span className="wbEpisodeCardNo">第 {String(number).padStart(2, '0')} 集</span>
                <span className="wbEpisodeCardTitle">{episode.title.trim() || '未命名'}</span>
                <span className="wbEpisodeCardSummary">{episode.summary.trim() || '还没有概要'}</span>
                {episode.hook.trim() && <span className="wbEpisodeCardHook">{episode.hook}</span>}
                {episode.beats.length > 0 && (
                  <span className="wbEpisodeCardStats">{episode.beats.length} 条节拍</span>
                )}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
