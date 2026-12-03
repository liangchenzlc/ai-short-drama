import { expect, test, type Page } from '@playwright/test';
import { fixture, fixtureModelConnection, root, shotsRoot, workspaceRoot } from '../support/studio-fixture';

async function openSaveDetails(page: Page) {
  const status = page.getByRole('button', { name: /^保存状态：/ });
  if (await status.getAttribute('aria-expanded') !== 'true') await status.click();
  return page.locator('.standard-save-details');
}

async function openImageDetails(page: Page) {
  const dialog = page.getByRole('dialog', { name: '分镜图', exact: true });
  const status = dialog.getByRole('button', { name: /^提示详情：/ });
  await expect(status).toBeVisible();
  if (await status.getAttribute('aria-expanded') !== 'true') await status.click();
  return dialog.locator('.studio-feedback-details');
}

async function standardFixture(page: Page) {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  const time = '2026-10-13T00:00:00Z';
  const conversation = { id: '301', project_id: '10', title: '创作讨论', scope_version: 3, stage: null, subject_type: null, subject_id: null, task_type: null, row_version: '1', status: 'active', archived: false, last_run_status: null, created_at: time, updated_at: time };
  await page.route('**/api/v1/auth/capabilities', route => route.fulfill({ json: { enabled: true } }));
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: '9007199254740993', username: 'creator', display_name: '创作者', email: 'creator@example.test', email_verified: true } } }));
  await page.route('**/api/v1/agent/status', route => route.fulfill({ json: { enabled: true, schema_ready: true } }));
  await page.route('**/api/v1/agent/models', route => route.fulfill({ json: { items: [{ id: '71', name: '创作讨论模型', row_version: '1', protocol: 'chat', preferred: true }], preferred_id: '71' } }));
  await page.route('**/api/v1/assistant/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/resolve') || /^.*\/conversations\/301$/.test(path)) return route.fulfill({ json: conversation });
    if (path.endsWith('/conversations')) return route.fulfill({ json: { items: [conversation], total: 1, offset: 0, limit: 20 } });
    if (path.endsWith('/events')) return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    if (path.endsWith('/state')) return route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: 0, resume_cursor: 0, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks: [], runs: [], operations: [], inputs: [], trace_blocks: [], pending_questions: [], has_more_trace: false, trace_before_seq: null, has_more_tasks: false, has_more_operations: false } });
    return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 50 } });
  });
  return state;
}

