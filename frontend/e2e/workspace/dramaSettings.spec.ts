import { expect, test, type Page } from '@playwright/test';
import { fixture, root, workspaceRoot } from '../support/studio-fixture';

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const choice = (page: Page, name: string) => page.getByRole('radio', { name, exact: true });
const setup = `${root}/source?setup=open`;
const blank = { origin: null, format: 'single', planned_episode_count: 1, aspect_ratio: '9:16', visual_style: '', source_text: '', row_version: '1' };

// Deliver the same SSE receipt used by the assistant, after a test changes the backing resource.
async function editsFromAgent(page: Page) {
  const state = await fixture(page, true);
  Object.assign(state.workspaceSettings, blank, { origin: 'idea' });
  let wake: (() => void) | undefined;
  const frames: string[] = [];
  await page.route('**/assistant/workbench-sources?**', route => route.fulfill({ json: { items: [{ conversation_id: '111', cursor: 0, task_ids: [] }], total: 1 } }));
  await page.route('**/global/conversations/111/events?**', async route => {
    const cursor = Number(new URL(route.request().url()).searchParams.get('cursor'));
    if (cursor >= frames.length) await new Promise<void>(resolve => { wake = resolve; });
    await route.fulfill({ contentType: 'text/event-stream', body: frames.slice(cursor).join('') });
  });
  function notify(resources = [{ kind: 'workspace_settings', id: '20', action: 'updated', row_version: state.workspaceSettings.row_version }]) {
    const seq = frames.length + 1;
    const change = { account_id: '1', project_id: '10', workspace_id: '20', source: { kind: 'operation', id: String(200 + seq) },
      resources, collections: [] };
    frames.push(`data: ${JSON.stringify({ seq, event_type: 'operation.completed', payload: { workbench_change: change } })}\n\n`); wake?.();
  }
  return { state, notify, writes: () => state.requests.filter(r => r.path === `${workspaceRoot}/settings` && r.method === 'PATCH').map(r => r.body) };
}

test('保存故事后自动片名出现在顶栏，无需刷新，仍可手动改名', async ({ page }) => {
  const { state, notify } = await editsFromAgent(page);
  state.project.name = '未命名项目';
  await page.goto(`${root}/source`);
  await expect(button(page, '未命名项目')).toBeVisible();
  Object.assign(state.project, { name: '逆时药房', row_version: '2' });
  notify([{ kind: 'project_name', id: '10', action: 'updated', row_version: '2' }]);
  await button(page, '逆时药房').click();
  const name = page.getByRole('textbox', { name: '作品名称' });
  await name.fill('末班药房'); await name.press('Enter');
  await expect.poll(() => state.project.name).toBe('末班药房');
  await expect(button(page, '末班药房')).toBeVisible();
});

test('手动新建只导航到作品设置；默认不是修改，单选不可取消，保存后回工作台', async ({ page }, info) => {
  const state = await fixture(page, true); Object.assign(state.workspaceSettings, blank);
  await page.goto('/projects'); await button(page, '新建项目').click();
  const dialog = page.getByRole('dialog'); await dialog.getByLabel('项目名称').fill('短剧设置验收');
  await dialog.getByRole('button', { name: /创建项目$/ }).click(); await expect(page).toHaveURL(/setup=open/);
  const save = button(page, '保存'); await expect(save).toBeDisabled();
  await expect(page.getByRole('radiogroup')).toHaveCount(4);
  for (const name of ['想法', '小说', '剧本']) await expect(choice(page, name)).not.toBeChecked();
  for (const name of ['单集', '9:16 竖屏', '无风格']) await expect(choice(page, name)).toBeChecked();
  await expect(page.getByText('未保存', { exact: true })).toHaveCount(0); await expect(button(page, 'AI 生成')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('settings-new.png'), animations: 'disabled' });
  await choice(page, '想法').click(); await choice(page, '想法').click(); await expect(choice(page, '想法')).toBeChecked();
  await choice(page, '多集').check(); const count = page.getByRole('spinbutton', { name: '集数' }); await expect(count).toHaveValue('24');
  for (const invalid of ['', '1', '2.5', '101']) { await count.fill(invalid); await expect(save).toBeDisabled(); }
  await count.fill('7'); await save.click(); await expect(page.getByText('作品设置保存成功')).toBeVisible(); await expect(button(page, '归档记录')).toBeVisible();
  expect(state.workspaceSettings).toMatchObject({ origin: 'idea', format: 'series', planned_episode_count: 7 });
  await button(page, '作品设置').click(); await expect(save).toBeDisabled(); await choice(page, '单集').check(); await expect(count).toHaveCount(0);
  await button(page, '返回').click(); await button(page, '取消').click(); await expect(choice(page, '单集')).toBeChecked();
  await button(page, '返回').click(); await button(page, '放弃修改').click(); await button(page, '作品设置').click(); await expect(count).toHaveValue('7');
});

