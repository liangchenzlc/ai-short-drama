import { layoutRects } from '../support/layoutRects';
import { expect, test } from '@playwright/test';
import { fixture } from '../support/studio-fixture';

for (const width of [1440, 1280]) test(`作品直接进入创作并保持60px顶栏 ${width}`, async ({ page }, info) => {
  const state = await fixture(page, true, undefined, true);
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/projects');
  await expect(page.locator('.project-tile')).toHaveCount(4);
  await expect(page.getByRole('link', { name: '素材库', exact: true })).toHaveCount(0);
  const link = page.getByRole('link', { name: '打开项目 雨夜来信' });
  expect(state.requests.some(item => item.path.includes('/episodes'))).toBe(false);
  const newTab = page.context().waitForEvent('page');
  await link.click({ modifiers: ['ControlOrMeta'] });
  const other = await newTab;
  await expect(other).toHaveURL(/\/projects\/10/);
  await expect(page).toHaveURL(/\/projects$/);
  await other.close();
  await link.click();
  const creation = page;
  await expect(creation).toHaveURL(/\/projects\/10\/source$/);
  await expect(creation.getByRole('button', { name: '雨夜来信', exact: true })).toBeVisible();
  await expect(creation.getByRole('navigation', { name: '创作流程' })).toBeVisible();
  const bounds = await creation.locator('.creation-top').boundingBox();
  expect(bounds?.height).toBe(60);
  expect(await creation.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  expect(state.requests.some(item => item.path.includes('/episodes') && item.method !== 'GET')).toBe(false);
  await creation.screenshot({ path: info.outputPath('creation.png'), fullPage: true, animations: 'disabled' });
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`项目三点菜单取消与删除不打开新标签，更多按钮位于封面右上 ${width}`, async ({ page }) => {
  const state = await fixture(page, true);
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/projects');
  const card = page.locator('.project-tile').first();
  const link = card.getByRole('link', { name: '打开项目 雨夜来信' });
  expect(await link.getAttribute('target')).toBeNull();
  await expect(card.locator('.project-tile-open')).toHaveCount(0);
  const boxes = await Promise.all([card.locator('h3').boundingBox(), card.locator('time').boundingBox(), card.getByRole('button', { name: /更多操作/ }).boundingBox()]);
  expect(boxes[2]!.y).toBeLessThan(boxes[0]!.y);
  expect(boxes[1]!.y).toBeGreaterThan(boxes[0]!.y);
  await card.getByRole('button', { name: /更多操作/ }).click();
  await page.getByRole('menuitem', { name: '删除项目' }).click();
  await page.getByRole('dialog', { name: '删除项目' }).getByRole('button', { name: '取消', exact: true }).click();
  await expect(card.getByRole('button', { name: /更多操作/ })).toBeFocused();
  expect(state.requests.filter(item => item.method === 'DELETE')).toEqual([]);
  await expect(card).toBeVisible();
  await card.getByRole('button', { name: /更多操作/ }).click();
  await page.getByRole('menuitem', { name: '删除项目' }).click();
  await page.getByRole('dialog', { name: '删除项目' }).getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(page.locator('.project-tile')).toHaveCount(3);
  await expect(page.getByRole('link', { name: '打开项目 雨夜来信' })).toHaveCount(0);
  const request = state.requests.find(item => item.method === 'DELETE');
  expect(request?.path).toBe('/projects/10');
  expect(request?.query.get('row_version')).toBe('1');
  expect(page.context().pages()).toHaveLength(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

test('项目删除409保留确认，重新核对后需要再次明确删除', async ({ page }) => {
  const state = await fixture(page, true);
  let attempt = 0;
  await page.route(/\/api\/v1\/projects\/10(?:\?.*)?$/, async route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { id: '10', name: '另一标签页修改后的项目', workspace_mode: 'standard', row_version: '2' } });
    if (route.request().method() !== 'DELETE') return route.fallback();
    attempt += 1;
    if (attempt === 1) return route.fulfill({ status: 409, json: { error: { code: 'project_version_conflict', message: '项目已变化' } } });
    expect(new URL(route.request().url()).searchParams.get('row_version')).toBe('2');
    state.controls.emptyProjects = true;
    return route.fulfill({ status: 204 });
  });
  await page.goto('/projects');
  await page.getByRole('button', { name: '项目 雨夜来信 的更多操作', exact: true }).click();
  await page.getByRole('menuitem', { name: '删除项目' }).click();
  const dialog = page.getByRole('dialog', { name: '删除项目' });
  const fields = ['.project-delete-dialog', '.project-delete-dialog .dialog-actions', '.project-delete-dialog .dialog-actions button'];
  await page.locator(fields[0]).evaluate(async dialog => { await Promise.all(dialog.getAnimations().map(animation => animation.finished)); });
  const before = await layoutRects(page, fields);
  await dialog.getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(dialog.getByRole('button', { name: '重新核对项目', exact: true })).toBeVisible();
  expect(await layoutRects(page, fields)).toEqual(before);
  await expect(page.locator('.project-tile')).toHaveCount(4);
  await dialog.getByRole('button', { name: '重新核对项目', exact: true }).click();
  await expect(dialog).toContainText('另一标签页修改后的项目');
  expect(attempt).toBe(1);
  await dialog.getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(page.getByRole('heading', { name: '开始你的第一部短剧' })).toBeVisible();
  expect(attempt).toBe(2);
  expect(state.errors).toEqual([]);
});

test('项目删除失败保留卡片并可重试，删除末页最后一项返回有效分页', async ({ page }) => {
  const state = await fixture(page, true);
  let deleted = false;
  let attempt = 0;
  await page.route('**/api/v1/projects?*', route => {
    const offset = new URL(route.request().url()).searchParams.get('offset');
    const total = deleted ? 20 : 21;
    const items = offset === '20' ? deleted ? [] : [{ id: '99', name: '末页项目', row_version: '1', workspace_mode: 'standard' }]
      : Array.from({ length: 20 }, (_, i) => ({ id: String(i + 1), name: `项目${i + 1}`, row_version: '1', workspace_mode: 'standard' }));
    return route.fulfill({ json: { items, total, offset: Number(offset), limit: 20 } });
  });
  await page.route('**/api/v1/projects/99?*', route => {
    attempt += 1;
    if (attempt === 1) return route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '删除暂时失败' } } });
    deleted = true;
    return route.fulfill({ status: 204 });
  });
  await page.goto('/projects');
  await page.locator('.ant-pagination-item-2').click();
  await page.getByRole('button', { name: '项目 末页项目 的更多操作', exact: true }).click();
  await page.getByRole('menuitem', { name: '删除项目' }).click();
  const dialog = page.getByRole('dialog', { name: '删除项目' });
  await dialog.getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('服务暂时不可用，请稍后重试。');
  await expect(page.getByRole('link', { name: '打开项目 末页项目' })).toBeVisible();
  await dialog.getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(page.locator('.project-tile')).toHaveCount(20);
  await expect(page.locator('.ant-pagination')).toHaveCount(0);
  expect(attempt).toBe(2);
  expect(state.errors).toEqual([]);
});

