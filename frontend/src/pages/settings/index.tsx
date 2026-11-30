import { modelKinds } from '@host/features/ai-config/editor/config-model';
import { ModelSettings } from '@host/features/ai-config/editor/ModelSettings';
import { safeCanvasReturn } from '@host/features/ai-config/editor/config-form-model';
import { AssistantGeneralSettings } from '@host/features/assistant/settings/AssistantGeneralSettings';
import { AssistantInstructions } from '@host/features/assistant/settings/AssistantInstructions';
import { AssistantMemorySettings } from '@host/features/assistant/settings/AssistantMemorySettings';
import { McpAccessTokens } from '@host/features/assistant/settings/McpAccessTokens';
import { SettingsFeedback } from '@host/features/assistant/settings/SettingsFeedback';
import { useSettingsSession } from '@host/features/assistant/settings/SettingsSession';
import { useAuth } from '@host/features/identity/session/AuthSession';
import { settingsPath } from '@host/shared/navigation/paths';
import { StudioFeedbackIndicator } from '@host/shared/ui/StudioFeedback';
import { AccessiblePageTitle } from '@host/shared/ui/Workspace';
import type { ServiceType } from '@host/types/ai-config/editor/config-model';
import { Button, Skeleton } from 'antd';
import { lazy, Suspense } from 'react';
import { Navigate, NavLink, useLocation } from 'react-router-dom';
import '@host/features/assistant/settings/assistant-settings.css';
import './index.css';

const sections = {
  models: '模型配置',
  skills: 'Skill 配置',
  'assistant/general': '通用设置',
  'assistant/memory': '长期记忆',
  'assistant/instructions': '个性化指令',
  mcp: 'MCP 令牌',
};
const SkillLibrary = lazy(() => import('@host/features/skills/library/SkillLibrary').then(({ SkillLibrary }) => ({ default: SkillLibrary })));

export function SettingsPage() {
  const { pathname, search } = useLocation();
  const { user } = useAuth();
  const settings = useSettingsSession();
  const section = pathname.replace(/^\/settings\/?/, '');
  const returnTo = safeCanvasReturn(new URLSearchParams(search).get('return_to'));
  const query = returnTo ? `?return_to=${encodeURIComponent(returnTo)}` : '';
  const assistant = section.startsWith('assistant/');
  const requestedType = new URLSearchParams(search).get('type') as ServiceType | null;
  const serviceType = requestedType && modelKinds.includes(requestedType) ? requestedType : 'text';
  const link = (path: keyof typeof sections, pending = false) => <NavLink to={`${settingsPath}/${path}${query}`}
    className={({ isActive }) => `settings-nav-item${isActive ? ' active' : ''}`}>
    {sections[path]}{pending && <span className="settings-pending-dot" aria-label="有未同步修改" />}
  </NavLink>;
  if (!(section in sections)) return <Navigate to={`${settingsPath}/models${query}`} replace />;

  return <section className="studio-page settings-page" aria-labelledby="settings-title">
    <AccessiblePageTitle id="settings-title" title="配置" />
    <div className="settingsActions">
      <StudioFeedbackIndicator />
      {returnTo && <Button onClick={() => window.location.assign(returnTo)}>返回画布</Button>}
    </div>
    <div className="settings-layout">
      <nav className="settings-navigation" aria-label="配置导航">
        <div className="settings-nav-group">{link('models')}{link('skills')}</div>
        <div className="settings-nav-group"><p>AI 创作助手</p>
          {link('assistant/general', !!settings.draft && (settings.draft.workbench_enabled !== settings.saved?.workbench_enabled || settings.draft.media_generation_enabled !== settings.saved?.media_generation_enabled))}
          {link('assistant/memory', !!settings.draft && settings.draft.long_term_memory_enabled !== settings.saved?.long_term_memory_enabled)}
          {link('assistant/instructions', !!settings.draft && settings.draft.custom_instructions !== settings.saved?.custom_instructions)}
        </div>
        <div className="settings-nav-group">{link('mcp')}</div>
      </nav>
      <div className="settings-panel" aria-label={sections[section as keyof typeof sections]}>
        {section === 'models' && <ModelSettings serviceType={serviceType} returnTo={returnTo} />}
        {section === 'skills' && <Suspense fallback={<Skeleton active paragraph={{ rows: 3 }} />}>
          <SkillLibrary accountId={user?.id ?? 'anonymous'} />
        </Suspense>}
        {assistant && <><SettingsFeedback />
          {settings.loading && !settings.draft ? <Skeleton active paragraph={{ rows: 3 }} /> : <>
            {section === 'assistant/general' && <AssistantGeneralSettings />}
            {section === 'assistant/memory' && <AssistantMemorySettings onManage={settings.openMemory} />}
            {section === 'assistant/instructions' && <AssistantInstructions />}
          </>}
        </>}
        <div hidden={section !== 'mcp'}><McpAccessTokens active={section === 'mcp'} /></div>
      </div>
    </div>
  </section>;
}
