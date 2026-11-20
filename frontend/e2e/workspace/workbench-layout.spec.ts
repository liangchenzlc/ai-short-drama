import { startWriting } from '../support/writingSetup';
import { expect, test } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';

for (const size of [{ width: 1280, height: 720 }, { width: 1366, height: 768 }, { width: 1440, height: 900 }, { width: 1920, height: 1080 }]) {
  test(`workbench navigation, story settings and dual resource views ${size.width}`, async ({ page }, info) => {
    await page.setViewportSize(size);
    const data = await fixture(page, true);
    await page.goto(`${root}/source`);
    const nav = page.getByRole('navigation', { name: '创作流程' });
    await expect(nav).toHaveCSS('width', '40px');
    await expect(nav).toHaveCSS('height', `${size.height}px`);
    await expect(nav.getByRole('button')).toHaveCount(4);
    await nav.getByRole('button', { name: '剧本创作', exact: true }).focus();
    await expect(page.getByRole('tooltip', { name: '剧本创作', exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: '作品设置', exact: true })).toBeVisible();
    await page.getByRole('button', { name: '悬疑', exact: true }).click();
    await startWriting(page);
    await page.getByRole('textbox', { name: '一句话故事', exact: true }).fill('她发现每次重拍都会改变现实。');
    const synopsis = '一名剪辑师在整理旧胶片时，发现画面里出现了尚未发生的事故。她试着重剪片段，却让身边人的记忆随之改变。为了找回失踪的搭档，她不断回到同一场戏，逐渐发现每一次修改都在抹去自己的过去。最终，她必须在保留共同的记忆与阻止事故之间作出选择。';
    await page.getByRole('textbox', { name: '故事梗概', exact: true }).fill(synopsis);
    const world = page.getByRole('textbox', { name: '世界观设定/背景', exact: true });
    await world.fill('当代城市，一座即将拆除的老电影厂。留存的胶片能够改变现实，但只有剪辑的人记得修改前的世界。每次重剪都会失去一段个人记忆，已经消失的胶片无法复原。');
    const field = page.getByRole('textbox', { name: '故事梗概', exact: true });
    await field.focus();
    await expect(field).toHaveCSS('border-top-width', '0px');
    await expect(field).toHaveCSS('outline-style', 'none');
    await expect(field).toHaveCSS('box-shadow', 'none');
    await page.locator('.writingDocumentScroll').evaluate(element => { element.scrollTop = 0; });
    await expect(world).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: info.outputPath(`story-settings-${size.width}.png`), animations: 'disabled' });
    await page.reload();
    await expect(page.getByRole('textbox', { name: '故事梗概', exact: true })).toHaveValue(synopsis);
    await expect(world).toHaveValue('当代城市，一座即将拆除的老电影厂。留存的胶片能够改变现实，但只有剪辑的人记得修改前的世界。每次重剪都会失去一段个人记忆，已经消失的胶片无法复原。');
    await page.getByRole('button', { name: '剧本正文', exact: true }).click();
    const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
    await editor.fill('新的剧本正文。');
    await expect(editor).toContainText('新的剧本正文。');
    await editor.press('Control+z');
    await expect(editor).not.toContainText('新的剧本正文。');
    await page.screenshot({ path: info.outputPath(`script-${size.width}.png`), animations: 'disabled' });
    for (const [stage, title, panelSelector, rowSelector, createLabel] of [
      ['资产生成', '资产库', '.standard-assets-list', '.standard-asset-card', '创建资产'],
      ['分镜制作', '分镜表', '.standard-storyboard-list', '.storyboard-shot-card', '创建分镜'],
    ]) {
      await nav.getByRole('button', { name: stage, exact: true }).click();
      const panel = page.locator(panelSelector);
      await expect(panel.getByRole('heading', { name: new RegExp(title) })).toBeVisible();
      await panel.getByRole('button', { name: '列表展示', exact: true }).click();
      await expect(panel.locator(rowSelector).first()).toHaveCSS('height', '45px');
      const create = panel.getByRole('button', { name: createLabel, exact: true });
      await expect(create).toHaveCSS('height', '45px');
      await expect(create).toBeInViewport();
      await expect(panel.getByRole('button', { name: /从剧本提取|^提取分镜$|^重新提取$/ })).toHaveCount(0);
      await panel.locator(rowSelector).first().hover();
      await expect(panel.getByRole('button', { name: /更多操作/ }).first()).toHaveCSS('opacity', '1');
      await page.screenshot({ path: info.outputPath(`${stage}-list-${size.width}.png`), animations: 'disabled' });
      await panel.getByRole('button', { name: '宫格展示', exact: true }).click();
      await page.screenshot({ path: info.outputPath(`${stage}-grid-${size.width}.png`), animations: 'disabled' });
      await panel.getByRole('button', { name: '列表展示', exact: true }).click();
      await page.reload();
      await expect(page.locator(panelSelector).getByRole('button', { name: '列表展示', exact: true })).toHaveAttribute('aria-pressed', 'true');
      if (stage === '分镜制作') {
        await page.getByRole('button', { name: createLabel, exact: true }).click();
        await expect.poll(() => data.shots.length).toBe(81);
        await expect(page.getByRole('textbox', { name: '镜头名称', exact: true })).toHaveValue('');
      } else {
        await page.getByRole('button', { name: createLabel, exact: true }).click();
        await expect(page.getByRole('textbox', { name: '素材名称', exact: true })).toHaveValue('');
      }
    }
    await nav.getByRole('button', { name: '成片预览', exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${root}/assembly`));
    await expect(page.getByRole('button', { name: 'AI 创作助手', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(data.errors).toEqual([]); expect(data.unexpected).toEqual([]);
  });
}

test('正式资产页保存角色资料并在刷新后恢复', async ({ page }, info) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '资产生成' }).click();
  await expect(page.locator('.standard-assets-list')).toBeVisible();
  const appearance = page.getByRole('textbox', { name: '外貌', exact: true });
  await appearance.fill('黑色短发，目光坚定');
  await expect.poll(() => data.requests.filter(request => request.path === '/assets/501' && request.method === 'PATCH').at(-1)?.body.profile?.appearance).toBe('黑色短发，目光坚定');
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    await page.screenshot({ path: info.outputPath(`asset-${width}.png`), animations: 'disabled' });
  }
  await page.reload();
  await expect(appearance).toHaveValue('黑色短发，目光坚定');
  expect(data.errors).toEqual([]);
});

test('正式资产工作区在三种视图切换时保留批量选择', async ({ page }, info) => {
  await fixture(page, true, String(info.project.use.baseURL));
  await page.goto(`${root}/assets`);
  const workspace = page.getByRole('region', { name: '资产工作区' });
  await workspace.getByRole('button', { name: '宫格展示', exact: true }).click();
  await workspace.getByRole('checkbox', { name: '选择资产：林晚', exact: true }).check();
  await workspace.getByRole('button', { name: '列表展示', exact: true }).click();
  await expect(workspace.getByRole('checkbox', { name: '选择资产：林晚', exact: true })).toBeChecked();
  await workspace.getByRole('button', { name: '单卡展示', exact: true }).click();
  await expect(workspace.getByText('已选 1 项', { exact: true })).toBeVisible();
  await expect(workspace.getByRole('button', { name: '批量生成图片', exact: true })).toBeEnabled();
  await expect(page.locator('.standard-assets-list')).toBeVisible();
  await expect(page.locator('.standard-assets-scroll')).toHaveCSS('overflow-y', 'auto');
  await expect(page.locator('.standard-assets-scroll')).toHaveCSS('scrollbar-width', 'none');
});

test('资产筛选变化时只显示和提交当前范围的勾选', async ({ page }) => {
  await fixture(page, true);
  await page.goto(`${root}/assets`);
  const workspace = page.getByRole('region', { name: '资产工作区' });
  const rail = page.locator('.standard-assets-list');
  await workspace.getByRole('button', { name: '宫格展示', exact: true }).click();
  await workspace.getByRole('checkbox', { name: '选择资产：林晚', exact: true }).check();
  await rail.getByRole('button', { name: '场景', exact: true }).click();
  await expect(workspace.getByText('已选 0 项', { exact: true })).toBeVisible();
  await expect(workspace.getByRole('button', { name: '批量生成图片', exact: true })).toBeDisabled();
  await rail.getByRole('button', { name: '全部', exact: true }).click();
  await expect(workspace.getByText('已选 1 项', { exact: true })).toBeVisible();
  await expect(workspace.getByRole('checkbox', { name: '选择资产：林晚', exact: true })).toBeChecked();
});

test('批量能力关闭时资产仍可切换视图，但不显示无效勾选', async ({ page }, info) => {
  await fixture(page, true, String(info.project.use.baseURL));
  await page.route('**/api/v1/ai/generation-batches/capabilities', (route) => route.fulfill({ json: { enabled: false } }));
  await page.goto(`${root}/assets`);
  const workspace = page.getByRole('region', { name: '资产工作区' });
  await workspace.getByRole('button', { name: '宫格展示', exact: true }).click();
  await expect(workspace.getByRole('button', { name: '打开林晚', exact: true })).toBeVisible();
  await expect(workspace.getByRole('checkbox')).toHaveCount(0);
  await expect(workspace.getByText('已选 0 项', { exact: true })).toHaveCount(0);
});

test('新建场景可在资料区填写信息并随创建保存', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/assets`);
  const rail = page.locator('.standard-assets-list');
  await rail.getByRole('button', { name: '场景', exact: true }).click();
  await rail.getByRole('button', { name: '创建资产', exact: true }).click();
  const workspace = page.getByRole('region', { name: '资产工作区' });
  await workspace.getByRole('textbox', { name: '地点', exact: true }).fill('雨夜车站');
  await workspace.getByRole('textbox', { name: '时间', exact: true }).fill('夜晚');
  await workspace.getByRole('textbox', { name: '素材名称', exact: true }).fill('旧站台');
  await expect.poll(() => data.requests.find((request) => request.path === '/projects/10/assets' && request.method === 'POST')?.body).toMatchObject({
    kind: 'scene', name: '旧站台', scene_time: '夜晚', profile: { location: '雨夜车站' },
  });
  await page.reload();
  await expect(workspace.getByRole('textbox', { name: '地点', exact: true })).toHaveValue('雨夜车站');
  await expect(workspace.getByRole('textbox', { name: '时间', exact: true })).toHaveValue('夜晚');
  expect(data.errors).toEqual([]);
});

