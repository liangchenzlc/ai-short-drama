import { BusyButton } from '@host/shared/ui/busyButton';
import { ApiError, errorMessage } from '@host/api/http';
import { skillsApi } from '@host/api/skills/catalog';
import { SkillImportDropzone } from '@host/features/skills/imports/skillImportDropzone';
import { SkillImportUnitList, type PreviewUnitState } from '@host/features/skills/imports/skillImportUnitList';
import {
  computePackageChanges,
  hasExplicitModes,
  modeChoice,
  modeOptions,
  modeValues,
} from '@host/features/skills/library/skill-model';
import { SkillFileBrowser } from '@host/features/skills/resources/SkillFileBrowser';
import { Dialog } from '@host/shared/ui/Dialog';
import { useStudioMessage } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AgentSkillContent, AgentSkillDetail } from '@host/types/assistant/engine';
import type { SkillModeChoice, SkillPackageChanges } from '@host/types/skills/library/skill-model';
import { Button, Popover, Segmented, Skeleton, Typography } from 'antd';
import { AlertTriangle, ArrowLeft, FileDiff, FileWarning } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

type SkillImportDialogProps = {
  accountId: string;
  target: AgentSkillDetail | null;
  onCompleted: (saved: AgentSkillDetail[]) => void;
  onClose: () => void;
};

type ImportPreviewState = {
  key: string;
  filename: string;
  ignoredPaths: string[];
  activeRoot: string;
  units: PreviewUnitState[];
};

const maxImportBytes = 8 * 1048576;
const maxImportFiles = 512;

function getUnitIssues(unit: PreviewUnitState): string[] {
  const modes = unit.draft?.modes ?? ['standard', 'infinite_canvas'];
  return [...unit.issues, ...(unit.modeIssues[modeChoice(modes)] ?? [])];
}

function splitSkillDirectory(files: File[]) {
  const roots = new Set(
    files
      .filter((file) => file.name === 'SKILL.md')
      .map((file) => file.webkitRelativePath.normalize('NFC').slice(0, -'/SKILL.md'.length)),
  );
  const entries: File[] = [];
  const ignored: string[] = [];
  for (const file of files) {
    const path = file.webkitRelativePath.normalize('NFC');
    const parent = path.split('/').slice(0, -1);
    while (parent.length && !roots.has(parent.join('/'))) parent.pop();
    if (parent.length) entries.push(file);
    else ignored.push(path);
  }
  return { entries, ignored };
}

