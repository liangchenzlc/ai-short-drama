import { dramaAspects, dramaFormats, dramaOrigins, dramaStyles, validSeriesCount } from '@host/features/creation/writing/brief/dramaSettings';
import type { DramaSettingsDraft } from '@host/types/creation/writing/settings';
import { Button, InputNumber, Modal, Popover, Segmented } from 'antd';
import { Ban, Check, ChevronDown, Clapperboard, Ratio } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';
import { HomeToolMenu } from './homeToolMenu';

type Props = { value: DramaSettingsDraft; disabled: boolean; onChange: (patch: Partial<DramaSettingsDraft>) => void };

export function DramaSourceTabs({ value, disabled, onChange }: Props) {
  return <Segmented<DramaSettingsDraft['origin']> aria-label="创作方式" tabIndex={-1} block
    value={value.origin} disabled={disabled} className="homeSources"
    options={(Object.keys(dramaOrigins) as (keyof typeof dramaOrigins)[]).map((origin) => ({ value: origin, label: dramaOrigins[origin] }))}
    onChange={(origin) => onChange({ origin })} />;
}

export function DramaEpisodePicker({ value, disabled, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const focusFormat = useCallback((node: HTMLDivElement | null) => {
    node?.querySelector<HTMLInputElement>('input:checked')?.focus();
  }, []);
  const series = value.format === 'series';
  const count = value.planned_episode_count;
  const summary = series && validSeriesCount(count) ? `${dramaFormats.series} ${count} 集` : dramaFormats[value.format];
  return <div onBlur={(event) => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
    }}>
      <Popover open={open && !disabled} onOpenChange={setOpen} placement="bottomLeft" trigger="click" arrow={false}
        getPopupContainer={(button) => button.parentElement!} fresh destroyOnHidden content={<>{open && !disabled && (
          <div className="homeEpisodes" role="group" aria-label="设置剧集" onKeyDown={(event) => {
            if (event.key !== 'Escape') return;
            event.stopPropagation();
            setOpen(false);
            trigger.current?.focus();
          }}>
            <Segmented<DramaSettingsDraft['format']> aria-label="剧集形式" tabIndex={-1} value={value.format}
              ref={focusFormat}
              options={(Object.keys(dramaFormats) as (keyof typeof dramaFormats)[]).map((format) => ({ value: format, label: dramaFormats[format] }))}
              onChange={(format) => onChange({ format, planned_episode_count: format === 'single' ? 1 : 24 })} />
            {series && <InputNumber aria-label="集数" min={2} max={100} value={count} aria-invalid={!validSeriesCount(count)}
              onChange={(planned_episode_count) => onChange({ planned_episode_count })} />}
          </div>
        )}</>}>
        <Button type="text" ref={trigger} disabled={disabled} className="homeTool" aria-expanded={open && !disabled}
          aria-label={`剧集：${summary}`}>{summary}<ChevronDown size={14} aria-hidden /></Button>
      </Popover>
    </div>;
}

export function DramaTools({ value, disabled, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const cards = useRef<HTMLDivElement>(null);
  return <>
    <Button type="text" className="homeTool" disabled={disabled} icon={<Clapperboard size={16} aria-hidden />}
      aria-label={value.visual_style ? `风格：${value.visual_style}` : '风格'} aria-haspopup="dialog"
      onClick={() => setOpen(true)}>{value.visual_style || '风格'}<ChevronDown size={14} aria-hidden /></Button>
    <HomeToolMenu label={`画幅：${value.aspect_ratio}`} disabled={disabled} icon={<Ratio size={16} aria-hidden />}
      options={Object.entries(dramaAspects).map(([key, label]) => ({ key, label }))} value={value.aspect_ratio}
      onChoose={(aspect) => onChange({ aspect_ratio: aspect as DramaSettingsDraft['aspect_ratio'] })}>{value.aspect_ratio}</HomeToolMenu>
    <Modal title="风格" open={open && !disabled} centered width={648} footer={null} onCancel={() => setOpen(false)}
      afterOpenChange={(visible) => { if (visible) cards.current?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus(); }}>
      <div ref={cards} className="homeStyleGrid">
        {dramaStyles.map((style) => <button key={style} type="button" className="homeStyleCard"
          aria-label={style || '无风格'} aria-pressed={style === value.visual_style} onClick={() => {
            onChange({ visual_style: style });
            setOpen(false);
          }}>
          <span className="homeStyleCover" aria-hidden>{style || <Ban size={24} />}</span>
          <span className="homeStyleName">{style || '无风格'}{style === value.visual_style && <Check size={16} aria-hidden />}</span>
        </button>)}
      </div>
    </Modal>
  </>;
}
