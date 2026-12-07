import { modeLabel } from '@host/features/skills/library/skill-model';
import type { AgentSkill } from '@host/types/assistant/engine';
import { Checkbox, ConfigProvider, Switch, Tooltip, type ThemeConfig } from 'antd';
import { AlertTriangle } from 'lucide-react';

type SkillCardProps = {
  item: AgentSkill;
  highlighted: boolean;
  selectionMode: boolean;
  selected: boolean;
  toggling: boolean;
  onOpen: (item: AgentSkill) => void;
  onToggleSelect: (id: string) => void;
  onToggleEnabled: (item: AgentSkill, enabled: boolean) => void;
};

const dangerCheckboxTheme: ThemeConfig = {
  components: {
    Checkbox: {
      colorPrimary: '#dc2626',
      colorPrimaryHover: '#ef4444',
      colorPrimaryBorder: '#f87171',
      colorBgContainer: '#141414',
      colorBorder: '#52525b',
      colorWhite: '#f5f5f5',
    },
  },
};

export function SkillCard({
  item,
  highlighted,
  selectionMode,
  selected,
  toggling,
  onOpen,
  onToggleSelect,
  onToggleEnabled,
}: SkillCardProps) {
  const cardClasses = [
    'skillCard',
    highlighted ? 'isHighlighted' : '',
    !item.enabled ? 'isDisabled' : '',
    selectionMode ? 'isSelecting' : '',
    selected ? 'isSelected' : '',
  ]
    .filter(Boolean)
    .join(' ');

  const handleCardClick = () => {
    if (selectionMode) {
      onToggleSelect(item.id);
    } else {
      onOpen(item);
    }
  };

  return (
    <article id={`skill-${item.id}`} className={cardClasses}>
      <button
        type="button"
        className="skillCardBody"
        aria-label={selectionMode ? `选择 ${item.name}` : `查看 ${item.name}`}
        aria-pressed={selectionMode ? selected : undefined}
        onClick={handleCardClick}
      >
        <div className="skillCardHeader">
          <h3 title={item.name}>{item.name}</h3>
          {!item.compatible && !selectionMode && (
            <Tooltip title={item.issues[0] || '此 Skill 暂不可用'}>
              <span className="skillCardWarning" aria-label="Skill 暂不可用">
                <AlertTriangle size={14} />
              </span>
            </Tooltip>
          )}
        </div>
        <p className="skillCardDesc">
          {item.compatible ? item.description : item.issues[0] || '此 Skill 暂不可用'}
        </p>
        <span className="skillCardMode">{modeLabel(item.modes)}</span>
      </button>

      {selectionMode ? (
        <span className="skillCardCheck" aria-hidden="true">
          <ConfigProvider theme={dangerCheckboxTheme}>
            <Checkbox checked={selected} tabIndex={-1} />
          </ConfigProvider>
        </span>
      ) : (
        <Switch
          className="skillCardSwitch"
          aria-label={`启用 ${item.name}`}
          checked={item.enabled}
          loading={toggling}
          disabled={toggling || (!item.enabled && !item.compatible)}
          onChange={(value) => onToggleEnabled(item, value)}
        />
      )}
    </article>
  );
}
