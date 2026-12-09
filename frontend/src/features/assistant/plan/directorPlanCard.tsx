import { BusyButton } from '@host/shared/ui/busyButton';
import { directorApi } from '@host/api/assistant/conversations/director';
import { ApiError, errorMessage } from '@host/api/http';
import { accountStorage } from '@host/features/identity/storage/account-storage';
import type { AssistantTask, TaskExecutionTarget } from '@host/types/assistant/api';
import type { DirectorEditSelection, DirectorKind, DirectorPlan, DirectorResult, DirectorScene, DirectorShot, DirectorShotValues } from '@host/types/assistant/director';
import { Button, Checkbox, Dropdown, Input, InputNumber, Modal, Select, Tooltip } from 'antd';
import { ChevronDown, Clapperboard, Ellipsis, ListChecks, MapPin, Play, RotateCcw } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { DirectorApprovalDialog, type DirectorSubmission, type PendingDirectorApproval } from './directorApprovalDialog';
import { DirectorReview, type DirectorReviewStart } from './directorReview';
import { effectiveReferenceIds, kindLabel, shotNumber, shotVersion, sizes, unit } from './directorPresentation';
import './directorPlan.css';

type DirectorPlanCardProps = {
  accountId: string;
  task: AssistantTask;
  active: boolean;
  visible: boolean;
  readOnly: boolean;
  inCurrentTarget: boolean;
  episodeLabel?: string;
  selectionScope?: string;
  workspaceSelection?: readonly string[];
  onPick?: (ids: readonly string[] | null) => Promise<boolean>;
  onEdit: (selection: DirectorEditSelection, numbers: string[]) => void;
  onSelection?: (value?: { taskId: string; selection: DirectorEditSelection; numbers: string[] }) => void;
  onLocate?: (target: TaskExecutionTarget, id: string, take?: { kind: DirectorKind; mediaId: string | null }) => Promise<void> | void;
  onChange?: (target: TaskExecutionTarget, ids: string[]) => void;
};

const statusLabel = { generating: '生成中', succeeded: '已生成', failed: '失败', unknown: '待核实' } as const;
const stepLabel = { queued: '待提交', waiting: '等首帧', blocked: '未提交' } as const;
const fieldLabels: Record<keyof DirectorShotValues, string> = {
  title: '镜头名称', shot_size: '景别', action: '动作', camera: '运镜', duration_seconds: '时长',
  image_prompt: '图片提示词', video_prompt: '视频提示词', reference_ids: '参考图', reason: '拆镜理由',
  inherit_scene_references: '沿用本场参考', first_frame_id: '视频首帧',
};
function valuesFor(shot: DirectorShot): DirectorShotValues {
  const { title, shot_size, action, camera, duration_seconds, image_prompt, video_prompt, reference_ids, reason, inherit_scene_references, first_frame_id } = shot;
  return { title, shot_size, action, camera, duration_seconds, image_prompt, video_prompt, reference_ids, reason, inherit_scene_references, first_frame_id };
}

