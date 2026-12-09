import { defaultDramaSettings } from '@host/features/creation/writing/brief/dramaSettings';
import type { WorkspaceMode } from '@host/types/projects/management';
import { Input, Segmented, type GetRef } from 'antd';
import { flushSync } from 'react-dom';
import { useCallback, useEffect, useRef, useState } from 'react';
import { HomeComposer } from './homeComposer';
import { RecentProjects } from './recentProjects';
import { usePromptLaunch, type HomeDraft } from './usePromptLaunch';
import './index.css';

export function HomePage() {
  const input = useRef<GetRef<typeof Input.TextArea>>(null);
  const { busy, active, error, clearError, check, submit } = usePromptLaunch();
  const [draft, setDraft] = useState<HomeDraft>({
    mode: 'infinite_canvas',
    canvasKind: 'agent',
    settings: defaultDramaSettings,
    text: '', sourceText: '', materials: [], references: [], skill: null,
  });
  const mode = draft.mode;
  useEffect(() => {
    if (!busy && error) input.current?.focus({ preventScroll: true });
  }, [busy, error]);

  const updateDraft = useCallback((patch: Partial<HomeDraft>) => {
    if (active.current) return;
    setDraft((current) => ({ ...current, ...patch }));
    clearError();
  }, [active, clearError]);

  return (
    <section className="homePage" aria-labelledby="homeTitle">
      <h1 id="homeTitle">你好，今天想要创作什么？</h1>
      <div className="homeModeRow">
        <Segmented<WorkspaceMode>
          className="homeModes studioSegmented"
          aria-label="创作模式"
          tabIndex={-1}
          value={mode}
          options={[{ label: '画布', value: 'infinite_canvas' }, { label: '短剧', value: 'standard' }]}
          disabled={busy}
          onChange={(next) => {
            const change = () => updateDraft({ mode: next, skill: null });
            if (!document.startViewTransition) return change();
            document.startViewTransition(() => flushSync(change));
          }}
        />
      </div>
      <HomeComposer
        draft={draft}
        input={input}
        busy={busy}
        error={error}
        onCheck={check}
        onClearError={clearError}
        onChange={updateDraft}
        onSubmit={submit}
      />
      <RecentProjects />
    </section>
  );
}
