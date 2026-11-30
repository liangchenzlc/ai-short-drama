import { ApiError, errorMessage } from '@host/api/http';
import { skillsApi } from '@host/api/skills/catalog';
import { createSkillDraft, downloadSkillText, skillContent } from '@host/features/skills/imports/skill-draft';
import { matchesSubmission, modeChoice, modeOptions, modeValues, packageChanges } from '@host/features/skills/library/skill-model';
import { SkillFileBrowser } from '@host/features/skills/resources/SkillFileBrowser';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AgentSkillDetail } from '@host/types/assistant/engine';
import type { SkillDraft, SkillImportSession } from '@host/types/skills/imports/skill-draft';
import type { SkillModeChoice } from '@host/types/skills/library/skill-model';
import { Button, Checkbox, Segmented, Skeleton, Typography } from 'antd';
import { Check, FolderOpen, Upload } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

type ImportUnit = SkillImportSession['units'][number];
const unitIssues = (unit: ImportUnit) => [
  ...unit.issues,
  ...(unit.mode_issues[modeChoice(unit.draft?.values.modes ?? ['standard', 'infinite_canvas'])] ?? []),
];

export function SkillImportDialog({
  accountId, target, restored, sameNames, storageIssue, onPersist, onSaved, onClose, onBusy, onDiscard,
}: {
  accountId: string;
  target: AgentSkillDetail | null;
  restored: SkillImportSession | null;
  sameNames: string[];
  storageIssue: string;
  onPersist: (draft: SkillImportSession, settled?: boolean) => Promise<boolean>;
  onSaved: (detail: AgentSkillDetail) => void;
  onClose: () => void;
  onBusy: (busy: boolean) => void;
  onDiscard: () => void;
}) {
  const [session, setSession] = useState(restored);
  const [issue, setIssue] = useState('');
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [latest, setLatest] = useState<AgentSkillDetail | null>(null);
  const [viewLatest, setViewLatest] = useState(false);
  const [changes, setChanges] = useState<Awaited<ReturnType<typeof packageChanges>> | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const directoryInput = useRef<HTMLInputElement>(null);
  const check = useRef<AbortController | null>(null);
  const live = useRef(true);
  const lock = useRef(false);
  const current = useRef(session);
  const active = session?.units.find((unit) => unit.relative_root === session.active_root);
  const draft = active?.draft;
  const base = draft?.base ?? target;
  const choice = modeChoice(draft?.values.modes ?? ['standard', 'infinite_canvas']);
  const issues = active ? unitIssues(active) : [];
  const selected = session?.units.filter((unit) => unit.selected && !unit.receipt) ?? [];
  const pending = session?.units.filter((unit) => unit.draft?.pending) ?? [];
  const savedCount = session?.units.filter((unit) => unit.receipt).length ?? 0;
  const replacing = !!target || !!session?.units.some((unit) => unit.draft?.base);

  useEffect(() => {
    live.current = true;
    return () => { live.current = false; check.current?.abort(); };
  }, []);
  useEffect(() => {
    const inputs = [input.current, directoryInput.current];
    const stopCancel = (event: Event) => event.stopPropagation();
    for (const node of inputs) node?.addEventListener('cancel', stopCancel);
    return () => { for (const node of inputs) node?.removeEventListener('cancel', stopCancel); };
  }, []);
  useEffect(() => {
    let live = true;
    setChanges(null);
    setLatest(null);
    setViewLatest(false);
    if (draft?.base && draft.imported && !active?.receipt) {
      void packageChanges(draft.base, skillContent(draft.values)).then((value) => {
        if (live) setChanges(value);
      }).catch((cause) => { if (live) setIssue(errorMessage(cause)); });
    }
    return () => { live = false; };
  }, [draft?.key, draft?.base, draft?.values, draft?.imported, active?.receipt]);

  function remember(value: SkillImportSession, settled = false) {
    current.current = value;
    if (live.current) setSession(value);
    return onPersist(value, settled);
  }
  function rememberUnit(root: string, change: Partial<ImportUnit>, settled = false) {
    const value = current.current!;
    return remember({ ...value, units: value.units.map((unit) => unit.relative_root === root ? { ...unit, ...change } : unit) }, settled);
  }
  function markBusy(value: boolean) {
    lock.current = value;
    if (live.current) { setBusy(value); onBusy(value); }
  }
  async function choose(files: File[], directory = false) {
    if (!files.length || lock.current || pending.length) return;
    const file = files[0];
    if (!directory && (!/\.(md|zip)$/i.test(file.name) || !file.size || file.size > 8 * 1048576)) {
      setIssue('请选择非空且不超过 8 MiB 的 Markdown 或 ZIP 文件');
      return;
    }
    const folder = directory ? splitSkillDirectory(files) : null;
    if (folder && !folder.entries.length) {
      setIssue('所选文件夹未找到 SKILL.md');
      return;
    }
    if (folder && (folder.entries.length > 512 || folder.entries.reduce((total, item) => total + item.size, 0) > 8 * 1048576)) {
      setIssue('Skill 文件合计不能超过 512 个文件或 8 MiB');
      return;
    }
    check.current?.abort();
    const controller = new AbortController();
    check.current = controller;
    setChecking(true);
    setIssue('');
    try {
      const result = folder
        ? await skillsApi.previewSkillDirectory(folder.entries, controller.signal)
        : await skillsApi.previewSkillImport(file, controller.signal);
      if (controller.signal.aborted || !live.current) return;
      const value: SkillImportSession = {
        schema_version: 1, key: crypto.randomUUID(), filename: result.filename,
        ignored_paths: [...(folder?.ignored ?? []), ...result.ignored_paths],
        active_root: result.units[0].relative_root,
        units: result.units.map((unit, index) => {
          const initial = unit.draft ? createSkillDraft(target ?? undefined, unit.draft) : null;
          if (initial) {
            initial.imported = true;
            initial.tags_provided = unit.tags_provided;
            initial.values.modes = target?.modes ?? initial.values.modes;
            initial.values.enabled = target?.enabled ?? true;
            if (target && !unit.tags_provided) initial.values.tags = target.tags;
          }
          return { relative_root: unit.relative_root, draft: initial,
            selected: !!initial && !unit.issues.length && (!target || index === 0),
            issues: unit.issues, mode_issues: unit.mode_issues, receipt: null, error: '' };
        }),
      };
      await remember(value);
    } catch (cause) {
      if (!controller.signal.aborted && live.current) setIssue(errorMessage(cause));
    } finally {
      if (!controller.signal.aborted && live.current) setChecking(false);
    }
  }
  async function accept(root: string, detail: AgentSkillDetail) {
    const unit = current.current!.units.find((unit) => unit.relative_root === root)!;
    const persisted = await rememberUnit(root, { receipt: detail, error: '', draft: { ...unit.draft!, pending: null, conflict: false } }, true);
    if (live.current) onSaved(detail);
    return persisted;
  }
  async function send(root: string, value: SkillDraft) {
    const pending = value.pending!;
    try {
      const { enabled: _enabled, ...content } = pending.body;
      const saved = value.base
        ? await skillsApi.updateSkill(value.base.id, { ...content, row_version: pending.row_version! })
        : await skillsApi.createSkill(pending.body, pending.key);
      return accept(root, saved);
    } catch (cause) {
      const conflict = cause instanceof ApiError && cause.status === 409;
      const unknown = !(cause instanceof ApiError) || !cause.status || cause.status === 408 || cause.status >= 500;
      if (unknown || (conflict && !value.base)) {
        return rememberUnit(root, { error: unknown ? '导入结果待核对' : errorMessage(cause) });
      }
      return rememberUnit(root, { draft: { ...value, pending: null, conflict }, error: errorMessage(cause) }, true);
    }
  }
  async function submit() {
    if (lock.current || !selected.length || selected.some((unit) => !unit.draft || unit.draft.pending || unit.draft.conflict || unitIssues(unit).length)) return;
    if (replacing && (!changes || !active?.selected)) return;
    if (changes?.removed.length && !(await confirmAction(`此次更新将移除：${changes.removed.join('、')}。历史任务继续使用原版本。`, {
      title: '确认完整包替换', confirmText: '确认更新', danger: true,
    }))) return;
    markBusy(true);
    setIssue('');
    try {
      for (const unit of selected) {
        const draft = unit.draft!;
        const body = skillContent(draft.values);
        if (draft.base && !draft.tags_provided) delete body.tags;
        const value = { ...draft, pending: { key: draft.key, body, row_version: draft.base?.row_version ?? null } };
        if (!(await rememberUnit(unit.relative_root, { draft: value, error: '' }))) break;
        if (!(await send(unit.relative_root, value))) break;
      }
    } catch (cause) { if (live.current) setIssue(errorMessage(cause)); }
    finally { markBusy(false); }
  }
  async function reconcile() {
    if (lock.current || !pending.length) return;
    markBusy(true);
    setIssue('');
    try {
      for (const unit of pending) {
        const value = unit.draft!;
        if (!value.base) {
          try {
            const receipt = await skillsApi.skillRequest(value.pending!.key);
            if (!(await accept(unit.relative_root, receipt))) break;
            continue;
          } catch (cause) { if (!(cause instanceof ApiError) || cause.status !== 404) throw cause; }
        } else {
          const server = await skillsApi.skill(value.base.id);
          if (await matchesSubmission(server, value.pending!.body)) {
            if (!(await accept(unit.relative_root, server))) break;
            continue;
          }
          if (server.row_version !== value.pending!.row_version) {
            await rememberUnit(unit.relative_root, { draft: { ...value, pending: null, conflict: true }, error: '当前版本与导入文件不同，请核对后继续' }, true);
            continue;
          }
        }
        if (!(await onPersist(current.current!))) break;
        if (!(await send(unit.relative_root, value))) break;
      }
    } catch (cause) { if (live.current) setIssue(`核对未完成：${errorMessage(cause)}`); }
    finally { markBusy(false); }
  }
  async function readLatest() {
    if (lock.current || !draft?.base) return;
    markBusy(true);
    try { const value = await skillsApi.skill(draft.base.id); if (live.current) setLatest(value); }
    catch (cause) { if (live.current) setIssue(errorMessage(cause)); }
    finally { markBusy(false); }
  }
  async function rebase() {
    if (!draft || !active || !latest || !(await confirmAction('已核对当前版本，将用导入的完整包替换它？', {
      title: '更新 Skill', confirmText: '按当前版本更新', danger: true,
    }))) return;
    await rememberUnit(active.relative_root, { draft: { ...draft, base: latest, conflict: false, pending: null }, error: '' }, true);
    setLatest(null);
    setIssue('');
    setViewLatest(false);
  }
  const shown = viewLatest && latest
    ? { instructions: latest.instructions, source_markdown: latest.source_markdown,
        resources: latest.resources.map((resource) => ({ ...resource, content: null, origin_version: latest.content_version })) }
    : draft?.values;

  return (
    <Dialog title={replacing ? '更新 Skill' : '导入 Skill'} className="skill-preview-dialog" canClose={!busy && !checking} onClose={onClose}>
      {(issue || storageIssue) && <StudioFeedback type="warning" persistent noticeKey="skill-import" message={storageIssue || issue} />}
      <input ref={input} type="file" accept=".md,.zip" hidden onChange={(event) => { void choose(Array.from(event.target.files ?? [])); event.target.value = ''; }} />
      <input ref={directoryInput} type="file" multiple {...{ webkitdirectory: '' }} hidden onChange={(event) => { void choose(Array.from(event.target.files ?? []), true); event.target.value = ''; }} />
      {!session && !checking && <div className="skill-import-drop" onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); void choose(Array.from(event.dataTransfer.files)); }}>
        <Upload size={28} /><p>选择或拖入 Markdown / ZIP 文件</p>
        <div className="skillImportChoices">
          <Button type="primary" onClick={() => input.current?.click()}>选择文件</Button>
          <Button icon={<FolderOpen size={16} />} onClick={() => directoryInput.current?.click()}>选择文件夹</Button>
        </div>
        <details><summary>格式要求</summary>
          <p>每个 SKILL.md 是独立单元，可选择导入。代码、HTML 和脚本仅按文本预览。</p>
          <p>主文件 64 KiB，单资源 256 KiB；每单元最多 64 文件、1 MiB。集合最多 32 单元、512 文件、8 MiB，选择文件夹时只计入 Skill 单元内的文件。</p>
        </details>
      </div>}
      {checking && <div className="skill-file-state" role="status"><p>正在检查文件…</p><Skeleton active /></div>}
      {session && !checking && <div className={`skillImportCollection ${session.units.length > 1 ? 'isCollection' : ''}`}>
        {session.units.length > 1 && <aside className="skillUnitList" aria-label="Skill 单元选择">
          <div className="skillUnitToolbar"><span>{session.units.length} 个单元</span>
            {!replacing && <Checkbox aria-label="选入全部可用单元" checked={session.units.every((unit) => !unit.draft || unitIssues(unit).length > 0 || unit.selected)} disabled={busy || !!pending.length}
              onChange={(event) => void remember({ ...session, units: session.units.map((unit) => ({ ...unit, selected: unit.receipt ? unit.selected : !!unit.draft && !unitIssues(unit).length && event.target.checked })) })}>全选</Checkbox>}
          </div>
          <div className="skillUnitRows">{session.units.map((unit) => <div key={unit.relative_root} className={`skillUnitRow ${session.active_root === unit.relative_root ? 'isSelected' : ''}`}>
            <Checkbox aria-label={`选入 ${unit.draft?.values.name ?? unit.relative_root}`} checked={unit.selected} disabled={busy || !!unit.receipt || !!unit.draft?.pending || !unit.draft || !!unitIssues(unit).length}
              onChange={(event) => void remember({ ...session, active_root: unit.relative_root, units: session.units.map((item) => ({ ...item, selected: item.relative_root === unit.relative_root ? event.target.checked : replacing ? false : item.selected })) })} />
            <button type="button" className="skillUnitButton" disabled={busy} aria-current={session.active_root === unit.relative_root ? 'true' : undefined} onClick={() => void remember({ ...session, active_root: unit.relative_root })}>
              <span className="skillUnitName">{unit.draft?.values.name ?? unit.relative_root}</span>
              <span className="skillUnitPath" title={unit.relative_root}>{unit.relative_root}</span>
              {unit.receipt ? <span className="skillUnitStatus isSaved"><Check size={12} />已保存</span> : (unit.error || unit.draft?.pending || unit.draft?.conflict || unitIssues(unit).length > 0) && <span className="skillUnitStatus isIssue">{unit.draft?.pending ? '待核对' : unit.draft?.conflict ? '版本冲突' : '需要处理'}</span>}
            </button>
          </div>)}</div>
        </aside>}
        <div className="skillUnitPreview">
          {session.ignored_paths.length > 0 && <details className="skillIgnoredPaths">
            <summary>已跳过 {session.ignored_paths.length} 个未归属文件</summary>
            <ul>{session.ignored_paths.map((path) => <li key={path}>{path}</li>)}</ul>
          </details>}
          {active && <div className="skill-preview-summary">
            <h3>{draft?.values.name ?? active.relative_root}</h3>
            {draft && <>
              <Typography.Paragraph className="skill-preview-purpose" ellipsis={{ rows: 2, expandable: 'collapsible', symbol: (expanded) => expanded ? '收起用途' : '展开用途' }}>{draft.values.description}</Typography.Paragraph>
              <div className="skill-mode-control"><span>适用范围</span><Segmented aria-label="适用范围" options={modeOptions} value={choice} disabled={busy || !!draft.pending || draft.conflict || !!active.receipt}
                onChange={(value) => void rememberUnit(active.relative_root, { draft: { ...draft, values: { ...draft.values, modes: modeValues(value as SkillModeChoice) } } })} /></div>
              {!base && !active.receipt && sameNames.includes(draft.values.name) && <p role="status">已有同名 Skill，将新增一份</p>}
            </>}
            {active.receipt && <p role="status">已保存「{active.receipt.name}」 · 版本 {active.receipt.content_version}</p>}
            {(active.error || issues.length > 0) && <div role="alert" className="skill-inline-issue">{active.error && <p>{active.error}</p>}{issues.map((value) => <p key={value}>{value}</p>)}</div>}
            {changes && <details className="skill-package-changes"><summary>查看变更</summary>
              {(['added', 'changed', 'removed'] as const).map((kind) => changes[kind].length > 0 && <p key={kind}>{{ added: '新增', changed: '修改', removed: '移除' }[kind]}：{changes[kind].join('、')}</p>)}
              {!changes.added.length && !changes.changed.length && !changes.removed.length && <p>文件内容未变化</p>}
            </details>}
            {latest && <div className="skill-conflict-options"><span>当前版本：{latest.name}</span>
              <Button size="small" onClick={() => setViewLatest((value) => !value)}>{viewLatest ? '查看导入文件' : '查看当前文件'}</Button>
              <Button size="small" disabled={busy} onClick={() => void rebase()}>按当前版本更新</Button>
            </div>}
          </div>}
          {shown && <SkillFileBrowser identity={`${accountId}:${draft!.key}:${viewLatest ? latest?.content_version : 'import'}`} skillId={viewLatest ? latest?.id : draft?.base?.id} instructions={shown.instructions} sourceMarkdown={shown.source_markdown} resources={shown.resources} />}
        </div>
      </div>}
      <footer className="skill-dialog-footer">
        {session && <><Button disabled={busy} onClick={() => downloadSkillText('skill-recovery.json', JSON.stringify(session, null, 2))}>下载记录</Button><Button danger disabled={busy} onClick={onDiscard}>清除记录</Button></>}
        <Button disabled={busy || checking || !!pending.length} onClick={() => input.current?.click()}>重新选择</Button>
        {session && <Button disabled={busy || checking || !!pending.length} icon={<FolderOpen size={16} />} onClick={() => directoryInput.current?.click()}>选择文件夹</Button>}
        <span className="skill-footer-spacer" />
        {session && <span className="skillImportCount" role="status">{savedCount ? `已保存 ${savedCount} / ${session.units.length}` : `已选 ${selected.length} / ${session.units.length}`}</span>}
        <Button disabled={busy || checking} onClick={onClose}>关闭</Button>
        {!!pending.length && <Button type="primary" loading={busy} onClick={() => void reconcile()}>核对导入结果</Button>}
        {draft?.conflict && <Button disabled={busy} onClick={() => void readLatest()}>读取当前版本</Button>}
        {storageIssue && session && <Button disabled={busy} onClick={() => void onPersist(session, true)}>重试保存记录</Button>}
        {session && <Button type="primary" loading={busy} disabled={checking || !selected.length || selected.some((unit) => !unit.draft || !!unit.draft.pending || unit.draft.conflict || unitIssues(unit).length > 0) || (replacing && (!changes || !active?.selected))} onClick={() => void submit()}>{replacing ? '确认更新' : `导入所选${selected.length ? ` (${selected.length})` : ''}`}</Button>}
      </footer>
    </Dialog>
  );
}

function splitSkillDirectory(files: File[]) {
  const roots = new Set(files.filter((file) => file.name === 'SKILL.md').map((file) =>
    file.webkitRelativePath.normalize('NFC').slice(0, -'/SKILL.md'.length),
  ));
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
