import { projectAssetsApi } from '@host/api/creation/assets/management';
import { serverDate } from '@host/shared/dates';
import { storyboardApi } from '@host/api/creation/storyboard/shots';
import { subjectsApi } from '@host/api/creation/subjects/subjects';
import { episodesApi } from '@host/api/creation/writing/episodes';
import { settingsApi } from '@host/api/creation/writing/settings';
import { storyApi } from '@host/api/creation/writing/story';
import { errorMessage } from '@host/api/http';
import { imageGroups } from '@host/api/media/image-groups';
import { SubjectInfo } from '@host/features/creation/shared/subjects/subjectInfo';
import { PreviewImage } from '@host/shared/ui/ImagePreview';
import type { LibraryAssetRead, Scope } from '@host/types/creation/assets/management';
import type { ShotRead } from '@host/types/creation/storyboard/shots';
import type { SubjectRead } from '@host/types/creation/subjects/subjects';
import type { ArchivePreviewProps, ArchiveRecordsProps, ArchiveResourceProps } from '@host/types/creation/workspaces/archiveView';
import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import type { ImageGroup, ImageTargetKind } from '@host/types/media/image-groups';
import { Button, Spin, Tabs } from 'antd';
import { Fragment, useEffect, useMemo, useState, type ReactNode } from 'react';
import { subjectFieldValue, subjectSchema } from './subjectModel';

