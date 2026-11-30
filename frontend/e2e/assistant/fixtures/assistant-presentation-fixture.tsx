import '@host/app/styles/index.css';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ConfigProvider } from 'antd';
import '@ant-design/v5-patch-for-react-19';
import { CreativeAssistantPanel } from '../../../src/features/assistant/panel/CreativeAssistantPanel';
import { studioTheme } from '../../../src/shared/ui/theme';

const parameters = new URLSearchParams(location.search);
const standard = parameters.get('layout') === 'standard';
const director = parameters.has('director');
const projectId = parameters.get('project') ?? '10';
createRoot(document.getElementById('root')!).render(<StrictMode><ConfigProvider theme={studioTheme} button={{ autoInsertSpace: false }}>
  <main style={{ width: director ? 'clamp(344px, 25vw, 410px)' : 'min(360px, 100%)', height: '100dvh' }}><CreativeAssistantPanel
    accountId="9007199254740993" projectId={projectId} projectTitle="展示兼容性" layout={standard ? 'standard' : undefined}
    discussionHistory={standard} readOnly={parameters.has('readOnly')}
    selectedConversationId={parameters.get('conversation')}
    workspaceSelection={parameters.getAll('selectedNode')}
    directorScript={parameters.has('script') ? { kind: 'node', id: parameters.get('script')!, name: '雨夜车站' } : undefined}
    mentionReferences={parameters.get('mentions') === 'nodes' ? [
      { kind: 'node', id: 'rain', name: '雨夜车站' }, { kind: 'node', id: 'hero', name: 'Hero Closeup' },
      { kind: 'node', id: 'rain', name: '雨夜车站' },
      ...Array.from({ length: 40 }, (_, index) => ({ kind: 'node' as const, id: `node-${index}`, name: `其他节点 ${index}` })),
    ] : undefined}
    executionTarget={standard ? { mode: 'standard', project_id: projectId, workspace_id: '1', ...(director && { episode_id: '2' }) } : { mode: 'infinite_canvas', project_id: projectId, canvas_id: 'canvas-key' }}
    prepareContext={async (_include, references) => parameters.get('mentions') === 'nodes' && references?.length
      ? { kind: 'canvas', id: 'canvas-key', revision: '1', selected: references.map(item => ({ ...item, revision: '1' })) } : null}
    onClose={() => {}} onOpenModelSettings={() => {}}/>
  </main>
</ConfigProvider></StrictMode>);
