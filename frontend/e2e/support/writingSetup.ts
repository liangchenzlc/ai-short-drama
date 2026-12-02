import { expect, type Page } from '@playwright/test';

export async function startWriting(page: Page, series = false) {
  if (!new URL(page.url()).searchParams.has('setup')) await page.getByRole('button', { name: '作品设置', exact: true }).click();
  await page.getByRole('radio', { name: '想法', exact: true }).check();
  await page.getByRole('radio', { name: series ? '多集' : '单集', exact: true }).check();
  const save = page.getByRole('button', { name: '保存', exact: true });
  await (await save.isEnabled() ? save : page.getByRole('button', { name: '返回', exact: true })).click();
  await expect(page.getByRole('heading', { name: '作品设置' })).toBeHidden();
}
