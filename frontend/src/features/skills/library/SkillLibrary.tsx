import { errorMessage } from '@host/api/http';
import { skillsApi } from '@host/api/skills/catalog';
import { SkillDetailDialog } from '@host/features/skills/details/SkillDetailDialog';
import { SkillImportDialog } from '@host/features/skills/imports/SkillImportDialog';
import { SkillCard } from '@host/features/skills/library/skillCard';
import { downloadBlob, modeLabel } from '@host/features/skills/library/skill-model';
import { BatchActionBar } from '@host/shared/ui/batchActionBar';
import { useStudioMessage } from '@host/shared/ui/StudioFeedback';
import { confirmAction } from '@host/shared/ui/confirm';
import type { AgentSkill, AgentSkillDetail, AgentSkillFilters } from '@host/types/assistant/engine';
import { Button, Input, Select, Skeleton, Tabs } from 'antd';
import { Search, Trash2, Upload } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import './skills.css';

type ImportDialogState =
  | { mode: 'import'; target: null }
  | { mode: 'update'; target: AgentSkillDetail };

const pageSize = 50;

export function SkillLibrary({ accountId }: { accountId: string }) {
  return <SkillLibraryBody key={accountId} accountId={accountId} />;
}

function SkillLibraryBody({ accountId }: { accountId: string }) {
  const [params, setParams] = useSearchParams();
  const source = params.get('tab') === 'builtin' ? 'builtin' : 'personal';
  const search = params.get('q')?.slice(0, 120) ?? '';
  const status = ['enabled', 'disabled'].includes(params.get('status') ?? '') ? params.get('status')! : 'all';
  const mode = ['standard', 'infinite_canvas'].includes(params.get('mode') ?? '') ? params.get('mode')! : 'all';
  const pageNumber = Math.max(1, Math.min(100000, Number(params.get('page')) || 1));
  const offset = (Math.floor(pageNumber) - 1) * pageSize;

  const [query, setQuery] = useState(search);
  const [composing, setComposing] = useState(false);
  const [list, setList] = useState<{
    items: AgentSkill[];
    total: number;
    loading: boolean;
    issue: string;
  }>({ items: [], total: 0, loading: true, issue: '' });
  const [counts, setCounts] = useState<{ personal?: number; builtin?: number }>({});
  const [listRevision, setListRevision] = useState(0);
  const [countRevision, setCountRevision] = useState(0);
  const [selected, setSelected] = useState<AgentSkill | null>(null);
  const [importDialog, setImportDialog] = useState<ImportDialogState | null>(null);
  const [highlight, setHighlight] = useState<string | null>(null);

  const [togglingIds, setTogglingIds] = useState<Set<string>>(() => new Set());
  const [updatingModeId, setUpdatingModeId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [batchDeleting, setBatchDeleting] = useState(false);

  const live = useRef(true);
  const message = useStudioMessage();

  const filtersActive = !!search || status !== 'all' || mode !== 'all';
  const canBatchDelete = source === 'personal' && list.items.length > 0 && !list.loading;
  const allCurrentSelected = list.items.length > 0 && list.items.every((item) => selectedIds.has(item.id));
  const someCurrentSelected = selectedIds.size > 0 && !allCurrentSelected;

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  useEffect(() => {
    setQuery(search);
  }, [search]);

  const updateParams = useCallback(
    (change: Record<string, string | null>) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.delete('tags');
          for (const [key, value] of Object.entries(change)) {
            if (value) next.set(key, value);
            else next.delete(key);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  useEffect(() => {
    if (composing || query.trim() === search) return;
    const timer = window.setTimeout(() => updateParams({ q: query.trim() || null, page: null }), query ? 300 : 0);
    return () => clearTimeout(timer);
  }, [query, search, composing, updateParams]);

  useEffect(() => {
    setSelectionMode(false);
    setSelectedIds(new Set());
  }, [source, search, status, mode, offset]);

  useEffect(() => {
    if (!selectionMode) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) {
        setSelectionMode(false);
        setSelectedIds(new Set());
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectionMode]);

  useEffect(() => {
    const controller = new AbortController();
    setList((current) => ({ ...current, loading: true, issue: '' }));
    const filters: AgentSkillFilters = {
      source,
      query: search || undefined,
      enabled: status === 'all' ? undefined : status === 'enabled',
      mode: mode === 'all' ? undefined : (mode as AgentSkillFilters['mode']),
    };
    skillsApi
      .skills(offset, controller.signal, filters)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!result.items.length && offset > 0) {
          updateParams({
            page: String(Math.max(1, Math.ceil(result.total / pageSize))),
          });
          return;
        }
        setList({
          items: result.items,
          total: result.total,
          loading: false,
          issue: '',
        });
        if (!filtersActive) {
          setCounts((current) => ({ ...current, [source]: result.total }));
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) {
          setList((current) => ({
            ...current,
            loading: false,
            issue: errorMessage(cause),
          }));
        }
      });
    return () => controller.abort();
  }, [source, search, status, mode, offset, listRevision, filtersActive, updateParams]);

  useEffect(() => {
    const controller = new AbortController();
    const otherSource: 'personal' | 'builtin' = source === 'personal' ? 'builtin' : 'personal';
    const targets: ('personal' | 'builtin')[] = filtersActive ? ['personal', 'builtin'] : [otherSource];
    void Promise.allSettled(
      targets.map(async (key) => {
        const total = await skillsApi.skillCount(key, controller.signal);
        if (!controller.signal.aborted) {
          setCounts((current) => ({ ...current, [key]: total }));
        }
      }),
    );
    return () => controller.abort();
  }, [countRevision, source, filtersActive]);

  useEffect(() => {
    if (!highlight || list.loading) return;
    document.getElementById(`skill-${highlight}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    const timer = window.setTimeout(() => setHighlight(null), 2400);
    return () => clearTimeout(timer);
  }, [highlight, list.loading]);

  const handleLoaded = useCallback((detail: AgentSkillDetail) => {
    setSelected((current) => (current?.id === detail.id ? detail : current));
  }, []);

  async function handleToggleEnabled(item: AgentSkill, nextEnabled: boolean) {
    if (togglingIds.has(item.id)) return;
    const prevEnabled = item.enabled;
    setTogglingIds((current) => new Set(current).add(item.id));
    setList((current) => ({
      ...current,
      items: current.items.map((entry) => (entry.id === item.id ? { ...entry, enabled: nextEnabled } : entry)),
    }));
    setSelected((current) => (current?.id === item.id ? { ...current, enabled: nextEnabled } : current));

    try {
      const updated = await skillsApi.updateSkillSettings(item.id, { enabled: nextEnabled });
      if (!live.current) return;
      const matchesStatus = status === 'all' || (status === 'enabled' ? updated.enabled : !updated.enabled);
      setList((current) => {
        if (!matchesStatus) {
          return {
            ...current,
            items: current.items.filter((entry) => entry.id !== item.id),
            total: Math.max(0, current.total - 1),
          };
        }
        return {
          ...current,
          items: current.items.map((entry) =>
            entry.id === item.id
              ? { ...entry, enabled: updated.enabled, settings_version: updated.settings_version }
              : entry,
          ),
        };
      });
      setSelected((current) =>
        current?.id === item.id
          ? { ...current, enabled: updated.enabled, settings_version: updated.settings_version }
          : current,
      );
      message.success(updated.enabled ? `已启用「${item.name}」` : `已停用「${item.name}」`, `skill-toggle:${item.id}`);
    } catch (cause) {
      if (!live.current) return;
      setList((current) => ({
        ...current,
        items: current.items.map((entry) => (entry.id === item.id ? { ...entry, enabled: prevEnabled } : entry)),
      }));
      setSelected((current) => (current?.id === item.id ? { ...current, enabled: prevEnabled } : current));
      message.error(errorMessage(cause));
    } finally {
      if (live.current) {
        setTogglingIds((current) => {
          const next = new Set(current);
          next.delete(item.id);
          return next;
        });
      }
    }
  }

  async function handleChangeMode(item: AgentSkill, modes: AgentSkill['modes']) {
    if (updatingModeId || !item.row_version) return;
    setUpdatingModeId(item.id);
    try {
      const updated = await skillsApi.updateSkill(item.id, { row_version: item.row_version, modes });
      if (!live.current) return;
      const matchesMode = mode === 'all' || updated.modes.includes(mode as 'standard' | 'infinite_canvas');
      setList((current) => {
        if (!matchesMode) {
          return {
            ...current,
            items: current.items.filter((entry) => entry.id !== item.id),
            total: Math.max(0, current.total - 1),
          };
        }
        return {
          ...current,
          items: current.items.map((entry) => (entry.id === item.id ? { ...entry, ...updated } : entry)),
        };
      });
      setSelected((current) => (current?.id === item.id ? updated : current));
      message.success('适用范围已更新');
    } catch (cause) {
      if (live.current) message.error(errorMessage(cause));
    } finally {
      if (live.current) setUpdatingModeId(null);
    }
  }

  async function handleExport(item: AgentSkill) {
    if (exporting) return;
    setExporting(true);
    try {
      const file = await skillsApi.exportSkill(item.id, item.content_version);
      if (live.current) downloadBlob(`${item.slug}.zip`, file);
    } catch (cause) {
      if (live.current) message.error(errorMessage(cause));
    } finally {
      if (live.current) setExporting(false);
    }
  }

  async function handleDeleteOne(item: AgentSkill) {
    if (!item.row_version) return;
    const confirmed = await confirmAction(`删除「${item.name}」？已加载的历史任务继续使用原版本。`, {
      title: '删除 Skill',
      confirmText: '删除',
      danger: true,
    });
    if (!confirmed) return;
    try {
      await skillsApi.deleteSkill(item.id, item.row_version);
      if (!live.current) return;
      setSelected(null);
      setList((current) => ({
        ...current,
        items: current.items.filter((entry) => entry.id !== item.id),
        total: Math.max(0, current.total - 1),
      }));
      setCounts((current) => ({
        ...current,
        personal: current.personal !== undefined ? Math.max(0, current.personal - 1) : undefined,
      }));
      message.success(`已删除「${item.name}」`);
    } catch (cause) {
      if (live.current) message.error(errorMessage(cause));
    }
  }

  function handleToggleSelect(id: string) {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function handleToggleSelectAll(checked: boolean) {
    setSelectedIds(checked ? new Set(list.items.map((item) => item.id)) : new Set());
  }

  function exitSelectionMode() {
    setSelectionMode(false);
    setSelectedIds(new Set());
  }

  async function handleConfirmBatchDelete() {
    const ids = Array.from(selectedIds);
    if (!ids.length || batchDeleting) return;
    const names = list.items.filter((item) => selectedIds.has(item.id)).map((item) => item.name);
    const preview = names.length <= 3 ? `「${names.join('」「')}」` : `已选的 ${ids.length} 个 Skill`;
    const confirmed = await confirmAction(`确定删除${preview}？已加载的历史任务将继续使用原版本。`, {
      title: '批量删除 Skill',
      confirmText: `删除 (${ids.length})`,
      danger: true,
    });
    if (!confirmed) return;

    setBatchDeleting(true);
    try {
      const result = await skillsApi.batchDeleteSkills(ids);
      if (!live.current) return;
      const deletedSet = new Set(result.deleted_ids);
      const removedCount = deletedSet.size;
      const remainingItems = list.items.filter((item) => !deletedSet.has(item.id));
      exitSelectionMode();
      if (remainingItems.length === 0 && offset > 0) {
        updateParams({ page: String(Math.max(1, Math.ceil(Math.max(0, list.total - removedCount) / pageSize))) });
      } else {
        setList((current) => ({
          ...current,
          items: current.items.filter((item) => !deletedSet.has(item.id)),
          total: Math.max(0, current.total - removedCount),
        }));
      }
      setCounts((current) => ({
        ...current,
        personal: current.personal !== undefined ? Math.max(0, current.personal - removedCount) : undefined,
      }));
      message.success(removedCount > 0 ? `已删除 ${removedCount} 个 Skill` : '所选 Skill 已被删除');
    } catch (cause) {
      if (live.current) message.error(errorMessage(cause));
    } finally {
      if (live.current) setBatchDeleting(false);
    }
  }

  function openImport() {
    exitSelectionMode();
    setSelected(null);
    setImportDialog({ mode: 'import', target: null });
  }

  function openUpdate(detail: AgentSkillDetail) {
    exitSelectionMode();
    setSelected(null);
    setImportDialog({ mode: 'update', target: detail });
  }

  function handleImportCompleted(savedItems: AgentSkillDetail[], isUpdate: boolean) {
    setImportDialog(null);
    if (!savedItems.length) return;
    const first = savedItems[0];
    if (isUpdate) {
      setList((current) => ({
        ...current,
        items: current.items.map((entry) => (entry.id === first.id ? { ...entry, ...first } : entry)),
      }));
      setHighlight(first.id);
      message.success(`已更新「${first.name}」`);
      return;
    }
    setQuery('');
    updateParams({ tab: null, q: null, status: null, mode: null, page: null });
    setListRevision((value) => value + 1);
    setCountRevision((value) => value + 1);
    setHighlight(first.id);
    message.success(
      savedItems.length === 1 ? `已导入「${first.name}」` : `已导入 ${savedItems.length} 个 Skill`,
    );
  }

  function clearFilters() {
    setQuery('');
    updateParams({ q: null, status: null, mode: null, page: null });
  }

  return (
    <section className="skillsPage" aria-labelledby="skills-title">
      <h2 id="skills-title" className="sr-only">
        Skill 配置
      </h2>
      <Tabs
        activeKey={source}
        tabBarExtraContent={
          <div className="skillHeaderActions">
            {selectionMode ? (
              <Button onClick={exitSelectionMode} disabled={batchDeleting}>
                退出删除
              </Button>
            ) : (
              <>
                {canBatchDelete && (
                  <Button icon={<Trash2 size={15} />} onClick={() => setSelectionMode(true)}>
                    批量删除
                  </Button>
                )}
                <Button type="primary" icon={<Upload size={15} />} onClick={openImport}>
                  导入 Skill
                </Button>
              </>
            )}
          </div>
        }
        onChange={(value) =>
          updateParams({
            tab: value === 'builtin' ? 'builtin' : null,
            page: null,
          })
        }
        items={(['personal', 'builtin'] as const).map((value) => ({
          key: value,
          label: (
            <>
              {value === 'personal' ? '我的 Skill' : '内置 Skill'}
              {counts[value] !== undefined && <span className="skillTabCount">{counts[value]}</span>}
            </>
          ),
        }))}
      />

      {selectionMode ? (
        <BatchActionBar
          totalCount={list.items.length}
          selectedCount={selectedIds.size}
          allSelected={allCurrentSelected}
          indeterminate={someCurrentSelected}
          busy={batchDeleting}
          onToggleAll={handleToggleSelectAll}
          onCancel={exitSelectionMode}
          onConfirm={() => void handleConfirmBatchDelete()}
        />
      ) : (
        <div className="skillToolbar">
          <Input
            aria-label="搜索 Skill"
            prefix={<Search size={15} />}
            placeholder="搜索名称或用途"
            value={query}
            maxLength={120}
            allowClear
            onCompositionStart={() => setComposing(true)}
            onCompositionEnd={(event) => {
              setComposing(false);
              setQuery(event.currentTarget.value);
            }}
            onChange={(event) => setQuery(event.target.value)}
          />
          <Select
            aria-label="Skill 启用状态"
            value={status}
            onChange={(value) => updateParams({ status: value === 'all' ? null : value, page: null })}
            options={[
              { value: 'all', label: '全部状态' },
              { value: 'enabled', label: '已启用' },
              { value: 'disabled', label: '已停用' },
            ]}
          />
          <Select
            aria-label="Skill 适用范围筛选"
            value={mode}
            onChange={(value) => updateParams({ mode: value === 'all' ? null : value, page: null })}
            options={[
              { value: 'all', label: '不限范围' },
              { value: 'standard', label: modeLabel(['standard']) },
              { value: 'infinite_canvas', label: '画布可用' },
            ]}
          />
          {!list.loading && (
            <span className="skillResultCount">
              {filtersActive ? `找到 ${list.total} 项` : `共 ${list.total} 项`}
            </span>
          )}
        </div>
      )}

      {list.loading ? (
        <div className="skillCardGrid" role="status" aria-label="正在读取 Skill">
          {[0, 1, 2].map((value) => (
            <Skeleton key={value} active className="skillCardSkeleton" />
          ))}
        </div>
      ) : list.issue ? (
        <div className="studio-empty" role="alert">
          <p>{list.issue}</p>
          <Button onClick={() => setListRevision((value) => value + 1)}>重试</Button>
        </div>
      ) : !list.items.length ? (
        <div className="studio-empty">
          <h3>{filtersActive ? '没有匹配的 Skill' : source === 'personal' ? '还没有 Skill' : '暂无内置 Skill'}</h3>
          {filtersActive ? (
            <Button onClick={clearFilters}>清除筛选</Button>
          ) : (
            source === 'personal' && (
              <>
                <Button type="primary" onClick={openImport}>
                  导入 Skill
                </Button>
                <Button type="text" onClick={() => updateParams({ tab: 'builtin', page: null })}>
                  查看内置 Skill
                </Button>
              </>
            )
          )}
        </div>
      ) : (
        <div className="skillCardGrid">
          {list.items.map((item) => (
            <SkillCard
              key={item.id}
              item={item}
              highlighted={highlight === item.id}
              selectionMode={selectionMode}
              selected={selectedIds.has(item.id)}
              toggling={togglingIds.has(item.id)}
              onOpen={setSelected}
              onToggleSelect={handleToggleSelect}
              onToggleEnabled={(entry, value) => void handleToggleEnabled(entry, value)}
            />
          ))}
        </div>
      )}

      {list.total > pageSize && (
        <nav className="skillPagination" aria-label="Skill 分页">
          <span>
            第 {Math.floor(offset / pageSize) + 1} / {Math.ceil(list.total / pageSize)} 页
          </span>
          <Button
            disabled={!offset || list.loading}
            onClick={() => updateParams({ page: String(Math.max(1, offset / pageSize)) })}
          >
            上一页
          </Button>
          <Button
            disabled={offset + pageSize >= list.total || list.loading}
            onClick={() => updateParams({ page: String(offset / pageSize + 2) })}
          >
            下一页
          </Button>
        </nav>
      )}

      {selected && (
        <SkillDetailDialog
          key={selected.id}
          accountId={accountId}
          item={selected}
          toggling={togglingIds.has(selected.id)}
          updatingMode={updatingModeId === selected.id}
          exporting={exporting}
          onClose={() => setSelected(null)}
          onLoaded={handleLoaded}
          onUpdate={openUpdate}
          onExport={(item) => void handleExport(item)}
          onDelete={(item) => void handleDeleteOne(item)}
          onEnabled={(item, value) => void handleToggleEnabled(item, value)}
          onMode={(item, modes) => void handleChangeMode(item, modes)}
        />
      )}

      {importDialog && (
        <SkillImportDialog
          key={importDialog.mode === 'update' ? `update:${importDialog.target.id}` : 'import'}
          accountId={accountId}
          target={importDialog.target}
          onCompleted={(saved) => handleImportCompleted(saved, importDialog.mode === 'update')}
          onClose={() => setImportDialog(null)}
        />
      )}
    </section>
  );
}
