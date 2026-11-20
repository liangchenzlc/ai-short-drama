import { startWriting } from '../support/writingSetup';
import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';
import { captureRefinement, refinementViewports } from '../support/refinement-visual';

test('setup choices can be cleared and focused custom fields have no border', async ({ page }, info) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  for (const label of ['从想法开始', '2 分钟', '9:16 竖屏', '写实电影', '不限', '青年']) {
    const choice = page.getByRole('button', { name: label, exact: true });
    await expect(choice).toHaveAttribute('aria-pressed', 'true');
    await choice.click();
    await expect(choice).toHaveAttribute('aria-pressed', 'false');
  }
  await page.getByRole('switch', { name: '多剧集' }).click();
  const count = page.getByRole('group', { name: '集数', exact: true });
  await count.getByRole('button', { name: '24 集', exact: true }).click();
  await expect(count.locator('[aria-pressed="true"]')).toHaveCount(0);
  const genres = page.getByRole('group', { name: '题材', exact: true });
  await genres.getByRole('button', { name: '悬疑', exact: true }).click();
  await genres.getByRole('button', { name: '悬疑', exact: true }).click();
  await expect(genres.locator('[aria-pressed="true"]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'AI 生成', exact: true })).toBeEnabled();
  const duration = page.getByRole('group', { name: '单集时长', exact: true });
  await duration.getByRole('button', { name: '自定义', exact: true }).click();
  const input = page.getByRole('spinbutton', { name: '自定义时长' });
  await input.fill('45');
  await expect(input).toHaveCSS('outline-style', 'none');
  await expect(input).toHaveCSS('box-shadow', 'none');
  await expect(input).toHaveCSS('border-top-width', '0px');
  const wrapper = page.locator('.writingSetupOptions .ant-input-number');
  await expect(wrapper).toHaveCSS('outline-style', 'none');
  await expect(wrapper).toHaveCSS('box-shadow', 'none');
  await expect(wrapper).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  const affix = page.locator('.writingSetupOptions .ant-input-number-affix-wrapper');
  await expect(affix).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  await expect(affix).toHaveCSS('box-shadow', 'none');
  await page.screenshot({ path: info.outputPath('custom-duration-focus.png'), animations: 'disabled' });
  await duration.getByRole('button', { name: '自定义', exact: true }).click();
  await expect(input).toHaveCount(0);
  await genres.getByRole('button', { name: '自定义', exact: true }).click();
  const genre = page.getByRole('textbox', { name: '自定义题材' });
  await genre.fill('新题材');
  await expect(genre).toBeFocused();
  await expect(genre).toHaveCSS('outline-style', 'none');
  await expect(genre).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  await page.screenshot({ path: info.outputPath('custom-genre-focus.png'), animations: 'disabled' });
  await genres.getByRole('button', { name: '自定义', exact: true }).click();
  await expect(genre).toHaveCount(0);
  await startWriting(page);
  await page.getByRole('button', { name: '作品设置', exact: true }).click();
  for (const label of ['从想法开始', '2 分钟', '9:16 竖屏', '写实电影', '不限', '青年']) {
    await expect(page.getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-pressed', 'false');
  }
});

test('source drawer focus keeps the text field free of borders', async ({ page }, info) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '从大纲扩写', exact: true }).click();
  await page.getByRole('button', { name: '载入大纲', exact: true }).click();
  const input = page.getByRole('textbox', { name: '大纲正文', exact: true });
  await input.fill('林晚收到一封旧信。');
  await expect(input).toBeFocused();
  await expect(input).toHaveCSS('outline-style', 'none');
  await expect(input).toHaveCSS('box-shadow', 'none');
  await expect(input).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  await page.screenshot({ path: info.outputPath('source-focus.png'), animations: 'disabled' });
});