export function SkillImportDialog({ accountId, target, onCompleted, onClose }: SkillImportDialogProps) {
  const [preview, setPreview] = useState<ImportPreviewState | null>(null);
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [changes, setChanges] = useState<SkillPackageChanges | null>(null);

  const fileInput = useRef<HTMLInputElement>(null);
  const directoryInput = useRef<HTMLInputElement>(null);
  const previewAbort = useRef<AbortController | null>(null);
  const live = useRef(true);
  const message = useStudioMessage();

  const replacing = !!target;
  const active = preview?.units.find((unit) => unit.relativeRoot === preview.activeRoot) ?? null;
  const activeDraft = active?.draft ?? null;
  const activeIssues = active ? getUnitIssues(active) : [];
  const selectedUnits = preview?.units.filter((unit) => unit.selected && !unit.receipt) ?? [];
  const savedUnits = preview?.units.filter((unit) => !!unit.receipt) ?? [];
  const activeChoice = modeChoice(activeDraft?.modes ?? ['standard', 'infinite_canvas']);

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      previewAbort.current?.abort();
    };
  }, []);

  useEffect(() => {
    const nodes = [fileInput.current, directoryInput.current];
    const stopCancel = (event: Event) => event.stopPropagation();
    for (const node of nodes) node?.addEventListener('cancel', stopCancel);
    return () => {
      for (const node of nodes) node?.removeEventListener('cancel', stopCancel);
    };
  }, []);

  useEffect(() => {
    let activeEffect = true;
    setChanges(null);
    if (target && activeDraft) {
      void computePackageChanges(target, activeDraft).then((result) => {
        if (activeEffect) setChanges(result);
      });
    }
    return () => {
      activeEffect = false;
    };
  }, [target, activeDraft]);

  async function handleChoose(files: File[], directory = false) {
    if (!files.length || submitting) return;
    const first = files[0];
    if (!directory && (!/\.(md|zip)$/i.test(first.name) || !first.size || first.size > maxImportBytes)) {
      message.error('请选择非空且不超过 8 MiB 的 Markdown 或 ZIP 文件');
      return;
    }
    const folder = directory ? splitSkillDirectory(files) : null;
    if (folder && !folder.entries.length) {
      message.error('所选文件夹未找到 SKILL.md');
      return;
    }
    if (
      folder &&
      (folder.entries.length > maxImportFiles ||
        folder.entries.reduce((total, item) => total + item.size, 0) > maxImportBytes)
    ) {
      message.error('Skill 文件合计不能超过 512 个文件或 8 MiB');
      return;
    }

    previewAbort.current?.abort();
    const controller = new AbortController();
    previewAbort.current = controller;
    setChecking(true);

    try {
      const result = folder
        ? await skillsApi.previewSkillDirectory(folder.entries, controller.signal)
        : await skillsApi.previewSkillImport(first, controller.signal);
      if (controller.signal.aborted || !live.current) return;

      const units: PreviewUnitState[] = result.units.map((unit, index) => {
        const draft: AgentSkillContent | null = unit.draft
          ? {
              ...unit.draft,
              modes:
                target && !hasExplicitModes(unit.draft.source_markdown)
                  ? target.modes
                  : (unit.draft.modes ?? ['standard', 'infinite_canvas']),
              enabled: target ? target.enabled : true,
              tags: target && !unit.tags_provided ? target.tags : (unit.draft.tags ?? []),
            }
          : null;

        const state: PreviewUnitState = {
          relativeRoot: unit.relative_root,
          draft,
          tagsProvided: unit.tags_provided,
          selected: false,
          issues: unit.issues,
          modeIssues: unit.mode_issues,
          receipt: null,
          error: '',
        };
        const valid = !!draft && getUnitIssues(state).length === 0;
        state.selected = valid && (!target || index === 0);
        return state;
      });

      const firstValid = units.find((unit) => unit.selected) ?? units[0];
      setPreview({
        key: crypto.randomUUID(),
        filename: result.filename,
        ignoredPaths: [...(folder?.ignored ?? []), ...result.ignored_paths],
        activeRoot: firstValid.relativeRoot,
        units,
      });
    } catch (cause) {
      if (!controller.signal.aborted && live.current) {
        message.error(errorMessage(cause));
      }
    } finally {
      if (!controller.signal.aborted && live.current) setChecking(false);
    }
  }

  function handleReset() {
    previewAbort.current?.abort();
    setPreview(null);
    setChanges(null);
  }

  function handleModeChange(value: SkillModeChoice) {
    if (!preview || !active || !active.draft) return;
    const nextModes = modeValues(value);
    setPreview({
      ...preview,
      units: preview.units.map((unit) =>
        unit.relativeRoot === active.relativeRoot && unit.draft
          ? { ...unit, draft: { ...unit.draft, modes: nextModes }, error: '' }
          : unit,
      ),
    });
  }

  function handleToggleAll(checked: boolean) {
    if (!preview) return;
    setPreview({
      ...preview,
      units: preview.units.map((unit) => ({
        ...unit,
        selected: unit.receipt ? unit.selected : !!unit.draft && getUnitIssues(unit).length === 0 && checked,
      })),
    });
  }

  function handleToggleUnit(root: string, checked: boolean) {
    if (!preview) return;
    setPreview({
      ...preview,
      activeRoot: root,
      units: preview.units.map((unit) => ({
        ...unit,
        selected: unit.relativeRoot === root ? checked : replacing ? false : unit.selected,
      })),
    });
  }

  async function handleSubmit() {
    if (!preview || submitting) return;
    const queue = replacing ? (active && active.selected && active.draft ? [active] : []) : selectedUnits;
    if (!queue.length || queue.some((unit) => !unit.draft || getUnitIssues(unit).length > 0)) return;

    if (
      replacing &&
      changes?.removed.length &&
      !(await confirmAction(`此次更新将移除：${changes.removed.join('、')}。历史任务将继续使用原版本。`, {
        title: '确认完整包替换',
        confirmText: '确认更新',
        danger: true,
      }))
    ) {
      return;
    }

    setSubmitting(true);
    const saved: AgentSkillDetail[] = [...savedUnits.map((unit) => unit.receipt!)];
    let firstError = '';
    let failedRoot: string | null = null;

    try {
      for (const unit of queue) {
        const draft = unit.draft!;
        try {
          let detail: AgentSkillDetail;
          if (target) {
            const { enabled: _enabled, ...content } = draft;
            if (!unit.tagsProvided) delete content.tags;
            detail = await skillsApi.updateSkill(target.id, {
              ...content,
              row_version: target.row_version!,
            });
          } else {
            detail = await skillsApi.createSkill(draft, crypto.randomUUID());
          }
          saved.push(detail);
          if (live.current) {
            setPreview((current) =>
              current
                ? {
                    ...current,
                    units: current.units.map((item) =>
                      item.relativeRoot === unit.relativeRoot
                        ? { ...item, receipt: detail, error: '', selected: false }
                        : item,
                    ),
                  }
                : null,
            );
          }
        } catch (cause) {
          const text =
            cause instanceof ApiError && cause.status === 409
              ? '该 Skill 已被更新，请关闭后重新打开详情再试'
              : errorMessage(cause);
          if (!firstError) {
            firstError = text;
            failedRoot = unit.relativeRoot;
          }
          if (live.current) {
            setPreview((current) =>
              current
                ? {
                    ...current,
                    units: current.units.map((item) =>
                      item.relativeRoot === unit.relativeRoot ? { ...item, error: text } : item,
                    ),
                  }
                : null,
            );
          }
        }
      }
    } finally {
      if (live.current) setSubmitting(false);
    }

    if (!live.current) return;

    if (!firstError) {
      onCompleted(saved);
      return;
    }

    message.error(firstError);
    if (failedRoot) {
      setPreview((current) => (current ? { ...current, activeRoot: failedRoot } : null));
    }
  }

  const canSubmit = replacing
    ? !!active?.selected && !!activeDraft && activeIssues.length === 0
    : selectedUnits.length > 0 && selectedUnits.every((unit) => !!unit.draft && getUnitIssues(unit).length === 0);

  const changePopoverContent = changes && (
    <div className="skillPopoverList">
      {changes.unchanged ? (
        <p>文件内容与当前版本完全一致</p>
      ) : (
        <>
          {changes.added.length > 0 && <p>新增：{changes.added.join('、')}</p>}
          {changes.changed.length > 0 && <p>修改：{changes.changed.join('、')}</p>}
          {changes.removed.length > 0 && <p className="isDangerText">移除：{changes.removed.join('、')}</p>}
        </>
      )}
    </div>
  );

  const ignoredPopoverContent = preview && preview.ignoredPaths.length > 0 && (
    <ul className="skillPopoverPaths">
      {preview.ignoredPaths.map((path) => (
        <li key={path}>{path}</li>
      ))}
    </ul>
  );

  const issuePopoverContent = (active?.error || activeIssues.length > 0) && (
    <div className="skillPopoverList">
      {active?.error && <p className="isDangerText">{active.error}</p>}
      {activeIssues.map((text) => (
        <p key={text}>{text}</p>
      ))}
    </div>
  );

  return (
    <Dialog
      title={target ? `更新「${target.name}」` : '导入 Skill'}
      className="skillPreviewDialog"
      canClose={!submitting && !checking}
      onClose={onClose}
    >
      <input
        ref={fileInput}
        type="file"
        accept=".md,.zip"
        hidden
        onChange={(event) => {
          void handleChoose(Array.from(event.target.files ?? []));
          event.target.value = '';
        }}
      />
      <input
        ref={directoryInput}
        type="file"
        multiple
        {...{ webkitdirectory: '' }}
        hidden
        onChange={(event) => {
          void handleChoose(Array.from(event.target.files ?? []), true);
          event.target.value = '';
        }}
      />

      {!preview && !checking && (
        <SkillImportDropzone
          replacing={replacing}
          onSelectFile={() => fileInput.current?.click()}
          onSelectDirectory={() => directoryInput.current?.click()}
          onDropFiles={(files) => void handleChoose(files)}
        />
      )}

      {checking && (
        <div className="skillFileState" role="status" aria-label="正在解析文件">
          <p>正在解析 Skill 文件…</p>
          <Skeleton active paragraph={{ rows: 5 }} />
        </div>
      )}

      {preview && !checking && (
        <div className={`skillImportCollection${preview.units.length > 1 ? ' isCollection' : ''}`}>
          {preview.units.length > 1 && (
            <SkillImportUnitList
              units={preview.units}
              activeRoot={preview.activeRoot}
              replacing={replacing}
              busy={submitting}
              getIssues={getUnitIssues}
              onToggleAll={handleToggleAll}
              onToggleUnit={handleToggleUnit}
              onActivate={(root) => setPreview((current) => (current ? { ...current, activeRoot: root } : null))}
            />
          )}

          <div className="skillUnitPreview">
            {active && (
              <div className="skillPreviewSummary">
                <div className="skillPreviewTitleRow">
                  <h3>{activeDraft?.name ?? active.relativeRoot}</h3>
                  <div className="skillPreviewBadges">
                    {changes && (
                      <Popover content={changePopoverContent} title="版本变更摘要" trigger="click" placement="bottomRight">
                        <button type="button" className="skillStatusPill">
                          <FileDiff size={14} />
                          {changes.unchanged
                            ? '内容无变化'
                            : `变更 ${changes.added.length + changes.changed.length + changes.removed.length} 项`}
                        </button>
                      </Popover>
                    )}
                    {preview.ignoredPaths.length > 0 && (
                      <Popover
                        content={ignoredPopoverContent}
                        title={`已跳过 ${preview.ignoredPaths.length} 个未归属文件`}
                        trigger="click"
                        placement="bottomRight"
                      >
                        <button type="button" className="skillStatusPill">
                          <FileWarning size={14} />
                          跳过 {preview.ignoredPaths.length} 个文件
                        </button>
                      </Popover>
                    )}
                    {(active.error || activeIssues.length > 0) && (
                      <Popover content={issuePopoverContent} title="需要处理的问题" trigger="click" placement="bottomRight">
                        <button type="button" className="skillStatusPill isWarning">
                          <AlertTriangle size={14} />
                          {(active.error ? 1 : 0) + activeIssues.length} 项需处理
                        </button>
                      </Popover>
                    )}
                  </div>
                </div>

                {activeDraft && (
                  <>
                    <Typography.Paragraph
                      className="skillPreviewPurpose"
                      ellipsis={{
                        rows: 2,
                        expandable: 'collapsible',
                        symbol: (expanded) => (expanded ? '收起' : '展开'),
                      }}
                    >
                      {activeDraft.description}
                    </Typography.Paragraph>
                    <div className="skillModeControl">
                      <span>适用范围</span>
                      <Segmented
                        aria-label="适用范围"
                        options={modeOptions}
                        value={activeChoice}
                        disabled={submitting || !!active.receipt}
                        onChange={(value) => handleModeChange(value as SkillModeChoice)}
                      />
                    </div>
                  </>
                )}
              </div>
            )}

            {activeDraft ? (
              <SkillFileBrowser
                identity={`${accountId}:${preview.key}:${active!.relativeRoot}`}
                instructions={activeDraft.instructions}
                sourceMarkdown={activeDraft.source_markdown}
                defaultView="preview"
                resources={(activeDraft.resources ?? []).map((resource) => ({
                  path: resource.path,
                  kind: resource.kind,
                  content: resource.content,
                  encoding: resource.encoding,
                }))}
              />
            ) : (
              <div className="skillFileState" role="alert">
                <p>{activeIssues.join('；') || '无法解析此单元，请修正后重新选择。'}</p>
              </div>
            )}
          </div>
        </div>
      )}

      <footer className="skillDialogFooter">
        {preview && (
          <Button icon={<ArrowLeft size={14} />} disabled={submitting || checking} onClick={handleReset}>
            重新选择
          </Button>
        )}
        <span className="skillFooterSpacer" />
        {preview && !replacing && preview.units.length > 1 && (
          <span className="skillImportCount" role="status">
            已选 {selectedUnits.length} / {preview.units.length}
          </span>
        )}
        <Button disabled={submitting || checking} onClick={onClose}>
          取消
        </Button>
        {preview && (
          <BusyButton type="primary" loading={submitting} disabled={checking || !canSubmit} onClick={() => void handleSubmit()}>
            {replacing
              ? '确认更新'
              : selectedUnits.length > 1
                ? `导入所选 (${selectedUnits.length})`
                : '确认导入'}
          </BusyButton>
        )}
      </footer>
    </Dialog>
  );
}
