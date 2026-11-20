import {
  audienceAges,
  audienceGenders,
  briefAspects,
  briefEndings,
  briefFormats,
  briefGenres,
  briefLanguages,
  briefOrigins,
  briefStyles,
  briefTones,
  episodeMinutes,
  episodePresets,
} from '@host/features/creation/writing/brief/briefOptions';
import { ChipRow, ChoiceRow, FieldRow } from '@host/features/creation/writing/brief/briefFields';
import { SourceTextDialog } from '@host/features/creation/writing/brief/sourceTextDialog';
import { scriptCharacterCount } from '@host/features/creation/writing/editor/script-selection';
import { Icon } from '@host/shared/ui/Icon';
import type { BriefOrigin, ProjectBrief } from '@host/types/creation/writing/brief/ProjectBrief';
import { Button, InputNumber } from 'antd';
import { useState, type ReactNode } from 'react';
import './brief.css';

const minuteOptions = episodeMinutes.map((value) => ({ id: String(value), label: `${value} 秒` }));
const episodeOptions = episodePresets.map((value) => ({ id: String(value), label: `${value} 集` }));

export function BriefPage({
  mode,
  brief,
  dirty,
  onChange,
  onEdit,
  onCancel,
  onApply,
  applyLabel,
  readOnly,
}: {
  mode: 'draft' | 'view';
  brief: ProjectBrief;
  dirty: boolean;
  onChange: (brief: ProjectBrief) => void;
  onEdit: () => void;
  onCancel?: () => void;
  onApply: () => void;
  applyLabel: string;
  readOnly?: boolean;
}) {
  const [source, setSource] = useState<'novel' | 'script' | null>(null);
  const editing = mode === 'draft' && !readOnly;
  const patch = (next: Partial<ProjectBrief>) => onChange({ ...brief, ...next });

  return (
    <div className="wbBrief">
      <header className="wbBriefHead">
        <h1>选题</h1>
        {editing ? (
          onCancel && (
            <Button type="text" onClick={onCancel}>
              返回
            </Button>
          )
        ) : (
          <Button type="text" onClick={onEdit}>
            编辑
          </Button>
        )}
      </header>
      <div className="wbBriefBody">
        <section className="wbSection">
          <h2>从哪开始</h2>
          {editing ? (
            <>
              <ChoiceRow
                size="large"
                options={briefOrigins}
                value={brief.origin}
                onChange={(origin) => patch({ origin })}
              />
              <OriginSource
                origin={brief.origin}
                brief={brief}
                onLoad={(kind) => setSource(kind)}
                onText={(text) => patch({ sourceText: text })}
              />
            </>
          ) : (
            <Value>{originSummary(brief)}</Value>
          )}
        </section>

        <section className="wbSection">
          <h2>形式与规模</h2>
          <FieldRow label="形式">
            {editing ? (
              <ChoiceRow
                options={briefFormats}
                value={brief.format}
                onChange={(format) =>
                  patch({
                    format,
                    episodes: format === 'single' ? 1 : brief.episodes > 1 ? brief.episodes : 24,
                  })
                }
              />
            ) : (
              <Value>{brief.format === 'single' ? '单集' : `剧集 · ${brief.episodes} 集`}</Value>
            )}
          </FieldRow>
          {editing && brief.format === 'series' && (
            <FieldRow label="集数">
              <div className="wbScale">
                <ChoiceRow
                  options={episodeOptions}
                  value={String(brief.episodes)}
                  onChange={(value) => patch({ episodes: Number(value) })}
                />
                <InputNumber
                  aria-label="集数"
                  min={2}
                  max={200}
                  suffix="集"
                  value={brief.episodes}
                  onChange={(value) => patch({ episodes: value ?? 2 })}
                />
              </div>
            </FieldRow>
          )}
          <FieldRow label="单集时长">
            {editing ? (
              <ChoiceRow
                options={minuteOptions}
                value={String(brief.minutesPerEpisode)}
                onChange={(value) => patch({ minutesPerEpisode: Number(value) })}
              />
            ) : (
              <Value>{brief.minutesPerEpisode} 秒</Value>
            )}
          </FieldRow>
          <FieldRow label="画幅">
            {editing ? (
              <ChoiceRow options={briefAspects} value={brief.aspect} onChange={(aspect) => patch({ aspect })} />
            ) : (
              <Value>{briefAspects.find((item) => item.id === brief.aspect)?.label}</Value>
            )}
          </FieldRow>
        </section>

        <section className="wbSection">
          <h2>定位</h2>
          <FieldRow label="题材">
            {editing ? (
              <ChipRow
                options={briefGenres}
                max={1}
                value={brief.genre ? [brief.genre] : []}
                onChange={(next) => patch({ genre: next.at(-1) ?? '' })}
              />
            ) : (
              <Value>{brief.genre || '未选'}</Value>
            )}
          </FieldRow>
          <FieldRow label="受众">
            {editing ? (
              <div className="wbScale">
                <ChipRow
                  options={audienceGenders}
                  max={1}
                  value={[brief.audienceGender]}
                  onChange={(next) => patch({ audienceGender: next.at(-1) ?? '不限' })}
                />
                <ChipRow
                  options={audienceAges}
                  max={1}
                  value={[brief.audienceAge]}
                  onChange={(next) => patch({ audienceAge: next.at(-1) ?? '青年' })}
                />
              </div>
            ) : (
              <Value>
                {brief.audienceGender} · {brief.audienceAge}
              </Value>
            )}
          </FieldRow>
          <FieldRow label="调性">
            {editing ? (
              <ChipRow
                options={briefTones}
                max={1}
                value={brief.tone ? [brief.tone] : []}
                onChange={(next) => patch({ tone: next.at(-1) ?? '' })}
              />
            ) : (
              <Value>{brief.tone || '未选'}</Value>
            )}
          </FieldRow>
          <FieldRow label="结局">
            {editing ? (
              <ChoiceRow options={briefEndings} value={brief.ending} onChange={(ending) => patch({ ending })} />
            ) : (
              <Value>{briefEndings.find((item) => item.id === brief.ending)?.label}</Value>
            )}
          </FieldRow>
          <FieldRow label="语言">
            {editing ? (
              <ChoiceRow options={briefLanguages} value={brief.language} onChange={(language) => patch({ language })} />
            ) : (
              <Value>{briefLanguages.find((item) => item.id === brief.language)?.label}</Value>
            )}
          </FieldRow>
          <FieldRow label="画风">
            {editing ? (
              <ChipRow
                options={briefStyles}
                max={1}
                value={[brief.style]}
                onChange={(next) => patch({ style: next.at(-1) ?? briefStyles[0] })}
              />
            ) : (
              <Value>{brief.style}</Value>
            )}
          </FieldRow>
        </section>

        <section className="wbSection">
          <h2>创作方向</h2>
          {editing ? (
            <textarea
              className="wbDirection"
              aria-label="创作方向"
              maxLength={1200}
              placeholder="这部剧要做成什么样，可以不填"
              value={brief.direction}
              onChange={(event) => patch({ direction: event.target.value })}
            />
          ) : (
            <p className="wbDirectionView">{brief.direction || '未填写'}</p>
          )}
        </section>
      </div>

      {editing && (
        <footer className="wbBriefFoot">
          <span className="wbBriefPending">{dirty && applyLabel ? '修改未生效' : ''}</span>
          <Button type="primary" disabled={!dirty} onClick={onApply}>
            {applyLabel}
          </Button>
        </footer>
      )}

      {source && (
        <SourceTextDialog
          title={source === 'novel' ? '载入小说' : '载入剧本'}
          fieldLabel={source === 'novel' ? '小说原文' : '剧本正文'}
          placeholder={source === 'novel' ? '粘贴小说正文，或导入文件' : '粘贴剧本正文，或导入文件'}
          value={brief.sourceText}
          onClose={() => setSource(null)}
          onConfirm={(text) => {
            patch({ sourceText: text });
            setSource(null);
          }}
        />
      )}
    </div>
  );
}