test('setup keeps preset choices compact and restores custom values', async ({ page }, info) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await expect(page.getByRole('group', { name: '语言', exact: true })).toHaveCount(0);
  await expect(page.getByRole('group', { name: '调性', exact: true })).toHaveCount(0);
  await expect(page.getByRole('textbox')).toHaveCount(0);
  const series = page.getByRole('switch', { name: '多剧集' });
  await series.click();
  const count = page.getByRole('group', { name: '集数', exact: true });
  await expect(count.getByRole('button')).toHaveText(['1 集', '24 集', '60 集', '80 集', '100 集', '自定义']);
  const duration = page.getByRole('group', { name: '单集时长', exact: true });
  await expect(duration.getByRole('button')).toHaveText(['30 秒', '60 秒', '90 秒', '2 分钟', '3 分钟', '自定义']);
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await page.getByRole('button', { name: '国风水墨', exact: true }).click();
  await page.getByRole('group', { name: '受众性别', exact: true }).getByRole('button', { name: '女性', exact: true }).click();
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: width === 1280 ? 720 : 900 });
    const box = await series.boundingBox();
    expect(box?.width).toBe(44);
    expect(box?.height).toBe(22);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: info.outputPath(`setup-${width}.png`), animations: 'disabled' });
  }
  await count.getByRole('button', { name: '自定义', exact: true }).click();
  await page.getByRole('spinbutton', { name: '自定义集数' }).fill('36');
  await duration.getByRole('button', { name: '自定义', exact: true }).click();
  await page.getByRole('spinbutton', { name: '自定义时长' }).fill('45');
  await startWriting(page);
  await page.getByRole('button', { name: '作品设置', exact: true }).click();
  await expect(page.getByRole('spinbutton', { name: '自定义集数' })).toHaveValue('36');
  await expect(page.getByRole('spinbutton', { name: '自定义时长' })).toHaveValue('45');
  await expect(page.getByRole('button', { name: '国风水墨', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: '女性', exact: true })).toHaveAttribute('aria-pressed', 'true');
  expect(data.errors).toEqual([]);
});

test('source drawer supports paste cancellation and file import without replacing the imported script', async ({ page }, info) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '从小说改编', exact: true }).click();
  await expect(page.getByRole('textbox')).toHaveCount(0);
  await page.getByRole('button', { name: '载入小说', exact: true }).click();
  let drawer = page.getByRole('dialog', { name: '载入小说', exact: true });
  await drawer.getByRole('textbox', { name: '小说正文' }).fill('尚未载入的小说正文');
  await drawer.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('button', { name: '载入小说', exact: true }).click();
  await expect(drawer.getByRole('textbox', { name: '小说正文' })).toHaveValue('');
  await drawer.getByRole('textbox', { name: '小说正文' }).fill('林晚收到一封旧信。');
  await drawer.getByRole('button', { name: '载入', exact: true }).click();
  await expect(page.getByRole('button', { name: '重新载入', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '已有剧本', exact: true }).click();
  await page.getByRole('button', { name: '重新载入', exact: true }).click();
  drawer = page.getByRole('dialog', { name: '载入剧本', exact: true });
  const source = '01-01 夜 内 书房\n林晚：这封信，终于等到了。';
  const chooser = page.waitForEvent('filechooser');
  await drawer.getByRole('button', { name: '导入文件', exact: true }).click();
  await (await chooser).setFiles({ name: '剧本.md', mimeType: 'text/markdown', buffer: Buffer.from(source) });
  await expect(drawer.getByRole('textbox', { name: '剧本正文' })).toHaveValue(source);
  await page.screenshot({ path: info.outputPath('source-drawer-1440.png'), animations: 'disabled' });
  await drawer.getByRole('button', { name: '载入', exact: true }).click();
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '生成剧本创作', exact: true });
  await expect(dialog.getByRole('checkbox', { name: '剧本正文', exact: true })).toBeDisabled();
  await dialog.getByRole('button', { name: '开始生成', exact: true }).click();
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '剧本正文', exact: true })).toHaveText(source, { useInnerText: true });
  expect(data.requests.filter(request => request.method !== 'GET' && !request.path.endsWith('/open'))).toEqual([]);
  expect(data.errors).toEqual([]);
});

