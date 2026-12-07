import { useContext, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Modal, Spin } from 'antd';
import { assistantApi } from '@host/api/assistant/conversations/requests';
import { episodesApi } from '@host/api/creation/writing/episodes';
import { ApiError, errorMessage } from '@host/api/http';
import { flushStandardProjectSessions } from '@host/features/creation/shared/sessions/registry';
import { WorkbenchSyncContext } from '@host/features/creation/workspace/sync/workbenchSync';
import type { AssistantOperation } from '@host/types/assistant/api';

type TextChange = { kind: string; id: string; field: string; before: string; after: string };
type ChangeRef = { kind: string; id: string; project_id: string; workspace_id: string;
  text_change: { fields: string[]; episode?: number; archive_id?: string; mode?: 'partial' | 'replace' } };
type Candidate = { values: { name: string; kind: 'character' | 'scene' | 'prop'; summary: string }; source: string };
const labels: Record<string, string> = {
  synopsis: '故事梗概', global_outline: '全局大纲', outline: '大纲', script: '正文', description: '主体描述',
};

export function CreativeResult({ operation, readOnly }: { operation: AssistantOperation; readOnly?: boolean }) {
  const sync = useContext(WorkbenchSyncContext);
  const undoKeys = useRef(new Map<string, string>());
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [view, setView] = useState<{ title: string; original?: string; changes?: TextChange[]; candidates?: Candidate[] }>();
  const [undone, setUndone] = useState<string[]>([]);
  const [adopted, setAdopted] = useState(false);
  const [selection, setSelection] = useState<number[]>([]);
  const refs = (operation.result_refs ?? []).filter((item): item is Record<string, unknown> & ChangeRef =>
    !!item.text_change && typeof item.id === 'string');
  const proposing = operation.tool_name === 'runtime__propose_subjects';

  async function perform(action: string, work: () => Promise<void>) {
    if (busy) return;
    setBusy(action); setError('');
    try { await work(); } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(''); }
  }
  function inspect(ref: ChangeRef, label: string) {
    const archiveId = ref.text_change.archive_id;
    setView({ title: archiveId ? `${label} · 原稿` : `${label} · 改动` });
    void perform('inspect', async () => {
      if (archiveId) {
        const revision = await episodesApi.scriptRevision(ref.project_id, ref.workspace_id, ref.id, archiveId);
        setView(current => current && { ...current, original: revision.before_content });
      } else {
        const { result } = await assistantApi.operation(operation.id);
        const changes = (result?.text_changes as TextChange[] | undefined)?.filter(item => item.kind === ref.kind && item.id === ref.id) ?? [];
        setView(current => current && { ...current, changes });
      }
    });
  }
  function undo(ref: ChangeRef) {
    void perform('undo', async () => {
      if (!(await flushStandardProjectSessions(ref.project_id, ref.workspace_id)))
        throw new ApiError('请先保存当前修改，再核对是否可撤销。', 'creative_undo_blocked');
      const preview = await assistantApi.undoPreview(operation.id);
      const item = preview.items.find(candidate => candidate.id === ref.id && candidate.kind === ref.kind);
      if (!item?.allowed) throw new ApiError(item?.reason ?? '当前内容不可撤销。', 'creative_undo_unavailable');
      const key = undoKeys.current.get(item.key) ?? crypto.randomUUID();
      undoKeys.current.set(item.key, key);
      const response = await assistantApi.undo(operation.id, preview.preview_hash, [item.key],
        key);
      if (response.workbench_change) sync?.receive(response.workbench_change);
      setUndone(current => [...current, `${ref.kind}:${ref.id}`]);
      undoKeys.current.delete(item.key);
    });
  }
  function inspectCandidates() {
    setView({ title: '主体候选' }); setSelection([]);
    void perform('inspect', async () => {
      const { result } = await assistantApi.operation(operation.id);
      setAdopted(!!result?.adoption);
      setView(current => current && { ...current, candidates: (result?.candidates as Candidate[] | undefined) ?? [] });
    });
  }
  return <div className="creativeResult">
    {proposing && <div className="creativeResultRow"><span>{adopted ? '已加入主体库' : '已整理主体候选'}</span>
      <Button type="link" size="small" disabled={!!busy} onClick={inspectCandidates}>查看候选</Button></div>}
    {refs.map(ref => {
      const key = `${ref.kind}:${ref.id}`;
      const { archive_id: archiveId, fields, episode, mode } = ref.text_change;
      const name = `${episode ? `第 ${episode} 集` : ''}${fields.map(field => labels[field] ?? field).join('、')}`;
      const wasUndone = undone.includes(key) || operation.undo_receipts?.some(receipt => receipt.selected_keys.includes(key));
      const summary = wasUndone ? `已撤销${name}` : archiveId ? `已重写${name}，原稿已归档` : mode === 'partial' ? `已局部修改${name}` : `已保存${name}`;
      return <div className="creativeResultRow" key={key}>
        <span>{summary}</span>
        <Button type="link" size="small" disabled={!!busy} onClick={() => inspect(ref, name)}>{archiveId ? '查看原稿' : '查看改动'}</Button>
        {!wasUndone && !readOnly && <Button type="link" size="small" disabled={!!busy} onClick={() => undo(ref)}>撤销</Button>}
      </div>;
    })}
    {error && !view && <span className="ai-assistant-error" role="alert">{error}</span>}
    <Modal title={view?.title} open={!!view} width={640} rootClassName="standard-creation-dialog standard-assistant-dialog"
      onCancel={() => setView(undefined)} destroyOnHidden
      footer={view?.candidates?.length && !adopted && !readOnly ? [
        <Button key="cancel" onClick={() => setView(undefined)}>取消</Button>,
        <Button key="adopt" type="primary" disabled={!selection.length} loading={busy === 'adopt'} onClick={() =>
          void perform('adopt', async () => {
            const { workbench_change } = await assistantApi.adoptSubjects(operation.id, selection);
            if (workbench_change) sync?.receive(workbench_change);
            setAdopted(true); setView(undefined);
          })}>加入主体库（{selection.length}）</Button>,
      ] : null}>
      {error && <Alert showIcon type="error" message={error} />}
      {busy === 'inspect' && <Spin />}
      {view?.original !== undefined && <pre className="creativeResultText">{view.original}</pre>}
      {view?.changes?.map(change => <section key={change.field} aria-label={labels[change.field]}>
        <strong>{labels[change.field]}</strong><div className="creativeResultDiff">
          <div><span>修改前</span><pre className="creativeResultText">{change.before || '（空白）'}</pre></div>
          <div><span>修改后</span><pre className="creativeResultText">{change.after}</pre></div>
        </div>
      </section>)}
      {view?.candidates?.length === 0 && <p>没有新的主体候选。</p>}
      {!!view?.candidates?.length && <Checkbox.Group value={selection} disabled={adopted || readOnly || !!busy}
        onChange={setSelection} className="creativeResultCandidates">
        {view.candidates.map(({ values, source }, index) => <Checkbox value={index} key={index}>
          <strong>{{ character: '角色', scene: '场景', prop: '道具' }[values.kind]} · {values.name}</strong>
          {values.summary && <p>{values.summary}</p>}<small>{source}</small>
        </Checkbox>)}
      </Checkbox.Group>}
    </Modal>
  </div>;
}