const noShots: readonly string[] = [];
export function DirectorPlanCard({ accountId, task, active, visible, readOnly, inCurrentTarget, episodeLabel, selectionScope, workspaceSelection = noShots, onPick, onEdit, onSelection, onLocate, onChange }: DirectorPlanCardProps) {
  const [plan, setPlan] = useState<DirectorPlan | null>(null);
  const [kind, setKind] = useState<DirectorKind>('video');
  const [modelId, setModelId] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [selectionPage, setSelectionPage] = useState(selectionScope);
  const [drafts, setDrafts] = useState<Set<string>>(new Set());
  const [sceneDraft, setSceneDraft] = useState<DirectorScene>();
  const [picking, setPicking] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [closing, setClosing] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  useEffect(() => {
    if (!onSelection || !plan || plan.proposal || collapsed) return;
    const items = plan.shots.filter(shot => (selectionPage === selectionScope && selected.has(shot.id)) ||
      (!!shot.target_id && workspaceSelection.includes(shot.target_id)));
    if (items.length && items.length <= 16 && !items.some(shot => drafts.has(shot.id))) {
      onSelection({ taskId: task.id, selection: { shots: items.map(shotVersion), prompts_only: false },
        numbers: items.map(shot => String(plan.shots.indexOf(shot) + 1)) });
      return () => onSelection();
    }
  }, [plan, selected, workspaceSelection, drafts, collapsed, selectionPage, selectionScope, task.id, onSelection]);
  const approvalSlot = `director-approval:${task.id}`;
  const [recovery] = useState(() => {
    try {
      const saved = accountStorage(accountId).getItem(approvalSlot);
      const pending = saved ? JSON.parse(saved) as PendingDirectorApproval : undefined;
      if (saved && (!pending?.key || !Array.isArray(pending.body?.steps))) throw new Error('Invalid approval receipt');
      return { pending, error: '' };
    } catch { return { pending: undefined, error: '无法读取本机生成确认，请恢复浏览器存储后刷新。' }; }
  });
  const [pendingApproval, setPendingApproval] = useState(recovery.pending);
  const [approvalError, setApprovalError] = useState('');
  const [showRecovery, setShowRecovery] = useState(false);
  const [submission, setSubmission] = useState<DirectorSubmission>();
  const [review, setReview] = useState<DirectorReviewStart>();
  const [preview, setPreview] = useState<DirectorResult>();
  const [adoption, setAdoption] = useState<{ shot: DirectorShot; result: DirectorResult }>();
  const pickHost = useRef(onPick);
  pickHost.current = onPick;
  const lock = useRef(false);
  const latest = useRef<DirectorPlan | null>(null);
  const listId = useId();
  const heading = useRef<HTMLButtonElement>(null);
  const watch = active || !!plan?.pending || !!plan?.shots.some(shot => shot.results.some(result => result.status === 'generating'));
  const accept = (next: DirectorPlan | null) => {
    if (!next || latest.current && BigInt(next.revision) < BigInt(latest.current.revision)) return;
    const old = latest.current;
    latest.current = next;
    setPlan(next);
    if (old && task.execution_target && onChange && inCurrentTarget) {
      const byId = new Map(old.shots.map(shot => [shot.id, shot]));
      const ids = next.shots.flatMap(shot => {
        const former = byId.get(shot.id);
        const signature = (item?: DirectorShot) => item?.results.map(result => `${result.generation_id}:${result.status}:${result.adopted}`).join(',');
        return shot.target_id && (shot.target_id !== former?.target_id || shot.revision !== former.revision ||
          signature(shot) !== signature(former) || shot.adopted_video?.media_id !== former.adopted_video?.media_id) ? [shot.target_id] : [];
      });
      if (ids.length) onChange(task.execution_target, ids);
    }
  };
  useEffect(() => {
    if (!visible) return;
    const controller = new AbortController();
    let reading = false;
    const read = async () => {
      if (lock.current || reading) return;
      reading = true;
      try {
        const next = await directorApi.read(task.id, controller.signal);
        if (!controller.signal.aborted && !lock.current) accept(next);
      } catch (cause) {
        if (!controller.signal.aborted) setError(errorMessage(cause));
      } finally { reading = false; }
    };
    void read();
    window.addEventListener('focus', read);
    const timer = watch ? window.setInterval(read, 1800) : undefined;
    return () => { controller.abort(); window.removeEventListener('focus', read); window.clearInterval(timer); };
  }, [task.id, task.input_revision, task.applied_input_revision, task.status, visible, watch, inCurrentTarget]);
  useEffect(() => {
    if (!picking || !visible || !inCurrentTarget) return;
    return () => { void pickHost.current?.(null); setPicking(false); };
  }, [picking, visible, inCurrentTarget]);

  async function perform(action: string, work: () => Promise<DirectorPlan | null>, after?: () => void) {
    if (lock.current || !inCurrentTarget || readOnly) return false;
    lock.current = true;
    setBusy(action);
    setError('');
    try { accept(await work()); after?.(); return true; }
    catch (cause) { setError(errorMessage(cause)); return false; }
    finally { lock.current = false; setBusy(''); }
  }
  async function approve(body: PendingDirectorApproval['body']) {
    if (lock.current || !inCurrentTarget || readOnly) return;
    lock.current = true;
    setBusy('approve');
    setApprovalError('');
    const record = pendingApproval ?? { body, key: crypto.randomUUID() };
    const storage = accountStorage(accountId);
    try {
      storage.setItem(approvalSlot, JSON.stringify(record));
      try {
        accept(await directorApi.approve(task.id, record.body, record.key));
      } catch (cause) {
        if (!(cause instanceof ApiError) || ![400, 403, 404, 409, 422].includes(cause.status ?? 0)) {
          setPendingApproval(record);
          setShowRecovery(true);
          setSubmission(undefined);
          throw cause;
        }
        storage.removeItem(approvalSlot);
        setPendingApproval(undefined);
        setShowRecovery(false);
        setSubmission(undefined);
        setError(errorMessage(cause));
        accept(await directorApi.read(task.id));
        return;
      }
      storage.removeItem(approvalSlot);
      setPendingApproval(undefined);
      setShowRecovery(false);
      setSubmission(undefined);
      setSelected(new Set());
    } catch (cause) { setApprovalError(errorMessage(cause)); }
    finally { lock.current = false; setBusy(''); }
  }
  async function locate(id: string, take?: { kind: DirectorKind; mediaId: string | null }) {
    if (!inCurrentTarget || !task.execution_target || !onLocate) return false;
    try { await onLocate(task.execution_target, id, take); setPicking(false); return true; }
    catch (cause) { setError(errorMessage(cause)); return false; }
  }
  if (!plan) return error ? <div role="alert" className="directorLoadError">{error}<Button size="small" type="link"
    onClick={() => void directorApi.read(task.id).then(next => { accept(next); setError(''); }).catch(cause => setError(errorMessage(cause)))}>重试读取</Button></div> : null;
  const shots = plan.shots.filter(shot => selected.has(shot.id));
  const workspaceShots = plan.shots.filter(shot => !!shot.target_id && workspaceSelection.includes(shot.target_id));
  const canEdit = (items: DirectorShot[]) => !active && !plan.proposal && items.length > 0 && items.length <= 16 && !items.some(shot => drafts.has(shot.id));
  const models = plan.models.filter(model => model.kind === kind);
  const model = models.find(item => item.id === modelId) ?? models[0];
  const disabled = readOnly || !inCurrentTarget || active || !!busy || !!pendingApproval || !!recovery.error;
  const canGenerate = (shot: DirectorShot) => {
    const result = shot.results.filter(item => item.kind === kind).at(-1);
    return !shot.pending && !!shot[`${kind}_prompt`].trim() && (!result ||
      (result.status === 'succeeded' || result.status === 'failed') && result.revision !== shot.revision);
  };
  const confirm = (items: DirectorShot[], redo?: DirectorResult) => {
    const media = redo?.kind ?? kind;
    const config = plan.models.find(item => item.id === modelId && item.kind === media) ?? plan.models.find(item => item.kind === media);
    if (!config) { setError(`请先配置并启用${kindLabel[media]}模型`); return; }
    setApprovalError('');
    setSubmission({ shots: items, model: config, sceneRevision: plan.scene.revision, drafts, redo });
  };
  const edit = (items: DirectorShot[], promptsOnly = false) => onEdit({ shots: items.map(shotVersion), prompts_only: promptsOnly },
    items.map(shot => shotNumber(plan.shots.indexOf(shot))));
  const build = () => perform('build', () => directorApi.build(task.id, shots.map(shotVersion)));
  const proposal = plan.proposal;
  const decide = (decision: 'apply' | 'dismiss') => proposal && perform('proposal',
    () => directorApi.decideProposal(task.id, proposal.id, decision), () => heading.current?.focus());
  const hasDrafts = shots.some(shot => drafts.has(shot.id));
  const canBuild = !hasDrafts && shots.length <= 16 && shots.some(shot => !shot.built);
  const adopt = (shot: DirectorShot, result: DirectorResult) => perform('adopt', () => directorApi.adopt(task.id, shot.id, result.generation_id));
  return <section className="assistantPlanCard directorPlan" aria-label="拍摄计划" data-testid="director-plan">
    <header className="planTop">
      <button ref={heading} className="planHeader" type="button" aria-expanded={!collapsed} aria-controls={listId} onClick={() => setCollapsed(!collapsed)}>
        <Clapperboard size={16} aria-hidden /><span className="planTitle">{episodeLabel ? `${episodeLabel} · ` : ''}拍摄计划 <span className="planCount">· {plan.shots.length} 镜</span></span>
        <ChevronDown size={14} className="planChevron" aria-hidden />
      </button>
      {plan.pending ? <BusyButton size="small" type="text" disabled={disabled} loading={busy === 'stop-pending'}
        onClick={() => void perform('stop-pending', () => directorApi.stopPending(task.id))}>停止未提交</BusyButton>
        : plan.draft_undo && !proposal && <Button size="small" type="text" disabled={disabled || !!drafts.size}
          icon={<RotateCcw size={14} aria-hidden="true" />} onClick={() => void perform('undo',
            () => directorApi.decideProposal(task.id, plan.draft_undo!.id, 'undo'), () => heading.current?.focus())}>撤销改镜</Button>}
    </header>
    <div id={listId} className="directorBody" hidden={collapsed}>
      <div className="directorBar">
        {plan.skill && <Tooltip title={`导演方法版本 ${plan.skill.content_version}`}><span className="directorName">{plan.skill.name}</span></Tooltip>}
        <div className="directorActions">
          {onPick && inCurrentTarget && plan.shots.some(shot => shot.target_id) && <Tooltip title={picking ? '退出工作区选镜' : '从工作区选镜'}>
            <Button size="small" type={picking ? 'default' : 'text'} aria-pressed={picking} aria-label="从工作区选镜" icon={<ListChecks size={16} />}
              disabled={disabled} onClick={async () => {
                if (picking) { setPicking(false); return; }
                if (await onPick(plan.shots.flatMap(shot => shot.target_id ? [shot.target_id] : []))) setPicking(true);
              }} />
          </Tooltip>}
          <Button size="small" type="text" disabled={!inCurrentTarget} onClick={() => setReview({})} icon={<Play size={14} />}>连播</Button>
        </div>
      </div>
      <DirectorSceneFields scene={plan.scene} draft={sceneDraft} setDraft={setSceneDraft} references={plan.references} disabled={disabled}
        onSave={scene => void perform('scene', () => directorApi.editScene(task.id, scene), () => setSceneDraft(undefined))} />
      <div className="directorBar directorSelectionBar">
        <Checkbox aria-label="选择全部镜头" indeterminate={shots.length > 0 && shots.length < plan.shots.length}
          checked={shots.length === plan.shots.length} disabled={disabled}
          onChange={event => { setSelectionPage(selectionScope); setSelected(new Set(event.target.checked ? plan.shots.map(shot => shot.id) : [])); }}>全选</Checkbox>
        {!proposal && !!workspaceShots.length && <Button size="small" type="text" disabled={disabled || !canEdit(workspaceShots)}
          onClick={() => edit(workspaceShots)}>修改工作区已选 {workspaceShots.length} 镜</Button>}
        {proposal && <strong className="directorReviewLabel">待审修改 · {proposal.edits.length} 镜</strong>}
      </div>
      <ol className="directorList" aria-label={proposal ? '待审镜头差异' : '镜头清单'}>
        {plan.shots.map((shot, index) => <DirectorShotRow key={shot.id} shot={shot} index={index} plan={plan} kind={kind}
          expanded={expanded === shot.id} closing={closing === shot.id}
          toggle={() => {
            setClosing(window.matchMedia('(prefers-reduced-motion: reduce)').matches ? null : expanded);
            setExpanded(expanded === shot.id ? null : shot.id);
          }} onClosed={() => setClosing(value => value === shot.id ? null : value)}
          checked={selected.has(shot.id)} onCheck={checked => {
            setSelectionPage(selectionScope);
            setSelected(value => {
              const next = new Set(value); if (checked) next.add(shot.id); else next.delete(shot.id); return next;
            });
          }} disabled={disabled} onLocate={onLocate && inCurrentTarget ? (id, result) => void locate(id, result) : undefined}
          onDraft={dirty => setDrafts(value => {
            const next = new Set(value); if (dirty) next.add(shot.id); else next.delete(shot.id); return next;
          })}
          onCheckStatus={() => void perform('read', () => directorApi.read(task.id))}
          onSave={(revision, values, done) => void perform('edit', () => directorApi.edit(task.id, { shot_id: shot.id, revision, values }), done)}
          generationBlocked={!!sceneDraft} onRedo={result => confirm([shot], result)} onReview={inCurrentTarget ? () => setReview({ shotId: shot.id }) : undefined}
          onPreview={result => result.kind === 'video' && inCurrentTarget
            ? setReview({ shotId: shot.id, generationId: result.adopted ? undefined : result.generation_id }) : setPreview(result)}
          onAdopt={result => setAdoption({ shot, result })} />)}
      </ol>
      {(error || recovery.error || !inCurrentTarget) && <div role="alert" className="directorAlert">
        {error || recovery.error || '此计划不在当前工作台。'}
      </div>}
      <footer className="directorFooter">
        {pendingApproval ? <Button type="primary" size="small" disabled={readOnly || !inCurrentTarget || !!busy}
          onClick={() => setShowRecovery(true)}>核对原确认</Button> : proposal ? <div className="directorActions">
          <Button size="small" disabled={disabled} onClick={() => void decide('dismiss')}>取消建议</Button>
          <BusyButton type="primary" size="small" loading={busy === 'proposal'}
            disabled={disabled || proposal.edits.some(item => drafts.has(item.shot_id))} onClick={() => void decide('apply')}>应用 {proposal.edits.length} 镜</BusyButton>
        </div> : <>
          <div className="directorModels">
            <Select<DirectorKind> size="small" aria-label="生成类型" value={kind} disabled={disabled}
              options={[{ value: 'video', label: '视频' }, { value: 'image', label: '图片' }]}
              onChange={value => { setKind(value); setModelId(''); }} />
            <Select size="small" aria-label="生成模型" title={model?.name} placeholder="暂无可用模型" value={model?.id} disabled={disabled}
              options={models.map(item => ({ value: item.id, label: item.name }))} onChange={setModelId} />
          </div>
          <div className="directorActions">
            <Dropdown trigger={['click']} menu={{ items: [
              { key: 'edit', label: '用助手修改所选镜头', disabled: !canEdit(shots) },
              { key: 'prompts', label: '仅优化所选提示词', disabled: !canEdit(shots) },
            ], onClick: ({ key }) => edit(shots, key === 'prompts') }}>
              <Button size="small" type="text" aria-label="镜头操作" disabled={disabled} icon={<Ellipsis size={16} />} />
            </Dropdown>
            <BusyButton type={model ? 'text' : 'primary'} size="small" loading={busy === 'build'} disabled={disabled || !canBuild}
              onClick={() => void build()}>只建分镜</BusyButton>
            {model && <Button type="primary" size="small" disabled={disabled || plan.pending || !!sceneDraft || hasDrafts || !shots.length || shots.length > 16 || !shots.every(canGenerate)}
              onClick={() => confirm(shots)}>{shots.length ? `生成 ${shots.length} ${unit[kind]}` : '选择镜头生成'}</Button>}
          </div>
        </>}
      </footer>
    </div>
    {visible && inCurrentTarget && (submission || showRecovery && pendingApproval) && <DirectorApprovalDialog plan={plan} submission={submission}
      pending={showRecovery ? pendingApproval : undefined} error={approvalError} busy={busy === 'approve'} onApprove={body => void approve(body)}
      onClose={() => { setShowRecovery(false); setSubmission(undefined); }} />}
    <Modal open={visible && inCurrentTarget && !!adoption} title="采用此版本？" okText="采用" cancelText="取消" confirmLoading={busy === 'adopt'}
      onCancel={() => { if (!lock.current) setAdoption(undefined); }} onOk={async () => { if (adoption && await adopt(adoption.shot, adoption.result)) setAdoption(undefined); }}>
      <p>只替换第 {adoption ? shotNumber(plan.shots.findIndex(shot => shot.id === adoption.shot.id)) : ''} 镜的当前版本，原作仍在历史中。</p>
      {error && <p role="alert">{error}</p>}
    </Modal>
    <Modal open={visible && !!preview} title={preview ? `${kindLabel[preview.kind]} · 版本 ${preview.version}` : ''} footer={null}
      onCancel={() => setPreview(undefined)} destroyOnHidden>
      {preview?.preview_url && (preview.kind === 'video' ? <video className="directorPreview" src={preview.preview_url} controls playsInline preload="metadata" />
        : <img className="directorPreview" src={preview.preview_url} alt="镜头候选图" />)}
    </Modal>
    {review && visible && inCurrentTarget && <DirectorReview plan={plan} initial={review} disabled={disabled}
      onRefresh={async () => accept(await directorApi.read(task.id))} onClose={() => setReview(undefined)}
      onLocate={onLocate && locate} onAdopt={adopt} />}
  </section>;
}