test('setup generation applies only selected local outputs', async ({ page }, info) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await page.getByRole('group', { name: '单集时长', exact: true }).getByRole('button', { name: '30 秒', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '生成剧本创作', exact: true });
  await dialog.getByRole('checkbox', { name: '故事大纲', exact: true }).uncheck();
  await dialog.getByRole('checkbox', { name: '主体设定', exact: true }).uncheck();
  await page.screenshot({ path: info.outputPath('setup-generation-1440.png'), animations: 'disabled' });
  await dialog.getByRole('button', { name: '开始生成', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '故事梗概', exact: true })).not.toHaveValue('');
  await page.getByRole('button', { name: '故事大纲', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '建置', exact: true })).toHaveValue('');
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await expect(page.getByText('还没有主体', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '作品设置', exact: true }).click();
  await expect(page.getByRole('button', { name: '30 秒', exact: true })).toHaveAttribute('aria-pressed', 'true');
  expect(data.requests.filter(request => request.method !== 'GET' && !request.path.endsWith('/open'))).toEqual([]);
  expect(data.errors).toEqual([]);
});

test('planned series starts empty and creates episode outlines on demand', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await expect(page.getByRole('heading', { name: '作品设置', exact: true })).toBeVisible();
  await expect(page.getByText('本机演示 · AI 模拟', { exact: true })).toBeVisible();
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('group', { name: '集数', exact: true }).getByRole('button', { name: '60 集', exact: true }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await expect(page.getByText('还没有分集', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('还没有分集', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '第 01 集标题' })).toBeVisible();
  expect(data.requests.filter(request => request.method !== 'GET' && request.path.endsWith('/script'))).toEqual([]);
});

test('episode scripts remain independent after switching and reloading', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('textbox', { name: '第 01 集标题' }).fill('第一封信');
  await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('textbox', { name: '第 02 集标题' }).fill('第二封信');
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('02-01 夜 内 书房\n第二集的内容');
  await page.getByRole('button', { name: '切换当前集' }).click();
  await page.getByRole('menuitem', { name: '第 01 集 · 第一封信' }).click();
  await expect(editor).not.toContainText('第二集的内容');
  await editor.fill('01-01 日 外 门口\n第一集的内容');
  await page.reload();
  await expect(editor).toContainText('第一集的内容');
  await page.getByRole('button', { name: '切换当前集' }).click();
  await page.getByRole('menuitem', { name: '第 02 集 · 第二封信' }).click();
  await expect(editor).toContainText('第二集的内容');
  expect(data.requests.filter(request => request.method !== 'GET' && request.path.endsWith('/script'))).toEqual([]);
});

test('each episode restores its own editor scroll position', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  for (let index = 0; index < 2; index++) await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill(Array.from({ length: 120 }, (_, index) => `第二集第 ${index + 1} 行正文。`).join('\n'));
  const scroll = page.locator('.writingScriptArea .cm-scroller');
  await scroll.evaluate((node) => { node.scrollTop = 900; });
  await expect.poll(() => scroll.evaluate((node) => node.scrollTop)).toBeGreaterThan(800);
  await page.getByRole('button', { name: '切换当前集' }).click();
  await page.getByRole('menuitem', { name: '第 01 集' }).click();
  await page.getByRole('button', { name: '切换当前集' }).click();
  await page.getByRole('menuitem', { name: '第 02 集' }).click();
  await expect.poll(() => scroll.evaluate((node) => node.scrollTop)).toBeGreaterThan(800);
});

test('failed local save keeps the user on the writing stage', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key.includes('writing-demo:v1:')) throw new Error('storage unavailable');
      return original.call(this, key, value);
    };
  });
  await page.getByRole('textbox', { name: '一句话故事' }).fill('尚未保存的故事');
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '资产生成' }).click();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('尚未保存的故事');
  await expect(page.getByText('本机保存失败')).toBeVisible();
  await page.getByRole('button', { name: '返回项目列表' }).click();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('尚未保存的故事');
});