for (const viewport of [{ width: 1280, height: 720 }, { width: 1440, height: 900 }]) {
  test(`两页正式布局在 ${viewport.width}×${viewport.height} 保持媒体、提示词和生成按钮可用`, async ({ page }, info) => {
    test.setTimeout(90_000);
    const state = await standardFixture(page);
    const portrait = viewport.width === 1280;
    const clip = `/e2e/media/fixtures/${portrait ? 'portraitPreview' : 'asset-preview'}.mp4`;
    Object.assign(state.shots[0], { has_video: true, video: { id: '9101', media_id: '9001', url: clip, duration_ms: portrait ? 1000 : 3000, is_stale: false } });
    await page.setViewportSize(viewport);
    for (const stage of ['assets', 'storyboard']) {
      const assetStage = stage === 'assets';
      const itemId = assetStage ? '501' : '101';
      await page.goto(root + '/' + stage);
      const assistant = page.getByRole('complementary', { name: 'AI 创作助手区域', exact: true });
      if (await assistant.isVisible()) await page.getByRole('button', { name: '关闭助手', exact: true }).click();
      const item = page.locator(`.workbenchGallery [data-open-item="${itemId}"]`);
      await expect(item.locator('.workbenchCover')).toBeVisible();
      const cover = (await item.locator('.workbenchCover').boundingBox())!;
      const title = (await item.locator('strong').boundingBox())!;
      const card = (await item.locator('..').boundingBox())!;
      expect(cover.height).toBeGreaterThan(65);
      expect(title.y + title.height).toBeLessThan(card.y + card.height);
      await expect(item.locator('strong')).toBeInViewport({ ratio: 1 });
      if (!assetStage) await expect(item.locator('video')).toHaveClass('isReady');
      await page.screenshot({ path: info.outputPath(`${stage}-grid.png`), animations: 'disabled' });
      const toggle = page.getByRole('button', { name: 'AI 创作助手', exact: true });
      for (const open of [false, true]) {
        if (open) {
          await toggle.click();
          const input = assistant.getByRole('textbox', { name: '给助手的消息', exact: true });
          await expect(input).toBeEditable();
          await input.fill('保留当前讨论草稿');
          await page.screenshot({ path: info.outputPath(`${stage}-grid-assistant.png`), animations: 'disabled' });
        }
        await page.getByRole('button', { name: '列表展示', exact: true }).click();
        expect((await item.boundingBox())!.height).toBeLessThan(60);
        if (!open) await page.screenshot({ path: info.outputPath(`${stage}-list.png`), animations: 'disabled' });
        await page.getByRole('button', { name: '宫格展示', exact: true }).click();
        await item.click();
        const prompt = page.getByRole('textbox', { name: assetStage ? '资产图片提示词' : '分镜视频提示词', exact: true });
        await expect(prompt).toBeInViewport({ ratio: 0.95 });
        expect((await prompt.boundingBox())!.height).toBeGreaterThan(240);
        await expect(page.getByRole('button', { name: assetStage ? '生成图片' : '生成视频', exact: true })).toBeInViewport({ ratio: 1 });
        const detail = page.locator('.workbenchBody');
        const preview = detail.getByRole('region', { name: assetStage ? '素材图片预览' : '分镜视频预览', exact: true });
        const information = detail.locator('.workbenchInfo');
        const previewBox = (await preview.boundingBox())!, infoBox = (await information.boundingBox())!;
        expect(previewBox.height).toBeGreaterThan(infoBox.height);
        expect(previewBox.y + previewBox.height).toBeCloseTo(infoBox.y, 0);
        if (!assetStage) {
          await expect(preview.locator('video')).toHaveCSS('object-fit', 'contain');
          await expect.poll(() => preview.locator('video').evaluate(node => (node as HTMLVideoElement).readyState)).toBeGreaterThanOrEqual(2);
          await expect.poll(() => preview.locator('video').evaluate(node => {
            const video = node as HTMLVideoElement;
            return [video.videoWidth, video.videoHeight];
          })).toEqual(portrait ? [90, 160] : [160, 90]);
          expect(await information.evaluate(node => node.scrollHeight > node.clientHeight)).toBe(true);
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && document.documentElement.scrollHeight <= innerHeight + 1)).toBe(true);
        await page.screenshot({ path: info.outputPath(`${stage}-detail${open ? '-assistant' : ''}.png`), animations: 'disabled' });
        if (assetStage && open) {
          const toolbar = detail.locator('.generation-composer-footer');
          const preset = toolbar.getByRole('button', { name: '预设', exact: true });
          const controls = await Promise.all([
            toolbar.getByRole('button', { name: '生图模型' }),
            toolbar.getByRole('button', { name: '比例与分辨率' }),
            toolbar.getByRole('combobox', { name: '生成张数' }),
            preset,
            toolbar.getByRole('button', { name: '生成图片' }),
          ].map(control => control.boundingBox()));
          for (let index = 1; index < controls.length; index += 1) {
            const previous = controls[index - 1]!, next = controls[index]!;
            expect(next.x).toBeGreaterThanOrEqual(previous.x + previous.width);
            expect(next.y + next.height / 2).toBeCloseTo(previous.y + previous.height / 2, 0);
          }
          await preset.click();
          await expect(page.getByRole('menuitem', { name: '角色四视图' })).toBeInViewport({ ratio: 1 });
          await page.screenshot({ path: info.outputPath('asset-preset-assistant.png'), animations: 'disabled' });
          await page.keyboard.press('Escape');
          await expect(preset).toBeFocused();
        }
        if (!assetStage) {
          const trigger = page.getByRole('button', { name: '分镜图', exact: true });
          await trigger.click();
          const modal = page.getByRole('dialog', { name: '分镜图', exact: true });
          expect((await modal.boundingBox())!.width).toBeGreaterThanOrEqual(1000);
          const imagePrompt = modal.getByRole('textbox', { name: '分镜图画面要求' });
          await expect(imagePrompt).toBeInViewport({ ratio: 1 });
          expect((await imagePrompt.boundingBox())!.height).toBeGreaterThan(320);
          expect((await modal.locator('.standard-reference-strip figure').first().boundingBox())!.height).toBeLessThan(66);
          await expect(modal.getByRole('button', { name: '生成图片', exact: true })).toBeInViewport({ ratio: 1 });
          await expect(modal.locator('.image-subject img')).toBeVisible();
          await page.screenshot({ path: info.outputPath(`shot-image${open ? '-assistant' : ''}.png`), animations: 'disabled' });
          await page.keyboard.press('Escape');
          await expect(trigger).toBeFocused();
        }
        await page.getByRole('button', { name: assetStage ? '返回资产' : '返回分镜', exact: true }).click();
        await expect(item).toBeFocused();
      }
      await page.getByRole('button', { name: '关闭助手', exact: true }).click();
    }
    expect(state.errors).toEqual([]);
    expect(state.unexpected).toEqual([]);
  });
}

