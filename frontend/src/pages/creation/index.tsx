import { StudioFeedback } from '@host/shared/ui/StudioFeedback';
import { useWorkbenchGenerationObserver, WorkbenchGenerationsContext } from '@host/features/creation/workspace/sync/workbenchGenerations';
import { StarOutlined } from '@ant-design/icons';
import { assistantApi } from '@host/api/assistant/conversations/requests';
import { ApiError } from '@host/api/http';
import { workspacesApi } from '@host/api/creation/workspaces/lifecycle';
import { projectsApi } from '@host/api/projects/management';
import { withCreationView } from '@host/features/assistant/runtime/agent-navigation';
import { useWorkbenchSync } from '@host/features/creation/workspace/sync/workbenchSources';
import { WorkbenchSyncContext } from '@host/features/creation/workspace/sync/workbenchSync';
import { StandardSaveStatus } from '@host/features/creation/shared/feedback/StandardSaveStatus';
import { flushStandardProjectSessions } from '@host/features/creation/shared/sessions/registry';
import { CreationWorkspace } from '@host/features/creation/workspace/layout/CreationWorkspace';
import {
  assistantView,
  replaceCreationView,
  selectAssistantConversation,
  selectCreationObject,
  setAssistantOpen,
} from '@host/features/creation/workspace/navigation/assistant-navigation';
import { creationStages } from '@host/features/creation/workspace/navigation/StageNav';
import { TopStepNav } from '@host/features/creation/workspace/navigation/TopStepNav';
import { EpisodePicker } from '@host/features/creation/workspace/navigation/episodePicker';
import { useWritingWorkspace } from '@host/features/creation/writing/workbench/useWritingWorkspace';
import { WritingSyncReview } from '@host/features/creation/writing/workbench/writingWorkbench';
import { writingAssistantContext } from '@host/features/creation/writing/workbench/assistantContext';
import { installWritingNavigationGuard } from '@host/features/creation/writing/sessions/writing-navigation';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { accountStorage, workflowStorage } from '@host/features/identity/storage/account-storage';
import { ProjectNameEditor } from '@host/features/projects/management/ProjectNameEditor';
import { preloadable } from '@host/shared/async/preloadable';
import { projectPath } from '@host/shared/navigation/paths';
import { Icon } from '@host/shared/ui/Icon';
import type { AssistantMentionReference, AssistantMessageContext, AssistantReference } from '@host/types/assistant/api';
import type { AgentSubject } from '@host/types/assistant/references/agent-scope';
import type { CreationPreferences, CreationStage as StageId } from '@host/types/creation/workspace/model';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { RemoteProject } from '@host/types/projects/management';
import type { ProjectSession } from '@host/types/projects/model';
import { Button, Spin } from 'antd';
import { lazy, Suspense, useCallback, useContext, useEffect, useRef, useState, type ComponentProps } from 'react';
import { UNSAFE_NavigationContext, useLocation, useNavigate, useParams } from 'react-router-dom';
import '../../features/assistant/runtime/agents.css';
import './index.css';
const loadSourceStage = () => import('./script/index');
const loadAssetsStage = () => import('./assets/index');
const loadStoryboardStage = () => import('./storyboard/index');
const CreativeAssistantPanel = lazy(() =>
  import('../../features/assistant/panel/CreativeAssistantPanel').then((module) => ({
    default: module.CreativeAssistantPanel,
  })),
);
const SourceStage = preloadable(() => loadSourceStage().then((module) => ({ default: module.SourceStage })));
const AssetsStage = preloadable(() => loadAssetsStage().then((module) => ({ default: module.AssetsStage })));
const StoryboardStage = preloadable(() =>
  loadStoryboardStage().then((module) => ({ default: module.StoryboardStage })),
);

export async function preloadCreationStage(stage?: string): Promise<void> {
  if (stage === 'source' || stage === 'script') await SourceStage.preload();
  else if (stage === 'assets') await AssetsStage.preload();
  else if (stage === 'storyboard' || stage === 'video') await StoryboardStage.preload();
}