test('a failed local save survives browser back and return within the application', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '返回项目列表' }).click();
  await expect(page).toHaveURL(/\/projects$/);
  await page.goBack();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toBeVisible();
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key.includes('writing-demo:v1:')) throw new Error('storage unavailable');
      return original.call(this, key, value);
    };
  });
  await page.getByRole('textbox', { name: '一句话故事' }).fill('需要保留的未保存内容');
  await expect(page.getByText('本机保存失败')).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(/\/projects$/);
  await page.goBack();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('需要保留的未保存内容');
  await expect(page.getByText('本机保存失败')).toBeVisible();
});

test('changing setup asks before clearing only the local writing demo', async ({ page }, info) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('textbox', { name: '一句话故事' }).fill('原本的故事');
  await page.getByRole('button', { name: '作品设置' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const confirm = page.getByRole('dialog', { name: '重新 AI 生成', exact: true });
  await expect(confirm).toContainText('现有梗概、大纲、主体设定与正文将被清空');
  await expect(page.getByRole('dialog', { name: '生成剧本创作', exact: true })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('regenerate-confirmation.png'), animations: 'disabled' });
  await confirm.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('button', { name: '返回', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('原本的故事');
  await page.getByRole('button', { name: '作品设置' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  await confirm.getByRole('button', { name: '继续', exact: true }).click();
  await expect(confirm).toHaveCount(0);
  const generation = page.getByRole('dialog', { name: '生成剧本创作', exact: true });
  await expect(generation).not.toContainText('将被清空');
  await page.screenshot({ path: info.outputPath('regenerate-options.png'), animations: 'disabled' });
  await generation.getByRole('button', { name: '取消', exact: true }).click();
  await page.getByRole('button', { name: '返回', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('原本的故事');
  await page.getByRole('button', { name: '作品设置' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page, true);
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('');
  expect(data.requests.filter(request => request.method !== 'GET' && (/\/script$|\/assets\//.test(request.path)))).toEqual([]);
});

test('subject creation keeps a single named record and rejects a duplicate', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  const name = page.getByRole('textbox', { name: '主体名称' });
  await name.fill('林晚');
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await name.fill('林 晚');
  await name.press('Tab');
  await expect(page.getByText('已有同名主体')).toBeVisible();
  await page.getByRole('button', { name: '打开该主体' }).click();
  await expect(page.getByRole('textbox', { name: '主体名称' })).toHaveValue('林晚');
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await page.getByRole('button', { name: '故事梗概', exact: true }).click();
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await expect(page.getByRole('button', { name: /未命名人物/ })).toHaveCount(0);
});

test('renaming a subject can replace its mentions in the local script', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await page.getByRole('textbox', { name: '主体名称' }).fill('林晚');
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('01-01 夜 内 车站\n林晚走进车站。');
  await expect(page.locator('.writingSubjectMention')).toHaveCount(1);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  const name = page.getByRole('textbox', { name: '主体名称' });
  await name.fill('林安');
  await name.press('Tab');
  const dialog = page.getByRole('dialog', { name: '更新正文中的名称' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '一并替换' }).click();
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  await expect(editor).toContainText('林安走进车站。');
});

test('an unnamed subject with other filled fields is not discarded on navigation', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await page.getByRole('textbox', { name: '身份', exact: true }).fill('记者');
  await page.getByRole('button', { name: '故事梗概', exact: true }).click();
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await expect(page.getByRole('button', { name: /未命名人物/ })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '身份', exact: true })).toHaveValue('记者');
});

test('an archived subject is restored instead of creating a same-name duplicate', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  let name = page.getByRole('textbox', { name: '主体名称' });
  await name.fill('林晚');
  await page.getByRole('textbox', { name: '身份', exact: true }).fill('记者');
  await page.getByRole('button', { name: '归档', exact: true }).click();
  await page.getByRole('dialog', { name: '归档主体' }).getByRole('button', { name: '归档', exact: true }).click();
  await page.getByRole('button', { name: '从大纲抽取', exact: true }).first().click();
  await expect(page.getByText(/「林晚」已归档/)).toBeVisible();
  await expect(page.getByRole('button', { name: '停止', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  name = page.getByRole('textbox', { name: '主体名称' });
  await name.fill('林 晚');
  await name.press('Tab');
  await expect(page.getByText('已有同名主体')).toBeVisible();
  await page.getByRole('button', { name: '恢复该主体' }).click();
  await expect(page.getByRole('textbox', { name: '主体名称' })).toHaveValue('林晚');
  await expect(page.getByRole('textbox', { name: '身份', exact: true })).toHaveValue('记者');
});

test('clearing overflow outline content requires confirmation', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '故事大纲', exact: true }).click();
  await page.getByRole('button', { name: '五幕式', exact: true }).click();
  await page.getByRole('textbox', { name: '结局', exact: true }).fill('需要保留的结局');
  await page.getByRole('button', { name: '三幕式', exact: true }).click();
  await page.getByRole('button', { name: '继续', exact: true }).click();
  await page.getByText('其他', { exact: true }).click();
  await page.getByRole('button', { name: '清空', exact: true }).click();
  await expect(page.getByText('需要保留的结局')).toBeVisible();
  await expect(page.getByText('清空后无法恢复')).toBeVisible();
  await page.getByRole('button', { name: '取消清空' }).click();
  await expect(page.getByText('需要保留的结局')).toBeVisible();
});

test('generation preflight explains the selected overwrite behavior', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'AI 生成分集大纲' });
  await dialog.getByRole('checkbox', { name: '覆盖已有纲要' }).check();
  await expect(dialog).toContainText('标题与正文保留');
  await expect(dialog).not.toContainText('已有纲要不会被覆盖');
});

test('resetting setup stops an in-progress episode generation', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'AI 生成分集大纲' });
  await dialog.getByRole('spinbutton', { name: '生成集数' }).fill('20');
  await dialog.getByRole('button', { name: '开始生成' }).click();
  await page.getByRole('button', { name: '作品设置' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page, true);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.waitForTimeout(600);
  await expect(page.getByText('还没有分集', { exact: true })).toBeVisible();
});