function DirectorSceneFields({ scene, draft, setDraft, references, disabled, onSave }: {
  scene: DirectorScene; draft?: DirectorScene; setDraft: (draft?: DirectorScene) => void;
  references: DirectorPlan['references']; disabled: boolean; onSave: (scene: DirectorScene) => void;
}) {
  const values = draft ?? scene;
  const update = (change: Partial<DirectorScene>) => setDraft({ ...values, ...change });
  return <details className="directorScene">
    <summary>本场参考 · {scene.reference_ids.length}{draft && ' · 未保存'}</summary>
    <div className="directorEditor">
      <label>共享参考图<DirectorReferenceSelect multiple label="本场参考图" references={references} values={values.reference_ids}
        disabled={disabled} onChange={reference_ids => update({ reference_ids })} /></label>
      <label>拍摄约束<Input.TextArea size="small" autoSize={{ minRows: 1, maxRows: 4 }} value={values.direction}
        maxLength={500} disabled={disabled} onChange={event => update({ direction: event.target.value })} /></label>
      {draft && <div className="directorEditActions">
        <Button size="small" onClick={() => setDraft(undefined)}>取消</Button>
        <Button size="small" type="primary" disabled={disabled} onClick={() => onSave(values)}>保存本场参考</Button>
      </div>}
    </div>
  </details>;
}

