import { audienceAges, audienceGenders, briefAspects, briefGenres, briefStyles, episodePresets, writingOriginLabels } from '@host/features/creation/writing/brief/briefOptions';
import { GenerationDialog } from '@host/features/creation/writing/brief/generationDialog';
import { SourceTextDialog } from '@host/features/creation/writing/brief/sourceTextDialog';
import { confirmAction } from '@host/shared/ui/confirm';
import { Dialog } from '@host/shared/ui/Dialog';
import { Icon } from '@host/shared/ui/Icon';
import type { WorkspaceSettingsValues } from '@host/types/creation/writing/settings';
import type { GenerationTarget } from '@host/features/creation/writing/brief/generationDialog';
import { Button, Checkbox, InputNumber, Switch, message } from 'antd';
import { BookOpenText, FileText, Lightbulb, ListTree, Sparkles, Upload } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';

const origins: { value: NonNullable<WorkspaceSettingsValues['origin']>; label: string; icon: typeof Lightbulb }[] = [
  { value: 'idea', label: writingOriginLabels.idea, icon: Lightbulb },
  { value: 'novel', label: writingOriginLabels.novel, icon: BookOpenText },
  { value: 'outline', label: writingOriginLabels.outline, icon: ListTree },
  { value: 'script', label: writingOriginLabels.script, icon: FileText },
];
const durations = [30, 60, 90, 120, 180];
const sourceLabels = { novel: '小说', outline: '大纲', script: '剧本' };

