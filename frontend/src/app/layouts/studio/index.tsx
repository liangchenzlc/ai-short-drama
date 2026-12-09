import { HostCommands } from '@host/features/media/library/hostCommands';
import { Sidebar } from '@host/app/layouts/studio/components/Sidebar';
import { AccountControls } from '@host/features/identity/account/AccountControls';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { accountPath, settingsPath } from '@host/shared/navigation/paths';
import { RouteBoundary } from '@host/shared/ui/RouteBoundary';
import { StudioFeedbackIndicator } from '@host/shared/ui/StudioFeedback';
import type { MainPage } from '@host/types/app/layouts/studio/components/Sidebar';
import { Skeleton } from 'antd';
import { Suspense, useLayoutEffect } from 'react';
import { Outlet, useLocation, useMatch } from 'react-router-dom';
import '../../../features/generations/tasks/generations.css';
import './index.css';
export function StudioLayout() {
  const { pathname } = useLocation();
  const auth = useAuth();
  const creation = useMatch('/projects/:projectId/:stage');
  const project = useMatch('/projects/:projectId');
  const canvas = useMatch('/projects/:projectId/canvases/:canvasId');
  let page: MainPage = 'projects';
  if (pathname === '/') page = 'home';
  else if (pathname.startsWith('/media-library')) page = 'media-library';
  else if (pathname.startsWith(settingsPath)) page = 'settings';
  else if (pathname === accountPath) page = 'account';
  const pageLabels: Record<MainPage, string> = {
    home: '首页',
    projects: '项目',
    'media-library': '资产库',
    settings: '配置',
    account: '账号中心',
  };
  const detail = !!(creation || project || canvas);
  useLayoutEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, [pathname]);
  return (
    <div className={detail ? `studio studio-detail studio-${creation ? 'creation' : 'detail'}` : 'studio'}>
      <a className="skip-link" href="#main">
        跳到主内容
      </a>
      {(pathname === '/' || pathname === '/projects' || project || /^\/media-library\/(all|image|video|audio)$/.test(pathname)) && <HostCommands key={pathname} />}
      {!detail && <Sidebar page={page} />}
      <div className="studio-content">
        {!detail && (
          <header className="studio-topbar">
            <span>
              创作空间 <span className="topbar-divider">/</span> {pageLabels[page]}
            </span>
            <div className="studioTopbarActions">
              {page === 'home' && <StudioFeedbackIndicator />}
              {auth.enabled && auth.user ? <AccountControls /> : <span className="workspace-label">个人创作空间</span>}
            </div>
          </header>
        )}
        <main id="main" tabIndex={-1} className="studio-main">
          <RouteBoundary resetKey={pathname}>
            <Suspense
              fallback={
                <div className="route-loading" role="status" aria-label="正在加载工作区">
                  <Skeleton active title paragraph={{ rows: 4 }} />
                </div>
              }
            >
              <Outlet />
            </Suspense>
          </RouteBoundary>
        </main>
      </div>
    </div>
  );
}