function originSummary(brief: ProjectBrief): string {
  const label = briefOrigins.find((item) => item.id === brief.origin)?.label ?? '';
  const count = scriptCharacterCount(brief.sourceText);
  if (brief.origin === 'original') return label;
  return `${label} · ${count ? `${count.toLocaleString()} 字` : '未载入内容'}`;
}

function OriginSource({
  origin,
  brief,
  onLoad,
  onText,
}: {
  origin: BriefOrigin;
  brief: ProjectBrief;
  onLoad: (kind: 'novel' | 'script') => void;
  onText: (text: string) => void;
}) {
  if (origin === 'original') return null;
  const count = scriptCharacterCount(brief.sourceText);
  if (origin === 'outline')
    return (
      <textarea
        className="wbOriginText"
        aria-label="已有大纲"
        spellCheck={false}
        value={brief.sourceText}
        placeholder="粘贴大纲正文"
        onChange={(event) => onText(event.target.value)}
      />
    );
  return (
    <div className="wbOriginAction">
      <Button icon={<Icon name="library" size={16} />} onClick={() => onLoad(origin)}>
        {count ? '重新载入' : origin === 'novel' ? '载入小说' : '载入剧本'}
      </Button>
      {count > 0 && <span className="wbOriginMeta">{count.toLocaleString()} 字</span>}
    </div>
  );
}

function Value({ children }: { children: ReactNode }) {
  return <span className="wbValue">{children}</span>;
}
