import type { DemoEpisode } from '@host/types/creation/writing/writingDemo';
import { Button, Empty } from 'antd';
import { ChevronRight, Plus } from 'lucide-react';
import './script.css';

export function ScriptList({ episodes, onOpen, onAdd, busy }: {
  episodes: DemoEpisode[];
  onOpen: (id: string) => void;
  onAdd: () => void;
  busy: boolean;
}) {
  return <div className="writingDocument writingScriptList">
    <header className="writingPageHeader"><h1>剧本列表</h1>
      <Button icon={<Plus size={15} aria-hidden="true" />} disabled={busy} onClick={onAdd}>新增一集</Button>
    </header>
    <div className="writingScriptListScroll">
      {episodes.length ? <div className="writingScriptGrid">{episodes.map((episode, index) => {
        const hasScript = !!episode.script.trim();
        const words = Array.from(episode.script.replace(/\s/g, '')).length;
        return <button type="button" key={episode.id} className="writingScriptCard"
          aria-label={`打开第 ${index + 1} 集${episode.title ? `：${episode.title}` : ''}`} onClick={() => onOpen(episode.id)}>
          <div className="writingScriptCardHead"><span className="writingScriptCardNumber">{String(index + 1).padStart(2, '0')}</span>
            <h2>{episode.title || '未命名剧本'}</h2><ChevronRight size={16} aria-hidden="true" /></div>
          <p>{episode.summary || '尚未填写本集大纲'}</p>
          <div className="writingScriptCardFoot"><span className={hasScript ? 'isWritten' : ''}>{hasScript ? '已有正文' : '待创作'}</span>
            <span>{words.toLocaleString()} 字</span></div>
        </button>;
      })}</div> : <div className="writingEmpty writingEmptyDocument"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有剧集" />
        <Button type="primary" icon={<Plus size={15} aria-hidden="true" />} onClick={onAdd}>新增一集</Button></div>}
    </div>
  </div>;
}
