import { BusyButton } from '@host/shared/ui/busyButton';
import { errorMessage } from '@host/api/http';
import { skillsApi } from '@host/api/skills/catalog';
import { modeChoice, modeLabel, modeOptions, modeValues } from '@host/features/skills/library/skill-model';
import { SkillFileBrowser } from '@host/features/skills/resources/SkillFileBrowser';
import { Dialog } from '@host/shared/ui/Dialog';
import type { AgentSkill, AgentSkillDetail } from '@host/types/assistant/engine';
import type { SkillModeChoice } from '@host/types/skills/library/skill-model';
import { Button, Dropdown, Segmented, Skeleton, Switch, Tooltip, Typography } from 'antd';
import { AlertTriangle, Ellipsis } from 'lucide-react';
import { useEffect, useState } from 'react';

type SkillDetailDialogProps = {
  accountId: string;
  item: AgentSkill;
  toggling: boolean;
  updatingMode: boolean;
  exporting: boolean;
  onClose: () => void;
  onLoaded: (detail: AgentSkillDetail) => void;
  onUpdate: (detail: AgentSkillDetail) => void;
  onExport: (item: AgentSkill) => void;
  onDelete: (item: AgentSkill) => void;
  onEnabled: (item: AgentSkill, enabled: boolean) => void;
  onMode: (item: AgentSkill, modes: AgentSkill['modes']) => void;
};

export function SkillDetailDialog({
  accountId,
  item,
  toggling,
  updatingMode,
  exporting,
  onClose,
  onLoaded,
  onUpdate,
  onExport,
  onDelete,
  onEnabled,
  onMode,
}: SkillDetailDialogProps) {
  const [detail, setDetail] = useState<AgentSkillDetail | null>(null);
  const [issue, setIssue] = useState('');
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setIssue('');
    skillsApi
      .skill(item.id, controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return;
        setDetail(value);
        onLoaded(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setIssue(errorMessage(cause));
      });
    return () => controller.abort();
  }, [item.id, item.content_version, revision, onLoaded]);

  const current: AgentSkill = detail
    ? {
        ...detail,
        enabled: item.enabled,
        settings_version: item.settings_version,
        row_version: item.row_version,
        modes: item.modes,
      }
    : item;

  const ready = !!detail;

  return (
    <Dialog title={current.name} className="skillPreviewDialog skillDetailDialog" onClose={onClose}>
      <div className="skillPreviewSummary">
        <Typography.Paragraph
          className="skillPreviewPurpose"
          ellipsis={{
            rows: 2,
            expandable: 'collapsible',
            symbol: (expanded) => (expanded ? '收起' : '展开'),
          }}
        >
          {current.description}
        </Typography.Paragraph>
        <div className="skillDetailToolbar">
          <div className="skillModeControl">
            <span>适用范围</span>
            {item.builtin ? (
              <span className="skillModeReadonly">{modeLabel(current.modes)}</span>
            ) : (
              <Segmented
                aria-label="适用范围"
                value={modeChoice(current.modes)}
                options={modeOptions}
                disabled={!ready || updatingMode}
                onChange={(value) => onMode(current, modeValues(value as SkillModeChoice))}
              />
            )}
            {!current.compatible && (
              <Tooltip title={current.issues.join('；') || '此 Skill 暂不可用'}>
                <span className="skillStatusPill isWarning">
                  <AlertTriangle size={14} />
                  暂不可用
                </span>
              </Tooltip>
            )}
          </div>
          <div className="skillDetailActions">
            <Switch
              aria-label={`启用 ${current.name}`}
              checked={current.enabled}
              loading={toggling}
              disabled={!ready || toggling || (!current.enabled && !current.compatible)}
              onChange={(value) => onEnabled(current, value)}
            />
            {item.builtin ? (
              <BusyButton disabled={!ready} loading={exporting} onClick={() => onExport(current)}>
                导出 ZIP
              </BusyButton>
            ) : (
              <>
                <Button
                  type="primary"
                  disabled={!ready || updatingMode}
                  onClick={() =>
                    detail &&
                    onUpdate({
                      ...detail,
                      enabled: current.enabled,
                      settings_version: current.settings_version,
                      row_version: current.row_version,
                      modes: current.modes,
                    })
                  }
                >
                  更新文件
                </Button>
                <Dropdown
                  trigger={['click']}
                  menu={{
                    items: [
                      { key: 'export', label: '导出 ZIP', disabled: exporting },
                      { key: 'delete', label: '删除', danger: true },
                    ],
                    onClick: ({ key }) => (key === 'export' ? onExport(current) : onDelete(current)),
                  }}
                >
                  <Button aria-label="更多 Skill 操作" icon={<Ellipsis size={16} />} disabled={!ready} />
                </Dropdown>
              </>
            )}
          </div>
        </div>
      </div>

      {issue ? (
        <div className="skillFileState" role="alert">
          <p>读取失败：{issue}</p>
          <Button onClick={() => setRevision((value) => value + 1)}>重试</Button>
        </div>
      ) : !detail ? (
        <div className="skillFileState" role="status" aria-label="正在读取 Skill">
          <Skeleton active paragraph={{ rows: 6 }} />
        </div>
      ) : (
        <SkillFileBrowser
          identity={`${accountId}:${detail.id}:${detail.content_version}`}
          skillId={detail.id}
          instructions={detail.instructions}
          sourceMarkdown={detail.source_markdown}
          defaultView="preview"
          resources={detail.resources.map((resource) => ({
            ...resource,
            content: null,
            origin_version: detail.content_version,
          }))}
        />
      )}
    </Dialog>
  );
}