for (const width of [1280, 1440]) test(`workbench model menu groups providers, searches IDs and saves the right same-name selection at ${width}px`, async ({ page }, info) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.route('**/api/v1/ai-model-configs?**', route => {
    const kind = new URL(route.request().url()).searchParams.get('service_type') ?? 'text';
    const items = Array.from({ length: 24 }, (_, index) => ({
      id: String(77 + index), name: index === 0 || index === 23 ? '通用模型' : `模型 ${index + 1} · 长名称用于核对菜单完整内容`,
      model_key: `fixture-model-${index + 1}`, service_type: kind, provider: 'fixture', enabled: 1,
      is_default: index === 0 ? 1 : 0, is_deleted: 0, row_version: '1', has_api_key: true,
      connection: index === 0 ? fixtureModelConnection('31', '供应商甲') : fixtureModelConnection('32', '供应商乙'),
    }));
    return route.fulfill({ json: { items, total: items.length, offset: 0, limit: 100 } });
  });
  await page.setViewportSize({ width, height: 844 });
  await page.emulateMedia({ reducedMotion: width === 1440 ? 'reduce' : 'no-preference' });
  await page.goto(`${root}/assets?asset=501`);
  const trigger = page.getByRole('button', { name: '生图模型', exact: true });
  await trigger.focus(); await page.keyboard.press('ArrowDown');
  const first = page.getByRole('menuitem', { name: /供应商甲/ });
  const second = page.getByRole('menuitem', { name: /供应商乙/ });
  await expect(first).toBeFocused();
  await expect(page.getByRole('menuitemradio')).toHaveCount(0);
  if (width === 1280) {
    await first.hover();
    const shortMenu = page.getByRole('menu', { name: '供应商甲', exact: true });
    const overflow = await shortMenu.locator('.providerModelLevel').evaluate(level => {
      // Check the entry frame even when the fade has already finished.
      for (const animation of level.getAnimations()) {
        animation.pause();
        animation.currentTime = 0;
      }
      const list = level.parentElement!;
      return [list.scrollWidth - list.clientWidth, list.scrollHeight - list.clientHeight];
    });
    expect(overflow).toEqual([0, 0]);
    const secondMenu = page.getByRole('menu', { name: '供应商乙', exact: true });
    for (const [target, next, previous] of [[second, secondMenu, shortMenu], [first, shortMenu, secondMenu]]) {
      await target.hover();
      await expect(previous).toBeHidden();
      await expect(next).toBeVisible();
      await target.focus();
      await page.keyboard.press('ArrowRight');
      await expect(next.getByRole('menuitemradio').first()).toBeFocused();
    }
    await page.keyboard.press('Escape');
    await expect(shortMenu).toBeHidden();
  }
  await page.keyboard.press('End');
  await expect(second).toBeFocused();
  const menuPosition = () => second.evaluate(node => {
    const popup = node.closest<HTMLElement>('.ant-popover')!;
    return [popup.offsetLeft, popup.offsetTop];
  });
  const before = await menuPosition();
  await page.keyboard.press('ArrowRight');
  const menu = page.getByRole('menu', { name: '供应商乙', exact: true });
  await expect(menu.getByRole('menuitemradio').first()).toBeFocused();
  await expect(first).toBeVisible();
  await expect(second).toHaveAttribute('aria-expanded', 'true');
  await expect.poll(menuPosition).toEqual(before);
  await expect(menu).toBeInViewport({ ratio: 1 });
  const box = (await menu.boundingBox())!;
  const anchor = (await second.boundingBox())!;
  expect(box.x + box.width <= anchor.x || box.x >= anchor.x + anchor.width).toBe(true);
  if (width === 1440) await expect(menu.locator('.providerModelLevel')).toHaveCSS('animation-name', 'none');
  await page.screenshot({ path: info.outputPath(`workbench-model-menu-${width}.png`), animations: 'disabled' });
  await page.keyboard.press('ArrowLeft');
  await expect(second).toBeFocused();
  await expect(menu).toBeHidden();
  await page.keyboard.press('ArrowRight'); await page.keyboard.press('End');
  await expect.poll(() => menu.evaluate(node => node.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press('Enter');
  await expect(trigger).toBeFocused();
  await expect.poll(() => state.creationDrafts.get('501:asset_image')?.model_config_id).toBe('100');
  await trigger.click(); await page.getByRole('textbox', { name: '搜索模型', exact: true }).fill('fixture-model-24');
  const match = page.getByRole('menuitemradio', { name: /通用模型.*供应商乙/ });
  await expect(match).toHaveAttribute('aria-checked', 'true');
  await page.keyboard.press('Escape'); await page.keyboard.press('Escape');
  await expect(trigger).toBeFocused();
  expect(state.errors).toEqual([]);
});

test('image and video prompts are independent private drafts and duration remains shared', async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  const shared = structuredClone(state.shots[0]);
  const submissions: { kind: string; body: any }[] = [];
  await page.route('**/api/v1/ai/generations/image', route => { submissions.push({ kind: 'image', body: route.request().postDataJSON() }); return route.fulfill({ json: { generation_id: '97001', service_type: 'image', status: 'queued' } }); });
  await page.route('**/api/v1/ai/generations/video', route => { submissions.push({ kind: 'video', body: route.request().postDataJSON() }); return route.fulfill({ json: { generation_id: '97002', service_type: 'video', status: 'queued' } }); });
  await page.goto(`${root}/storyboard?shot=101`);
  const videoPrompt = page.getByRole('textbox', { name: '分镜视频提示词', exact: true });
  await expect(videoPrompt).toHaveText('');
  await page.getByRole('button', { name: '分镜图', exact: true }).click();
  const imagePrompt = page.getByRole('textbox', { name: '分镜图画面要求', exact: true });
  await expect(imagePrompt).toHaveText('');
  await imagePrompt.fill('私人分镜图要求');
  await page.getByRole('button', { name: '比例与分辨率', exact: true }).click();
  await page.getByRole('dialog', { name: '生成选项', exact: true }).getByRole('button', { name: '生成 4 张图片', exact: true }).click();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '生成图片', exact: true }).click();
  await expect.poll(() => submissions.length).toBe(1);
  const imageDraft = state.creationDrafts.get('101:storyboard_image');
  expect(submissions[0].body.source).toMatchObject({ draft_id: imageDraft.id, draft_version: imageDraft.draft_version });
  expect(submissions[0].body.parameters.count).toBe(4); expect(imageDraft.input_text).toBe('私人分镜图要求');
  await page.getByRole('button', { name: '第 1 张图片更多工具', exact: true }).click();
  await page.getByRole('menuitem', { name: '用作视频参考', exact: true }).click();
  await page.getByRole('textbox', { name: '分镜视频提示词', exact: true }).fill('分镜视频要求');
  await page.getByRole('button', { name: '视频比例与分辨率', exact: true }).click();
  await page.getByRole('dialog', { name: '视频生成选项', exact: true }).getByRole('button', { name: '视频时长 5秒', exact: true }).click();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '生成视频', exact: true }).click();
  await expect.poll(() => submissions.length).toBe(2);
  const videoDraft = state.creationDrafts.get('101:storyboard_video');
  expect(submissions[1].body.source).toMatchObject({ draft_id: videoDraft.id, draft_version: videoDraft.draft_version });
  expect(videoDraft.video_references).toEqual(expect.arrayContaining([
    { type: 'asset', asset_id: '501' }, { type: 'shot_image', media_id: shared.image.media_id },
  ]));
  expect(submissions[1].body.parameters.duration_ms).toBe(5000); expect(state.shots[0].script).toBe(shared.script);
  expect(videoDraft.input_text).toBe('分镜视频要求');
  expect(state.shots[0].duration_ms).toBe(5000); expect(state.shots[0].video_settings).toEqual(shared.video_settings);
  expect(state.shots[0].video_prompt).toBe(shared.video_prompt); expect(state.shots[0].asset_ids).toEqual(shared.asset_ids);
  await page.reload();
  await expect(videoPrompt).toHaveText('分镜视频要求');
  await expect(page.getByRole('textbox', { name: '分镜脚本', exact: true })).toHaveValue(shared.script);
  await page.getByRole('button', { name: '分镜图', exact: true }).click();
  await expect(imagePrompt).toHaveText('私人分镜图要求');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const kind of ['image', 'video'] as const) test(`unknown shot ${kind} uses readonly lookup after reload`, async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  const keys: string[] = []; const lookups: string[] = [];
  await page.route(`**/api/v1/ai/generations/${kind}`, route => { keys.push(route.request().headers()['idempotency-key']); return route.fulfill({ status: 503, json: { error: { code: 'OFFLINE', message: '受理回执未确认' } } }); });
  await page.route('**/api/v1/ai/generations/by-idempotency-key?**', route => { const query = new URL(route.request().url()).searchParams; expect(query.get('service_type')).toBe(kind); lookups.push(query.get('idempotency_key')!); return route.fulfill({ json: null }); });
  await page.goto(`${root}/storyboard?shot=101${kind === 'image' ? '&source_media=image' : ''}`);
  const send = page.getByRole('button', { name: kind === 'image' ? '生成图片' : '生成视频', exact: true });
  if (kind === 'video') await page.getByRole('textbox', { name: '分镜视频提示词', exact: true }).fill('固定机位，人物转向。');
  await expect(send).toBeEnabled(); await send.click();
  await expect.poll(() => keys.length).toBe(1);
  await (kind === 'image' ? openImageDetails(page) : openSaveDetails(page));
  const check = page.getByRole('button', { name: kind === 'image' ? '核对原图片请求' : '核对原视频请求', exact: true });
  await expect(check).toBeVisible();
  page.removeAllListeners('dialog');
  page.on('dialog', dialog => { void dialog.accept(); });
  await page.reload();
  await (kind === 'image' ? openImageDetails(page) : openSaveDetails(page));
  await check.click(); await expect.poll(() => lookups.length).toBe(1);
  expect(lookups[0]).toBe(keys[0]); expect(keys).toHaveLength(1); await expect(send).toBeDisabled();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('shot conflict pauses autosave and preserves title and script after reload', async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  let saves = 0;
  await page.route(`**/api/v1${shotsRoot}/101`, route => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    saves++; state.shots[0].row_version = '2';
    return route.fulfill({ status: 409, json: { error: { code: 'version_conflict' } } });
  });
  await page.goto(`${root}/storyboard?shot=101`);
  await page.getByRole('textbox', { name: '分镜脚本', exact: true }).fill('恢复后仍保留的脚本');
  await page.getByRole('button', { name: /^修改镜头名称：/ }).click();
  await page.getByRole('textbox', { name: '修改镜头名称', exact: true }).fill('恢复后仍保留的名称');
  await page.getByRole('textbox', { name: '修改镜头名称', exact: true }).press('Enter');
  await expect(page.getByRole('button', { name: /^保存状态：需处理/ })).toBeVisible();
  await expect(await openSaveDetails(page)).toContainText('镜头保存已暂停，输入保留。');
  await page.getByRole('button', { name: /^保存状态：/ }).click();
  await page.getByRole('button', { name: '返回分镜' }).click();
  await expect(page).toHaveURL(/shot=101/);
  page.removeAllListeners('dialog');
  page.once('dialog', async dialog => { expect(dialog.type()).toBe('beforeunload'); await dialog.accept(); });
  await page.reload();
  await expect(page.locator('.workbenchTitle')).toHaveText('恢复后仍保留的名称');
  await expect(page.getByRole('textbox', { name: '分镜脚本', exact: true })).toHaveValue('恢复后仍保留的脚本');
  await expect(page.getByRole('button', { name: '生成视频', exact: true })).toBeDisabled();
  expect(saves).toBe(1); expect(state.errors).toEqual([]);
});

