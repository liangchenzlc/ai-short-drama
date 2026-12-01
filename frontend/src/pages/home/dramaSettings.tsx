import { briefStyles, writingOriginLabels } from '@host/features/creation/writing/brief/briefOptions';
import type { PromptDramaSettings } from '@host/types/projects/management';
import { Button, Dropdown, InputNumber, Modal, Popover, Segmented, type MenuProps } from 'antd';
import { Ban, Check, ChevronDown, Clapperboard, Ratio } from 'lucide-react';
import { useCallback, useRef, useState, type ReactNode } from 'react';

type Props = { value: PromptDramaSettings; disabled: boolean; onChange: (patch: Partial<PromptDramaSettings>) => void };
const origins = ['idea', 'novel', 'script'] as const;

export function DramaSourceTabs({ value, disabled, onChange }: Props) {
  return <Segmented<PromptDramaSettings['origin']> aria-label="创作方式" tabIndex={-1} block
    value={value.origin} disabled={disabled} className="homeSources"
    options={origins.map((origin) => ({ value: origin, label: writingOriginLabels[origin] }))}
    onChange={(origin) => onChange({ origin })} />;
}

export function DramaEpisodePicker({ value, disabled, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const focusFormat = useCallback((node: HTMLDivElement | null) => {
    node?.querySelector<HTMLInputElement>('input:checked')?.focus();
  }, []);
  const series = value.format === 'series';
  const summary = series ? `多集 ${value.planned_episode_count} 集` : '单集';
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
            <Segmented<PromptDramaSettings['format']> aria-label="剧集形式" tabIndex={-1} value={value.format}
              ref={focusFormat}
              options={[{ label: '单集', value: 'single' }, { label: '多集', value: 'series' }]}
              onChange={(format) => onChange({ format })} />
            {series && <InputNumber aria-label="集数" min={2} max={100} precision={0} value={value.planned_episode_count}
              onChange={(count) => { if (count !== null && count >= 2 && count <= 100) onChange({ planned_episode_count: count }); }} />}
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
    <Button type="text" className="homeTool" disabled={disabled} icon={<Clapperboard size={15} aria-hidden />}
      aria-label={value.visual_style ? `风格：${value.visual_style}` : '风格'} aria-haspopup="dialog"
      onClick={() => setOpen(true)}>{value.visual_style || '风格'}<ChevronDown size={14} aria-hidden /></Button>
    <HomeToolMenu label={`画幅：${value.aspect_ratio}`} disabled={disabled} icon={<Ratio size={15} aria-hidden />}
      options={['9:16', '16:9'].map((key) => ({ key, label: key }))} value={value.aspect_ratio}
      onChoose={(aspect) => onChange({ aspect_ratio: aspect as PromptDramaSettings['aspect_ratio'] })}>{value.aspect_ratio}</HomeToolMenu>
    <Modal title="风格" open={open && !disabled} centered width={648} footer={null} onCancel={() => setOpen(false)}
      afterOpenChange={(visible) => { if (visible) cards.current?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus(); }}>
      <div ref={cards} className="homeStyleGrid">
        {['', ...briefStyles].map((style) => <button key={style} type="button" className="homeStyleCard"
          aria-label={style || '无风格'} aria-pressed={style === value.visual_style} onClick={() => {
            onChange({ visual_style: style });
            setOpen(false);
          }}>
          <span className="homeStyleCover" aria-hidden>{style || <Ban size={24} />}</span>
          <span className="homeStyleName">{style || '无风格'}{style === value.visual_style && <Check size={15} aria-hidden />}</span>
        </button>)}
      </div>
    </Modal>
  </>;
}

export function HomeToolMenu({ label, value, icon, options, disabled, onChoose, children, triggerRef }: {
  label: string; value?: string; icon?: ReactNode; options: MenuProps['items']; disabled: boolean;
  onChoose: (key: string) => void; children: ReactNode; triggerRef?: React.RefObject<HTMLButtonElement | null>;
}) {
  const [open, setOpen] = useState(false);
  const ownTrigger = useRef<HTMLButtonElement>(null);
  const trigger = triggerRef ?? ownTrigger;
  function close() { setOpen(false); trigger.current?.focus({ preventScroll: true }); }
  return <Dropdown trigger={['click']} placement="bottomLeft" autoFocus open={open && !disabled} onOpenChange={setOpen}
    menu={{ items: options, selectable: !!value, selectedKeys: value ? [value] : [],
      onClick: ({ key }) => { close(); onChoose(key); }, onKeyDown: (event) => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); }
      } }}>
    <Button ref={trigger} type="text" className="homeTool" disabled={disabled} icon={icon} aria-label={label}
      aria-haspopup="menu" aria-expanded={open && !disabled}>{children}{value && <ChevronDown size={14} aria-hidden />}</Button>
  </Dropdown>;
}
