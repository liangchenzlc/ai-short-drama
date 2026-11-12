import type { WritingWorkspace } from './useWritingWorkspace';
import { Button } from 'antd';
import { ArrowRight, Sparkles } from 'lucide-react';

export function SynopsisPage({ workspace, onNext }: { workspace: WritingWorkspace; onNext: () => void }) {
  const story = workspace.story.getSnapshot().value;
  const settings = workspace.settings.getSnapshot().value;
  if (!story || !settings) return null;
  return <div className="writingDocument">
    <header className="writingPageHeader"><h1>故事梗概</h1><Button type="primary" disabled title="梗概 AI 生成暂未接通" icon={<Sparkles size={14} aria-hidden="true" />}>{story.synopsis.trim() ? '重新生成' : '生成梗概'}</Button></header>
    <div className="writingDocumentScroll"><div className="writingPaper writingSynopsis">
      {settings.origin && settings.origin !== 'idea' && settings.source_text && <details className="writingSourceReference"><summary>原文</summary><p>{settings.source_text}</p></details>}
      <label className="writingTextField isLead"><span>一句话故事</span><textarea aria-label="一句话故事" value={story.logline} rows={2} maxLength={2000} placeholder="用一句话说清这个故事" onChange={(event) => workspace.editStory({ logline: event.target.value })} /></label>
      <label className="writingTextField isSynopsis"><span>故事梗概</span><textarea aria-label="故事梗概" value={story.synopsis} rows={5} placeholder="从头到尾，写下这个故事" onChange={(event) => workspace.editStory({ synopsis: event.target.value })} /></label>
      <label className="writingTextField"><span>世界观设定/背景</span><textarea aria-label="世界观设定/背景" value={story.world_background} rows={3} placeholder="时代、地点与故事背景" onChange={(event) => workspace.editStory({ world_background: event.target.value })} /></label>
    </div></div>
    <footer className="writingDocumentFooter"><Button onClick={onNext}>下一步：{settings.format === 'series' ? '剧本大纲' : '故事大纲'} <ArrowRight size={14} aria-hidden="true" /></Button></footer>
  </div>;
}
