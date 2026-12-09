import { BusyButton } from '@host/shared/ui/busyButton';
import { useContext, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Modal, Spin } from 'antd';
import { assistantApi } from '@host/api/assistant/conversations/requests';
import { episodesApi } from '@host/api/creation/writing/episodes';
import { ApiError, errorMessage } from '@host/api/http';
import { flushStandardProjectSessions } from '@host/features/creation/shared/sessions/registry';
import { WorkbenchSyncContext } from '@host/features/creation/workspace/sync/workbenchSync';
import type { AssistantOperation, AssistantUndoReceipt } from '@host/types/assistant/api';
import type { AssistantTraceBlock } from '@host/types/assistant/trace';
import { FilePenLine, Users } from 'lucide-react';

type TextChange = { kind: string; id: string; field: string; before: string; after: string };
type ChangeRef = {
  kind: string;
  id: string;
  project_id: string;
  workspace_id: string;
  text_change: { fields: string[]; episode?: number; archive_id?: string; mode?: 'partial' | 'replace' };
};
type Candidate = {
  values: { name: string; kind: 'character' | 'scene' | 'prop'; summary: string };
  source: string;
};
type OutcomeSource = {
  operationId: string;
  toolName: string;
  resultRefs: Record<string, unknown>[];
  undoReceipts: AssistantUndoReceipt[];
};

const labels: Record<string, string> = {
  synopsis: '故事梗概',
  global_outline: '全局大纲',
  outline: '大纲',
  script: '正文',
  description: '主体描述',
};

function toSources(
  blocks?: readonly AssistantTraceBlock[],
  operation?: AssistantOperation,
): OutcomeSource[] {
  if (blocks?.length) {
    return blocks
      .filter((item) => item.operation_id)
      .map((item) => ({
        operationId: item.operation_id!,
        toolName: item.tool_name ?? '',
        resultRefs: item.result_refs ?? [],
        undoReceipts: item.undo_receipts ?? [],
      }));
  }
  if (operation) {
    return [
      {
        operationId: operation.id,
        toolName: operation.tool_name,
        resultRefs: operation.result_refs ?? [],
        undoReceipts: operation.undo_receipts ?? [],
      },
    ];
  }
  return [];
}

