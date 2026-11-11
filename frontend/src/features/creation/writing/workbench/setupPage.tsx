import { audienceAges, audienceGenders, briefAspects, briefGenres, briefStyles, episodePresets } from '@host/features/creation/writing/brief/briefOptions';
import { GenerationDialog } from '@host/features/creation/writing/brief/generationDialog';
import { SourceTextDialog } from '@host/features/creation/writing/brief/sourceTextDialog';
import { confirmAction } from '@host/shared/ui/confirm';
import type { DemoGenerationTarget, DemoOrigin, DemoSettings } from '@host/types/creation/writing/writingDemo';
import { Button, InputNumber, Switch } from 'antd';
import { BookOpenText, FileText, Lightbulb, ListTree, Sparkles, Upload } from 'lucide-react';
import { useState, type ReactNode } from 'react';

const origins: { value: DemoOrigin; label: string; icon: typeof Lightbulb }[] = [
  { value: 'idea', label: '从想法开始', icon: Lightbulb },
  { value: 'novel', label: '从小说改编', icon: BookOpenText },
  { value: 'outline', label: '从大纲扩写', icon: ListTree },
  { value: 'script', label: '已有剧本', icon: FileText },
];
const durations = [30, 60, 90, 120, 180];
const sourceLabels = { novel: '小说', outline: '大纲', script: '剧本' };