function DirectorReferenceSelect(props: { label: string; references: DirectorPlan['references']; disabled: boolean } & (
  { multiple: true; values: string[]; onChange: (ids: string[]) => void } |
  { multiple?: false; values: string | null; onChange: (id: string | null) => void }
)) {
  const ids = props.multiple ? props.values : props.values ? [props.values] : [];
  const options = props.references.map(ref => ({ value: ref.id, label: ref.name, preview: ref.preview_url }));
  ids.filter(id => !options.some(option => option.value === id)).forEach(value => options.push({ value, label: '参考已失效', preview: null }));
  return <>
    <Select size="small" aria-label={props.label} allowClear mode={props.multiple ? 'multiple' : undefined} placeholder="未选择"
      value={props.values ?? undefined} disabled={props.disabled} maxCount={props.multiple ? 9 : undefined} maxTagCount="responsive"
      options={options} optionRender={option => <span className="directorReferenceOption">
        {option.data.preview && <img src={option.data.preview} alt="" loading="lazy" />}{option.label}
      </span>} onChange={value => props.multiple ? props.onChange(value as string[]) : props.onChange((value as string | undefined) ?? null)} />
    {!!ids.length && <span className="directorReferences">{props.references.filter(ref => ref.preview_url && ids.includes(ref.id)).map(ref =>
      <img key={ref.id} src={ref.preview_url!} alt={ref.name} title={ref.name} loading="lazy" />)}</span>}
  </>;
}