test('历史大纲不回写；切换方式须明确载入正文，支持粘贴取消及 Markdown', async ({ page }) => {
  const state = await fixture(page, true); Object.assign(state.workspaceSettings, { origin: 'outline', visual_style: '旧画风', planned_episode_count: 170, source_text: '旧大纲' });
  await page.goto(setup); await expect(page.getByText('旧画风')).toBeVisible(); await expect(button(page, '保存')).toBeDisabled();
  await choice(page, '小说').check(); await expect(button(page, '保存')).toBeDisabled(); await button(page, '载入小说').click();
  const drawer = page.getByRole('dialog', { name: '载入小说' }); const text = drawer.getByRole('textbox'); await expect(text).toHaveValue('旧大纲');
  await text.fill('暂不载入'); await drawer.getByRole('button', { name: '取消' }).click(); await expect(button(page, '保存')).toBeDisabled();
  await button(page, '载入小说').click(); const file = drawer.locator('input[type=file]');
  await file.setInputFiles({ name: '旧编码.txt', mimeType: 'text/plain', buffer: Buffer.from([0xd3, 0xea, 0xd2, 0xb9]) }); await expect(text).toHaveValue('雨夜');
  await file.setInputFiles({ name: '错误.txt', mimeType: 'text/plain', buffer: Buffer.from([0x81]) }); await expect(drawer.getByText('原文须使用 UTF-8 或 GB18030 编码')).toBeVisible(); await expect(text).toHaveValue('雨夜');
  await file.setInputFiles({ name: '开头.markdown', mimeType: 'text/markdown', buffer: Buffer.from('开头\n 雨🙂') });
  await expect(text).toHaveValue('开头\n 雨🙂'); await drawer.getByRole('button', { name: '载入', exact: true }).click();
  await expect(page.getByText('已载入 4 字')).toBeVisible(); await button(page, '保存').click();
  await expect(button(page, '作品设置')).toBeVisible(); expect(state.workspaceSettings).toMatchObject({ origin: 'novel', visual_style: '旧画风', planned_episode_count: 170, source_text: '开头\n 雨🙂' });
});

test('助手更新干净表单；有草稿时保留本人字段，不自动保存', async ({ page }) => {
  const { state, notify, writes } = await editsFromAgent(page);
  await page.goto(setup); await expect(choice(page, '9:16 竖屏')).toBeChecked();
  Object.assign(state.workspaceSettings, { visual_style: '写实电影', row_version: '2' }); notify(); await expect(choice(page, '写实电影')).toBeChecked();
  await expect(button(page, '保存')).toBeDisabled(); await choice(page, '国风水墨').check();
  Object.assign(state.workspaceSettings, { aspect_ratio: '16:9', row_version: '3' }); notify(); await expect(button(page, '保存')).toBeDisabled();
  await button(page, '保留我的修改').click(); await expect(choice(page, '16:9 横屏')).toBeChecked(); await expect(choice(page, '国风水墨')).toBeChecked();
  expect(writes()).toEqual([]); await button(page, '保存').click(); await expect(button(page, '作品设置')).toBeVisible();
  expect(writes()).toEqual([{ row_version: '3', visual_style: '国风水墨' }]);
});

test('409 先于事件仍保留草稿，同一字段冲突可重新读取且不覆盖', async ({ page }) => {
  const { state, notify, writes } = await editsFromAgent(page); await page.goto(setup);
  await choice(page, '写实电影').check(); Object.assign(state.workspaceSettings, { visual_style: '国风水墨', row_version: '2' });
  await button(page, '保存').click(); await expect(page.getByText('设置已被改动，请重新读取')).toBeVisible(); notify();
  await expect(choice(page, '写实电影')).toBeChecked(); await expect(page.getByText('保留修改将采用你填写的风格。')).toBeVisible();
  await button(page, '重新读取').click(); await expect(choice(page, '国风水墨')).toBeChecked(); await expect(button(page, '保存')).toBeDisabled();
  expect(writes()).toEqual([{ row_version: '1', visual_style: '写实电影' }]);
});

