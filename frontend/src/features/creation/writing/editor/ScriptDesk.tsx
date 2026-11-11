import { ScriptSceneEditor } from '@host/features/creation/writing/editor/ScriptSceneEditor';
import type { WritingSession } from '@host/features/creation/writing/sessions/writing-session';
import type { WritingTask } from '@host/types/creation/writing/documents';
import type { ScriptSelection, WritingTarget } from '@host/types/creation/writing/rewrite/writing-requests';
import type { WritingSnapshot } from '@host/types/creation/writing/sessions/writing-session';
import { LoaderCircle } from 'lucide-react';
import type { ReactNode } from 'react';

export function ScriptDesk({
  writing,
  session,
  readOnly,
  onRewrite,
  selection,
  pendingTarget,
  submitting,
  rewriteDisabled,
  onStop,
  stopping,
  feedback,
  views,
  panel,
  showScript = true,
}: {
  writing: Pick<WritingSnapshot, 'script' | 'loaded' | 'activeWritingTasks'>;
  session: Pick<WritingSession, 'edit'>;
  readOnly: boolean;
  onRewrite: (selection: ScriptSelection) => void;
  selection: ScriptSelection | null;
  pendingTarget?: WritingTarget;
  submitting: boolean;
  rewriteDisabled: boolean;
  onStop: (task: WritingTask) => void;
  stopping: string | null;
  feedback: ReactNode;
  views?: ReactNode;
  panel?: ReactNode;
  showScript?: boolean;
}) {
  const task = writing.activeWritingTasks.find((item) => item.target === 'script');
  const locked = readOnly || !!task || pendingTarget === 'script';
  const progress = task ? (
    <>
      <span className="sd-task-status" role="status">
        <LoaderCircle size={13} className="sd-spinner" />
        {task.operation === 'script_rewrite' ? '正在改写选区' : '正在更新剧本'}
      </span>
      <button
        type="button"
        className="sd-btn is-quiet"
        disabled={stopping !== null}
        aria-busy={stopping === task.task_id}
        onClick={() => onStop(task)}
      >
        {stopping === task.task_id ? '停止中…' : '停止'}
      </button>
    </>
  ) : pendingTarget === 'script' ? (
    <span className="sd-task-status" role="status">
      {submitting ? '正在提交改写' : '改写请求待核对'}
    </span>
  ) : null;
  return (
    <div className="sd-desk">
      <section className="sd-doc" aria-label="剧本正文">
        <header className="sd-doc-head">
          {!views && <h1>剧本正文</h1>}
          <div className="sd-head-actions">
            {progress}
            {readOnly && <span className="sd-readonly">只读</span>}
          </div>
        </header>
        {views}
        <div className="sd-tab-pane" hidden={!showScript}>
          <ScriptSceneEditor
            script={writing.script}
            readOnly={locked}
            rewriteDisabled={rewriteDisabled}
            loaded={writing.loaded}
            frozenSelection={selection}
            onChange={(content) => session.edit('script', content)}
            onRewrite={onRewrite}
          />
        </div>
        {panel && (
          <div className="sd-tab-pane" hidden={showScript}>
            {panel}
          </div>
        )}
        {feedback}
      </section>
    </div>
  );
}
