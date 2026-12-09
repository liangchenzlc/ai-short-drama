import { BusyButton } from '@host/shared/ui/busyButton';
import { Conversations } from '@ant-design/x';
import { assistantApi } from '@host/api/assistant/conversations/requests';
import { ApiError, errorMessage } from '@host/api/http';
import { AssistantDeleteDialog } from '@host/features/assistant/history/AssistantDeleteDialog';
import {
  clearAssistantPendingAction,
  readAssistantPendingAction,
  saveAssistantPendingAction,
} from '@host/features/assistant/recovery/assistant-draft';
import { workflowStorage } from '@host/features/identity/storage/account-storage';
import { attemptStorage, clearAttempt, requestAttempt } from '@host/features/shared/async/request-receipt';
import { Dialog } from '@host/shared/ui/Dialog';
import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import type { ProjectAssistantConversation } from '@host/types/assistant/api';
import type { AssistantPendingAction } from '@host/types/assistant/recovery/assistant-draft';
import { Button, Input, Skeleton } from 'antd';
import { Ellipsis } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
export function AssistantHistory({
  accountId,
  projectId,
  conversation,
  currentId,
  onSelect,
  onNew,
  onClose,
  onUpdated,
  onDeleted,
  layout,
}: {
  accountId: string;
  projectId: string;
  conversation: ProjectAssistantConversation | null;
  currentId: string;
  onSelect: (id: string) => void;
  onNew: () => Promise<void>;
  onClose: () => void;
  onUpdated: (conversation: ProjectAssistantConversation) => void;
  onDeleted: (id: string) => void;
  layout?: 'standard';
}) {
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<ProjectAssistantConversation[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [renaming, setRenaming] = useState<ProjectAssistantConversation | null>(null);
  const [deleting, setDeleting] = useState<ProjectAssistantConversation | null>(null);
  const [title, setTitle] = useState('');
  const historyScope = `history:${projectId}`;
  const [restoredDeletion] = useState(() => {
    const storage = workflowStorage();
    const current = readAssistantPendingAction(accountId, historyScope, 'delete', storage);
    if (current.pending || current.error) return { ...current, scope: historyScope };
    const legacy = readAssistantPendingAction(accountId, 'history', 'delete', storage);
    return legacy.pending || legacy.error ? { ...legacy, scope: 'history' } : { ...current, scope: historyScope };
  });
  const [deletionScope, setDeletionScope] = useState(restoredDeletion.scope);
  const [pendingDeletion, setPendingDeletion] = useState<Extract<AssistantPendingAction, { kind: 'delete' }> | null>(
    restoredDeletion.pending?.kind === 'delete' ? restoredDeletion.pending : null,
  );
  const alive = useRef(true);
  const locked = useRef(false);
  const currentConversation = useRef(conversation);
  currentConversation.current = conversation;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    const request = assistantApi.globalConversations(projectId, offset, controller.signal, search);
    request
      .then((page) => {
        if (!controller.signal.aborted) {
          const latest = currentConversation.current;
          setItems(
            page.items.map((item) =>
              latest?.id === item.id && BigInt(latest.row_version) > BigInt(item.row_version)
                ? { ...item, title: latest.title, row_version: latest.row_version }
                : item,
            ),
          );
          setTotal(page.total);
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorMessage(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [projectId, offset, search, revision]);
  useEffect(() => {
    if (!conversation || conversation.id !== currentId) return;
    setItems((previous) =>
      previous.map((item) =>
        item.id === conversation.id && BigInt(conversation.row_version) > BigInt(item.row_version)
          ? { ...item, title: conversation.title, row_version: conversation.row_version }
          : item,
      ),
    );
  }, [conversation?.id, conversation?.row_version, conversation?.title, currentId]);
  async function mutate(operation: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError('');
    try {
      await operation();
      if (alive.current) setRevision((value) => value + 1);
    } catch (cause) {
      if (alive.current) setError(errorMessage(cause));
    } finally {
      locked.current = false;
      if (alive.current) setBusy(false);
    }
  }
  async function deleteConversation(request: Extract<AssistantPendingAction, { kind: 'delete' }>, retry = false) {
    const storage = workflowStorage();
    if (!saveAssistantPendingAction(accountId, deletionScope, request, storage))
      throw new ApiError(
        '浏览器无法保存删除核对记录，本次尚未发送。请允许本机存储后重试。',
        'assistant_recovery_unavailable',
      );
    setPendingDeletion(request);
    const scope = `assistant-delete:${request.targetId}`;
    try {
      const result = await assistantApi.deleteGlobalConversation(
        request.targetId,
        request.body.row_version,
        request.key,
      );
      const cleared = clearAssistantPendingAction(accountId, deletionScope, 'delete', request.key, storage);
      if (cleared) clearAttempt(scope, attemptStorage());
      if (!alive.current) return;
      setPendingDeletion(cleared ? null : request);
      if (cleared) setDeletionScope(historyScope);
      if (!cleared) setError('删除已受理，但本机记录尚未清理。请使用原请求核对。');
      if (result.status === 'deleted') onDeleted(request.targetId);
      else onUpdated(result);
    } catch (cause) {
      if (
        !retry &&
        cause instanceof ApiError &&
        cause.status &&
        cause.status >= 400 &&
        cause.status < 500 &&
        clearAssistantPendingAction(accountId, deletionScope, 'delete', request.key, storage)
      ) {
        clearAttempt(scope, attemptStorage());
        if (alive.current) setPendingDeletion(null);
      }
      throw cause;
    }
  }
  return (
    <>
      <Dialog
        title="对话记录"
        className={`ai-assistant-history-dialog${layout === 'standard' ? ' standard-creation-dialog standard-assistant-dialog' : ''}`}
        canClose={!busy}
        onClose={onClose}
      >
        <div className="ai-assistant-history-body">
          <form
            className="ai-assistant-history-search"
            onSubmit={(event) => {
              event.preventDefault();
              setSearch(query.trim());
              setOffset(0);
            }}
          >
            <Input
              aria-label="搜索对话"
              placeholder="搜索对话标题"
              value={query}
              disabled={busy}
              onChange={(event) => setQuery(event.target.value)}
            />
            <Button htmlType="submit" disabled={busy}>
              搜索
            </Button>
          </form>
          {error && (
            <StudioFeedback
              scope="chat"
              type="error"
              title="对话记录"
              message={error}
              noticeKey="assistant-history"
              actions={
                <Button size="small" onClick={() => setRevision((value) => value + 1)}>
                  重新读取
                </Button>
              }
            />
          )}
          {restoredDeletion.error && (
            <StudioFeedback
              scope="chat"
              type="error"
              persistent
              title="删除记录无法恢复"
              message={restoredDeletion.error}
              noticeKey="assistant-delete-corrupt"
            />
          )}
          {pendingDeletion && !busy && (
            <StudioFeedback
              scope="chat"
              type="warning"
              persistent
              title="删除结果待核对"
              message="删除结果尚未确认，原请求已保留。"
              noticeKey={`assistant-delete:${pendingDeletion.targetId}`}
              actions={
                <Button size="small" onClick={() => void mutate(() => deleteConversation(pendingDeletion, true))}>
                  使用原请求核对删除
                </Button>
              }
            />
          )}
          {loading ? (
            <Skeleton active paragraph={{ rows: 4 }} />
          ) : !items.length && !error ? (
            <p className="ai-assistant-history-empty">{search ? '没有匹配的对话' : '还没有对话记录'}</p>
          ) : (
            <Conversations
              className="ai-assistant-history-list"
              aria-label="助手对话列表"
              activeKey={currentId}
              items={items.map((item) => ({
                key: item.id,
                disabled: busy,
                className: item.id === currentId ? 'is-current' : '',
                label: (
                  <button
                    className="ai-assistant-history-entry"
                    type="button"
                    disabled={busy}
                    aria-current={item.id === currentId ? 'true' : undefined}
                  >
                    <strong>{item.title || '新对话'}</strong>
                    <p>{item.last_message_preview || '暂无消息'}</p>
                    <span>
                      {new Date(item.updated_at).toLocaleString()}
                      {'status' in item && item.status === 'deleting'
                        ? ' · 当前工具结束后删除'
                        : item.id === currentId
                          ? ' · 当前对话'
                          : ''}
                    </span>
                  </button>
                ),
              }))}
              onActiveChange={(id) => {
                if (busy) return;
                if (id !== currentId) onSelect(id);
                onClose();
              }}
              menu={(conversation) => {
                const item = items.find((value) => value.id === conversation.key) as
                  | ProjectAssistantConversation
                  | undefined;
                if (!item || item.status === 'deleting') return undefined;
                return {
                  className:
                    layout === 'standard'
                      ? 'standard-assistant-menu standard-creation-menu standard-creation-popup'
                      : undefined,
                  getPopupContainer:
                    layout === 'standard'
                      ? (trigger: HTMLElement) => trigger.closest('dialog') ?? trigger.parentElement ?? document.body
                      : undefined,
                  items: [
                    {
                      key: 'rename',
                      label: '重命名',
                      onClick: () => {
                        setRenaming(item);
                        setTitle(item.title);
                      },
                    },
                    {
                      key: 'delete',
                      label: '删除',
                      danger: true,
                      disabled: !!pendingDeletion || !!restoredDeletion.error,
                      onClick: () => {
                        setError('');
                        setDeleting(item);
                      },
                    },
                  ],
                  trigger: (
                    <Button
                      type="text"
                      size="small"
                      aria-label={`管理对话${item.title}`}
                      disabled={busy}
                      icon={<Ellipsis size={16} />}
                    />
                  ),
                };
              }}
            />
          )}
          {renaming ? (
            <form
              className="ai-assistant-history-rename"
              onSubmit={(event) => {
                event.preventDefault();
                void mutate(async () => {
                  onUpdated(
                    await assistantApi.renameGlobalConversation(renaming.id, renaming.row_version, title.trim()),
                  );
                  if (alive.current) setRenaming(null);
                });
              }}
            >
              <label>
                对话名称
                <Input
                  aria-label="对话名称"
                  value={title}
                  maxLength={120}
                  disabled={busy}
                  onChange={(event) => setTitle(event.target.value)}
                />
              </label>
              <div>
                <BusyButton htmlType="submit" type="primary" loading={busy} disabled={!title.trim()}>
                  保存
                </BusyButton>
                <Button disabled={busy} onClick={() => setRenaming(null)}>
                  取消
                </Button>
              </div>
            </form>
          ) : null}
          {total > 20 ? (
            <div className="ai-assistant-history-pagination">
              <Button
                disabled={busy || loading || offset === 0}
                onClick={() => setOffset((value) => Math.max(0, value - 20))}
              >
                上一页
              </Button>
              <span>
                {offset + 1}–{Math.min(offset + 20, total)} / {total}
              </span>
              <Button
                disabled={busy || loading || offset + 20 >= total}
                onClick={() => setOffset((value) => value + 20)}
              >
                下一页
              </Button>
            </div>
          ) : null}
        </div>
        <footer className="ai-assistant-history-footer">
          <BusyButton
            disabled={busy}
            loading={busy}
            onClick={() =>
              void mutate(async () => {
                await onNew();
                onClose();
              })
            }
          >
            新对话
          </BusyButton>
          <Button disabled={busy} onClick={onClose}>
            关闭
          </Button>
        </footer>
      </Dialog>
      {deleting && (
        <AssistantDeleteDialog
          key={deleting.id}
          conversation={deleting}
          busy={busy}
          pending={pendingDeletion?.targetId === deleting.id}
          error={error}
          layout={layout}
          onClose={() => setDeleting(null)}
          onRetry={() =>
            pendingDeletion &&
            void mutate(async () => {
              await deleteConversation(pendingDeletion, true);
              setDeleting(null);
            })
          }
          onSubmit={(body) =>
            void mutate(async () => {
              const key = await requestAttempt(`assistant-delete:${deleting.id}`, body, attemptStorage());
              await deleteConversation({
                version: 1,
                kind: 'delete',
                targetId: deleting.id,
                body,
                key,
              });
              if (alive.current) setDeleting(null);
            })
          }
        />
      )}
    </>
  );
}
