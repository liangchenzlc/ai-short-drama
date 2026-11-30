import { kindLabel, shotNumber, shotVersion, unit, effectiveReferenceIds } from './directorPresentation';
import type { DirectorApproval, DirectorKind, DirectorModel, DirectorPlan, DirectorResult, DirectorShot, DirectorStep } from '@host/types/assistant/director';
import { Checkbox, Modal, Select } from 'antd';
import { useState } from 'react';

export type DirectorSubmission = { shots: DirectorShot[]; model: DirectorModel; sceneRevision: string; drafts: ReadonlySet<string>; redo?: DirectorResult };
export type PendingDirectorApproval = { body: DirectorApproval; key: string };

type DirectorApprovalDialogProps = {
  plan: DirectorPlan;
  submission?: DirectorSubmission;
  pending?: PendingDirectorApproval;
  error?: string;
  busy: boolean;
  onApprove: (body: DirectorApproval) => void;
  onClose: () => void;
};

function inputIssue(plan: DirectorPlan, shot: DirectorShot, model: DirectorModel, hasDependency: boolean) {
  const first = model.kind === 'video' ? shot.first_frame_id : null;
  const references = effectiveReferenceIds(plan, shot).filter(id => id !== first);
  const catalog = new Set(plan.references.map(ref => ref.id));
  if ((first && !catalog.has(first)) || references.some(id => !catalog.has(id))) return '参考素材已失效，请重新选择。';
  if (model.kind !== 'video') return '';
  if (first && hasDependency) return '已有首帧，不能再指定本批图片。';
  if ((first || hasDependency) && (!model.first_frame || references.length)) return '不支持首帧与当前参考的组合，请调整参考或更换模型。';
  if (!first && !hasDependency && references.length && !model.reference_images) return '不支持普通参考，请更换模型或指定首帧。';
  return '';
}

