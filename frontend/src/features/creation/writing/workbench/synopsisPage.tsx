import type { DemoChange, DemoRun, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { Button } from 'antd';
import { ArrowRight, Sparkles } from 'lucide-react';
import { useState } from 'react';

export function SynopsisPage({ demo, onChange, onNext, run, busy, onStop }: {
  demo: WritingDemo;
  onChange: DemoChange;
  onNext: () => void;
  run: DemoRun;
  busy: boolean;
  onStop: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const hasContent = !!demo.synopsis.trim();

  function generate(replacing: boolean) {
    const logline = demo.logline.trim() || `在一场突如其来的变故中，主人公必须重新选择自己的命运。`;
    const steps: ((previous: WritingDemo) => WritingDemo)[] = [
      (previous) => ({ ...previous, logline }),
      (previous) => ({ ...previous, synopsis: `一个看似平静的日常，因为一件意外被彻底打破。主人公循着线索接近真相，也逐渐发现自己与这场变故的联系。随着选择的代价越来越大，人与人之间的关系被重新定义，故事最终走向一个无法回避的决定。` }),
    ];
    if (!replacing) {
      steps.push((previous) => ({ ...previous, world: previous.world || `故事发生在充满未知的${previous.settings.genre || '城市'}背景中。` }));
    }
    setConfirm(false);
    run(steps);
  }

  return <div className="writingDocument">
    <header className="writingPageHeader"><h1>故事梗概</h1>
      {busy ? <Button onClick={onStop}>停止</Button> : <Button type="primary" icon={<Sparkles size={14} aria-hidden="true" />}
        onClick={() => hasContent ? setConfirm(true) : generate(false)}>{hasContent ? '重新生成' : '生成梗概'}</Button>}
    </header>
    <div className="writingDocumentScroll"><div className="writingPaper writingSynopsis">
      {demo.settings.origin && demo.settings.origin !== 'idea' && demo.settings.source && <details className="writingSourceReference"><summary>原文</summary><p>{demo.settings.source}</p></details>}
      {confirm && <div className="writingConfirm" role="alert"><span>将覆盖一句话故事与故事梗概，世界观设定/背景保留。</span>
        <button type="button" onClick={() => setConfirm(false)}>取消</button><button type="button" onClick={() => generate(true)}>继续</button></div>}
      <label className="writingTextField isLead"><span>一句话故事</span><textarea aria-label="一句话故事" value={demo.logline} readOnly={busy}
        rows={2} placeholder="用一句话说清这个故事" onChange={(event) => onChange({ ...demo, logline: event.target.value })} /></label>
      <label className="writingTextField isSynopsis"><span>故事梗概</span><textarea aria-label="故事梗概" value={demo.synopsis} readOnly={busy}
        rows={5} placeholder="从头到尾，写下这个故事" onChange={(event) => onChange({ ...demo, synopsis: event.target.value })} /></label>
      <label className="writingTextField"><span>世界观设定/背景</span><textarea aria-label="世界观设定/背景" value={demo.world} readOnly={busy}
        rows={3} placeholder="时代、地点与故事背景" onChange={(event) => onChange({ ...demo, world: event.target.value })} /></label>
    </div></div>
    <footer className="writingDocumentFooter"><Button onClick={onNext}>下一步：{demo.settings.series ? '剧本大纲' : '故事大纲'} <ArrowRight size={14} aria-hidden="true" /></Button></footer>
  </div>;
}
