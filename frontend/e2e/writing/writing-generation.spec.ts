import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';
import { startWriting } from '../support/writingSetup';

async function setup(page: Page) {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await startWriting(page);
  return data;
}

test('manual writing pages do not carry standalone AI generation buttons', async ({ page }) => {
  const data = await setup(page);
  await expect(page.getByRole('textbox', { name: '故事梗概' })).toBeEditable();
  await expect(page.getByRole('button', { name: /^(生成梗概|重新生成)$/ })).toHaveCount(0);
  const nav = page.locator('.writingNav');
  await nav.getByRole('button', { name: '故事大纲', exact: true }).click();
  await expect(page.getByRole('heading', { name: '故事大纲', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'AI 生成', exact: true })).toHaveCount(0);
  await nav.getByRole('button', { name: '主体设定', exact: true }).click();
  await expect(page.getByRole('heading', { name: '主体设定', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'AI 生成', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '新建主体', exact: true }).click();
  const subject = page.getByRole('dialog', { name: '新建角色' });
  await expect(subject).toBeVisible();
  await expect(subject.getByRole('button', { name: 'AI 生成描述' })).toHaveCount(0);
  await subject.getByRole('button', { name: '取消' }).click();
  await nav.getByRole('button', { name: '剧本正文', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '剧本正文', exact: true })).toBeEditable();
  await expect(page.getByRole('button', { name: /^(生成.*正文|重新生成)$/ })).toHaveCount(0);
  expect(data.requests.filter(request => request.method === 'POST' && request.path.includes('/ai/generations'))).toEqual([]);
});

test('inline rewriting still submits only the selected text without opening the assistant', async ({ page }) => {
  const data = await setup(page);
  const script = '😀林晚走进车站。';
  await page.route('**/workspaces/20/episodes/40', route => route.fulfill({ json: {
    id: '40', workspace_id: '20', position: 1, title: '测试正文', outline: '', script,
    row_version: '1', shots_version: '1', has_script: true,
  } }));
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await expect(editor).toContainText(script);
  await editor.press('Control+a');
  await page.getByRole('toolbar', { name: '选区操作' }).getByRole('button', { name: '改写', exact: true }).click();
  await page.getByRole('dialog', { name: '改写选区' }).getByRole('button', { name: '改写', exact: true }).click();
  await expect.poll(() => data.requests.find(request => request.path === '/ai/generations/text' && request.method === 'POST')?.body).toMatchObject({
    instructions: '改写选中文字。',
    source: { scene: 'script_rewrite', episode_id: '40', row_version: '1', start: 0, end: Array.from(script).length, selected_text: script },
  });
  await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true })).toHaveCount(0);
});
