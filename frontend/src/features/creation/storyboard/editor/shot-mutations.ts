import { ApiError, errorMessage } from '@host/api/http';
import { loadLoadedShots } from '@host/features/creation/storyboard/sessions/collection';
import { confirmAction } from '@host/shared/ui/confirm';
import type { ShotMutationOptions } from '@host/types/creation/storyboard/editor/mutations';
/** 移动和删除共享写入互斥；先保存本机输入，再用最新行版本和集合版本提交。 */
export function createShotMutations({
  api,
  collection,
  selection,
  lifecycle,
  locks,
  state,
  flushAll,
}: ShotMutationOptions) {
  const {
    pageRef,
    getShot,
    setPage,
    mergeLoadedPage,
    removedShotIds,
    storyboardVersionFloor,
    extraShots,
    editing,
  } = collection;
  const { selectedShotRef, selectShotId, selectSubject } = selection;
  const { contextEpoch, isCurrentContext, currentAccess } = lifecycle;
  const { shotMutation, shotLocks } = locks;
  const { setBusy, setMessage, setDeletingShotId, setDeleteNotice, setLoading, setLoadError, setStoryboardRevision } =
    state;
  async function mutateShot(id: string, target: string) {
    const access = currentAccess.current;
    if (shotMutation.current || access.readOnly || access.busy || access.loading || access.loadError || shotLocks.current.size) return;
    const epoch = contextEpoch.current;
    const token = Symbol(id);
    shotMutation.current = token;
    setBusy(true);
    setMessage('');
    try {
      if (!(await flushAll()) || !isCurrentContext(epoch) || currentAccess.current.readOnly || shotLocks.current.size) return;
      const current = pageRef.current;
      if (!current) return;
      const ids = current.items.map(item => item.id);
      const from = ids.indexOf(id), to = ids.indexOf(target);
      if (ids.length !== current.total || from < 0 || to < 0 || from === to) return;
      ids.splice(to, 0, ...ids.splice(from, 1));
      await api.order(current.shots_version, ids);
      if (isCurrentContext(epoch)) setStoryboardRevision(revision => revision + 1);
    } catch (cause) {
      if (isCurrentContext(epoch)) setMessage(errorMessage(cause));
    } finally {
      if (shotMutation.current === token) shotMutation.current = null;
      if (isCurrentContext(epoch)) setBusy(false);
    }
  }

  async function deleteShot(id: string) {
    const access = currentAccess.current;
    const shot = getShot(id);
    if (
      !shot ||
      shot.deleted_at ||
      shotMutation.current ||
      access.readOnly ||
      access.busy ||
      access.loading ||
      access.loadError ||
      shotLocks.current.size
    )
      return;
    const epoch = contextEpoch.current,
      token = Symbol(id);
    shotMutation.current = token;
    setBusy(true);
    setDeletingShotId(id);
    setDeleteNotice(null);
    try {
      const title = shot.title || `分镜 ${String(shot.position).padStart(2, '0')}`;
      if (
        !(await confirmAction(
          `删除“${title}”后无法恢复。当前输入会先保存，保存失败时不会删除。媒体与生成历史保留，已加入成片的片段保留并标记来源已删除。`,
          {
            title: '删除分镜',
            confirmText: '删除分镜',
            danger: true,
            className: 'standard-creation-dialog',
          },
        ))
      )
        return;
      if (!isCurrentContext(epoch) || currentAccess.current.readOnly) return;
      // 确认弹窗和自动保存都可能跨越项目切换；每个异步边界后重新核对上下文。
      if (!(await flushAll())) {
        if (isCurrentContext(epoch))
          setDeleteNotice({
            id,
            type: 'warning',
            message: '分镜或生成设置尚未保存，未执行删除。当前输入已保留，请先处理保存详情。',
          });
        return;
      }
      if (!isCurrentContext(epoch) || currentAccess.current.readOnly || shotLocks.current.size) return;
      const current = pageRef.current,
        saved = getShot(id);
      if (!current || !saved || saved.deleted_at) return;
      await api.remove(id, {
        row_version: saved.row_version,
        shots_version: current.shots_version,
      });
      if (!isCurrentContext(epoch)) return;
      const wasSelected = selectedShotRef.current === id;
      removedShotIds.current.add(id);
      storyboardVersionFloor.current = String(BigInt(current.shots_version) + 1n);
      for (const savedId of editing.ids()) editing.forget(savedId);
      extraShots.current.clear();
      setPage(null);
      setLoading(true);
      setLoadError('');
      if (wasSelected) {
        selectShotId(null);
        selectSubject?.(null);
      }
      try {
        const remote = await loadLoadedShots(api, new AbortController().signal, Number.POSITIVE_INFINITY);
        if (!isCurrentContext(epoch)) return;
        if (BigInt(remote.shots_version) < BigInt(storyboardVersionFloor.current))
          throw new Error('分镜列表仍是删除前版本，请重新加载。');
        setPage(mergeLoadedPage(remote));
      } catch (cause) {
        if (isCurrentContext(epoch)) {
          setLoadError(errorMessage(cause));
          setDeleteNotice({
            id,
            type: 'error',
            message: '分镜已删除，列表尚未刷新。请重新加载列表后继续编辑。',
            description: errorMessage(cause),
          });
        }
      } finally {
        if (isCurrentContext(epoch)) setLoading(false);
      }
      window.dispatchEvent(new Event('creation-workflow-updated'));
    } catch (cause) {
      if (isCurrentContext(epoch))
        setDeleteNotice({
          id,
          type: cause instanceof ApiError && cause.status === 409 ? 'warning' : 'error',
          message:
            cause instanceof ApiError && cause.status === 409
              ? '分镜版本已变化，未执行删除。当前卡片和输入已保留。'
              : '删除结果未确认，当前卡片和输入已保留。请重新加载列表核对。',
          description: errorMessage(cause),
        });
    } finally {
      if (shotMutation.current === token) shotMutation.current = null;
      if (isCurrentContext(epoch)) {
        setBusy(false);
        setDeletingShotId(null);
      }
    }
  }
  return { mutateShot, deleteShot };
}