test('structure boundaries can be adjusted and restored', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  for (let index = 0; index < 4; index++) await page.getByRole('button', { name: '手动添加', exact: true }).click();
  const boundary = page.getByRole('slider', { name: '调整建置结束集' });
  await boundary.fill('2');
  await expect(boundary).toHaveValue('2');
  await page.reload();
  await expect(page.getByRole('slider', { name: '调整建置结束集' })).toHaveValue('2');
});

test('episode rows can be reordered without losing their own titles', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  for (let index = 0; index < 2; index++) await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('textbox', { name: '第 01 集标题' }).fill('第一集');
  await page.getByRole('textbox', { name: '第 02 集标题' }).fill('第二集');
  const handle = page.getByRole('button', { name: '拖动第 01 集排序' });
  await expect(handle).toBeVisible();
  await handle.dragTo(page.getByRole('row').nth(2));
  await expect(page.getByRole('textbox', { name: '第 01 集标题' })).toHaveValue('第二集');
  await expect(page.getByRole('textbox', { name: '第 02 集标题' })).toHaveValue('第一集');
});

test('AI episode demo generates only after the user chooses a count', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'AI 生成分集大纲' });
  await dialog.getByRole('spinbutton', { name: '生成集数' }).fill('2');
  await dialog.getByRole('button', { name: '开始生成' }).click();
  await expect(page.getByRole('textbox', { name: '第 02 集标题' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '第 03 集标题' })).toHaveCount(0);
});

test('selection rewrite changes only the selected text and can be undone', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('林晚走进车站。');
  await editor.press('Control+a');
  await page.getByRole('toolbar', { name: '选区操作' }).getByRole('button', { name: '改写', exact: true }).click();
  await page.getByRole('dialog', { name: '改写选区' }).getByRole('button', { name: '应用' }).click();
  await expect(editor).toContainText('这一刻，林晚走进车站。');
  await editor.press('Control+z');
  await expect(editor).not.toContainText('这一刻，');
  await expect(editor).toContainText('林晚走进车站。');
});