export function ArchivePreview({ projectId, workspaceId }: ArchivePreviewProps) {
  const scope: Scope = useMemo(() => ({ kind: 'project', projectId, workspaceId }), [projectId, workspaceId]);
  const settings = useMemo(() => () => settingsApi.get(projectId, workspaceId), [projectId, workspaceId]);
  const story = useMemo(() => () => storyApi.get(projectId, workspaceId), [projectId, workspaceId]);
  const episodes = useMemo(() => (offset: number, signal: AbortSignal) => episodesApi.list(projectId, workspaceId, offset, 20, signal), [projectId, workspaceId]);
  const assets = useMemo(() => (offset: number, signal: AbortSignal) => projectAssetsApi.list(scope, { offset, limit: 20 }, signal), [scope]);
  return <Tabs className="writingArchiveTabs" items={[
    { key: 'settings', label: '作品设置', children: <ArchiveResource load={settings}>{(value) => <>
      <dl className="writingArchiveSettings">{[
        ['创作来源', value.origin ? { idea: '从想法开始', novel: '从小说改编', outline: '从大纲扩写', script: '已有剧本' }[value.origin] : '未选择'],
        ['作品类型', value.format === 'series' ? '多剧集' : '单集'],
        ['计划集数', value.planned_episode_count === null ? '未设置' : value.planned_episode_count + ' 集'],
        ['单集时长', value.target_episode_duration_seconds === null ? '未设置' : value.target_episode_duration_seconds + ' 秒'],
        ['画幅', value.aspect_ratio ?? '未设置'], ['题材', value.genre || '未设置'], ['画风风格', value.visual_style || '未设置'],
        ['受众性别', value.audience_gender ? { all: '不限', female: '女性', male: '男性' }[value.audience_gender] : '未设置'],
        ['受众年龄', value.audience_age ? { all: '全龄', young: '青年', middle: '中年', senior: '中老年' }[value.audience_age] : '未设置'],
      ].map(([label, text]) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}</dl>
      <ArchiveText sections={[['载入原文', value.source_text]]} />
    </>}</ArchiveResource> },
    { key: 'story', label: '故事', children: <ArchiveResource load={story}>{(value) =>
      <ArchiveText sections={[['一句话故事', value.logline], ['故事梗概', value.synopsis], ['世界背景', value.world_background], ['全局大纲', value.global_outline]]} />}
    </ArchiveResource> },
    { key: 'episodes', label: '分集与镜头', children: <ArchiveRecords load={episodes}>{(episode) =>
      <ArchiveEpisode scope={scope} episode={episode} />}</ArchiveRecords> },
    { key: 'subjects', label: '主体', children: <>
      <ArchiveSubjects projectId={projectId} workspaceId={workspaceId} archived={false} />
      <ArchiveDetails title="已归档主体"><ArchiveSubjects projectId={projectId} workspaceId={workspaceId} archived /></ArchiveDetails>
    </> },
    { key: 'assets', label: '资产', children: <ArchiveRecords load={assets}>{(asset) => <ArchiveAsset asset={asset} />}</ArchiveRecords> },
  ]} />;
}

function ArchiveEpisode({ scope, episode }: { scope: Scope; episode: EpisodeSummary }) {
  const read = useMemo(() => () => episodesApi.get(scope.projectId, scope.workspaceId, episode.id), [scope, episode.id]);
  const shots = useMemo(() => (offset: number, signal: AbortSignal) => storyboardApi(scope.projectId, scope.workspaceId, episode.id).shots(signal, false, offset, 20), [scope, episode.id]);
  return <ArchiveDetails title={'第 ' + String(episode.position).padStart(2, '0') + ' 集' + (episode.title ? ' · ' + episode.title : '')}>
    <ArchiveResource load={read}>{(value) => <ArchiveText sections={[['本集大纲', value.outline], ['剧本正文', value.script]]} />}</ArchiveResource>
    <h3>镜头</h3>
    <ArchiveRecords load={shots}>{(shot) => <ArchiveShot scope={scope} shot={shot} />}</ArchiveRecords>
  </ArchiveDetails>;
}

function ArchiveSubjects({ projectId, workspaceId, archived }: ArchivePreviewProps & { archived: boolean }) {
  const load = useMemo(() => (offset: number) => subjectsApi.list(projectId, workspaceId, { archived, offset, limit: 20 }), [projectId, workspaceId, archived]);
  return <ArchiveRecords load={load}>{(subject) =>
    <ArchiveDetails title={subject.name}><ArchiveSubject subject={subject} /></ArchiveDetails>}</ArchiveRecords>;
}

function ArchiveSubject({ subject }: { subject: SubjectRead }) {
  const schema = subjectSchema[subject.kind];
  return <SubjectInfo name={subject.name} metadata={Object.entries(subject.profile).map(([key, value]) => ({
    label: schema.fields.find((field) => field.key === key)?.label ?? key, value: subjectFieldValue(key, value),
  }))} sections={[{ label: '一句话设定', value: subject.summary }, { label: '描述', value: subject.description }].filter((section) => section.value)} />;
}

function ArchiveAsset({ asset }: { asset: LibraryAssetRead }) {
  return <ArchiveDetails title={subjectSchema[asset.kind].label + ' · ' + asset.name}>
    {asset.subject && <ArchiveSubject subject={asset.subject} />}
    {asset.image && <PreviewImage src={asset.image.url} alt={asset.name + '当前图片'} presentation="standard-creation" />}
    <ArchiveDetails title="图片历史"><ArchiveImages kind="asset" targetId={asset.id} /></ArchiveDetails>
  </ArchiveDetails>;
}

function ArchiveShot({ scope, shot }: { scope: Scope; shot: ShotRead }) {
  const videos = useMemo(() => (offset: number, signal: AbortSignal) => storyboardApi(scope.projectId, scope.workspaceId, shot.episode_id).videos(shot.id, offset, signal), [scope, shot.id, shot.episode_id]);
  const labels = { wide_shot: '远景', full_shot: '全景', medium_shot: '中景', close_up: '近景', extreme_close_up: '特写', two_shot: '双人镜头' };
  return <ArchiveDetails title={String(shot.position).padStart(2, '0') + ' · ' + (shot.title || '未命名镜头')}>
    <dl className="writingArchiveSettings"><div><dt>景别</dt><dd>{shot.shot_size ? labels[shot.shot_size] : '未设置'}</dd></div>
      <div><dt>预期时长</dt><dd>{shot.duration_ms / 1000} 秒</dd></div></dl>
    <ArchiveText sections={[['分镜脚本', shot.script], ['机位角度', shot.details.camera_angle ?? ''], ['运镜', shot.details.camera_movement ?? ''], ['来源原文', shot.source_excerpt]]} />
    {shot.asset_ids.length > 0 && <ArchiveDetails title="关联资产">{shot.asset_ids.map((id) => <ArchiveLinkedAsset key={id} scope={scope} id={id} />)}</ArchiveDetails>}
    {shot.image?.url && <PreviewImage src={shot.image.url} alt={shot.title + '当前分镜图'} presentation="standard-creation" />}
    {shot.video?.url && <video src={shot.video.url} controls preload="metadata" aria-label={shot.title + '当前视频'} />}
    <ArchiveDetails title="图片历史"><ArchiveImages kind="shot" targetId={shot.id} /></ArchiveDetails>
    <ArchiveDetails title="视频历史"><ArchiveRecords load={videos}>{(video) => <figure>
      {video.url && <video src={video.url} controls preload="metadata" aria-label="历史镜头视频" />}
      <figcaption>{video.is_current ? '当前视频 · ' : ''}{video.created_at && mediaTime(video.created_at)}
        {video.media.duration_ms !== null && ' · ' + video.media.duration_ms / 1000 + ' 秒'}</figcaption>
    </figure>}</ArchiveRecords></ArchiveDetails>
  </ArchiveDetails>;
}

function ArchiveLinkedAsset({ scope, id }: { scope: Scope; id: string }) {
  const load = useMemo(() => (signal: AbortSignal) => projectAssetsApi.detail(scope, id, signal), [scope, id]);
  return <ArchiveResource load={load}>{(asset) => <ArchiveAsset asset={asset} />}</ArchiveResource>;
}

function ArchiveImages({ kind, targetId }: { kind: ImageTargetKind; targetId: string }) {
  const load = useMemo(() => (offset: number, signal: AbortSignal) => imageGroups.history(kind, targetId, offset, signal), [kind, targetId]);
  return <ArchiveRecords load={load}>{(group) => <ArchiveImageGroup group={group} />}</ArchiveRecords>;
}

function ArchiveImageGroup({ group }: { group: ImageGroup }) {
  const load = useMemo(() => (signal: AbortSignal) => imageGroups.detail(group.id, signal), [group.id]);
  return <ArchiveDetails title={mediaTime(group.created_at) + (group.is_current ? ' · 当前图片组' : '')}>
    <ArchiveResource load={load}>{(value) => <div className="writingArchiveImages">{value.items.map((item) => <figure key={item.id}>
      {item.url ? <PreviewImage src={item.url} alt={'图片 ' + item.output_index} presentation="standard-creation" /> : <p>{item.error || '此位置尚无图片'}</p>}
      <figcaption>图片 {item.output_index}{item.width && item.height ? ' · ' + item.width + ' × ' + item.height : ''}</figcaption>
      {item.history.length > 0 && <ArchiveDetails title="处理前原图">{item.history.map((media, index) =>
        media.url && <PreviewImage key={media.media_id + ':' + index} src={media.url} alt="处理前原图" presentation="standard-creation" />)}</ArchiveDetails>}
    </figure>)}</div>}</ArchiveResource>
  </ArchiveDetails>;
}

function ArchiveDetails({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <details className="writingArchiveDetails" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>{title}</summary>{open && <div className="writingArchiveDetailBody">{children}</div>}
  </details>;
}

function ArchiveText({ sections }: { sections: [string, string][] }) {
  const filled = sections.filter(([, value]) => value);
  return filled.length ? <div className="writingArchiveText">{filled.map(([label, value]) =>
    <section key={label}><h3>{label}</h3><p>{value}</p></section>)}</div> : <p className="writingArchiveEmpty">暂无内容</p>;
}

function ArchiveResource<T>({ load, children }: ArchiveResourceProps<T>) {
  const [value, setValue] = useState<T | null>(null), [loading, setLoading] = useState(true);
  const [error, setError] = useState(''), [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    void load(controller.signal).then((result) => { if (!controller.signal.aborted) setValue(result); })
      .catch((cause) => { if (!controller.signal.aborted) setError(errorMessage(cause)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [load, revision]);
  if (loading) return <div className="writingArchiveEmpty" role="status"><Spin /></div>;
  if (error) return <div role="alert" className="writingArchiveError">{error}<Button size="small" onClick={() => setRevision((number) => number + 1)}>重新读取</Button></div>;
  return value !== null ? <>{children(value)}</> : null;
}

function ArchiveRecords<T extends { id: string }>({ load, children }: ArchiveRecordsProps<T>) {
  const [items, setItems] = useState<T[]>([]), [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0), [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true), [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    void load(offset, controller.signal).then((page) => {
      if (controller.signal.aborted) return;
      setItems((current) => offset === 0 ? page.items : [...current, ...page.items]); setTotal(page.total);
    }).catch((cause) => { if (!controller.signal.aborted) setError(errorMessage(cause)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [load, offset, revision]);
  return <>
    {items.map((item) => <Fragment key={item.id}>{children(item)}</Fragment>)}
    {loading && <div className="writingArchiveEmpty" role="status"><Spin /></div>}
    {error && <div role="alert" className="writingArchiveError">{error}<Button size="small" onClick={() => setRevision((number) => number + 1)}>重新读取</Button></div>}
    {!loading && !error && !items.length && <p className="writingArchiveEmpty">暂无记录</p>}
    {!loading && !error && items.length < total && <Button onClick={() => setOffset(items.length)}>加载更多</Button>}
  </>;
}

function mediaTime(value: string) {
  return serverDate(value).toLocaleString('zh-CN');
}
