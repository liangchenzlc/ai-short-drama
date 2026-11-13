import { StarOutlined } from '@ant-design/icons';
import { workspacesApi } from '@host/api/creation/workspaces/lifecycle';
import { projectsApi } from '@host/api/projects/management';
import { withCreationView } from '@host/features/assistant/runtime/agent-navigation';
import { ASSISTANT_BUSINESS_CHANGED } from '@host/features/assistant/runtime/assistant-business-events';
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
import { installWritingNavigationGuard } from '@host/features/creation/writing/sessions/writing-navigation';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { accountStorage, workflowStorage } from '@host/features/identity/storage/account-storage';
import { ProjectNameEditor } from '@host/features/projects/management/ProjectNameEditor';
import { preloadable } from '@host/shared/async/preloadable';
import { projectPath } from '@host/shared/navigation/paths';
import { Icon } from '@host/shared/ui/Icon';
import type { AssistantMessageContext, AssistantReference } from '@host/types/assistant/api';
import type { AgentSubject } from '@host/types/assistant/references/agent-scope';
import type { AssistantBusinessChange } from '@host/types/assistant/runtime/assistant-business-events';
import type { CreationPreferences, CreationStage as StageId } from '@host/types/creation/workspace/model';
import type { NavigationBarrier } from '@host/types/creation/writing/sessions/writing-navigation';
import type { RemoteProject } from '@host/types/projects/management';
import type { ProjectSession } from '@host/types/projects/model';
import { Button, Spin } from 'antd';
import { lazy, Suspense, useCallback, useContext, useEffect, useRef, useState, type ComponentProps } from 'react';
import { UNSAFE_NavigationContext, useLocation, useNavigate, useParams } from 'react-router-dom';
import '../../features/assistant/runtime/agents.css';
import './index.css';
const loadAssemblyStage = () => import('./assembly/index');
const loadSourceStage = () => import('./script/index');
const loadAssetsStage = () => import('./assets/index');
const loadStoryboardStage = () => import('./storyboard/index');
const AssemblyStage = preloadable(() => loadAssemblyStage().then((module) => ({ default: module.AssemblyStage })));
const CreativeAssistantPanel = lazy(() =>
  import('../../features/assistant/panel/CreativeAssistantPanel').then((module) => ({
    default: module.CreativeAssistantPanel,
  })),
);
const ImageGroupSource = lazy(() =>
  import('../../features/media/image-groups/ImageGroupSource').then((module) => ({ default: module.ImageGroupSource })),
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
  else if (stage === 'assembly') await AssemblyStage.preload();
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
  const assemblyBarrier = useRef<NavigationBarrier | null>(null);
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
      !!extractionBarrier.current?.hasUnsettled() ||
      !!assemblyBarrier.current?.hasUnsettled(),
    flush: async () => {
      for (const barrier of [
        nameBarrier.current,
        sourceBarrier.current,
        storyboardBarrier.current,
        extractionBarrier.current,
        assemblyBarrier.current,
      ]) {
        if (barrier?.hasUnsettled() && !(await barrier.flush())) return false;
      }
      return true;
    },
  })).current;
  const writing = useWritingWorkspace(session.projectId, project.activeWorkspaceId!, auth.user?.id ?? 'anonymous');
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
  const step = stage === 'script' ? 'source' : (creationStages.find((item) => item.id === stage)?.id ?? 'source');
  const requestedEpisode = parameters.get('episode');
  const currentEpisode = requestedEpisode !== null ? writing.episodes.find((item) => item.id === requestedEpisode) : (step === 'storyboard' ? writing.episodes[0] : undefined);
  const episodeSession = currentEpisode ? writing.episodeSession(currentEpisode.id) : null;
  const episode = currentEpisode?.position ?? 1;
  useEffect(() => { if (step === 'storyboard' && episodeSession) void episodeSession.load(); }, [step, episodeSession]);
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
  const objectView = useRef({ step, updateParameters });
  objectView.current = { step, updateParameters };
  const selectSubject = useCallback((next: AgentSubject | null) => {
    const { step, updateParameters } = objectView.current;
    setSubjects((previous) => {
      const old = previous[step];
      return old?.id === next?.id && old?.label === next?.label && old?.revision === next?.revision
        ? previous
        : { ...previous, [step]: next };
    });
    updateParameters((previous) => selectCreationObject(previous.toString(), step, next?.id ?? null));
  }, []);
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
  async function returnToProjects() { if ((await writing.flush()) && (await getStoryboardBarrier().flush())) navigate('/projects'); }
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
  const assistantContext = useRef({ step, subject, writing, readOnly });
  assistantContext.current = { step, subject, writing, readOnly };
  const [assistantRevision, setAssistantRevision] = useState(0);
  useEffect(() => {
    const refresh = (event: Event) => {
      const change = (event as CustomEvent<AssistantBusinessChange>).detail;
      if (change?.projectId !== session.projectId) return;
      setAssistantRevision((value) => value + 1);
      if (change.kinds.includes('script')) { const current = assistantContext.current.writing; void current.refreshEpisodes(); for (const resource of current.sessions()) void resource.load(); }
    };
    window.addEventListener(ASSISTANT_BUSINESS_CHANGED, refresh);
    return () => window.removeEventListener(ASSISTANT_BUSINESS_CHANGED, refresh);
  }, [session.projectId]);
  const prepareAssistantContext = useCallback(async (_include: boolean, references: readonly AssistantReference[] = []): Promise<AssistantMessageContext | null> => {
    if (!(await writingRef.current.flush()) || !(await getStoryboardBarrier().flush())) throw new Error('当前作品尚未保存成功，请处理同步提示后再发送。');
    if (references.length) throw new Error('当前对象引用暂未接通，请移除引用后发送。');
    return null;
  }, [getStoryboardBarrier]);
  function update(change: CreationPreferences | ((v: CreationPreferences) => CreationPreferences)) {
    if (readOnly) return;
    const changed = typeof change === 'function' ? change(latest.current) : change;
    const next = changed;
    latest.current = next;
    setValue(next);
  }
  if (writing.loaded && requestedEpisode !== null && !currentEpisode)
    return <div className="studio-empty" role="status"><p>来源分集当前不可用。</p>
      <Button onClick={() => navigate(projectPath(session.projectId))}>返回工作台</Button>
      <Button onClick={() => void returnToProjects()}>返回项目列表</Button></div>;
  return (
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
          {writing.episodes.length > 0 && step !== 'source' && (
            <EpisodePicker
              episodes={writing.episodes}
              current={currentEpisode?.id}
              onChange={setEpisode}
            />
          )}
          {step !== 'source' && <span className="creation-mode-label" title={readOnly ? '当前为只读模式，可查看当前作品内容。' : undefined}>
            {readOnly ? '只读模式' : '创作模式'}
          </span>}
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
      <div className="creation-layout">
        <CreationWorkspace
          accountId={auth.user?.id}
          workRequest={0}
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
                  executionTarget={{
                    mode: 'standard',
                    project_id: session.projectId,
                  }}
                  layout="standard"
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
                  onOpenModelSettings={() => navigate('/settings/models/text')}
                  contextPreview={{
                    key: `${session.projectId}:${step}:${subject?.id ?? ''}`,
                    label: `${project.name}${subject ? ` · ${subject.label}` : ''}`,
                  }}
                  mentionReferences={
                    subject
                      ? [
                          {
                            kind: subject.type,
                            id: subject.id,
                            name: subject.label,
                            revision: subject.revision,
                          },
                        ]
                      : []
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
            {(step === 'source' || visitedStages.has('source')) && (
              <section
                hidden={step !== 'source'}
                id="creation-stage-source"
                data-testid="creation-stage-source"
                className="creation-stage"
                aria-label="剧本创作"
              >
                <SourceStage
                  workspace={writing}
                  onRestoreWorkspace={restoreWorkspace}
                  registerBarrier={(barrier) => {
                    sourceBarrier.current = barrier;
                  }}
                />
              </section>
            )}
            {(step === 'assets' || visitedStages.has('assets')) && (
              <section
                hidden={step !== 'assets'}
                id="creation-stage-assets"
                data-testid="creation-stage-assets"
                className="creation-stage"
                aria-label="素材准备"
              >
                <AssetsStage
                  workspaceId={writing.workspaceId}
                  refreshToken={assistantRevision}
                  readOnly={readOnly}
                  projectId={session.projectId}
                  registerBarrier={(barrier) => {
                    extractionBarrier.current = barrier;
                  }}
                />
              </section>
            )}
            {step === 'storyboard' && (
              <section
                id="creation-stage-storyboard"
                data-testid="creation-stage-storyboard"
                className="creation-stage"
                aria-label="分镜制作"
              >
                <StoryboardStage
                  key={`${session.projectId}:${writing.workspaceId}:${currentEpisode?.id ?? 'empty'}`}
                  refreshToken={assistantRevision}
                  value={workflow}
                  readOnly={writingReadOnly}
                  onChange={update}
                  projectId={session.projectId}
                  episodePosition={episode}
                  workspaceId={writing.workspaceId}
                  episodeId={currentEpisode?.id ?? null}
                  currentScript={episodeSession?.getSnapshot().value?.script ?? ''}
                  writingSession={episodeSession}
                  sourceMedia={parameters.get('source_media') === 'video' ? 'video' : undefined}
                  registerBarrier={(barrier) => {
                    storyboardBarrier.current = barrier;
                  }}
                />
              </section>
            )}
            {step === 'assembly' && (
              <section id="creation-stage-assembly" className="creation-stage">
                <AssemblyStage
                  workspaceId={writing.workspaceId}
                  projectId={session.projectId}
                  readOnly={readOnly}
                  registerBarrier={(barrier) => {
                    assemblyBarrier.current = barrier;
                  }}
                  onStoryboard={() => goToStep('storyboard')}
                />
              </section>
            )}
          </Suspense>
        </CreationWorkspace>
        {parameters.get('source_image_group') && selectedObjectId && (step === 'assets' || step === 'storyboard') && (
          <Suspense fallback={<Spin />}>
            <ImageGroupSource
              groupId={parameters.get('source_image_group')!}
              slotId={parameters.get('source_image_slot')}
              targetKind={step === 'assets' ? 'asset' : 'shot'}
              targetId={selectedObjectId}
              onClose={() =>
                updateParameters((previous) => {
                  previous.delete('source_image_group');
                  previous.delete('source_image_slot');
                  return previous;
                })
              }
            />
          </Suspense>
        )}
      </div>
    </div>
  );
}