export function CreationPage(props: ComponentProps<typeof CreationPageBody>) {
  const { user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const workspace = new URLSearchParams(location.search).get('workspace');
  if (!user || !props.project.activeWorkspaceId) return <div className="studio-empty" role="status">正在读取工作台…</div>;
  if (workspace !== null && workspace !== props.project.activeWorkspaceId)
    return <div className="studio-empty" role="status"><p>来源工作台当前不可用。</p>
      <Button onClick={() => navigate(projectPath(props.session.projectId))}>打开当前工作台</Button>
      <Button onClick={() => navigate('/projects')}>返回项目列表</Button></div>;
  return (
    <CreationPageBody
      key={`${user?.id ?? 'anonymous'}:${props.session.projectId}:${props.project.projectId}:${props.project.activeWorkspaceId}`}
      {...props}
    />
  );
}
function CreationPageBody({
  session,
  project,
  onProjectUpdated,
}: {
  session: ProjectSession;
  project: RemoteProject;
  onProjectUpdated: (project: RemoteProject) => void;
}) {
  const auth = useAuth();
  const [value, setValue] = useState<CreationPreferences>({
    models: {
      script: '',
      analysis: '',
      assetImage: '',
      storyboardText: '',
      storyboardImage: '',
      video: '',
    },
  });
  const storyboardBarrier = useRef<NavigationBarrier | null>(null);
  const extractionBarrier = useRef<NavigationBarrier | null>(null);
  const nameBarrier = useRef<NavigationBarrier | null>(null);
  const registerNameBarrier = useCallback((barrier: NavigationBarrier | null) => {
    nameBarrier.current = barrier;
  }, []);
  const sourceBarrier = useRef<NavigationBarrier | null>(null);
  const getStoryboardBarrier = useRef(() => ({
    hasUnsettled: () =>
      !!nameBarrier.current?.hasUnsettled() ||
      !!sourceBarrier.current?.hasUnsettled() ||
      !!storyboardBarrier.current?.hasUnsettled() ||
      !!extractionBarrier.current?.hasUnsettled(),
    hasMemoryOnlyChanges: () =>
      [nameBarrier.current, sourceBarrier.current, storyboardBarrier.current, extractionBarrier.current]
        .some((barrier) => !!barrier?.hasMemoryOnlyChanges?.()),
    flush: async () => {
      for (const barrier of [
        nameBarrier.current,
        sourceBarrier.current,
        storyboardBarrier.current,
        extractionBarrier.current,
      ]) {
        if (barrier?.hasUnsettled() && !(await barrier.flush())) return false;
      }
      return true;
    },
  })).current;
  const { sync, subscribed, sourceError, retrySources } = useWorkbenchSync(auth.user?.id ?? 'anonymous', session.projectId, project.activeWorkspaceId!);
  const nativeReady = subscribed || !!sourceError;
  const generationsObserver = useWorkbenchGenerationObserver(sync, nativeReady);
  const writing = useWritingWorkspace(session.projectId, project.activeWorkspaceId!, auth.user?.id ?? 'anonymous', sync, nativeReady);
  const writingRef = useRef(writing); writingRef.current = writing;
  const restoreTarget = useRef<string | null>(null);
  const { navigator } = useContext(UNSAFE_NavigationContext);
  useEffect(() => installWritingNavigationGuard(navigator, { getSnapshot: () => ({ loaded: writingRef.current.loaded, dirty: writingRef.current.hasUnsettled(), busy: writingRef.current.busy, status: writingRef.current.status }), hasMemoryOnlyChanges: () => writingRef.current.hasMemoryOnlyChanges() }, window, getStoryboardBarrier), [navigator, getStoryboardBarrier]);
  useEffect(() => {
    if (auth.user?.id && project.ownerUserId === auth.user.id && project.workspaceMode === 'standard') {
      const key = `writing-demo:v1:${session.projectId}`;
      accountStorage(auth.user.id).removeItem(key); workflowStorage().removeItem(key);
    }
  }, [auth.user?.id, project.ownerUserId, project.workspaceMode, session.projectId]);
  const workflow = value;
  const { stage } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const updateParameters = useCallback(
    (update: (previous: URLSearchParams) => URLSearchParams) => {
      replaceCreationView(projectPath(session.projectId), navigate, update);
    },
    [session.projectId, navigate],
  );
  const parameters = assistantView(location.search);
  const step = stage === 'storyboard' && writing.episodes.length > 0 ? 'storyboard'
    : stage === 'script' ? 'source' : (creationStages.find((item) => item.id === stage)?.id ?? 'source');
  const requestedEpisode = parameters.get('episode');
  const isSeries = writing.multipleEpisodes;
  const currentEpisode = !isSeries ? writing.episodes[0] : requestedEpisode !== null ? writing.episodes.find((item) => item.id === requestedEpisode) : (step === 'storyboard' ? writing.episodes[0] : undefined);
  const episodeSession = currentEpisode ? writing.episodeSession(currentEpisode.id) : null;
  const episode = currentEpisode?.position ?? 1;
  useEffect(() => {
    if (step === 'storyboard' && episodeSession && !episodeSession.getSnapshot().loaded) void episodeSession.load();
  }, [step, episodeSession]);
  const selectEpoch = useRef(0);
  const setEpisode = useCallback(async (id: string) => {
    const epoch = ++selectEpoch.current;
    if (!(await writingRef.current.flush()) || !(await getStoryboardBarrier().flush()) || epoch !== selectEpoch.current) return;
    updateParameters((previous) => { previous.set('episode', id); previous.delete('shot'); return previous; });
  }, [updateParameters, getStoryboardBarrier]);
  const [visitedStages, setVisitedStages] = useState(() => new Set([step]));
  useEffect(() => {
    setVisitedStages((previous) => (previous.has(step) ? previous : new Set([...previous, step])));
  }, [step]);
  const assistantOpen = parameters.get('assistant') === 'open';
  const conversationId = parameters.get('conversation') ?? undefined;
  const [assistantMounted, setAssistantMounted] = useState(assistantOpen);
  useEffect(() => {
    if (assistantOpen) setAssistantMounted(true);
  }, [assistantOpen]);
  useEffect(() => {
    if (parameters.toString() !== new URLSearchParams(location.search).toString())
      updateParameters((previous) => assistantView(previous.toString()));
  }, [location.search, updateParameters]);
  const [subjects, setSubjects] = useState<Record<string, AgentSubject | null>>({});
  const objectParameter = step === 'assets' ? 'asset' : step === 'storyboard' ? 'shot' : null;
  const selectedObjectId = objectParameter ? parameters.get(objectParameter) : null;
  const selectedSubject = subjects[step];
  const subject: AgentSubject | null = selectedObjectId
    ? selectedSubject?.id === selectedObjectId
      ? selectedSubject
      : {
          type: step === 'assets' ? 'asset' : 'shot',
          id: selectedObjectId,
          label: step === 'assets' ? '当前素材' : '当前分镜',
        }
    : null;
  const selectSubject = useCallback((owner: StageId, next: AgentSubject | null) => {
    setSubjects((previous) => {
      const old = previous[owner];
      return old?.id === next?.id && old?.label === next?.label && old?.revision === next?.revision
        ? previous
        : { ...previous, [owner]: next };
    });
    updateParameters((previous) => selectCreationObject(previous.toString(), owner, next?.id ?? null));
  }, [updateParameters]);
  const closeAssistant = useCallback(() => {
    updateParameters((previous) => setAssistantOpen(previous.toString(), false));
  }, [updateParameters]);
  useEffect(() => {
    if (stage !== step)
      navigate(withCreationView(projectPath(session.projectId, step), location.search), { replace: true });
  }, [stage, step, session.projectId, navigate, location.search]);
  // 模型选择只保留界面状态；持久偏好由 ModelPreferencesProvider 串行保存。
  const latest = useRef(value);
  const readOnly = false;
  const writingReadOnly = readOnly || !writing.loaded;
  async function goToStep(next: StageId) {
    if (!(await writing.flush()) || !(await getStoryboardBarrier().flush())) return;
    navigate(withCreationView(projectPath(session.projectId, next), window.location.search));
    window.scrollTo({ top: 0, behavior: 'instant' });
  }
  async function returnToProjects() { if (sourceBarrier.current?.confirmLeave && !(await sourceBarrier.current.confirmLeave())) return; if ((await writing.flush()) && (await getStoryboardBarrier().flush())) navigate('/projects'); }
  async function restoreWorkspace(workspaceId: string) {
    const currentWorkspace = writingRef.current.workspaceId;
    if (writingRef.current.busy || !(await getStoryboardBarrier().flush()) ||
      !(await flushStandardProjectSessions(session.projectId, currentWorkspace)) || getStoryboardBarrier().hasUnsettled())
      throw new Error('当前内容尚未保存成功，请关闭归档记录并处理同步提示。输入已保留。');
    const current = await projectsApi.get(session.projectId);
    if (current.activeWorkspaceId === currentWorkspace) {
      restoreTarget.current = workspaceId;
      await workspacesApi.restore(session.projectId, workspaceId, {
        project_row_version: current.rowVersion, active_workspace_id: currentWorkspace,
      });
    } else if (restoreTarget.current !== workspaceId || current.activeWorkspaceId !== workspaceId) {
      throw new Error('当前工作台已切换，请重新读取作品后核对。');
    }
    const next = await projectsApi.get(session.projectId);
    updateParameters((previous) => {
      for (const key of ['workspace', 'episode', 'asset', 'shot', 'source_media', 'source_line']) previous.delete(key);
      return previous;
    });
    onProjectUpdated(next);
  }
  const directorScope = `${writing.workspaceId}:${currentEpisode?.id ?? ''}`;
  const directorScopeRef = useRef(directorScope);
  directorScopeRef.current = directorScope;
  const [directorVideo, setDirectorVideo] = useState<{ scope: string; shotId: string; mediaId: string }>();
  const [directorPick, setDirectorPick] = useState<{ scope: string; eligible: readonly string[]; ids: string[] }>();
  const pickingShots = assistantOpen && step === 'storyboard' && directorPick?.scope === directorScope ? directorPick : undefined;
  const pickDirectorShots = useCallback(async (ids: readonly string[] | null) => {
    if (!ids) { setDirectorPick(undefined); return true; }
    if (!(await writingRef.current.flush()) || !(await getStoryboardBarrier().flush()) || directorScopeRef.current !== directorScope) return false;
    const next = selectCreationObject(window.location.search, 'storyboard', null);
    navigate(withCreationView(projectPath(session.projectId, 'storyboard'), next.toString()));
    setDirectorPick({ scope: directorScope, eligible: ids, ids: [] });
    return true;
  }, [directorScope, navigate, session.projectId, getStoryboardBarrier]);
  const [selectedText, setSelectedText] = useState<AssistantMentionReference>();
  const [outlineFocus, setOutlineFocus] = useState<string>();
  const writingPage = parameters.get('setup') === 'open' ? 'setup' : parameters.get('writing') ?? 'synopsis';
  const creative = writingAssistantContext(writing, step === 'source' ? writingPage : step, currentEpisode,
    outlineFocus, step === 'source' ? selectedText : undefined, parameters.get('subject'));
  const prepareAssistantContext = useCallback(async (_include: boolean, references: readonly AssistantReference[] = []): Promise<AssistantMessageContext | null> => {
    if (!writingRef.current.loaded) throw new ApiError('当前工作台尚未载入，请稍后再发送。', 'assistant_context_loading');
    const workspaceId = writingRef.current.workspaceId;
    if (!(await (sourceBarrier.current?.flush() ?? writingRef.current.flush())) || !(await getStoryboardBarrier().flush()) ||
      !(await flushStandardProjectSessions(session.projectId, workspaceId)))
      throw new ApiError('当前作品尚未保存成功，请处理同步提示后再发送。', 'assistant_context_blocked');
    const selected = references.length ? await assistantApi.inspectSubjects(references.map((reference) => ({
      ...reference, project_id: session.projectId, source_kind: 'project', source_id: session.projectId,
      workspace_id: reference.workspace_id ?? workspaceId,
      episode_id: reference.episode_id ?? (reference.kind === 'shot' ? currentEpisode?.id : undefined),
      revision: reference.revision ?? '1',
    }))) : [];
    return { kind: 'project', id: session.projectId, workspace_id: workspaceId,
      episode_id: currentEpisode?.id, revision: project.rowVersion, selected };
  }, [getStoryboardBarrier, session.projectId, currentEpisode?.id, project.rowVersion]);
  function update(change: CreationPreferences | ((v: CreationPreferences) => CreationPreferences)) {
    if (readOnly) return;
    const changed = typeof change === 'function' ? change(latest.current) : change;
    const next = changed;
    latest.current = next;
    setValue(next);
  }
  if (writing.loaded && isSeries && requestedEpisode !== null && !currentEpisode)
    return <div className="studio-empty" role="status"><p>来源分集当前不可用。</p>
      <Button onClick={() => navigate(projectPath(session.projectId))}>返回工作台</Button>
      <Button onClick={() => void returnToProjects()}>返回项目列表</Button></div>;
  return (
    <WorkbenchSyncContext.Provider value={sync}>
    <WorkbenchGenerationsContext.Provider value={generationsObserver}>
    <div className="creation-page web-episode">
      <TopStepNav currentStage={step} onStageChange={goToStep} />
      <header className="creation-top">
        <div className="creation-project-location">
          <Button
            type="text"
            className="detail-back"
            aria-label="返回项目列表"
            icon={<Icon name="back" size={16} />}
            onClick={() => void returnToProjects()}
          />
          <span className="creation-brand-mark" aria-hidden="true">
            <Icon name="film" size={22} />
          </span>
          <ProjectNameEditor
            project={project}
            readOnly={readOnly}
            onUpdated={onProjectUpdated}
            registerBarrier={registerNameBarrier}
          />
          {step === 'source' && <span id="writingHeader" />}
          {isSeries && writing.episodes.length > 0 && step !== 'source' && (
            <EpisodePicker
              episodes={writing.episodes}
              current={currentEpisode?.id}
              onChange={setEpisode}
            />
          )}
          <span className="creation-mode-label" title={readOnly ? '当前为只读模式，可查看当前作品内容。' : undefined}>
            {readOnly ? '只读模式' : '短剧工作台'}
          </span>
        </div>
        <div className="creation-project-actions">
          {step !== 'source' && <StandardSaveStatus><WritingSyncReview workspace={writing} /></StandardSaveStatus>}
          <Button
            className="creation-assistant-entry"
            aria-label="AI 创作助手"
            icon={<StarOutlined aria-hidden="true" />}
            aria-expanded={assistantOpen}
            aria-controls="agent-conversation-pane"
            onClick={() =>
              updateParameters((previous) =>
                setAssistantOpen(previous.toString(), previous.get('assistant') !== 'open'),
              )
            }
          >
            AI 创作助手
          </Button>
        </div>
      </header>
      {sourceError && <StudioFeedback type="error" scope="read" title="工作台同步" message={sourceError} actions={<Button onClick={retrySources}>重新连接</Button>} />}
      <div className="creation-layout">
        <CreationWorkspace
          accountId={auth.user?.id}
          stage={step}
          subject={subject}
          onSubject={selectSubject}
          assistantOpen={assistantOpen}
          assistantPanel={
            assistantMounted ? (
              <>
              <Suspense
                fallback={
                  <div role="status" className="studio-empty">
                    正在载入 AI 创作助手…
                  </div>
                }
              >
                <CreativeAssistantPanel
                  discussionHistory
                  executionTarget={{
                    mode: 'standard',
                    project_id: session.projectId,
                    workspace_id: writing.workspaceId,
                    episode_id: currentEpisode?.id,
                  }}
                  layout="standard"
                  creative={creative}
                  open={assistantOpen}
                  key={`${auth.user?.id ?? 'anonymous'}:${session.projectId}`}
                  projectId={session.projectId}
                  projectTitle={project.name}
                  accountId={auth.user?.id}
                  readOnly={readOnly}
                  onClose={closeAssistant}
                  selectedConversationId={conversationId}
                  onConversationChange={(id) =>
                    updateParameters((previous) => selectAssistantConversation(previous.toString(), id))
                  }
                  onOpenModelSettings={() => navigate('/settings/models')}
                  directorEpisodes={writing.loaded ? writing.episodes : undefined}
                  onDirectorStarted={async (target) => {
                    if (target.mode !== 'standard' || target.workspace_id !== writing.workspaceId || !target.episode_id) return;
                    if (!writingRef.current.episodes.some(item => item.id === target.episode_id)) await writingRef.current.refreshEpisodes();
                    if (directorScopeRef.current === directorScope) await setEpisode(target.episode_id);
                  }}
                  workspaceSelection={pickingShots?.ids}
                  onDirectorPick={pickDirectorShots}
                  onLocateDirectorShot={async (target, id, take) => {
                    if (target.mode !== 'standard' || target.workspace_id !== writing.workspaceId || !target.episode_id)
                      throw new Error('该分镜不在当前工作台。');
                    if (!(await writing.flush()) || !(await getStoryboardBarrier().flush())) throw new Error('请先保存当前分镜。');
                    setDirectorPick(undefined);
                    const next = new URLSearchParams(window.location.search);
                    next.set('episode', target.episode_id);
                    next.set('shot', id);
                    if (take?.kind === 'image') next.set('source_media', 'image'); else next.delete('source_media');
                    setDirectorVideo(take?.kind === 'video' && take.mediaId ? { scope: `${target.workspace_id}:${target.episode_id}`, shotId: id, mediaId: take.mediaId } : undefined);
                    navigate(withCreationView(projectPath(session.projectId, 'storyboard'), next.toString()));
                  }}
                  onDirectorChange={(target, ids) => {
                    if (target.mode !== 'standard' || target.workspace_id !== sync.workspaceId) return;
                    sync.receive({ account_id: sync.accountId, project_id: target.project_id, workspace_id: sync.workspaceId,
                      source: { kind: 'request', id: crypto.randomUUID() },
                      resources: ids.map(id => ({ kind: 'shot', id, action: 'updated', episode_id: target.episode_id })),
                      collections: [{ kind: 'shots', episode_id: target.episode_id }],
                    });
                  }}
                  contextPreview={{
                    key: `${session.projectId}:${writing.workspaceId}:${currentEpisode?.id ?? ''}:${step}:${step === 'source' ? writingPage : ''}:${subject?.id ?? ''}`,
                    label: `${project.name}${subject ? ` · ${subject.label}` : ''}`,
                  }}
                  mentionReferences={
                    [...(creative.active ? [creative.active] : []), ...(subject
                      ? [
                          {
                            kind: subject.type,
                            id: subject.id,
                            name: subject.label,
                            revision: subject.revision,
                            workspace_id: writing.workspaceId,
                            episode_id: subject.type === 'shot' ? currentEpisode?.id : undefined,
                          },
                        ]
                      : [])]
                  }
                  prepareContext={prepareAssistantContext}
                />
              </Suspense>
              </>
            ) : null
          }
        >
          <Suspense
            fallback={
              <div className="studio-empty" role="status">
                <Spin /> 正在载入创作阶段…
              </div>
            }
          >
            {nativeReady && (step === 'source' || visitedStages.has('source')) && (
              <section
                hidden={step !== 'source'}
                id="creation-stage-source"
                data-testid="creation-stage-source"
                className="creation-stage"
                aria-label="剧本创作"
              >
                <SourceStage
                  workspace={writing}
                  onSelectedText={setSelectedText}
                  onOutlineFocus={setOutlineFocus}
                  onRestoreWorkspace={restoreWorkspace}
                  registerBarrier={(barrier) => {
                    sourceBarrier.current = barrier;
                  }}
                />
              </section>
            )}
            {nativeReady && (step === 'assets' || visitedStages.has('assets')) && (
              <section
                hidden={step !== 'assets'}
                id="creation-stage-assets"
                data-testid="creation-stage-assets"
                className="creation-stage"
                aria-label="素材准备"
              >
                <AssetsStage
                  workspaceId={writing.workspaceId}
                  readOnly={readOnly}
                  projectId={session.projectId}
                  registerBarrier={(barrier) => {
                    extractionBarrier.current = barrier;
                  }}
                />
              </section>
            )}
            {nativeReady && step === 'storyboard' && (
              <section
                id="creation-stage-storyboard"
                data-testid="creation-stage-storyboard"
                className="creation-stage"
                aria-label="分镜制作"
              >
                <StoryboardStage
                  key={`${session.projectId}:${writing.workspaceId}:${currentEpisode?.id ?? 'empty'}`}
                  value={workflow}
                  readOnly={writingReadOnly}
                  onChange={update}
                  projectId={session.projectId}
                  episodePosition={episode}
                  workspaceId={writing.workspaceId}
                  episodeId={currentEpisode?.id ?? null}
                  currentScript={episodeSession?.getSnapshot().value?.script}
                  directorVideo={directorVideo?.scope === directorScope ? directorVideo : undefined}
                  directorPick={pickingShots && { ...pickingShots, toggle: id => setDirectorPick(current => current && ({
                    ...current, ids: current.ids.includes(id) ? current.ids.filter(item => item !== id) : [...current.ids, id],
                  })) }}
                  writingSession={episodeSession}
                  sourceMedia={parameters.get('source_media') === 'video' ? 'video' : parameters.get('source_media') === 'image' ? 'image' : undefined}
                  registerBarrier={(barrier) => {
                    storyboardBarrier.current = barrier;
                  }}
                />
              </section>
            )}

          </Suspense>
        </CreationWorkspace>
      </div>
    </div>
    </WorkbenchGenerationsContext.Provider>
    </WorkbenchSyncContext.Provider>
  );
}
