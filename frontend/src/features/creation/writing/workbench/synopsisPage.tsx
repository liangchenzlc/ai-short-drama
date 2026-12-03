import type { WritingWorkspace } from './useWritingWorkspace';

export function SynopsisPage({ workspace }: { workspace: WritingWorkspace }) {
  const story = workspace.story.getSnapshot().value;
  const settings = workspace.settings;
  if (!story || !settings) return null;
  return <div className="writingDocument">
    <header className="writingPageHeader"><h1>故事梗概</h1></header>
    <div className="writingDocumentScroll"><div className="writingPaper writingSynopsis">
      {settings.origin && settings.origin !== 'idea' && settings.source_text && <details className="writingSourceReference"><summary>原文</summary><p>{settings.source_text}</p></details>}
      <label className="writingTextField isLead"><span>一句话故事</span><textarea aria-label="一句话故事" value={story.logline} rows={2} maxLength={2000} placeholder="用一句话说清这个故事" onChange={(event) => workspace.editStory({ logline: event.target.value })} /></label>
      <label className="writingTextField isSynopsis"><span>故事梗概</span><textarea aria-label="故事梗概" value={story.synopsis} rows={5} placeholder="从头到尾，写下这个故事" onChange={(event) => workspace.editStory({ synopsis: event.target.value })} /></label>
      <label className="writingTextField"><span>世界观设定/背景</span><textarea aria-label="世界观设定/背景" value={story.world_background} rows={3} placeholder="时代、地点与故事背景" onChange={(event) => workspace.editStory({ world_background: event.target.value })} /></label>
    </div></div>
  </div>;
}
