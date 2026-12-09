import type { Page } from '@playwright/test';

export function layoutRects(page: Page, selectors: string[]) {
  return page.evaluate((selectors) => Object.fromEntries(selectors.map(selector => {
    const { x, y, width, height } = document.querySelector(selector)!.getBoundingClientRect();
    return [selector, [x, y, width, height]];
  })), selectors);
}
