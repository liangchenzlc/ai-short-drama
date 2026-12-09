import { BusyButton } from '@host/shared/ui/busyButton';
import { ApiError, errorMessage } from '@host/api/http';
import { DramaFields } from '@host/features/creation/writing/brief/dramaFields';
import { documentOrigin, dramaFormValues, dramaOrigins, validSeriesCount, type DramaForm } from '@host/features/creation/writing/brief/dramaSettings';
import { SourceTextDialog } from '@host/features/creation/writing/brief/sourceTextDialog';
import { scriptCharacterCount } from '@host/features/creation/writing/editor/script-selection';
import type { WorkspaceSettingsPatch, WorkspaceSettingsRead } from '@host/types/creation/writing/settings';
import { Alert, Button } from 'antd';
import { Upload } from 'lucide-react';
import { useEffect, useState } from 'react';

type Edit = { base: WorkspaceSettingsRead; values: DramaForm; pendingText?: string };

function edits(base: WorkspaceSettingsRead, values: DramaForm): Partial<DramaForm> {
  const original = dramaFormValues(base);
  const changes: Partial<DramaForm> = Object.fromEntries((Object.keys(values) as (keyof DramaForm)[]).filter(key => values[key] !== original[key]).map(key => [key, values[key]]));
  if (changes.origin && documentOrigin(changes.origin)) changes.source_text = values.source_text;
  return changes;
}

export function SetupPage({ settings, active, save, read, onDirtyChange, onSaved, onCancel }: {
  settings: WorkspaceSettingsRead; active: boolean; save: (patch: WorkspaceSettingsPatch) => Promise<WorkspaceSettingsRead>;
  read: () => Promise<WorkspaceSettingsRead>; onDirtyChange: (dirty: boolean) => void; onSaved: () => void; onCancel: () => void;
}) {
  const [edit, setEdit] = useState<Edit | null>(null);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [operation, setOperation] = useState<'save' | 'read' | null>(null), [stale, setStale] = useState(false), [error, setError] = useState('');
  const busy = operation !== null;
  const base = edit?.base ?? settings, values = edit?.values ?? dramaFormValues(settings);
  const changes = edits(base, values), conflict = !!edit && (stale || base.row_version !== settings.row_version);
  const remote = dramaFormValues(settings), original = dramaFormValues(base);
  const labels = { origin: '创作方式', source_text: '正文', format: '剧集', planned_episode_count: '集数', aspect_ratio: '画幅', visual_style: '风格' };
  function retainedFields(latest: DramaForm) {
    const fields = { ...changes };
    if ('format' in changes || 'planned_episode_count' in changes) Object.assign(fields, { format: values.format, planned_episode_count: values.planned_episode_count });
    if ('source_text' in changes || edit?.pendingText !== undefined) {
      fields.origin = values.origin;
      if (latest.origin !== values.origin) fields.source_text = values.source_text;
    }
    return fields;
  }
  const local = retainedFields(remote);
  if (edit?.pendingText !== undefined) local.source_text = edit.pendingText;
  const overlap = (Object.keys(labels) as (keyof DramaForm)[]).filter(key => key in local && original[key] !== remote[key] && local[key] !== remote[key]).map(key => labels[key]);
  const source = documentOrigin(values.origin) ? dramaOrigins[values.origin] : null;
  useEffect(() => setSourceOpen(false), [values.origin]);
  const countInvalid = ('planned_episode_count' in changes || 'format' in changes) && values.format === 'series' && !validSeriesCount(values.planned_episode_count);
  const canSave = !!edit && !!values.origin && (!source || !!values.source_text.trim()) && !countInvalid && !conflict && !sourceOpen;

  function update(next: DramaForm, pendingText?: string, baseline = base) {
    const dirty = Object.keys(edits(baseline, next)).length > 0 || pendingText !== undefined;
    setEdit(dirty ? { base: baseline, values: next, pendingText } : null);
    onDirtyChange(dirty); setError(''); if (!dirty) setStale(false);
  }
  async function reconcile(keep: boolean) {
    setOperation('read'); setError('');
    try {
      const latest = await read(), next = dramaFormValues(latest);
      if (stale && latest.row_version === base.row_version) { setError('尚未读到新版本，请重试。'); return; }
      if (keep) Object.assign(next, retainedFields(next));
      else setSourceOpen(false);
      update(next, keep ? edit?.pendingText : undefined, latest); setStale(false);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setOperation(null); }
  }
  async function submit() {
    if (!canSave || busy) return;
    setOperation('save'); setError('');
    try {
      await save({ ...changes, origin: changes.origin ?? undefined, planned_episode_count: changes.planned_episode_count ?? undefined, row_version: base.row_version });
      onSaved();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setStale(true); try { await read(); } catch (failure) { setError(errorMessage(failure)); }
      } else setError(errorMessage(cause));
    } finally { setOperation(null); }
  }
  const sourceSeed = values.origin !== base.origin && !values.source_text ? base.source_text : values.source_text;
  const notice = <>{conflict && <Alert type="warning" showIcon message="设置已被改动，请重新读取" description={overlap.length ? `保留修改将采用你填写的${overlap.join('、')}。` : undefined} action={<div className="writingConflictActions">
        <Button size="small" disabled={busy} onClick={() => void reconcile(false)}>重新读取</Button>
        <Button size="small" disabled={busy} onClick={() => void reconcile(true)}>保留我的修改</Button>
      </div>} />}{error && <Alert type="error" message={error} />}</>;
  return <div className="writingSetup" hidden={!active}>
    <header className="writingPageHeader"><h1>作品设置</h1><Button type="text" disabled={busy} onClick={onCancel}>返回</Button></header>
    <div className="writingSetupScroll"><div className="writingSetupContent">
      {!sourceOpen && notice}
      <DramaFields value={values} disabled={busy} onChange={change => update({ ...values, ...change, ...(change.origin && change.origin !== values.origin ? {
        source_text: documentOrigin(change.origin) && change.origin !== base.origin ? '' : base.source_text,
      } : {}) })}>
        {source && <div className="dramaSourceAction"><Button disabled={busy} icon={<Upload size={16} />} onClick={() => setSourceOpen(true)}>载入{source}</Button>
          <span>已载入 {scriptCharacterCount(values.source_text).toLocaleString()} 字</span></div>}
      </DramaFields>
      <div className="writingSetupFooter"><BusyButton type="primary" disabled={!canSave || busy} aria-label="保存" loading={operation === 'save'} onClick={() => void submit()}>保存</BusyButton></div>
    </div></div>
    {active && sourceOpen && source && <SourceTextDialog presentation="drawer" title={`载入${source}`} fieldLabel={`${source}正文`} placeholder={`粘贴${source}正文`}
      notice={notice} disabled={busy} value={values.source_text} editor={{ text: edit?.pendingText ?? sourceSeed, change: text => update(values, text === sourceSeed ? undefined : text) }}
      onConfirm={source_text => { update({ ...values, source_text }); setSourceOpen(false); }} onClose={() => { update(values); setSourceOpen(false); }} />}
  </div>;
}
