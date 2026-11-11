import type { Page } from '@playwright/test';

export async function startWriting(page: Page, replacing = false) {
  await page.getByRole('button', { name: 'AI 生成', exact: true }).click();
  if (replacing) await page.getByRole('dialog', { name: '重新 AI 生成', exact: true }).getByRole('button', { name: '继续', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '生成剧本创作', exact: true });
  for (const checkbox of await dialog.getByRole('checkbox').all()) {
    if (await checkbox.isChecked()) await checkbox.uncheck();
  }
  await dialog.getByRole('button', { name: '开始写', exact: true }).click();
}