function DirectorShotDiff({ plan, before, after, conflicted }: {
  plan: DirectorPlan; before: DirectorShotValues; after: DirectorShotValues; conflicted: boolean;
}) {
  const format = (key: keyof DirectorShotValues, value: DirectorShotValues[typeof key]) => {
    const refName = (id: string) => plan.references.find(ref => ref.id === id)?.name ?? '参考已失效';
    if (value === null || value === '') return '未设置';
    if (Array.isArray(value)) return value.map(refName).join('、') || '未选择';
    if (key === 'first_frame_id') return refName(String(value));
    if (key === 'shot_size') return sizes[value as keyof typeof sizes];
    if (typeof value === 'boolean') return value ? '沿用' : '不沿用';
    return String(value);
  };
  const fields = (Object.keys(fieldLabels) as (keyof DirectorShotValues)[]).filter(key =>
    JSON.stringify(before[key]) !== JSON.stringify(after[key]));
  return <div className="directorProposal">
    {conflicted && <p className="directorAlert">镜头版本已更新，请取消建议后重新选镜。</p>}
    {fields.map(key => <dl key={key}>
      <dt>{fieldLabels[key]}</dt>
      <dd><del>{format(key, before[key])}</del><span aria-hidden>→</span><ins>{format(key, after[key])}</ins></dd>
    </dl>)}
  </div>;
}