export function SetupPage({ settings: savedSettings, active, initial, saving, onDirtyChange, onSave, onArchives, onSubmit, onCancel }: {
  settings: WorkspaceSettingsValues;
  active: boolean;
  initial: boolean;
  saving: boolean;
  onDirtyChange: (dirty: boolean) => void;
  onSave: (settings: WorkspaceSettingsValues, continueGeneration: boolean) => Promise<boolean>;
  onArchives: () => void;
  onSubmit: (targets: GenerationTarget[], archiveCurrent: boolean) => Promise<boolean>;
  onCancel: () => void;
}) {
  const saved = settingsValues(savedSettings);
  const initialValues: WorkspaceSettingsValues = initial && !saved.origin ? { ...saved, origin: 'idea' } : saved;
  const [settings, setSettings] = useState(initialValues);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [generationOpen, setGenerationOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [archiveCurrent, setArchiveCurrent] = useState(true);
  const [customCount, setCustomCount] = useState(settings.planned_episode_count !== null && !episodePresets.includes(settings.planned_episode_count));
  const [customDuration, setCustomDuration] = useState(settings.target_episode_duration_seconds !== null && !durations.includes(settings.target_episode_duration_seconds));
  const [customGenre, setCustomGenre] = useState(!!settings.genre && !briefGenres.includes(settings.genre));
  const savedKey = JSON.stringify(saved);
  const initialKey = JSON.stringify(initialValues);
  const draftKey = JSON.stringify(settings);
  const dirty = draftKey !== savedKey;
  // The initial suggestion is not a user edit and must not lock the rest of the workspace.
  const unsettled = dirty && draftKey !== initialKey;
  useEffect(() => { onDirtyChange(unsettled); }, [unsettled]);
  const patch = (change: Partial<WorkspaceSettingsValues>) => {
    const next = { ...settings, ...change };
    setSettings(next);
    const nextKey = JSON.stringify(next);
    onDirtyChange(nextKey !== savedKey && nextKey !== initialKey);
  };
  const sourceLabel = settings.origin && settings.origin !== 'idea' ? sourceLabels[settings.origin] : '';
  const sourceCount = Array.from(settings.source_text.replace(/\s/g, '')).length;
  const durationSeconds = settings.target_episode_duration_seconds;

  function openGeneration() {
    setArchiveCurrent(true);
    if (initial) void message.warning('请先保存作品设置');
    else if (dirty) setConfirmOpen(true);
    else setGenerationOpen(true);
  }
  async function finishSave(continueGeneration: boolean) {
    if (initial && !dirty) { void message.warning('请先设置作品信息'); return; }
    if (!(await onSave(settings, continueGeneration))) return;
    onDirtyChange(false);
    setConfirmOpen(false);
    if (continueGeneration) setGenerationOpen(true);
  }
  function requestSave() {
    if (!initial && dirty) { setArchiveCurrent(true); setConfirmOpen(true); }
    else void finishSave(false);
  }
  async function discardInitial() {
    if (!(await confirmAction('作品设置尚未保存，放弃后将丢弃本次修改。', { title: '未保存的作品设置', confirmText: '放弃修改' }))) return;
    const saved = settingsValues(savedSettings);
    setSettings(saved); onDirtyChange(false);
    setCustomCount(saved.planned_episode_count !== null && !episodePresets.includes(saved.planned_episode_count));
    setCustomDuration(saved.target_episode_duration_seconds !== null && !durations.includes(saved.target_episode_duration_seconds));
    setCustomGenre(!!saved.genre && !briefGenres.includes(saved.genre));
  }

  return <div className="writingSetup" hidden={!active}>
    <header className="writingPageHeader"><h1>作品设置</h1>
      <Button type="text" onClick={onArchives}>归档记录</Button>
      {!initial && <Button type="text" onClick={onCancel}>返回</Button>}
      {initial && unsettled && <Button type="text" onClick={() => void discardInitial()}>放弃修改</Button>}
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
          <Switch aria-label="多剧集" checked={(settings.format === 'series')} onChange={(series) => patch({ format: series ? 'series' : 'single' })} />
        </SetupRow>
        {(settings.format === 'series') && <SetupRow label="集数"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="集数">{episodePresets.map((count) =>
            <button type="button" key={count} className={!customCount && settings.planned_episode_count === count ? 'isSelected' : ''}
              aria-pressed={!customCount && settings.planned_episode_count === count} onClick={() => { setCustomCount(false); patch({ planned_episode_count: !customCount && settings.planned_episode_count === count ? null : count }); }}>{count} 集</button>)}
            <button type="button" className={customCount ? 'isSelected' : ''} aria-pressed={customCount} onClick={() => { setCustomCount(!customCount); if (customCount) patch({ planned_episode_count: null }); }}>自定义</button>
          </div>
          {customCount && <InputNumber autoFocus aria-label="自定义集数" min={1} max={200} precision={0} value={settings.planned_episode_count}
            suffix="集" onChange={(plannedEpisodes) => patch({ planned_episode_count: plannedEpisodes })} />}
        </div></SetupRow>}
        <SetupRow label="单集时长"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="单集时长">{durations.map((seconds) =>
            <button type="button" key={seconds} className={!customDuration && durationSeconds === seconds ? 'isSelected' : ''}
              aria-pressed={!customDuration && durationSeconds === seconds} onClick={() => { setCustomDuration(false); patch({ target_episode_duration_seconds: !customDuration && durationSeconds === seconds ? null : seconds }); }}>
              {seconds < 120 ? `${seconds} 秒` : `${seconds / 60} 分钟`}
            </button>)}
            <button type="button" className={customDuration ? 'isSelected' : ''} aria-pressed={customDuration} onClick={() => { setCustomDuration(!customDuration); if (customDuration) patch({ target_episode_duration_seconds: null }); }}>自定义</button>
          </div>
          {customDuration && <InputNumber autoFocus aria-label="自定义时长" min={1} max={3600} precision={0} value={durationSeconds}
            suffix="秒" onChange={(seconds) => patch({ target_episode_duration_seconds: seconds })} />}
        </div></SetupRow>
        <SetupRow label="画幅"><div className="writingChoices" role="group" aria-label="画幅">{briefAspects.map(({ id, label }) =>
          <button type="button" key={id} className={settings.aspect_ratio === id ? 'isSelected' : ''} aria-pressed={settings.aspect_ratio === id}
            onClick={() => patch({ aspect_ratio: settings.aspect_ratio === id ? null : id })}>{label}</button>)}</div></SetupRow>
        <SetupRow label="题材"><div className="writingSetupOptions">
          <div className="writingChoices" role="group" aria-label="题材">{briefGenres.map((genre) =>
            <button type="button" key={genre} className={!customGenre && settings.genre === genre ? 'isSelected' : ''}
              aria-pressed={!customGenre && settings.genre === genre} onClick={() => { setCustomGenre(false); patch({ genre: !customGenre && settings.genre === genre ? '' : genre }); }}>{genre}</button>)}
            <button type="button" className={customGenre ? 'isSelected' : ''} aria-pressed={customGenre} onClick={() => { setCustomGenre(!customGenre); patch({ genre: '' }); }}>自定义</button>
          </div>
          {customGenre && <input autoFocus className="writingInput" aria-label="自定义题材" placeholder="输入题材" value={settings.genre} onChange={(event) => patch({ genre: event.target.value })} />}
        </div></SetupRow>
        <SetupRow label="画风风格"><SettingChoices label="画风风格" options={briefStyles} value={settings.visual_style} onChange={(style) => patch({ visual_style: style })} /></SetupRow>
        <SetupRow label="受众"><div className="writingAudienceOptions">
          <SettingChoices label="受众性别" options={audienceGenders} value={settings.audience_gender === null ? '' : ({ all: '不限', female: '女性', male: '男性' }[settings.audience_gender])} onChange={(value) => patch({ audience_gender: ({ '不限': 'all', '女性': 'female', '男性': 'male' } as const)[value as '不限' | '女性' | '男性'] ?? null })} />
          <SettingChoices label="受众年龄" options={audienceAges} value={settings.audience_age === null ? '' : ({ all: '全龄', young: '青年', middle: '中年', senior: '中老年' }[settings.audience_age])} onChange={(value) => patch({ audience_age: ({ '全龄': 'all', '青年': 'young', '中年': 'middle', '中老年': 'senior' } as const)[value as '全龄' | '青年' | '中年' | '中老年'] ?? null })} />
        </div></SetupRow>
      </div>
    </div></div>
    <footer className="writingSetupFooter">
      <Button loading={saving} onClick={requestSave}>保存</Button>
      <Button type="primary" icon={<Sparkles size={15} aria-hidden="true" />} onClick={openGeneration}>AI 生成</Button>
    </footer>
    {active && confirmOpen && <Dialog title="保存作品设置" className="studio-confirm-dialog writingRegenerateConfirm" onClose={() => setConfirmOpen(false)}>
      <div className="studio-confirm-content is-danger">
        <span className="studio-confirm-icon"><Icon name="warning" size={22} /></span>
        <div className="writingArchiveChoice">
          <p>作品设置已修改，是否重新 AI 生成？</p>
          <Checkbox checked={archiveCurrent} onChange={(event) => setArchiveCurrent(event.target.checked)}>归档当前工作台</Checkbox>
          <p>{archiveCurrent ? '重新生成时归档现有内容，可从归档记录回溯。' : '重新生成时当前内容将被替换，无法回溯。'}</p>
        </div>
      </div>
      <div className="dialog-actions">
        <Button autoFocus data-dialog-autofocus onClick={() => setConfirmOpen(false)}>取消</Button>
        <Button loading={saving} onClick={() => void finishSave(false)}>仅保存</Button>
        <Button type="primary" loading={saving} onClick={() => void finishSave(true)}>保存并继续生成</Button>
      </div>
    </Dialog>}
    {active && sourceOpen && <SourceTextDialog presentation="drawer" title={`载入${sourceLabel}`} fieldLabel={`${sourceLabel}正文`}
      placeholder={`粘贴${sourceLabel}正文，或导入文件`} value={settings.source_text} onClose={() => setSourceOpen(false)}
      onConfirm={(source) => { patch({ source_text: source }); setSourceOpen(false); }} />}
    {active && generationOpen && <GenerationDialog series={(settings.format === 'series')} origin={settings.origin}
      saving={saving} onClose={() => setGenerationOpen(false)} onSubmit={async (targets) => { if (await onSubmit(targets, archiveCurrent)) setGenerationOpen(false); }} />}
  </div>;
}

function settingsValues(value: WorkspaceSettingsValues): WorkspaceSettingsValues {
  const { origin, source_text, format, planned_episode_count, target_episode_duration_seconds, aspect_ratio, genre, visual_style, audience_gender, audience_age } = value;
  return { origin, source_text, format, planned_episode_count, target_episode_duration_seconds, aspect_ratio, genre, visual_style, audience_gender, audience_age };
}

function SetupRow({ label, children }: { label: string; children: ReactNode }) {
  return <div className="writingSetupRow"><span className="writingSetupLabel">{label}</span><div className="writingSetupValue">{children}</div></div>;
}

function SettingChoices({ label, options, value, onChange }: { label: string; options: string[]; value: string; onChange: (value: string) => void }) {
  return <div className="writingChoices" role="group" aria-label={label}>{options.map((option) =>
    <button type="button" key={option} className={value === option ? 'isSelected' : ''} aria-pressed={value === option} onClick={() => onChange(value === option ? '' : option)}>{option}</button>)}</div>;
}