export function CreativeResult({
  operation,
  blocks,
  readOnly,
}: {
  operation?: AssistantOperation;
  blocks?: readonly AssistantTraceBlock[];
  readOnly?: boolean;
}) {
  const sync = useContext(WorkbenchSyncContext);
  const undoKeys = useRef(new Map<string, string>());
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [view, setView] = useState<{
    title: string;
    operationId?: string;
    original?: string;
    changes?: TextChange[];
    candidates?: Candidate[];
  }>();
  const [undone, setUndone] = useState<string[]>([]);
  const [adoptedIds, setAdoptedIds] = useState<string[]>([]);
  const [selection, setSelection] = useState<number[]>([]);

  const sources = toSources(blocks, operation);
  const proposeSources = sources.filter((item) => item.toolName === 'runtime__propose_subjects');

  // Consolidate repeated edits on the same entity into the latest entry + edit count.
  const changeMap = new Map<
    string,
    { ref: ChangeRef; operationId: string; undoReceipts: AssistantUndoReceipt[]; count: number }
  >();
  for (const source of sources) {
    for (const raw of source.resultRefs) {
      if (!raw.text_change || typeof raw.id !== 'string') continue;
      const ref = raw as unknown as ChangeRef;
      const key = `${ref.kind}:${ref.id}`;
      const previous = changeMap.get(key);
      changeMap.set(key, {
        ref,
        operationId: source.operationId,
        undoReceipts: [...(previous?.undoReceipts ?? []), ...source.undoReceipts],
        count: (previous?.count ?? 0) + 1,
      });
    }
  }
  const changeEntries = [...changeMap.entries()];

  async function perform(action: string, work: () => Promise<void>) {
    if (busy) return;
    setBusy(action);
    setError('');
    try {
      await work();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy('');
    }
  }

  function inspect(operationId: string, ref: ChangeRef, label: string) {
    const archiveId = ref.text_change.archive_id;
    setView({ title: archiveId ? `${label} · 原稿` : `${label} · 改动`, operationId });
    void perform('inspect', async () => {
      if (archiveId) {
        const revision = await episodesApi.scriptRevision(
          ref.project_id,
          ref.workspace_id,
          ref.id,
          archiveId,
        );
        setView((current) => current && { ...current, original: revision.before_content });
      } else {
        const { result } = await assistantApi.operation(operationId);
        const changes =
          (result?.text_changes as TextChange[] | undefined)?.filter(
            (item) => item.kind === ref.kind && item.id === ref.id,
          ) ?? [];
        setView((current) => current && { ...current, changes });
      }
    });
  }

  function undo(operationId: string, ref: ChangeRef) {
    void perform('undo', async () => {
      if (!(await flushStandardProjectSessions(ref.project_id, ref.workspace_id))) {
        throw new ApiError('请先保存当前修改，再核对是否可撤销。', 'creative_undo_blocked');
      }
      const preview = await assistantApi.undoPreview(operationId);
      const item = preview.items.find(
        (candidate) => candidate.id === ref.id && candidate.kind === ref.kind,
      );
      if (!item?.allowed) {
        throw new ApiError(item?.reason ?? '当前内容不可撤销。', 'creative_undo_unavailable');
      }
      const key = undoKeys.current.get(item.key) ?? crypto.randomUUID();
      undoKeys.current.set(item.key, key);
      const response = await assistantApi.undo(operationId, preview.preview_hash, [item.key], key);
      if (response.workbench_change) sync?.receive(response.workbench_change);
      setUndone((current) => [...current, `${ref.kind}:${ref.id}`]);
      undoKeys.current.delete(item.key);
    });
  }

  function inspectCandidates(operationId: string) {
    setView({ title: '主体候选', operationId });
    setSelection([]);
    void perform('inspect', async () => {
      const { result } = await assistantApi.operation(operationId);
      if (result?.adoption) {
        setAdoptedIds((prev) => (prev.includes(operationId) ? prev : [...prev, operationId]));
      }
      setView(
        (current) =>
          current && {
            ...current,
            candidates: (result?.candidates as Candidate[] | undefined) ?? [],
          },
      );
    });
  }

  if (!proposeSources.length && !changeEntries.length) return null;

  const activeAdopted = view?.operationId ? adoptedIds.includes(view.operationId) : false;

  return (
    <div className="creativeResult">
      {proposeSources.map((source) => {
        const adopted = adoptedIds.includes(source.operationId);
        return (
          <div className="creativeResultRow" key={source.operationId}>
            <Users size={14} className="creativeResultIcon" aria-hidden="true" />
            <span className="creativeResultSummary">{adopted ? '已加入主体库' : '已整理主体候选'}</span>
            <div className="creativeResultActions">
              <Button
                type="link"
                size="small"
                disabled={!!busy}
                onClick={() => inspectCandidates(source.operationId)}
              >
                查看候选
              </Button>
            </div>
          </div>
        );
      })}
      {changeEntries.map(([key, { ref, operationId, undoReceipts, count }]) => {
        const { archive_id: archiveId, fields, episode, mode } = ref.text_change;
        const name = `${episode ? `第 ${episode} 集` : ''}${fields.map((field) => labels[field] ?? field).join('、')}`;
        const wasUndone =
          undone.includes(key) ||
          undoReceipts.some((receipt) => receipt.selected_keys.includes(key));
        const suffix = count > 1 ? `（${count} 次保存）` : '';
        const summary = wasUndone
          ? `已撤销 ${name}`
          : archiveId
            ? `已重写 ${name}${suffix}`
            : mode === 'partial'
              ? `已更新 ${name}${suffix}`
              : `已保存 ${name}${suffix}`;
        return (
          <div className="creativeResultRow" key={key}>
            <FilePenLine size={14} className="creativeResultIcon" aria-hidden="true" />
            <span className="creativeResultSummary">{summary}</span>
            <div className="creativeResultActions">
              <Button
                type="link"
                size="small"
                disabled={!!busy}
                onClick={() => inspect(operationId, ref, name)}
              >
                {archiveId ? '查看原稿' : '查看改动'}
              </Button>
              {!wasUndone && !readOnly ? (
                <Button
                  type="link"
                  size="small"
                  disabled={!!busy}
                  onClick={() => undo(operationId, ref)}
                >
                  撤销
                </Button>
              ) : null}
            </div>
          </div>
        );
      })}
      {error && !view ? (
        <span className="ai-assistant-error" role="alert">
          {error}
        </span>
      ) : null}
      <Modal
        title={view?.title}
        open={!!view}
        width={640}
        rootClassName="standard-creation-dialog standard-assistant-dialog"
        onCancel={() => setView(undefined)}
        destroyOnHidden
        footer={
          view?.candidates?.length && !activeAdopted && !readOnly && view.operationId
            ? [
                <Button key="cancel" onClick={() => setView(undefined)}>
                  取消
                </Button>,
                <BusyButton
                  key="adopt"
                  type="primary"
                  disabled={!selection.length}
                  loading={busy === 'adopt'}
                  onClick={() =>
                    void perform('adopt', async () => {
                      const opId = view.operationId!;
                      const { workbench_change } = await assistantApi.adoptSubjects(
                        opId,
                        selection,
                      );
                      if (workbench_change) sync?.receive(workbench_change);
                      setAdoptedIds((prev) => (prev.includes(opId) ? prev : [...prev, opId]));
                      setView(undefined);
                    })
                  }
                >
                  加入主体库（{selection.length}）
                </BusyButton>,
              ]
            : null
        }
      >
        {error ? <Alert showIcon type="error" message={error} /> : null}
        {busy === 'inspect' ? <Spin /> : null}
        {view?.original !== undefined ? (
          <pre className="creativeResultText">{view.original}</pre>
        ) : null}
        {view?.changes?.map((change) => (
          <section key={change.field} aria-label={labels[change.field]}>
            <strong>{labels[change.field]}</strong>
            <div className="creativeResultDiff">
              <div>
                <span>修改前</span>
                <pre className="creativeResultText">{change.before || '（空白）'}</pre>
              </div>
              <div>
                <span>修改后</span>
                <pre className="creativeResultText">{change.after}</pre>
              </div>
            </div>
          </section>
        ))}
        {view?.candidates?.length === 0 ? <p>没有新的主体候选。</p> : null}
        {view?.candidates?.length ? (
          <Checkbox.Group
            value={selection}
            disabled={activeAdopted || readOnly || !!busy}
            onChange={setSelection}
            className="creativeResultCandidates"
          >
            {view.candidates.map(({ values, source }, index) => (
              <Checkbox value={index} key={index}>
                <strong>
                  {{ character: '角色', scene: '场景', prop: '道具' }[values.kind]} · {values.name}
                </strong>
                {values.summary ? <p>{values.summary}</p> : null}
                <small>{source}</small>
              </Checkbox>
            ))}
          </Checkbox.Group>
        ) : null}
      </Modal>
    </div>
  );
}