export function SetupPage({ settings, editing, onChange, onSubmit, onCancel }: {
  settings: DemoSettings;
  editing: boolean;
  onChange: (settings: DemoSettings) => void;
  onSubmit: (targets: DemoGenerationTarget[]) => void;
  onCancel: () => void;
}) {
  const [sourceOpen, setSourceOpen] = useState(false);
  const [generationOpen, setGenerationOpen] = useState(false);
  const [customCount, setCustomCount] = useState(settings.plannedEpisodes !== null && !episodePresets.includes(settings.plannedEpisodes));
  const [customDuration, setCustomDuration] = useState(settings.minutes !== null && !durations.includes(Math.round(settings.minutes * 60)));
  const [customGenre, setCustomGenre] = useState(!!settings.genre && !briefGenres.includes(settings.genre));
  const patch = (change: Partial<DemoSettings>) => onChange({ ...settings, ...change });
  const sourceLabel = settings.origin && settings.origin !== 'idea' ? sourceLabels[settings.origin] : '';
  const sourceCount = Array.from(settings.source.replace(/\s/g, '')).length;
  const sourceRequired = !!sourceLabel && !settings.source.trim();
  const durationSeconds = settings.minutes === null ? null : Math.round(settings.minutes * 60);

  async function openGeneration() {
    if (editing && !await confirmAction('开始生成后，现有梗概、大纲、主体设定与正文将被清空，且无法恢复。', {
      title: '重新 AI 生成', confirmText: '继续', danger: true,
    })) return;
    setGenerationOpen(true);
  }

  return <div className="writingSetup">
    <header className="writingPageHeader"><h1>作品设置</h1>
      {editing && <Button type="text" onClick={onCancel}>返回</Button>}
    </header>
    <div className="writingSetupScroll"><div className="writingSetupContent">
      <section className="writingSetupOrigins">
        <h2>从哪里开始</h2>
        <div className="writingOrigins">{origins.map(({ value, label, icon: OriginIcon }) =>
          <button key={value} type="button" className={`writingOrigin${settings.origin === value ? ' isSelected' : ''}`}
            aria-pressed={settings.origin === value} onClick={() => patch({ origin: settings.origin === value ? null : value })}>
            <OriginIcon size={16} aria-hidden="true" /><span>{label}</span>
          </button>)}</div>
        {sourceLabel && <div className="writingSourceAction">
          <Button icon={<Upload size={15} aria-hidden="true" />} onClick={() => setSourceOpen(true)}>
            {sourceCount ? '重新载入' : `载入${sourceLabel}`}
          </Button>
          {sourceCount > 0 && <span>{sourceCount.toLocaleString()} 字</span>}
        </div>}
      </section>
      <div className="writingSetupFields">
        <SetupRow label="多剧集">
          <Switch aria-label="多剧集" checked={settings.series} onChange={(series) => patch({ series, plannedEpisodes: series ? settings.plannedEpisodes ?? 24 : settings.plannedEpisodes })} />
        </SetupRow>
        {settings.series && <SetupRow label="集数"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="集数">{episodePresets.map((count) =>
            <button type="button" key={count} className={!customCount && settings.plannedEpisodes === count ? 'isSelected' : ''}
              aria-pressed={!customCount && settings.plannedEpisodes === count} onClick={() => { setCustomCount(false); patch({ plannedEpisodes: !customCount && settings.plannedEpisodes === count ? null : count }); }}>{count} 集</button>)}
            <button type="button" className={customCount ? 'isSelected' : ''} aria-pressed={customCount} onClick={() => { setCustomCount(!customCount); if (customCount) patch({ plannedEpisodes: null }); }}>自定义</button>
          </div>
          {customCount && <InputNumber autoFocus aria-label="自定义集数" min={1} max={200} precision={0} value={settings.plannedEpisodes}
            suffix="集" onChange={(plannedEpisodes) => patch({ plannedEpisodes })} />}
        </div></SetupRow>}
        <SetupRow label="单集时长"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="单集时长">{durations.map((seconds) =>
            <button type="button" key={seconds} className={!customDuration && durationSeconds === seconds ? 'isSelected' : ''}
              aria-pressed={!customDuration && durationSeconds === seconds} onClick={() => { setCustomDuration(false); patch({ minutes: !customDuration && durationSeconds === seconds ? null : seconds / 60 }); }}>
              {seconds < 120 ? `${seconds} 秒` : `${seconds / 60} 分钟`}
            </button>)}
            <button type="button" className={customDuration ? 'isSelected' : ''} aria-pressed={customDuration} onClick={() => { setCustomDuration(!customDuration); if (customDuration) patch({ minutes: null }); }}>自定义</button>
          </div>
          {customDuration && <InputNumber autoFocus aria-label="自定义时长" min={1} max={3600} precision={0} value={durationSeconds}
            suffix="秒" onChange={(seconds) => patch({ minutes: seconds === null ? null : seconds / 60 })} />}
        </div></SetupRow>
        <SetupRow label="画幅"><div className="writingChoices" role="group" aria-label="画幅">{briefAspects.map(({ id, label }) =>
          <button type="button" key={id} className={settings.aspect === id ? 'isSelected' : ''} aria-pressed={settings.aspect === id}
            onClick={() => patch({ aspect: settings.aspect === id ? null : id })}>{label}</button>)}</div></SetupRow>
        <SetupRow label="题材"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="题材">{briefGenres.map((genre) =>
            <button type="button" key={genre} className={!customGenre && settings.genre === genre ? 'isSelected' : ''}
              aria-pressed={!customGenre && settings.genre === genre} onClick={() => { setCustomGenre(false); patch({ genre: !customGenre && settings.genre === genre ? '' : genre }); }}>{genre}</button>)}
            <button type="button" className={customGenre ? 'isSelected' : ''} aria-pressed={customGenre} onClick={() => { setCustomGenre(!customGenre); patch({ genre: '' }); }}>自定义</button>
          </div>
          {customGenre && <input autoFocus className="writingInput" aria-label="自定义题材" placeholder="输入题材" value={settings.genre} onChange={(event) => patch({ genre: event.target.value })} />}
        </div></SetupRow>
        <SetupRow label="画风风格"><SettingChoices label="画风风格" options={briefStyles} value={settings.style} onChange={(style) => patch({ style })} /></SetupRow>
        <SetupRow label="受众"><div className="writingAudienceOptions">
          <SettingChoices label="受众性别" options={audienceGenders} value={settings.audience} onChange={(audience) => patch({ audience })} />
          <SettingChoices label="受众年龄" options={audienceAges} value={settings.age} onChange={(age) => patch({ age })} />
        </div></SetupRow>
      </div>
    </div></div>
    <footer className="writingSetupFooter"><Button type="primary" icon={<Sparkles size={15} aria-hidden="true" />}
      disabled={sourceRequired} onClick={openGeneration}>AI 生成</Button></footer>
    {sourceOpen && <SourceTextDialog presentation="drawer" title={`载入${sourceLabel}`} fieldLabel={`${sourceLabel}正文`}
      placeholder={`粘贴${sourceLabel}正文，或导入文件`} value={settings.source} onClose={() => setSourceOpen(false)}
      onConfirm={(source) => { patch({ source }); setSourceOpen(false); }} />}
    {generationOpen && <GenerationDialog series={settings.series} origin={settings.origin}
      onClose={() => setGenerationOpen(false)} onSubmit={onSubmit} />}
  </div>;
}

function SetupRow({ label, children }: { label: string; children: ReactNode }) {
  return <div className="writingSetupRow"><span className="writingSetupLabel">{label}</span><div className="writingSetupValue">{children}</div></div>;
}

function SettingChoices({ label, options, value, onChange }: { label: string; options: string[]; value: string; onChange: (value: string) => void }) {
  return <div className="writingChoices" role="group" aria-label={label}>{options.map((option) =>
    <button type="button" key={option} className={value === option ? 'isSelected' : ''} aria-pressed={value === option} onClick={() => onChange(value === option ? '' : option)}>{option}</button>)}</div>;
}