export function DirectorApprovalDialog({ plan, submission, pending, error, busy, onApprove, onClose }: DirectorApprovalDialogProps) {
  const [keyframe, setKeyframe] = useState<{ source: DirectorShot; model: DirectorModel }>();
  const [dependent, setDependent] = useState<string[]>([]);
  const source = keyframe?.source;
  const imageModels = plan.models.filter(model => model.kind === 'image');
  const canLink = submission?.model.kind === 'video' && submission.model.first_frame
    && !submission.redo && !!imageModels.length;
  const numberFor = (id: string) => shotNumber(plan.shots.findIndex(shot => shot.id === id));
  const imageSources = canLink ? plan.shots.filter(shot => {
    const latest = shot.results.filter(result => result.kind === 'image').at(-1);
    if (submission.drafts.has(shot.id) || submission.shots.length === 16 && !submission.shots.some(item => item.id === shot.id)) return false;
    return !!shot.image_prompt.trim() && !shot.pending && (!latest ||
      (latest.status === 'succeeded' || latest.status === 'failed') && latest.revision !== shot.revision);
  }) : [];
  const stepFor = (shot: DirectorShot, model: DirectorModel): DirectorStep => ({
    ...shotVersion(shot), kind: model.kind, model_id: model.id, model_revision: model.revision,
  });
  const steps = submission?.shots.map(shot => ({
    ...stepFor(shot, submission.model),
    ...(source && dependent.includes(shot.id) ? { after_image_shot_id: source.id } : {}),
    ...(submission.redo ? { redo_generation_id: submission.redo.generation_id } : {}),
  })) ?? [];
  const body: DirectorApproval = pending?.body ?? { mode: 'automatic', scene_revision: submission?.sceneRevision ?? plan.scene.revision, steps: [
    ...(keyframe ? [stepFor(keyframe.source, keyframe.model)] : []), ...steps,
  ] };
  const counts = (['image', 'video'] as const).flatMap(kind => {
    const selected = body.steps.filter(step => step.kind === kind);
    return selected.length ? [{ kind, selected, label: `${selected.length} ${unit[kind]}` }] : [];
  });
  const issue = source && !imageSources.some(shot => shot.id === source.id && shot.revision === source.revision)
    ? '关键帧来源已变化，请重新选择。' : source && !dependent.length ? '请选择使用这张首帧的镜头。'
    : submission && plan.scene.revision !== submission.sceneRevision ? '本场参考已更新，请返回后重新确认。' : '';
  const modelChanged = !pending && body.steps.some(step => !plan.models.some(model => model.id === step.model_id && model.revision === step.model_revision));
  const issues = submission && !pending ? submission.shots.flatMap(shot => {
    const fresh = plan.shots.find(item => item.id === shot.id);
    const message = shot.revision !== fresh?.revision ? '内容已变化，请返回后重新确认。'
      : inputIssue(plan, shot, submission.model, !!source && dependent.includes(shot.id));
    return message ? [`${numberFor(shot.id)} · ${message}`] : [];
  }) : [];
  return <Modal open title={`生成 ${counts.map(count => count.label).join('、')}`}
    okText={pending ? '核对原确认' : '确认生成'} cancelText="返回" confirmLoading={busy}
    okButtonProps={{ disabled: !pending && (!!issue || !!issues.length || modelChanged || !body.steps.length) }}
    onCancel={() => { if (!busy) onClose(); }} onOk={() => onApprove(body)}>
    <div className="directorConfirm">
      <div className="directorConfirmList" aria-label="生成清单">
        {counts.map(({ kind, selected, label }) => <div key={kind} className="directorConfirmGroup">
          {counts.length > 1 && <h3>{label}</h3>}
          <ul>{selected.map(step => <li key={step.shot_id}>
            <span>{numberFor(step.shot_id)} · {plan.models.find(model => model.id === step.model_id)?.name ?? step.model_id}</span>
            {step.after_image_shot_id && <span>首帧用 {numberFor(step.after_image_shot_id)} 的图片</span>}
          </li>)}</ul>
        </div>)}
      </div>
      {!pending && !!imageSources.length && <details className="directorDependency">
        <summary>加生成一张关键帧（可选）</summary>
        <label>本批新首帧<Select aria-label="本批新首帧" placeholder="不生成图片" allowClear value={source?.id}
          options={imageSources.map(shot => ({ value: shot.id, label: `${numberFor(shot.id)} · ${shot.title}` }))}
          onChange={id => {
            const next = imageSources.find(shot => shot.id === id);
            setKeyframe(next ? { source: next, model: imageModels[0] } : undefined);
            setDependent([]);
          }} /></label>
        {source && <>
          <label>关键帧模型<Select aria-label="关键帧模型" value={keyframe?.model.id} onChange={id => {
            const model = imageModels.find(item => item.id === id);
            if (model) setKeyframe({ source, model });
          }}
            options={imageModels.map(model => ({ value: model.id, label: model.name }))} /></label>
          <fieldset><legend>用作这些镜头的首帧</legend>
            <Checkbox.Group value={dependent} onChange={setDependent} options={submission?.shots.map(shot => ({
              value: shot.id, label: numberFor(shot.id), disabled: !!shot.first_frame_id,
            }))} />
          </fieldset>
        </>}
      </details>}
      {body.steps.some(step => plan.shots.some(shot => shot.id === step.shot_id && !shot.built)) && <p>同时建立清单中尚未创建的分镜。</p>}
      <p>生成可能产生模型费用，不会替换已采用版本。</p>
      {pending && <p>上一笔确认尚未核实。只会按原确认核对，不会另开一批。</p>}
      {(error || issue || modelChanged || !!issues.length) && <p role="alert" className="directorConfirmError">
        {[error, issue, modelChanged && '模型已变化，请返回后重新确认。', ...issues].filter(Boolean).join(' ')}
      </p>}
    </div>
  </Modal>;
}
