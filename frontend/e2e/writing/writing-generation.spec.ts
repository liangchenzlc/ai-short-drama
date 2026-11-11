import { startWriting } from '../support/writingSetup';
import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';

async function setup(page: Page) {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '悬疑', exact: true }).click();
  await startWriting(page);
  return data;
}

test('synopsis generation uses demo content without a generation request', async ({ page }) => {
  const data = await setup(page);
  await page.getByRole('textbox', { name: '一句话故事' }).fill('她收到一封来自明天的信。');
  await page.getByRole('button', { name: '生成梗概', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '故事梗概' })).not.toHaveValue('');
  await expect(page.getByRole('textbox', { name: '一句话故事' })).toHaveValue('她收到一封来自明天的信。');
  const world = page.getByRole('textbox', { name: '世界观设定/背景', exact: true });
  await expect(world).toBeVisible();
  await expect(world).not.toHaveValue('');
  await world.fill('近未来的城市，所有信件都必须在旧车站中转。');
  await page.getByRole('button', { name: '重新生成', exact: true }).click();
  await page.getByRole('alert').getByRole('button', { name: '取消', exact: true }).click();
  await expect(world).toHaveValue('近未来的城市，所有信件都必须在旧车站中转。');
  await page.getByRole('button', { name: '重新生成', exact: true }).click();
  await page.getByRole('alert').getByRole('button', { name: '继续', exact: true }).click();
  await expect(page.getByRole('button', { name: '重新生成', exact: true })).toBeVisible();
  await expect(world).toHaveValue('近未来的城市，所有信件都必须在旧车站中转。');
  expect(data.requests.filter((request) => request.method === 'POST' && request.path.includes('/ai/generations'))).toEqual([]);
});

test('stopping generated text retains the part already written', async ({ page }) => {
  const data = await setup(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  await page.getByRole('button', { name: '生成本集正文' }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await expect(editor).toContainText('01-01');
  await page.getByRole('button', { name: '停止', exact: true }).click();
  const partial = await editor.innerText();
  await expect(editor).toBeEditable();
  await page.waitForTimeout(250);
  expect(await editor.innerText()).toBe(partial);
  expect(partial).not.toContain('手里的信微微颤动');
  expect(data.requests.filter((request) => request.method === 'POST' && request.path.includes('/ai/generations'))).toEqual([]);
});

test('regeneration explains the overwrite and cancel preserves the script', async ({ page }) => {
  await setup(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('已经写好的正文');
  await page.getByRole('button', { name: '重新生成', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('将覆盖本集正文');
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await expect(editor).toContainText('已经写好的正文');
});

test('selection rewrite is a single undoable editor change', async ({ page }) => {
  await setup(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('😀林晚走进车站。');
  await editor.press('Control+a');
  await page.getByRole('toolbar', { name: '选区操作' }).getByRole('button', { name: '改写', exact: true }).click();
  await page.getByRole('dialog', { name: '改写选区' }).getByRole('button', { name: '应用' }).click();
  await expect(editor).toContainText('这一刻，😀林晚走进车站。');
  await editor.press('Control+z');
  await expect(editor).toContainText('😀林晚走进车站。');
  await expect(editor).not.toContainText('这一刻，');
});
