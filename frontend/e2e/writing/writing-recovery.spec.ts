import { startWriting } from '../support/writingSetup';
import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';

async function setup(page: Page) {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  return data;
}

test('local writing survives refresh without replacing the server script', async ({ page }) => {
  const data = await setup(page);
  const serverText = data.writing.editing_script.content;
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('本机演示中的剧本');
  await page.reload();
  await expect(editor).toContainText('本机演示中的剧本');
  expect(data.writing.editing_script.content).toBe(serverText);
  expect(data.requests.filter((request) => request.method !== 'GET' && request.path.endsWith('/script'))).toEqual([]);
});

test('a failed local save keeps input and succeeds on explicit retry', async ({ page }) => {
  await setup(page);
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    (window as Window & { restoreDemoStorage?: () => void }).restoreDemoStorage = () => { Storage.prototype.setItem = original; };
    Storage.prototype.setItem = function(key, value) {
      if (key.includes('writing-demo:v1:')) throw new Error('storage unavailable');
      return original.call(this, key, value);
    };
  });
  const story = page.getByRole('textbox', { name: '一句话故事' });
  await story.fill('失败时保留的故事');
  await expect(page.getByText('本机保存失败')).toBeVisible();
  await expect(story).toHaveValue('失败时保留的故事');
  await page.evaluate(() => (window as Window & { restoreDemoStorage?: () => void }).restoreDemoStorage?.());
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByText('已保存至本机')).toBeVisible();
  await page.reload();
  await expect(story).toHaveValue('失败时保留的故事');
});

test('switching stages retains local synopsis and does not write it to the server', async ({ page }) => {
  const data = await setup(page);
  const synopsis = page.getByRole('textbox', { name: '故事梗概', exact: true });
  await synopsis.fill('一封来自明天的信。');
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '资产生成' }).click();
  await page.getByRole('navigation', { name: '创作流程' }).getByRole('button', { name: '剧本创作' }).click();
  await expect(synopsis).toHaveValue('一封来自明天的信。');
  expect(data.requests.filter((request) => request.method !== 'GET' && /\/script$|\/story-settings$/.test(request.path))).toEqual([]);
});