test('正式分镜页保存机位、运镜与声音设想', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/storyboard`);
  await page.getByRole('textbox', { name: '运镜', exact: true }).fill('缓慢推进');
  await expect.poll(() => data.requests.filter(request => request.path === '/projects/10/shots/101' && request.method === 'PATCH').at(-1)?.body.details?.camera_movement).toBe('缓慢推进');
  await page.reload();
  await expect(page.getByRole('textbox', { name: '运镜', exact: true })).toHaveValue('缓慢推进');
  await expect(page.locator('.standard-storyboard-list')).toBeVisible();
});

test('local synopsis remains independent of server story-settings conflicts', async ({ page }) => {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  const logline = page.getByRole('textbox', { name: '一句话故事', exact: true });
  await logline.fill('本机保留的卖点');
  await page.reload();
  await expect(logline).toHaveValue('本机保留的卖点');
  expect(data.requests.filter(request => request.path.endsWith('/story-settings') && request.method !== 'GET')).toEqual([]);
  expect(data.errors).toEqual([]);
});

test('story settings defer Chinese composition and restore unsent input after reload', async ({ page }) => {
  await page.clock.install();
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  const synopsis = page.getByRole('textbox', { name: '故事梗概', exact: true });
  await synopsis.focus(); await synopsis.dispatchEvent('compositionstart', { data: '' });
  await synopsis.fill('合成中的中文梗概');
  await page.clock.runFor(1500);
  expect(data.requests.filter(request => request.path.endsWith('/story-settings') && request.method === 'PUT')).toHaveLength(0);
  await synopsis.dispatchEvent('compositionend', { data: '合成中的中文梗概' });
  await page.reload();
  await expect(synopsis).toHaveValue('合成中的中文梗概');
  await page.clock.runFor(1500);
  expect(data.requests.filter(request => request.path.endsWith('/story-settings') && request.method !== 'GET')).toEqual([]);
  expect(data.errors).toEqual([]);
});