test('writing workbench stays usable at desktop review widths', async ({ page }, info) => {
  test.setTimeout(60000);
  const data = await fixture(page, true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${root}/source`);
  await expect(page.getByRole('heading', { name: '作品设置', exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('writing-setup-1440.png'), animations: 'disabled' });
  await page.getByRole('switch', { name: '多剧集' }).click();
  await page.getByRole('group', { name: '集数', exact: true }).getByRole('button', { name: '60 集', exact: true }).click();
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  await page.getByRole('textbox', { name: '一句话故事' }).fill('一封迟到多年的信，让她重新追寻一段被遗忘的真相。');
  await page.getByRole('textbox', { name: '故事梗概' }).fill('林晚在旧车站收到一封没有寄件人的信。她沿着信中的线索寻找真相，却发现每一次追问都与自己的过去有关。');
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  for (let index = 0; index < 3; index++) await page.getByRole('button', { name: '手动添加', exact: true }).click();
  await page.getByRole('textbox', { name: '第 01 集标题' }).fill('雨夜来信');
  await page.getByRole('textbox', { name: '第 01 集剧情' }).fill('林晚在抽屉里找到一封旧信。');
  await page.getByRole('textbox', { name: '第 01 集钩子' }).fill('信上的邮戳来自明天。');
  await page.getByRole('textbox', { name: '第 02 集标题' }).fill('第二个名字');
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await page.getByRole('textbox', { name: '主体名称' }).fill('林晚');
  await page.getByRole('textbox', { name: '身份', exact: true }).fill('记者');
  await page.getByRole('textbox', { name: '性格', exact: true }).fill('克制而执着，对真相有近乎固执的追求。');
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  await page.getByRole('textbox', { name: '剧本正文', exact: true }).fill('03-01 夜 内 旧车站\n\n林晚推开门，停在昏暗的灯下。\n\n林晚：这封信，是谁留下的？\n\n远处传来脚步声。她转过身，手里的信微微颤动。');
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: width === 1280 ? 720 : 900 });
    for (const [label, name] of [['故事梗概', 'synopsis'], ['分集大纲', 'outline'], ['主体设定', 'subjects'], ['剧本正文', 'script']]) {
      await page.getByRole('navigation', { name: '剧本创作' }).getByRole('button', { name: label, exact: true }).click();
      if (name === 'script') await expect(page.getByRole('textbox', { name: '剧本正文', exact: true })).toBeVisible();
      else await expect(page.getByRole('heading', { name: label, exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`writing-${name}-${width}.png`), animations: 'disabled' });
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole('button', { name: '分集大纲', exact: true }).click();
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'AI 生成分集大纲' });
  await expect(dialog).toBeVisible();
  await page.screenshot({ path: info.outputPath('writing-dialog-1440.png'), animations: 'disabled' });
  await dialog.getByRole('button', { name: '取消' }).click();
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await expect(page.getByRole('heading', { name: '主体设定', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  await expect(page.getByText('本机演示内容暂未接入助手')).toBeVisible();
  await expect(page.locator('.creation-assistant-sidebar').getByRole('heading', { name: 'AI 创作助手' })).toBeVisible();
  await expect(page.getByRole('button', { name: '主体详情', exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('writing-assistant-1280.png'), animations: 'disabled' });
  await page.getByRole('button', { name: '主体详情', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '主体名称' })).toBeVisible();
  expect(data.errors).toEqual([]);
});

test('assistant stays readable beside the subject workbench', async ({ page }, info) => {
  await fixture(page, true);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '主体设定', exact: true }).click();
  await page.getByRole('button', { name: '新建主体', exact: true }).first().click();
  await page.getByRole('textbox', { name: '主体名称' }).fill('林晚');
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  await expect(page.locator('.creation-assistant-sidebar').getByRole('heading', { name: 'AI 创作助手' })).toBeVisible();
  await expect(page.getByText('本机演示内容暂未接入助手')).toBeVisible();
  await expect(page.getByRole('button', { name: '主体详情', exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('writing-assistant-ready-1280.png'), animations: 'disabled' });
});

test('local script remains available when continuing to assets and returning', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('进入下一阶段前保存的正文');
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '资产生成', exact: true }).click();
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '剧本创作', exact: true }).click();
  await expect(editor).toContainText('进入下一阶段前保存的正文');
  expect(data.requests.filter(request => request.method !== 'GET' && request.path.endsWith('/script'))).toEqual([]);
  expect(data.errors).toEqual([]);
});

test('storyboard history remains reachable with creation at the sidebar bottom', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/storyboard`);
  await page.getByRole('button', { name: '分镜生成记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '分镜生成记录', exact: true });
  await expect(history).toBeVisible();
  await history.getByRole('button', { name: '关闭', exact: true }).click();
  await expect(history).toHaveCount(0);
  await expect(page.getByRole('button', { name: '创建分镜', exact: true })).toBeInViewport();
  await expect(page.getByRole('button', { name: '提取分镜', exact: true })).toHaveCount(0);
  expect(data.errors).toEqual([]);
});

test('asset cards select the shared preview and settings panel without a details modal', async ({ page }) => {
  const data = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.goto(`${root}/assets`);
  const card = page.locator('.standard-asset-card').first();
  const detail = page.locator('.creation-asset-detail');
  await expect(card.getByRole('button', { name: '编辑素材', exact: true })).toHaveCount(0);
  await card.getByRole('button', { name: '林晚', exact: true }).click();
  await expect(detail).toBeVisible();
  await detail.locator('.image-subject-open').click();
  await expect(page.getByRole('dialog', { name: '图片预览', exact: true })).toBeVisible();
  await expect(detail).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(card.getByRole('button', { name: '林晚更多操作', exact: true })).toHaveCount(0);
  await detail.getByRole('button', { name: '生成记录', exact: true }).click();
  await page.locator('.asset-generation-history-dialog').getByRole('button', { name: '素材更多操作', exact: true }).click();
  await expect(page.getByRole('button', { name: '从资产库选择', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '删除素材', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: '删除素材', exact: true })).toBeHidden();
  await page.keyboard.press('Escape');
  await expect(page.locator('.asset-generation-history-dialog')).toHaveCount(0);
  const box = await card.boundingBox();
  await card.click({ position: { x: box!.width - 80, y: box!.height - 16 } });
  await expect(detail).toBeVisible();
  await expect(page.locator('.creation-editor-target .creation-asset-detail')).toBeVisible();
  await expect(page.locator('.creation-work-stage .creation-asset-detail')).toHaveCount(0);
  await expect(detail.getByRole('button', { name: '生成图片', exact: true })).toBeVisible();
  await expect(detail.getByRole('textbox', { name: '描述', exact: true })).toHaveValue(data.asset.description);
  expect(data.errors).toEqual([]);
});

test('asset extraction history remains available from the library heading', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/assets`);
  await page.getByRole('button', { name: '资产提取记录', exact: true }).click();
  const history = page.locator('.asset-extraction-dialog');
  await expect(history).toBeVisible();
  await history.getByRole('button', { name: '查看', exact: true }).first().click();
  await expect(history.locator('.extraction-candidate').first()).toBeVisible();
  expect(data.errors).toEqual([]);
});

test('material cards, right editor and storyboard remain usable at the review viewports', async ({ page }) => {
  const data = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.goto(`${root}/assets`);
  for (const viewport of refinementViewports) {
    await page.setViewportSize(viewport);
    const entry = page.getByRole('button', { name: '林晚', exact: true });
    await expect(entry).toBeVisible();
    await captureRefinement(page, 'material-cards', viewport.width);
    await entry.click();
    const detail = page.locator('.creation-editor-target .creation-asset-detail');
    await expect(detail).toBeVisible();
    await captureRefinement(page, 'material-editor', viewport.width);
  }
  await page.goto(`${root}/storyboard`);
  for (const viewport of refinementViewports) {
    await page.setViewportSize(viewport);
    await expect(page.locator('.storyboard-item').first()).toBeVisible();
    await captureRefinement(page, 'storyboard-cards', viewport.width);
  }
  expect(data.errors).toEqual([]); expect(data.unexpected).toEqual([]);
});
