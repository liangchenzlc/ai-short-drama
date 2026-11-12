import { assistantScriptApi } from '@host/api/assistant/operations/script';
import { errorMessage } from '@host/api/http';
import { Dialog } from '@host/shared/ui/Dialog';
import type { AssistantScriptProposal as Proposal } from '@host/types/assistant/api';
import { Button, Skeleton } from 'antd';
import { useEffect, useState } from 'react';
import '../../creation/writing/rewrite/script-review.css';
export function AssistantScriptProposal({ operationId, disabled }: { operationId: string; disabled?: boolean }) {
  const [open, setOpen] = useState(false),
    [loading, setLoading] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null),
    [error, setError] = useState(''),
    [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    assistantScriptApi
      .preview(operationId, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setProposal(value);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorMessage(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, operationId, revision]);
  return (
    <>
      <Button size="small" disabled={disabled} onClick={() => setOpen(true)}>
        审阅剧本修改
      </Button>
      {open && (
        <Dialog
          title="审阅剧本修改"
          className="standard-creation-dialog assistant-script-review"
          onClose={() => setOpen(false)}
        >
          <div className="assistant-script-review-body">
            {loading ? (
              <Skeleton active />
            ) : (
              proposal && (
                <>
                  <p>
                    基于正文版本 {proposal.content_version} ·{' '}
                    {proposal.start === proposal.end ? '插入新内容' : `替换第 ${proposal.start + 1}–${proposal.end} 字`}
                    。
                  </p>
                  <div className="assistant-script-diff">
                    <section>
                      <h3>修改前</h3>
                      <pre>{proposal.before || '空正文'}</pre>
                    </section>
                    <section>
                      <h3>修改后</h3>
                      <pre>{proposal.after || '移除此段文字'}</pre>
                    </section>
                  </div>
                  {proposal.applied_version && <p role="status">已写入正文，保存版本 {proposal.applied_version}。</p>}
                </>
              )
            )}
            {error && (
              <div className="script-review-error" role="alert">
                <p>{error}</p>
                <Button disabled={loading} onClick={() => setRevision((value) => value + 1)}>
                  重新读取建议
                </Button>
              </div>
            )}
          </div>
          <footer className="script-review-footer">
            <Button onClick={() => setOpen(false)}>
              关闭
            </Button>

          </footer>
        </Dialog>
      )}
    </>
  );
}