test('只改集数遇到助手切换单集，保留前明确提示两项联动变化', async ({ page }) => {
  const { state, notify, writes } = await editsFromAgent(page); Object.assign(state.workspaceSettings, { format: 'series', planned_episode_count: 7 });
  await page.goto(setup); const count = page.getByRole('spinbutton', { name: '集数' }); await count.fill('8');
  Object.assign(state.workspaceSettings, { format: 'single', planned_episode_count: 1, row_version: '2' }); notify();
  await expect(page.getByText('保留修改将采用你填写的剧集、集数。')).toBeVisible(); await button(page, '保留我的修改').click();
  await expect(choice(page, '多集')).toBeChecked(); await expect(count).toHaveValue('8'); expect(writes()).toEqual([]);
  await button(page, '保存').click(); await expect(button(page, '作品设置')).toBeVisible();
  expect(writes()).toEqual([{ row_version: '2', format: 'series', planned_episode_count: 8 }]);
});

test('正文抽屉内遇到助手修改仍保留尚未载入的文字', async ({ page }) => {
  const { state, notify, writes } = await editsFromAgent(page); Object.assign(state.workspaceSettings, { origin: 'script', source_text: '第一稿' });
  await page.goto(setup); await button(page, '载入剧本').click(); const drawer = page.getByRole('dialog', { name: '载入剧本' });
  await drawer.getByRole('textbox').fill('我修改的正文'); Object.assign(state.workspaceSettings, { source_text: '助手修改的正文', aspect_ratio: '16:9', row_version: '2' }); notify();
  await drawer.getByRole('button', { name: '保留我的修改' }).click(); await expect(drawer.getByRole('textbox')).toHaveValue('我修改的正文');
  await drawer.getByRole('button', { name: '载入', exact: true }).click(); await expect(choice(page, '16:9 横屏')).toBeChecked();
  expect(writes()).toEqual([]); await button(page, '保存').click(); await expect(button(page, '作品设置')).toBeVisible();
  expect(writes()).toEqual([{ row_version: '2', source_text: '我修改的正文' }]);
});

test('归档中的作品设置只有五行，只读历史值', async ({ page }, info) => {
  const state = await fixture(page, true);
  await page.route('**/projects/10/workspaces?**', route => route.fulfill({ json: { items: [{ id: '19', sequence: 1, archived_at: '2026-10-01T00:00:00Z', episode_count: 3, subject_count: 0, asset_count: 0, shot_count: 0 }], total: 1 } }));
  await page.route('**/workspaces/19/settings', route => { expect(route.request().method()).toBe('GET'); return route.fulfill({ json: { ...state.workspaceSettings, origin: 'outline', aspect_ratio: null, format: 'single', planned_episode_count: 80, visual_style: '旧画风', source_text: '不展示的原文' } }); });
  await page.goto(`${root}/source`); await button(page, '归档记录').click(); const tab = page.getByRole('tabpanel', { name: '作品设置' });
  await expect(tab.locator('dt')).toHaveText(['创作方式', '剧集', '集数', '画幅', '风格']); await expect(tab.locator('dd')).toHaveText(['未选择', '单集', '1 集', '未设置', '旧画风']);
  await expect(tab).not.toContainText('不展示的原文');
  await page.screenshot({ path: info.outputPath('settings-archive.png'), animations: 'disabled' });
});

test('设置布局 1440', async ({ page }, info) => {
  const state = await fixture(page, true); Object.assign(state.workspaceSettings, blank, { origin: 'novel', source_text: '雨夜的候车厅', format: 'series', planned_episode_count: 7, visual_style: '国风水墨' });
  const width = 1440; await page.setViewportSize({ width, height: 900 }); await page.goto(setup);
  await expect(choice(page, '国风水墨')).toBeChecked(); await expect(button(page, '保存')).toBeInViewport();
  const size = await page.locator('.writingSetupContent').evaluate(el => ({ content: el.clientWidth, total: el.scrollWidth }));
  expect(size.content).toBeLessThanOrEqual(720); expect(size.total).toBeLessThanOrEqual(size.content + 1);
  await page.screenshot({ path: info.outputPath(`settings-${width}.png`), animations: 'disabled' });
});