for (const width of [1440, 1280, 390]) test(`项目回收站失败重试和原项目恢复 ${width}`, async ({ page }, info) => {
  const state = await fixture(page, true);
  const project = { id: '10', name: '雨夜来信', row_version: '1', workspace_mode: width === 1280 ? 'infinite_canvas' : 'standard' };
  let archived = false;
  const restoreVersions: (string | null)[] = [];
  await page.route('**/api/v1/projects?*', route => route.fulfill({
    json: { items: archived ? [] : [project], total: archived ? 0 : 1, offset: 0, limit: 20 },
  }));
  await page.route('**/api/v1/projects/10?*', route => {
    expect(route.request().method()).toBe('DELETE');
    expect(new URL(route.request().url()).searchParams.get('row_version')).toBe('1');
    archived = true;
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/v1/projects/recycle-bin?*', route => route.fulfill({
    json: {
      items: archived ? [{ ...project, row_version: '2', archived_at: '2026-11-29T10:12:00Z' }] : [],
      total: archived ? 1 : 0, offset: 0, limit: 20,
    },
  }));
  await page.route('**/api/v1/projects/recycle-bin/10/restore?*', route => {
    expect(route.request().method()).toBe('POST');
    restoreVersions.push(new URL(route.request().url()).searchParams.get('row_version'));
    if (restoreVersions.length === 1) return route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '暂时无法恢复' } } });
    archived = false;
    return route.fulfill({ status: 204 });
  });
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.goto('/projects');
  const entry = page.getByRole('button', { name: '项目回收站', exact: true });
  await entry.click();
  const bin = page.getByRole('dialog', { name: '项目回收站' });
  await expect(bin.getByText('回收站为空')).toBeVisible();
  await expect(bin.getByRole('button', { name: '关闭弹窗' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(entry).toBeFocused();

  const more = page.getByRole('button', { name: '项目 雨夜来信 的更多操作' });
  await more.click();
  await page.getByRole('menuitem', { name: '删除项目' }).click();
  const confirmation = page.getByRole('dialog', { name: '删除项目' });
  await expect(confirmation.getByRole('button', { name: '取消', exact: true })).toBeFocused();
  await expect(confirmation.getByText('「雨夜来信」将移入回收站。', { exact: true })).toBeVisible();
  await confirmation.screenshot({ path: info.outputPath('move-to-recycle-bin.png'), animations: 'disabled' });
  await confirmation.getByRole('button', { name: '移入回收站', exact: true }).click();
  await expect(page.getByRole('link', { name: '打开项目 雨夜来信' })).toHaveCount(0);
  await expect(entry).toBeFocused();

  await entry.click();
  const restore = bin.getByRole('button', { name: '恢复 雨夜来信', exact: true });
  await expect(restore).toBeVisible();
  await expect(bin.getByText(width === 1280 ? '画布' : '短剧', { exact: true })).toBeVisible();
  await expect(bin.locator('time')).toHaveAttribute('datetime', '2026-11-29T10:12:00Z');
  const bounds = await bin.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  await page.screenshot({ path: info.outputPath('project-recycle-bin.png'), animations: 'disabled' });
  await restore.click();
  await expect(bin.getByRole('alert')).toContainText('服务暂时不可用，请稍后重试');
  await expect(restore).toBeEnabled();
  await restore.click();
  await expect(bin.getByRole('status').filter({ hasText: '已恢复「雨夜来信」' })).toBeVisible();
  await expect(bin.getByText('回收站为空')).toBeVisible();
  await expect(bin.locator('.projectRecycleBody')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(entry).toBeFocused();
  await expect(page.getByRole('link', { name: '打开项目 雨夜来信' })).toHaveAttribute('href', /\/projects\/10(?:\/|$)/);
  await expect(page).toHaveURL(/\/projects$/);
  expect(restoreVersions).toEqual(['2', '2']);
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

test('项目回收站卡片保持页头和分页可见', async ({ page }, info) => {
  const state = await fixture(page, true);
  const titles = ['雨夜来信', '海岸线以北', '漫长的星期天：片尾改稿与场景衔接试拍的导演讨论版', '零点电台', '未寄出的日记', '山风来信', '月下车站', '雾里的灯塔', '无人来电'];
  const projects = Array.from({ length: 21 }, (_, index) => ({
    id: String(100 + index), name: titles[index] ?? `验收项目 ${index + 1}`, row_version: '2',
    workspace_mode: index % 2 ? 'infinite_canvas' : 'standard',
    archived_at: `2026-11-${String(29 - index).padStart(2, '0')}T10:12:00Z`,
  }));
  await page.route('**/api/v1/projects/recycle-bin?*', route => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset'));
    return route.fulfill({ json: { items: projects.slice(offset, offset + 20), total: projects.length, offset, limit: 20 } });
  });
  await page.route('**/api/v1/projects/recycle-bin/119/restore?*', route =>
    route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '暂时无法恢复' } } }),
  );
  await page.setViewportSize({ width: 1280, height: 760 });
  await page.goto('/projects');
  await page.getByRole('button', { name: '项目回收站', exact: true }).click();
  const bin = page.getByRole('dialog', { name: '项目回收站' });
  const body = bin.locator('.projectRecycleBody');
  const cards = body.getByRole('listitem');
  await expect(cards).toHaveCount(20);
  const rows = await cards.evaluateAll(elements => elements.slice(0, 4).map(card => card.getBoundingClientRect().top));
  expect(rows.slice(0, 3)).toEqual([rows[0], rows[0], rows[0]]);
  expect(rows[3]).toBeGreaterThan(rows[0]);
  await expect(body.getByRole('heading', { name: titles[2], exact: true })).toHaveAttribute('title', titles[2]);
  expect(await body.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await bin.screenshot({ path: info.outputPath('project-recycle-cards.png'), animations: 'disabled' });

  await page.keyboard.press('Tab');
  await expect(cards.first().getByRole('button', { name: '恢复 雨夜来信', exact: true })).toBeFocused();
  await body.evaluate(element => { element.scrollTop = element.scrollHeight; });
  await expect(cards.last()).toBeInViewport();
  await cards.last().getByRole('button').click();
  await expect(bin.getByRole('alert')).toBeInViewport();
  await expect(bin.getByRole('button', { name: '关闭弹窗' })).toBeInViewport();
  const nextPage = bin.getByTitle('2', { exact: true });
  await expect(nextPage).toBeInViewport();
  await nextPage.click();
  await expect(cards).toHaveCount(1);
  await expect(cards.first()).toContainText('验收项目 21');
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

test('原位修改名称只提交名称与版本，保存后四阶段仍保持当前作品', async ({ page }) => {
  const state = await fixture(page, true);
  await page.goto('/projects/10/source');
  await page.getByRole('button', { name: '雨夜来信', exact: true }).click();
  await page.getByRole('textbox', { name: '作品名称', exact: true }).fill('改名后的作品');
  await page.getByRole('textbox', { name: '作品名称', exact: true }).press('Enter');
  await expect.poll(() => state.requests.filter(item => item.path === '/projects/10' && item.method === 'PATCH').map(item => item.body)).toEqual([{ name: '改名后的作品', row_version: '1' }]);
  await expect(page.getByRole('button', { name: '改名后的作品', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /资产生成/ }).click();
  await expect(page).toHaveURL(/\/projects\/10\/assets$/);
  await expect(page.getByRole('heading', { name: '资产库' })).toBeVisible();
  expect(state.requests.some(item => item.path.includes('/episodes') || item.path.includes('/libraries/'))).toBe(false);
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

test('名称409保留本机输入并提供明确的恢复选择', async ({ page }) => {
  const state = await fixture(page, true);
  await page.route('**/api/v1/projects/10', route => route.request().method() === 'PATCH'
    ? route.fulfill({ status: 409, json: { error: { code: 'project_version_conflict', message: '版本已变化' } } }) : route.fallback());
  await page.goto('/projects/10/source');
  await page.getByRole('button', { name: '雨夜来信', exact: true }).click();
  await page.getByRole('textbox', { name: '作品名称', exact: true }).fill('保留的名称');
  await page.getByRole('textbox', { name: '作品名称', exact: true }).press('Enter');
  await expect(page.getByRole('button', { name: '保留的名称', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /保存状态：需处理/ }).click();
  await expect(page.getByRole('button', { name: '核对后保留本机名称' })).toBeVisible();
  await expect(page.getByRole('button', { name: '使用服务端名称' })).toBeVisible();
  expect(state.errors).toEqual([]);
});

test('名称停顿不提交，Escape取消，Enter和失焦各只提交一次', async ({ page }) => {
  const state = await fixture(page, true);
  const updates = () => state.requests.filter(item => item.path === '/projects/10' && item.method === 'PATCH').map(item => item.body);
  await page.goto('/projects/10/source');
  await page.getByRole('button', { name: '雨夜来信', exact: true }).click();
  const name = page.getByRole('textbox', { name: '作品名称', exact: true });
  await name.fill('尚未确认的名称');
  await page.waitForTimeout(1200);
  expect(updates()).toEqual([]);
  await name.press('Escape');
  await expect(page.getByRole('button', { name: '雨夜来信', exact: true })).toBeVisible();
  expect(updates()).toEqual([]);
  await page.getByRole('button', { name: '雨夜来信', exact: true }).click();
  await name.fill('回车确认');
  await name.press('Enter');
  await expect.poll(updates).toEqual([{ name: '回车确认', row_version: '1' }]);
  await page.getByRole('button', { name: '回车确认', exact: true }).click();
  await name.fill('失焦确认');
  await name.press('Tab');
  await expect.poll(updates).toEqual([{ name: '回车确认', row_version: '1' }, { name: '失焦确认', row_version: '2' }]);
  await page.waitForTimeout(1200);
  expect(updates()).toHaveLength(2);
  expect(state.errors).toEqual([]);
  expect(state.unexpected).toEqual([]);
});

test('旧分集、项目素材库、全局素材库与协作链接均为退役入口', async ({ page }) => {
  const state = await fixture(page);
  for (const [path, heading] of [
    ['/projects/10/episodes/20/source', '没有找到内容'],
    ['/projects/10?section=resources', '此功能已停用'],
    ['/assets/character', '没有找到内容'],
    ['/invite/old', '没有找到内容'],
  ]) {
    await page.goto(path);
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
  }
  expect(state.requests.some(item => /episodes|libraries|invitations/.test(item.path))).toBe(false);
  expect(state.errors).toEqual([]);
});

test('空项目名称标记不移动弹窗、输入或操作区', async ({ page }) => {
  await fixture(page, true);
  await page.goto('/projects');
  await page.getByRole('button', { name: '新建项目', exact: true }).click();
  const fields = ['.project-start-dialog', '#project-name', '.project-mode-field', '.project-create-form .dialog-actions'];
  await page.locator(fields[0]).evaluate(async dialog => { await Promise.all(dialog.getAnimations().map(animation => animation.finished)); });
  const before = await layoutRects(page, fields);
  await page.getByRole('button', { name: '创建项目', exact: true }).click();
  await expect(page.locator('#project-name')).toHaveAttribute('aria-invalid', 'true');
  await expect(page.locator('#project-name')).toHaveAccessibleDescription('请输入项目名称。');
  expect(await layoutRects(page, fields)).toEqual(before);
});
