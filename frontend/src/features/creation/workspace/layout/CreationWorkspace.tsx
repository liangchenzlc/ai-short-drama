import { accountStorage } from '@host/features/identity/storage/account-storage';
import type { AgentSubject } from '@host/types/assistant/references/agent-scope';
import type { CreationStage } from '@host/types/creation/workspace/layout/CreationWorkspace';
import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react';
import '../../../assistant/panel/standard-assistant.css';
import './index.css';
import './overlays.css';
const CreationContext = createContext<{
  stage: CreationStage;
  subject: AgentSubject | null;
  selectSubject: (stage: CreationStage, subject: AgentSubject | null) => void;
} | null>(null);

export function useCreationWorkspace() {
  return useContext(CreationContext) !== null;
}

export function useCreationControls(stage: CreationStage) {
  const workspace = useContext(CreationContext);
  const onSubject = workspace?.selectSubject;
  const selectSubject = useCallback((subject: AgentSubject | null) => onSubject?.(stage, subject), [onSubject, stage]);
  return {
    active: !workspace || workspace.stage === stage,
    subject: workspace?.subject ?? null,
    selectSubject,
  };
}

export function CreationWorkspace({
  accountId,
  stage,
  assistantOpen,
  assistantPanel,
  children,
  subject,
  onSubject,
}: {
  accountId?: string;
  stage: CreationStage;
  assistantOpen: boolean;
  assistantPanel: ReactNode;
  children: ReactNode;
  subject: AgentSubject | null;
  onSubject: (stage: CreationStage, subject: AgentSubject | null) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [assistantWidth, setAssistantWidth] = useState(380);
  const [assistantMaxWidth, setAssistantMaxWidth] = useState(560);
  const resize = useRef<{ pointerId: number; x: number; width: number } | null>(null);
  const visibleWidth = Math.min(assistantWidth, assistantMaxWidth);
  useLayoutEffect(() => {
    resize.current = null;
    let stored = 380;
    if (accountId) {
      try {
        const raw = accountStorage(accountId).getItem('creation:assistant-width');
        if (raw) stored = Number(raw);
      } catch {
        /* Width remains usable without browser storage. */
      }
    }
    setAssistantWidth(Number.isFinite(stored) ? Math.max(320, Math.min(560, Math.round(stored))) : 380);
  }, [accountId]);
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    const update = () => {
      const gap = Number.parseFloat(getComputedStyle(element).columnGap) || 0;
      setAssistantMaxWidth(Math.max(320, Math.min(560, Math.floor(element.clientWidth - 640 - gap))));
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  function changeAssistantWidth(width: number) {
    const next = Math.max(320, Math.min(assistantMaxWidth, Math.round(width)));
    setAssistantWidth(next);
    if (accountId) {
      try {
        accountStorage(accountId).setItem('creation:assistant-width', String(next));
      } catch {
        /* Keep the in-session preference. */
      }
    }
  }
  const workspace = useMemo(() => ({ stage, subject, selectSubject: onSubject }), [stage, subject, onSubject]);
  return (
    <CreationContext.Provider value={workspace}>
      <div
        ref={frame}
        style={{ '--creation-assistant-width': `${visibleWidth}px` } as CSSProperties}
        className={`standard-creation-layout is-${stage}${assistantOpen ? ' is-assistant-open' : ''}`}
      >
        <div className="standard-creation-work"><div className="creation-work-stage">{children}</div></div>
        {assistantOpen && (
          <button
            type="button"
            className="creation-assistant-resize"
            role="separator"
            aria-label="调整助手宽度"
            aria-controls="agent-conversation-pane"
            aria-orientation="vertical"
            aria-valuemin={320}
            aria-valuemax={assistantMaxWidth}
            aria-valuenow={visibleWidth}
            onPointerDown={(event) => {
              if (event.button !== 0) return;
              event.preventDefault();
              event.currentTarget.focus();
              resize.current = {
                pointerId: event.pointerId,
                x: event.clientX,
                width: visibleWidth,
              };
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              const start = resize.current;
              if (start?.pointerId === event.pointerId) changeAssistantWidth(start.width + start.x - event.clientX);
            }}
            onPointerUp={() => {
              resize.current = null;
            }}
            onPointerCancel={() => {
              resize.current = null;
            }}
            onLostPointerCapture={() => {
              resize.current = null;
            }}
            onKeyDown={(event) => {
              if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
              event.preventDefault();
              changeAssistantWidth(
                event.key === 'Home'
                  ? 320
                  : event.key === 'End'
                    ? assistantMaxWidth
                    : visibleWidth + (event.key === 'ArrowLeft' ? 16 : -16),
              );
            }}
          />
        )}
        <aside
          id="agent-conversation-pane"
          className="creation-assistant-sidebar"
          hidden={!assistantOpen}
          aria-label="AI 创作助手区域"
        >
          {assistantPanel}
        </aside>
      </div>
    </CreationContext.Provider>
  );
}
