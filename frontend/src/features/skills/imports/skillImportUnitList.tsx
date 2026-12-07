import type { AgentSkillContent, AgentSkillDetail } from '@host/types/assistant/engine';
import { Checkbox, Tooltip } from 'antd';
import { AlertTriangle, Check } from 'lucide-react';

export interface PreviewUnitState {
  relativeRoot: string;
  draft: AgentSkillContent | null;
  tagsProvided: boolean;
  selected: boolean;
  issues: string[];
  modeIssues: Record<string, string[]>;
  receipt: AgentSkillDetail | null;
  error: string;
}

type SkillImportUnitListProps = {
  units: PreviewUnitState[];
  activeRoot: string;
  replacing: boolean;
  busy: boolean;
  getIssues: (unit: PreviewUnitState) => string[];
  onToggleAll: (checked: boolean) => void;
  onToggleUnit: (root: string, checked: boolean) => void;
  onActivate: (root: string) => void;
};

export function SkillImportUnitList({
  units,
  activeRoot,
  replacing,
  busy,
  getIssues,
  onToggleAll,
  onToggleUnit,
  onActivate,
}: SkillImportUnitListProps) {
  const selectable = units.filter((unit) => !!unit.draft && !unit.receipt && getIssues(unit).length === 0);
  const allChecked = selectable.length > 0 && selectable.every((unit) => unit.selected);
  const someChecked = selectable.some((unit) => unit.selected) && !allChecked;

  return (
    <aside className="skillUnitList" aria-label="Skill 单元选择">
      <div className="skillUnitToolbar">
        <span>{units.length} 个单元</span>
        {!replacing && (
          <Checkbox
            aria-label="选入全部可用单元"
            checked={allChecked}
            indeterminate={someChecked}
            disabled={busy || selectable.length === 0}
            onChange={(event) => onToggleAll(event.target.checked)}
          >
            全选
          </Checkbox>
        )}
      </div>
      <div className="skillUnitRows">
        {units.map((unit) => {
          const issues = getIssues(unit);
          const hasProblem = !!unit.error || issues.length > 0 || !unit.draft;
          const isCurrent = activeRoot === unit.relativeRoot;
          const canSelect = !!unit.draft && !unit.receipt && issues.length === 0;
          const problemTip = [unit.error, ...issues].filter(Boolean).join('；');

          return (
            <div key={unit.relativeRoot} className={`skillUnitRow${isCurrent ? ' isSelected' : ''}`}>
              <Checkbox
                aria-label={`选入 ${unit.draft?.name ?? unit.relativeRoot}`}
                checked={unit.selected}
                disabled={busy || !canSelect}
                onChange={(event) => onToggleUnit(unit.relativeRoot, event.target.checked)}
              />
              <button
                type="button"
                className="skillUnitButton"
                disabled={busy}
                aria-current={isCurrent ? 'true' : undefined}
                onClick={() => onActivate(unit.relativeRoot)}
              >
                <span className="skillUnitName">{unit.draft?.name ?? unit.relativeRoot}</span>
                <span className="skillUnitPath" title={unit.relativeRoot}>
                  {unit.relativeRoot}
                </span>
                {unit.receipt ? (
                  <span className="skillUnitStatus isSaved">
                    <Check size={12} />
                    已保存
                  </span>
                ) : (
                  hasProblem && (
                    <Tooltip title={problemTip || '单元无法导入'}>
                      <span className="skillUnitStatus isIssue">
                        <AlertTriangle size={12} />
                        需要处理
                      </span>
                    </Tooltip>
                  )
                )}
              </button>
            </div>
          );
        })}
      </div>
    </aside>
  );
}
