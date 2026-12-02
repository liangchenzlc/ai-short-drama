import type { DramaSettingsDraft } from '@host/types/creation/writing/settings';
import { useId, type ReactNode } from 'react';
import { dramaAspects, dramaFormats, dramaOrigins, dramaStyles, validSeriesCount } from './dramaSettings';
import './dramaFields.css';

export function DramaFields({ value, disabled = false, onChange, children }: {
  value: DramaSettingsDraft; disabled?: boolean; onChange: (patch: Partial<DramaSettingsDraft>) => void; children?: ReactNode;
}) {
  return <div className="dramaFields">
    <Choices label="创作方式" options={dramaOrigins} value={value.origin} disabled={disabled} onSelect={origin => onChange({ origin })}>{children}</Choices>
    <Choices label="剧集" options={dramaFormats} value={value.format} disabled={disabled}
      onSelect={format => onChange({ format, planned_episode_count: format === 'single' ? 1 : 24 })}>
      {value.format === 'series' && <label className="dramaEpisodeCount">集数<input type="number" min={2} max={100} step={1}
        value={value.planned_episode_count ?? ''} disabled={disabled} aria-invalid={!validSeriesCount(value.planned_episode_count)}
        onChange={event => onChange({ planned_episode_count: Number.isFinite(event.target.valueAsNumber) ? event.target.valueAsNumber : null })} /></label>}
    </Choices>
    <Choices label="画幅" options={dramaAspects} value={value.aspect_ratio} disabled={disabled} onSelect={aspect_ratio => onChange({ aspect_ratio })} />
    <Choices label="风格" options={Object.fromEntries(dramaStyles.map(style => [style, style || '无风格']))} value={value.visual_style} disabled={disabled}
      onSelect={visual_style => onChange({ visual_style })}>
      {!dramaStyles.includes(value.visual_style) && <span>{value.visual_style}</span>}
    </Choices>
  </div>;
}

function Choices<T extends string>({ label, options, value, disabled, onSelect, children }: {
  label: string; options: Record<T, string>; value: T | null; disabled: boolean; onSelect: (key: T) => void; children?: ReactNode;
}) {
  const name = useId();
  return <div className="dramaField"><span id={name} className="dramaFieldLabel">{label}</span>
    <div className="dramaFieldBody"><div className="dramaChoices" role="radiogroup" aria-labelledby={name}>
      {(Object.keys(options) as T[]).map(key => <label className="dramaChoice" key={key}>
        <input type="radio" name={name} checked={key === value} disabled={disabled} onChange={() => onSelect(key)} /><span>{options[key]}</span>
      </label>)}
    </div>{children}</div>
  </div>;
}