function DirectorShotRow({ shot, index, plan, kind, expanded, closing, toggle, onClosed, checked, onCheck, disabled, generationBlocked, onSave, onRedo, onReview, onPreview, onAdopt, onLocate, onDraft, onCheckStatus }: {
  shot: DirectorShot; index: number; plan: DirectorPlan; kind: DirectorKind; expanded: boolean; closing: boolean; toggle: () => void; onClosed: () => void;
  checked: boolean; onCheck: (checked: boolean) => void; disabled: boolean; generationBlocked: boolean;
  onSave: (revision: string, values: DirectorShotValues, done: () => void) => void;
  onRedo: (result: DirectorResult) => void; onReview?: () => void; onPreview: (result: DirectorResult) => void;
  onAdopt: (result: DirectorResult) => void; onLocate?: (id: string, take?: { kind: DirectorKind; mediaId: string | null }) => void;
  onDraft: (dirty: boolean) => void; onCheckStatus: () => void;
}) {
  const id = useId();
  const entry = useRef<HTMLButtonElement>(null);
  const [draft, setDraft] = useState<{ revision: string; values: DirectorShotValues }>();
  const last = shot.results.filter(result => result.kind === kind).at(-1) ?? shot.results.at(-1);
  const proposal = plan.proposal?.edits.find(edit => edit.shot_id === shot.id);
  const step = shot.steps.find(item => item.kind === kind) ?? shot.steps[0];
  const settled = last?.status === 'succeeded';
  const status = draft ? '未保存' : step ? stepLabel[step.status] : shot.error ? '未提交' : last
    ? last.adopted ? '已采用' : settled && last.kind === 'video' && shot.adopted_video ? '有新候选' : statusLabel[last.status]
    : shot.adopted_video ? '已采用' : '未提交';
  const update = (fields: Partial<DirectorShotValues>) => {
    if (!draft) onDraft(true);
    setDraft(current => ({ revision: current?.revision ?? shot.revision,
      values: { ...(current?.values ?? valuesFor(shot)), ...fields } }));
  };
  const values = draft?.values ?? valuesFor(shot);
  const closeEdit = () => { setDraft(undefined); onDraft(false); entry.current?.focus(); };
  return <li className="directorShot" data-status={shot.error ? 'failed' : last?.status}>
    <div className="directorRow">
      <Checkbox aria-label={`选择第 ${index + 1} 镜`} checked={checked} onChange={event => onCheck(event.target.checked)} disabled={disabled} />
      <button type="button" ref={entry} className="directorExpand" aria-expanded={expanded} aria-controls={id} onClick={toggle}>
        <span className="directorIndex">{shotNumber(index)}</span>
        <span className="directorTitle" title={shot.title}>{shot.shot_size ? `${sizes[shot.shot_size]} · ` : ''}{shot.title}</span>
        <span className="directorSeconds">{shot.duration_seconds} 秒</span>
        <span className="directorStatus">{proposal ? '待审' : status}</span><ChevronDown size={14} aria-hidden />
      </button>
    </div>
    {proposal && plan.proposal && <DirectorShotDiff plan={plan} before={plan.proposal.before[shot.id]} after={proposal.values}
      conflicted={proposal.revision !== shot.revision} />}
    <div className="directorDetails" data-open={expanded} inert={!expanded} id={id}
      onTransitionEnd={event => { if (event.currentTarget === event.target && !expanded) onClosed(); }}>
      <div className="directorClip">
      {(expanded || closing) && <div className="directorEditor">
        {shot.adopted_video && <div className="directorCurrentTake">
          <strong>当前采用 · A</strong>
          <div className="directorResultActions">
            {shot.adopted_video.preview_url && onReview && <Button size="small" type="text" onClick={onReview} icon={<Play size={14} />}>预览</Button>}
            {onLocate && <Button size="small" type="text" onClick={() => onLocate(shot.adopted_video!.destination_id)} icon={<MapPin size={14} />}>定位</Button>}
          </div>
        </div>}
        {!!shot.steps.length && <ul className="directorSteps" aria-label="本批步骤">{shot.steps.map(item =>
          <li key={item.kind} data-status={item.status}>{kindLabel[item.kind]} · {item.message ?? stepLabel[item.status]}</li>)}</ul>}
        {!!shot.results.length && <ul className="directorResults" aria-label="生成结果">{[...shot.results].reverse().map(result =>
          <li key={result.generation_id} data-status={result.status}>
            <div><strong>{kindLabel[result.kind]} · 第 {result.version} 版</strong><span>{statusLabel[result.status]}{result.adopted ? ' · 已采用' : result.status === 'succeeded' ? ' · 候选' : ''}</span></div>
            {result.error && result.error !== '生成失败' && <span className="directorResultError">{result.error}{result.status === 'unknown' ? ` · ${result.generation_id}` : ''}</span>}
            <div className="directorResultActions">
              {result.preview_url && <Button size="small" type="text" onClick={() => onPreview(result)} icon={<Play size={14} />}>预览</Button>}
              {onLocate && <Button size="small" type="text" onClick={() => onLocate(result.destination_id, result.adopted ? undefined : { kind: result.kind, mediaId: result.media_id })} icon={<MapPin size={14} />}>定位</Button>}
              {result.status === 'unknown' && <Button size="small" type="text" onClick={onCheckStatus}>核对原任务</Button>}
              {result.can_redo && <Button size="small" type="text" disabled={disabled || generationBlocked || !!draft || !!plan.proposal || plan.pending || (!shot.built && plan.mode === 'manual')} onClick={() => onRedo(result)} icon={<RotateCcw size={14} />}>{result.status === 'failed' ? '重试' : '重做'}</Button>}
              {result.status === 'succeeded' && result.media_id && !result.adopted && <Button size="small" disabled={disabled} onClick={() => onAdopt(result)}>采用</Button>}
            </div>
          </li>)}</ul>}
        {shot.reason && <p className="directorReason">{shot.reason}</p>}
        <label>镜头名称<Input size="small" disabled={disabled} maxLength={120} value={values.title} onChange={event => update({ title: event.target.value })} /></label>
        <div className="directorFieldPair">
          <label>景别<Select size="small" aria-label="景别" allowClear value={values.shot_size ?? undefined} disabled={disabled}
            options={Object.entries(sizes).map(([value, label]) => ({ value, label }))} onChange={value => update({ shot_size: value ?? null })} /></label>
          <label>时长（秒）<InputNumber size="small" disabled={disabled} min={1} max={60} precision={0} value={values.duration_seconds}
            onChange={value => { if (value !== null) update({ duration_seconds: value }); }} /></label>
        </div>
        <label>动作<Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} disabled={disabled} value={values.action} maxLength={4000} onChange={event => update({ action: event.target.value })} /></label>
        <label>运镜<Input size="small" disabled={disabled} value={values.camera} maxLength={1000} onChange={event => update({ camera: event.target.value })} /></label>
        <label>参考图<DirectorReferenceSelect multiple label="此镜参考图" references={plan.references} values={values.reference_ids}
          disabled={disabled} onChange={reference_ids => update({ reference_ids })} /></label>
        <Checkbox checked={values.inherit_scene_references} disabled={disabled}
          onChange={event => update({ inherit_scene_references: event.target.checked })}>沿用本场参考</Checkbox>
        {values.inherit_scene_references && !!plan.scene.reference_ids.length && <div className="directorReferences" aria-label="沿用的本场参考">
          {effectiveReferenceIds(plan, values).filter(id => !values.reference_ids.includes(id)).map(id => {
            const ref = plan.references.find(item => item.id === id);
            return ref?.preview_url ? <img key={id} src={ref.preview_url} alt={ref.name} title={ref.name} loading="lazy" />
              : <span key={id}>{ref?.name ?? '参考已失效'}</span>;
          })}
        </div>}
        <label>视频首帧<DirectorReferenceSelect label="视频首帧" references={plan.references} values={values.first_frame_id}
          disabled={disabled} onChange={first_frame_id => update({ first_frame_id })} /></label>
        <label>图片提示词<Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} disabled={disabled} value={values.image_prompt} maxLength={4000} onChange={event => update({ image_prompt: event.target.value })} /></label>
        <label>视频提示词<Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} disabled={disabled} value={values.video_prompt} maxLength={4000} onChange={event => update({ video_prompt: event.target.value })} /></label>
        {draft && <div className="directorEditActions"><Button size="small" onClick={closeEdit}>取消</Button><Button size="small" type="primary"
          disabled={disabled || !values.title.trim() || !values.action.trim()} onClick={() => onSave(draft.revision, values, closeEdit)}>保存此镜</Button></div>}
        {shot.target_id && onLocate && !shot.results.length && <Button size="small" type="link" onClick={() => onLocate(shot.target_id!)} icon={<MapPin size={14} />}>定位分镜</Button>}

      </div>}
      </div>
    </div>
  </li>;
}
