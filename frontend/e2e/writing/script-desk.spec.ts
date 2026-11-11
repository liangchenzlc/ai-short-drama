import { startWriting } from '../support/writingSetup';
import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';

async function setup(page: Page) {
  const data = await fixture(page, true);
  await page.goto(`${root}/source`);
  await page.getByRole('button', { name: '都市', exact: true }).click();
  await startWriting(page);
  await page.getByRole('button', { name: '剧本正文', exact: true }).click();
  return data;
}

test('plain text including spaces, line breaks and emoji survives a reload', async ({ page }) => {
  const data = await setup(page);
  const text = '01-01 夜 内 车站\n\n林晚：你好。  \n😀\n';
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill(text);
  await page.reload();
  await expect(editor).toContainText('林晚：你好。');
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('writing-demo:v1:10')!).episodes[0].script)).toBe(text);
  expect(data.requests.filter((request) => request.method !== 'GET' && request.path.endsWith('/script'))).toEqual([]);
  expect(data.errors).toEqual([]);
});

test('scene headings insert a tab without moving focus out of the editor', async ({ page }) => {
  await setup(page);
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('01-01 夜 内 车站');
  await editor.press('Tab');
  await expect(editor).toBeFocused();
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('writing-demo:v1:10')!).episodes[0].script)).toBe('01-01 夜 内 车站\t');
});

test('scene navigation jumps to a recognized heading', async ({ page }) => {
  await setup(page);
  const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await editor.fill('01-01 夜 内 车站\n第一场\n\n01-02 日 外 街道\n第二场');
  await page.getByRole('button', { name: '场次导航' }).click();
  const secondScene = page.getByRole('button', { name: '01-02 日 外 街道' });
  await expect(secondScene).toBeVisible();
  await secondScene.click();
  await expect(secondScene).toHaveAttribute('aria-current', 'location');
  await expect(editor).toBeFocused();
});

test('the workbench does not nest its main landmark inside the application main', async ({ page }) => {
  await setup(page);
  await expect(page.locator('main main')).toHaveCount(0);
});

for (const width of [1280, 1440, 1920]) {
  test(`writing editor stays within the desktop viewport at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await setup(page);
    const editor = page.getByRole('textbox', { name: '剧本正文', exact: true });
    await expect(editor).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