for (const kind of ['image', 'video'] as const) test(`resolved default ${kind} model is saved when the private draft loads late`, async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  let releaseDraft!: () => void;
  const draftReady = new Promise<void>(resolve => { releaseDraft = resolve; });
  let draftRequested = false;
  await page.route(`**/api/v1${workspaceRoot}/creation-drafts/storyboard_${kind}/101`, async route => {
    if (route.request().method() !== 'GET') return route.fallback();
    draftRequested = true;
    await draftReady;
    return route.fallback();
  });
  const submissions: any[] = [];
  await page.route(`**/api/v1/ai/generations/${kind}`, route => {
    submissions.push(route.request().postDataJSON());
    return route.fulfill({ json: { generation_id: '97001', service_type: kind, status: 'queued' } });
  });
  await page.goto(`${root}/storyboard?shot=101${kind === 'image' ? '&source_media=image' : ''}`);
  await expect.poll(() => draftRequested).toBe(true);
  const model = page.getByRole('button', { name: kind === 'image' ? '分镜生图模型' : '视频模型', exact: true });
  await expect(model).toBeDisabled();
  await expect(page.locator('.generation-config-select').filter({ has: model }).getByText('本地验收模型', { exact: true })).toBeVisible();
  releaseDraft();
  const send = page.getByRole('button', { name: kind === 'image' ? '生成图片' : '生成视频', exact: true });
  if (kind === 'video') await page.getByRole('textbox', { name: '分镜视频提示词', exact: true }).fill('固定机位，人物转向。');
  await expect(send).toBeEnabled(); await send.click();
  await expect.poll(() => submissions.length).toBe(1);
  const saved = state.creationDrafts.get(`101:storyboard_${kind}`);
  expect(saved.model_config_id).toBe('77');
  expect(submissions[0].config_id).toBe('77');
  expect(submissions[0].source).toMatchObject({ draft_id: saved.id, draft_version: saved.draft_version });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('shot reload keeps a local backup and locks editing without confirmation', async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.route(`**/api/v1${shotsRoot}/101`, route => route.request().method() === 'PATCH'
    ? route.fulfill({ status: 409, json: { error: { code: 'version_conflict' } } }) : route.fallback());
  await page.goto(`${root}/storyboard?shot=101`);
  const titleButton = page.getByRole('button', { name: /^修改镜头名称：/ });
  await titleButton.click();
  const title = page.getByRole('textbox', { name: '修改镜头名称', exact: true });
  await title.fill('确认载入前的本机名称');
  await title.press('Enter');
  await expect(page.getByRole('button', { name: /^保存状态：需处理/ })).toBeVisible();
  await expect(await openSaveDetails(page)).toContainText('镜头保存已暂停，输入保留。');
  let releaseRead!: () => void;
  const readReady = new Promise<void>(resolve => { releaseRead = resolve; });
  let readStarted = false;
  await page.route(`**/api/v1${shotsRoot}/101`, async route => {
    if (route.request().method() !== 'GET') return route.fallback();
    readStarted = true; await readReady; return route.fallback();
  });
  await page.locator('.standard-save-details').getByRole('button', { name: '载入服务端镜头', exact: true }).first().click();
  await expect(page.getByRole('button', { name: '确认继续', exact: true })).toHaveCount(0);
  await expect.poll(() => readStarted).toBe(true);
  await expect(titleButton).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '分镜视频提示词', exact: true })).toBeDisabled();
  releaseRead();
  await expect(titleButton).toHaveAccessibleName('修改镜头名称：' + state.shots[0].title);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const action of ['retry', 'reload'] as const) test(`private draft ${action} locks feedback actions through a delayed readonly check`, async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  let failSave = true;
  await page.route(`**/api/v1${workspaceRoot}/creation-drafts/storyboard_image/101`, route => route.request().method() === 'PUT' && failSave
    ? route.fulfill({ status: 503, json: { error: { code: 'OFFLINE', message: '个人设置保存暂时失败' } } }) : route.fallback());
  await page.goto(`${root}/storyboard?shot=101&source_media=image`);
  const prompt = page.getByRole('textbox', { name: '分镜图画面要求', exact: true });
  await prompt.fill('核对期间保留的私人输入');
  const retry = page.getByRole('button', { name: '重试保存设置', exact: true, includeHidden: true });
  const reload = page.getByRole('button', { name: '载入服务端设置', exact: true, includeHidden: true });
  await openImageDetails(page);
  await expect(retry).toBeVisible();
  let releaseRead!: () => void;
  const ready = new Promise<void>(resolve => { releaseRead = resolve; });
  let reads = 0;
  await page.route(`**/api/v1${workspaceRoot}/creation-drafts/storyboard_image/101`, async route => {
    if (route.request().method() !== 'GET') return route.fallback();
    reads++; await ready; return route.fallback();
  });
  failSave = false;
  await (action === 'retry' ? retry : reload).click();
  await expect(retry).toBeDisabled(); await expect(reload).toBeDisabled();
  await expect(action === 'retry' ? retry : reload).toHaveClass(/ant-btn-loading/);
  await expect(page.getByRole('button', { name: '确认继续', exact: true })).toHaveCount(0);
  await expect.poll(() => reads).toBe(1);
  if (action === 'reload') await expect(prompt).toBeDisabled();
  expect(reads).toBe(1); releaseRead();
  await expect(prompt).toBeEnabled();
  await expect(retry).toHaveCount(0);
  if (action === 'retry') {
    await expect.poll(() => state.creationDrafts.get('101:storyboard_image')?.input_text).toBe('核对期间保留的私人输入');
    await expect(prompt).toHaveText('核对期间保留的私人输入');
  }
  // A timed-out create can require another scoped lookup after the locked read.
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('image groups retain each image size and full preview without group zoom controls', async ({ page }) => {
  const state = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.goto(`${root}/storyboard?shot=101`);
  await page.getByRole('button', { name: '分镜图', exact: true }).click();
  const group = page.getByRole('region', { name: '分镜图片预览' }).locator('.standard-image-group');
  await expect(group.locator('.image-subject')).toHaveCount(1);
  await expect(group.locator('.image-subject-size')).toHaveText('1920 × 1080');
  await expect(group.locator('.image-group-caption')).toHaveCount(0);
  await expect(group.locator('.image-subject-label .image-primary-badge')).toHaveText('主图');
  await expect(page.getByRole('group', { name: '图片预览工具', exact: true })).toHaveCount(0);
  await group.locator('.image-subject-open').click();
  await expect(page.getByRole('dialog', { name: '图片预览', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: '图片预览', exact: true })).toHaveCount(0);
  await expect(group).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});
