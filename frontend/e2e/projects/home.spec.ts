import { layoutRects } from '../support/layoutRects';
import { expect, test, type Page } from '@playwright/test';
import { fixture, image } from '../support/studio-fixture';

const homeGeometry = ['.homeComposerCard', '.homeComposerToolbar', '.homePromptInput', '.homeSend', '.homeProjects'];
const PROMPT_ROUTE = '**/api/v1/projects/from-prompt';
const input = (page: Page) => page.getByRole('textbox', { name: /创作提示词|创作要求/ });
const sourceText = (page: Page) => page.getByRole('textbox', { name: '创作原文' });
const suggestions = (page: Page) => page.locator('.homeSuggestionMenu.ant-cascader-dropdown').getByRole('menu');
const option = (page: Page, name: RegExp) => suggestions(page).getByRole('menuitemcheckbox', { name });
const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: typeof name === 'string' });
const send = (page: Page) => button(page, '发送');
const card = (page: Page) => page.getByTestId('homeComposer');
const tabs = (page: Page, name: string) => page.getByRole('radiogroup', { name: '创作方式' }).getByText(name, { exact: true }).click();
const episodePicker = (page: Page) => button(page, /^剧集：/);
const episodeFormat = (page: Page, name: string) => page.getByRole('radiogroup', { name: '剧集形式' }).getByText(name, { exact: true });
const mode = (page: Page, name: string) => page.getByLabel('创作模式').getByText(name, { exact: true }).click();
const tempFile = (name: string) => ({ name, mimeType: 'text/plain', buffer: Buffer.from('一行原文') });
const draft = '夜班列车停在没有名字的站台。';
const model = (id: string, name: string, service_type = 'text', direct_generation = true) => ({
  id, name, service_type, direct_generation, enabled: true, model_key: `fixture-${id}`, connection_id: '71', connection_name: '验收供应商',
});
const textModels = [model('81', '创作标准'), model('82', '创作推理')];
const mediaModels = [model('91', '画面一', 'image'), model('92', '画面二', 'image'), model('93', '镜头', 'video'), model('94', '非生成工具', 'audio', false)];
const asset = (id: number, name: string, kind = 'image', project_id?: string) => ({
  asset_id: String(id + 60), media_id: String(id), name, media_type: kind, project_id,
  url: kind === 'image' ? image : kind === 'video' ? '/e2e/media/fixtures/asset-preview.mp4' : '/canvas/e2e/fixtures/canvasVoiceSample.mp3',
});
const materials = [asset(1, '雨夜站台'), asset(2, '雨夜站台', 'image', '10'), asset(3, '车辆驶过', 'video'), asset(4, '雨声', 'audio'),
  ...Array.from({ length: 18 }, (_, index) => asset(index + 5, `场景 ${index + 1}`, 'image', '10'))];
const assistantReceipt = { destination: 'short_drama', workspace_mode: 'standard', project_id: '10', workspace_id: '20', conversation_id: '902', message_id: '903' };

async function homeFixture(page: Page, extraSkills = 0) {
  const state = await fixture(page, true);
  await page.route('**/api/v1/agent/models', (route) => route.fulfill({ json: { items: textModels, preferred_id: '82' } }));
  await page.route('**/api/v1/canvas-runtime/workspace/model-config', (route) => route.fulfill({ json: { models: mediaModels, preferences: {} } }));
  await page.route('**/api/v1/agent/skills?**', (route) => {
    const query = new URL(route.request().url()).searchParams;
    const selectedMode = query.get('mode');
    expect(query.get('enabled')).toBe('true');
    expect(query.get('compatible_only')).toBe('true');
    const names = selectedMode === 'standard' ? ['故事大纲', '分集节奏'] : ['镜头语言', '视觉构思'];
    names.push(...Array.from({ length: extraSkills }, (_, index) => `验收技能 ${index + 1}`));
    const items = names.map((name, index) => ({ id: `${selectedMode}-${index}`, name,
      description: index < 2 ? `${name}的方法` : '这是不应把候选列表撑宽的长描述。'.repeat(20),
      enabled: true, compatible: true, issues: [], modes: [selectedMode], content_version: '11', builtin: index === 0,
    })).filter((item) => item.name.includes(query.get('query') ?? ''));
    return route.fulfill({ json: { items, total: items.length, offset: 0, limit: 50 } });
  });
  await page.route('**/api/v1/media-library/items?**', (route) => {
    const query = new URL(route.request().url()).searchParams;
    const all = materials.filter((item) => (!query.has('media_type') || item.media_type === query.get('media_type')) &&
      (!query.has('name') || item.name.includes(query.get('name')!)) &&
      (query.get('resource_scope') === 'all' || !!item.project_id === (query.get('resource_scope') === 'project')));
    const offset = Number(query.get('offset'));
    return route.fulfill({ json: { items: all.slice(offset, offset + 20), total: all.length, offset, limit: 20 } });
  });
  let uploaded = 0;
  await page.route(`${PROMPT_ROUTE}/uploads`, (route) => {
    const data = route.request().postDataBuffer()?.toString('utf8') ?? '';
    if (data.includes('reject.txt')) return route.fulfill({ status: 422, json: { error: { code: 'invalid_agent_attachment', message: '无效的原文文件' } } });
    return route.fulfill({ status: 201, json: { upload_id: String(200 + ++uploaded), kind: 'text', text_characters: 4 } });
  });
  return { state, uploaded: () => uploaded };
}
const assetDialog = (page: Page) => page.getByRole('dialog', { name: '素材库' });
async function library(page: Page) {
  await button(page, '素材').click();
  await page.getByRole('menuitem', { name: '从资产库选择' }).click();
  const dialog = assetDialog(page);
  await expect(dialog.getByRole('textbox', { name: '搜索素材' })).toBeFocused();
  return dialog;
}
async function chooseMenu(page: Page, trigger: string | RegExp, name: string | RegExp) {
  await button(page, trigger).click();
  const item = { name, exact: typeof name === 'string' };
  await page.getByRole('menuitemradio', item).or(page.getByRole('menuitem', item)).click();
}
async function chooseSkill(page: Page, name: string) {
  await button(page, '技能').click();
  await expect(button(page, '技能')).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await option(page, new RegExp(name)).click();
  await expect(suggestions(page)).toHaveCount(0);
  await expect(button(page, '技能')).toBeFocused();
}

for (const viewport of [{ width: 1280, height: 720 }, { width: 1440, height: 900 }]) {
  test(`desktop ${viewport.width}: account library adds labels and @ only lists added materials`, async ({ page }, info) => {
    const { state } = await homeFixture(page);
    await page.setViewportSize(viewport);
    await page.goto('/');
    await expect(input(page)).toHaveAttribute('placeholder', '描述你想生成的画面，或说清要做什么');
    await expect(button(page, '文本模型')).toHaveText('创作推理');
    await expect(send(page)).toBeDisabled();
    await input(page).press('@');
    await expect(assetDialog(page)).toHaveCount(0);
    await expect(suggestions(page)).toHaveCount(0);
    await input(page).fill(draft);
    const dialog = await library(page);
    await expect(dialog.getByRole('button', { name: '全部素材' })).toBeVisible();
    const search = dialog.getByRole('textbox', { name: '搜索素材' });
    if (viewport.width === 1440) {
      const tile = dialog.getByRole('button', { name: '车辆驶过', exact: true });
      const video = tile.locator('video');
      await tile.hover();
      await expect(video).toHaveJSProperty('paused', false);
      await search.hover();
      await expect(video).toHaveJSProperty('paused', true);
    }
    const same = dialog.getByRole('button', { name: '雨夜站台', exact: true });
    await same.first().click();
    await dialog.locator('[title="2"]').click();
    await dialog.getByRole('button', { name: '场景 18', exact: true }).click();
    await search.fill('雨夜');
    await same.nth(1).click();
    await expect(dialog.getByText('已选 3', { exact: true })).toBeVisible();
    await search.clear();
    await expect(dialog.getByRole('button', { name: '场景 1', exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath('home-picker.png'), animations: 'disabled' });
    await button(page, '使用已选素材').click();
    await expect(button(page, '素材')).toBeFocused();
    await expect(input(page)).toHaveValue(draft);
    await expect(card(page).getByRole('button', { name: /^移除 / })).toHaveCount(3);
    await expect(button(page, '移除 雨夜站台 (2)')).toBeVisible();
    await library(page);
    await same.first().click();
    await button(page, '使用已选素材').click();
    await expect(card(page).getByRole('button', { name: /^移除 / })).toHaveCount(3);
    await input(page).press('End');
    await input(page).press('@');
    await expect(option(page, /^场景 18$/)).toBeVisible();
    await expect(option(page, /^车辆驶过$/)).toHaveCount(0);
    await expect(assetDialog(page)).toHaveCount(0);
    await input(page).press('Escape');
    await expect(input(page)).toBeFocused();
    await expect(input(page)).toHaveValue(`${draft}@`);
    await input(page).press('Backspace');
    await input(page).press('@');
    await page.keyboard.insertText('雨夜');
    await expect(option(page, /^场景 18$/)).toHaveCount(0);
    await option(page, /^雨夜站台 \(2\)$/).click();
    await expect(input(page)).toHaveValue(`${draft}@雨夜站台 (2) `);
    await button(page, '移除 雨夜站台 (2)').click();
    await expect(input(page)).toHaveValue(`${draft}@雨夜站台 (2) `);
    await input(page).press('End');
    await input(page).press('ArrowLeft');
    await input(page).press('Backspace');
    await expect(input(page)).toHaveValue(draft);
    expect(state.errors).toEqual([]);
  });
}

test('media types remember models, restrict typed references and route to the native node', async ({ page }) => {
  await homeFixture(page);
  await page.goto('/');
  const selectKind = (name: string) => chooseMenu(page, /^创作类型：/, name);
  await selectKind('图片生成');
  await expect(input(page)).toHaveAttribute('placeholder', '描述画面主体、构图与光线');
  await button(page, '图片模型').click();
  await page.getByRole('textbox', { name: '搜索模型' }).fill('画面二');
  await page.getByRole('menuitemradio', { name: /^画面二/ }).click();
  await selectKind('视频生成');
  await expect(button(page, '视频模型')).toHaveText('镜头');
  await selectKind('音频生成');
  await expect(page.getByRole('link', { name: '去配置模型' })).toHaveAttribute('href', '/settings/models?type=audio');
  await expect(send(page)).toBeEnabled();
  const dialog = await library(page);
  await dialog.getByRole('button', { name: '雨声', exact: true }).click();
  await dialog.getByRole('button', { name: '车辆驶过', exact: true }).click();
  await button(page, '使用已选素材').click();
  await input(page).press('@');
  await expect(option(page, /^雨声$/)).toBeVisible();
  await expect(option(page, /^车辆驶过$/)).toHaveCount(0);
  await input(page).press('Escape');
  await expect(suggestions(page)).toHaveCount(0);
  await expect(input(page)).toBeFocused();
  await button(page, '移除 雨声').click();
  await button(page, '移除 车辆驶过').click();
  await selectKind('图片生成');
  await expect(button(page, '图片模型')).toHaveText('画面二');
  await mode(page, '短剧');
  await expect(button(page, /^创作类型：/)).toHaveCount(0);
  await expect(button(page, '文本模型')).toHaveText('创作推理');
  await mode(page, '画布');
  await expect(button(page, '图片模型')).toHaveText('画面二');
  await input(page).fill(draft);
  await page.route('**/canvas-app/canvas/*?node=*', (route) => route.fulfill({ body: 'native target fixture' }));
  await page.route(PROMPT_ROUTE, (route) => {
    expect(route.request().postDataJSON()).toMatchObject({ workspace_mode: 'infinite_canvas', canvas_kind: 'image', model_config_id: '92', prompt: draft });
    return route.fulfill({ status: 201, json: { destination: 'canvas_node', workspace_mode: 'infinite_canvas', project_id: '12', canvas_source_key: 'canvas-test', node_id: 'home-generation' } });
  });
  await send(page).click();
  await expect(page).toHaveURL('/canvas-app/canvas/canvas-test?node=home-generation');
});

test('audio preview plays and an incompatible model keeps the reference in the draft', async ({ page }) => {
  await homeFixture(page);
  await page.route('**/api/v1/canvas-runtime/workspace/model-config', (route) => route.fulfill({
    json: { models: [model('95', '原生朗读', 'audio')], preferences: {} },
  }));
  const reason = '此音频模型不支持参考音频，请移除参考素材';
  await page.route(PROMPT_ROUTE, (route) => {
    expect(route.request().postDataJSON()).toMatchObject({ canvas_kind: 'audio', model_config_id: '95',
      media_references: [{ media_id: '4', token: '@雨声' }], media_attachment_ids: [],
    });
    return route.fulfill({ status: 422, json: { error: { code: 'prompt_reference_modality', message: reason } } });
  });
  await page.goto('/');
  await chooseMenu(page, /^创作类型：/, '音频生成');
  await expect(button(page, '音频模型')).toHaveText('原生朗读');
  await input(page).fill('朗读，并参考 ');
  const dialog = await library(page);
  await dialog.getByRole('button', { name: '试听 雨声' }).click();
  const audio = dialog.locator('audio');
  await expect.poll(() => audio.evaluate((element: HTMLAudioElement) => element.currentTime)).toBeGreaterThan(0);
  await dialog.getByRole('button', { name: '停止试听 雨声' }).click();
  await expect(audio).toHaveCount(0);
  await dialog.getByRole('button', { name: '雨声', exact: true }).click();
  await button(page, '使用已选素材').click();
  await input(page).press('End');
  await input(page).press('@');
  await option(page, /^雨声$/).click();
  await button(page, '移除 雨声').click();
  await send(page).click();
  await expect(page.getByRole('alert').filter({ hasText: reason })).toBeVisible();
  await expect(input(page)).toHaveValue('朗读，并参考 @雨声 ');
});

test('slash and toolbar share a compact, keyboard-accessible skills menu', async ({ page }, info) => {
  await homeFixture(page, 24);
  await page.goto('/');
  await input(page).press('/');
  await expect(page.getByText('内置技能', { exact: true })).toBeVisible();
  await expect(page.getByText('我的技能', { exact: true })).toBeVisible();
  const menu = suggestions(page);
  expect(await menu.evaluate((node) => node.clientHeight < node.scrollHeight && node.clientHeight <= 242 && node.clientWidth <= 320)).toBe(true);
  await page.screenshot({ path: info.outputPath('home-slash-menu.png'), animations: 'disabled' });
  await page.keyboard.insertText('镜头');
  await expect(page.getByText('视觉构思', { exact: true })).toHaveCount(0);
  await expect(page.getByText('镜头语言', { exact: true })).toBeVisible();
  await input(page).press('ArrowDown');
  await input(page).press('ArrowUp');
  await input(page).press('Enter');
  await expect(button(page, '移除 镜头语言')).toBeVisible();
  await expect(input(page)).toHaveValue('');
  const skillButton = button(page, '技能');
  await skillButton.focus();
  await page.keyboard.press('ArrowDown');
  await expect(skillButton).toHaveAttribute('aria-expanded', 'true');
  await expect(option(page, /视觉构思/)).toBeVisible();
  await expect(option(page, /镜头语言/)).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.keyboard.press('ArrowUp');
  const lastSkill = option(page, /浏览全部 Skill/);
  await expect(lastSkill).toHaveAttribute('aria-checked', 'true');
  await expect(lastSkill).toBeInViewport();
  await expect.poll(() => menu.evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press('Escape');
  await expect(menu).toHaveCount(0);
  await expect(skillButton).toBeFocused();
  await skillButton.press('Enter');
  await expect(option(page, /镜头语言/)).toHaveAttribute('aria-checked', 'true');
  await page.screenshot({ path: info.outputPath('home-toolbar-skills.png'), animations: 'disabled' });
  await skillButton.press('ArrowDown');
  await expect(option(page, /视觉构思/)).toHaveAttribute('aria-checked', 'true');
  await skillButton.press('Enter');
  await expect(button(page, '移除 镜头语言')).toHaveCount(0);
  await expect(button(page, '移除 视觉构思')).toBeVisible();
  await expect(menu).toHaveCount(0);
  await input(page).press('/');
  await expect(option(page, /浏览全部 Skill/)).toBeVisible();
  await input(page).press('Escape');
  await expect(input(page)).toBeFocused();
  await expect(menu).toHaveCount(0);
});

test('drama tabs preserve the draft and a failed send keeps attachments, source, skill and settings', async ({ page }, info) => {
  const { uploaded } = await homeFixture(page);
  await page.goto('/');
  await mode(page, '短剧');
  await expect(input(page)).toHaveAttribute('placeholder', '一句话说清你想拍什么');
  await input(page).fill(draft);
  await chooseSkill(page, '故事大纲');
  await (await library(page)).getByRole('button', { name: '车辆驶过' }).click();
  await button(page, '使用已选素材').click();
  const origins = card(page).getByRole('radiogroup', { name: '创作方式' });
  const radio = (name: string) => origins.getByRole('radio', { name, exact: true });
  await expect(origins.getByRole('radio')).toHaveCount(3);
  for (const origin of ['想法', '小说', '剧本']) await expect(radio(origin)).not.toBeChecked();
  expect((await origins.boundingBox())!.width).toBeGreaterThan(850);
  await page.getByRole('radio', { name: '短剧', exact: true }).focus();
  await page.keyboard.press('Tab');
  await expect(radio('想法')).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(radio('小说')).toBeChecked();
  await page.keyboard.press('ArrowLeft');
  await button(page, '技能').focus();
  await page.keyboard.press('Tab');
  await expect(button(page, '剧集：单集')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('radio', { name: '单集', exact: true })).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Tab');
  const count = page.getByRole('spinbutton', { name: '集数' });
  await expect(count).toBeFocused();
  await expect(count).toHaveValue('24');
  await count.press('ArrowUp');
  await expect(count).toHaveValue('25');
  await count.press('ArrowDown');
  await count.fill('24.5');
  await expect(send(page)).toBeDisabled();
  await count.fill('24');
  await count.press('Escape');
  await expect(button(page, '剧集：多集 24 集')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(button(page, '文本模型')).toBeFocused();
  await button(page, '风格').click();
  const styles = page.getByRole('dialog', { name: '风格' });
  const noStyle = styles.getByRole('button', { name: '无风格', exact: true });
  await expect(noStyle).toBeFocused();
  await expect(noStyle).toHaveAttribute('aria-pressed', 'true');
  await page.screenshot({ path: info.outputPath('home-styles.png'), animations: 'disabled' });
  await page.keyboard.press('Escape');
  await expect(button(page, '风格')).toBeFocused();
  await button(page, '风格').click();
  await styles.getByRole('button', { name: '国风水墨', exact: true }).click();
  await chooseMenu(page, '画幅：9:16', '16:9 横屏');
  await tabs(page, '小说');
  await expect(sourceText(page)).toHaveAttribute('placeholder', '或粘贴小说原文，TXT 或 Markdown');
  await expect(input(page)).toHaveAttribute('placeholder', '补充改编要求（可选）');
  await expect(send(page)).toBeDisabled();
  await sourceText(page).fill('粘贴的原文第一章');
  await expect(input(page)).toHaveValue(draft);
  await input(page).press('End');
  await input(page).press('Enter');
  await expect(input(page)).toHaveValue(`${draft}\n`);
  const chooser = page.waitForEvent('filechooser');
  await button(page, '载入小说').click();
  await (await chooser).setFiles([tempFile('第一章.md'), tempFile('reject.txt')]);
  await expect(button(page, '移除 第一章.md')).toBeVisible();
  await expect(card(page).getByLabel('未发送：无效的原文文件')).toBeVisible();
  const beforeIssue = await layoutRects(page, homeGeometry);
  await send(page).click();
  await expect(button(page, '仅发送已就绪项')).toBeVisible();
  expect(await layoutRects(page, homeGeometry)).toEqual(beforeIssue);
  await page.screenshot({ path: info.outputPath('home-file-notice.png'), animations: 'disabled' });
  await tabs(page, '想法');
  await expect(button(page, '移除 第一章.md')).toHaveCount(0);
  for (const item of ['故事大纲', '车辆驶过']) await expect(button(page, `移除 ${item}`)).toBeVisible();
  await tabs(page, '剧本');
  await button(page, '使用这份原文').click();
  await expect(sourceText(page)).toHaveAttribute('placeholder', '或粘贴剧本原文，TXT 或 Markdown');
  await expect(sourceText(page)).toHaveValue('粘贴的原文第一章');
  await expect(input(page)).toHaveAttribute('placeholder', '补充创作要求（可选）');
  await expect(button(page, '移除 第一章.md')).toBeVisible();
  await page.screenshot({ path: info.outputPath('home-drama-source.png'), animations: 'disabled' });
  let submissions = 0;
  let finish!: () => void;
  const wait = new Promise<void>((resolve) => { finish = resolve; });
  await page.route(PROMPT_ROUTE, async (route) => {
    submissions++;
    expect(route.request().postDataJSON()).toMatchObject({ workspace_mode: 'standard', prompt: `${draft}\n`, source_text: '粘贴的原文第一章', model_config_id: '82',
      settings: { origin: 'script', visual_style: '国风水墨', format: 'series', planned_episode_count: 24, aspect_ratio: '16:9' },
      media_attachment_ids: ['3'], media_references: [], upload_ids: [], source_upload_ids: ['201'], skill: { id: 'standard-0', content_version: '11' },
    });
    await wait;
    return route.fulfill({ status: 422, json: { error: { code: 'fixture_rejected', message: '验收用的创建失败' } } });
  });
  await send(page).click();
  await expect(button(page, '仅发送已就绪项')).toBeVisible();
  expect(submissions).toBe(0);
  const beforeLoading = await layoutRects(page, homeGeometry);
  await button(page, '仅发送已就绪项').click();
  await expect(card(page)).toHaveAttribute('aria-busy', 'true');
  expect(await layoutRects(page, homeGeometry)).toEqual(beforeLoading);
  await expect(input(page)).toBeDisabled();
  await expect(sourceText(page)).toBeDisabled();
  await expect(button(page, '素材')).toBeDisabled();
  await expect(page.getByLabel('创作模式').getByRole('radio').first()).toBeDisabled();
  finish();
  await expect(card(page)).toHaveAttribute('aria-busy', 'false');
  await expect(page.getByRole('alert').filter({ hasText: '验收用的创建失败' })).toBeVisible();
  await expect(input(page)).toHaveValue(`${draft}\n`);
  await expect(sourceText(page)).toHaveValue('粘贴的原文第一章');
  await expect(button(page, '移除 第一章.md')).toBeVisible();
  await expect(button(page, '风格：国风水墨')).toBeVisible();
  await expect(button(page, '画幅：16:9')).toBeVisible();
  await expect(button(page, '剧集：多集 24 集')).toBeVisible();
  expect(submissions).toBe(1);
  expect(uploaded()).toBe(1);
  await mode(page, '画布');
  await expect(input(page)).toHaveValue(`${draft}\n`);
});

test('home selectors carry source, seven episodes, aspect and style into the workbench', async ({ page }) => {
  await homeFixture(page);
  let settings: { origin: string; visual_style: string } | undefined;
  let savedSource = '';
  await page.route(PROMPT_ROUTE, (route) => {
    const request = route.request().postDataJSON();
    expect(request).toMatchObject({ prompt: '', source_text: draft });
    settings = request.settings;
    savedSource = request.source_text;
    expect(settings).toEqual({ origin: 'novel', format: 'series', planned_episode_count: 7, aspect_ratio: '16:9', visual_style: '国风水墨' });
    return route.fulfill({ status: 201, json: assistantReceipt });
  });
  await page.route('**/api/v1/projects/10/workspaces/20/settings', (route) => {
    expect(settings).toBeDefined();
    expect(route.request().method()).toBe('GET');
    return route.fulfill({ json: { workspace_id: '20', row_version: '2', ...settings, source_text: savedSource,
      target_episode_duration_seconds: 60, genre: '', audience_gender: '', audience_age: '',
    } });
  });
  await page.goto('/');
  await mode(page, '短剧');
  await tabs(page, '小说');
  await sourceText(page).fill(draft);
  await episodePicker(page).click();
  await episodeFormat(page, '多集').click();
  const count = page.getByRole('spinbutton', { name: '集数' });
  await count.fill('7');
  await count.press('Escape');
  await chooseMenu(page, '画幅：9:16', '16:9 横屏');
  await button(page, '风格').click();
  await page.getByRole('dialog', { name: '风格' }).getByRole('button', { name: '国风水墨', exact: true }).click();
  await send(page).click();
  await expect(page).toHaveURL('/projects/10/source?workspace=20&assistant=open&conversation=902');
  await button(page, '作品设置').click();
  await page.reload();
  for (const name of ['小说', '多集', '16:9 横屏', '国风水墨']) await expect(page.getByRole('radio', { name, exact: true })).toBeChecked();
  await expect(page.getByRole('spinbutton', { name: '集数' })).toHaveValue('7');
  await expect(button(page, '保存')).toBeDisabled();
  await expect(page.getByRole('radio', { name: '从大纲扩写' })).toHaveCount(0);
});

test('未选择方式也可发送有效要求：单集固定为 1，不默认选想法', async ({ page }) => {
  await homeFixture(page);
  await page.route(PROMPT_ROUTE, route => route.fulfill({ status: 201, json: assistantReceipt }));
  await page.goto('/');
  await mode(page, '短剧');
  await episodePicker(page).click();
  await episodeFormat(page, '多集').click();
  const count = page.getByRole('spinbutton', { name: '集数' });
  await count.fill('9');
  await episodeFormat(page, '单集').click();
  await expect(count).toHaveCount(0);
  await input(page).fill(draft); const request = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/from-prompt'));
  await send(page).click(); expect((await request).postDataJSON().settings).toEqual({ origin: null, format: 'single', planned_episode_count: 1, aspect_ratio: '9:16', visual_style: '' });
  await expect(page).toHaveURL(/assistant=open/); await expect(button(page, '作品设置')).toBeVisible();
});

test('drop and paste deduplicate the file and enforce the twelve slots across both channels', async ({ page }) => {
  const { uploaded } = await homeFixture(page);
  await page.goto('/');
  await mode(page, '短剧');
  await tabs(page, '小说');
  await expect(send(page)).toBeDisabled();
  await sourceText(page).fill('第一章\n雨夜');
  const transfer = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(['第二章'], '第二章.txt', { type: 'text/plain', lastModified: 1 }));
    return data;
  });
  await page.locator('.homeSourceDrop').dispatchEvent('drop', { dataTransfer: transfer });
  await expect(button(page, '移除 第二章.txt')).toBeVisible();
  await sourceText(page).dispatchEvent('paste', { clipboardData: transfer });
  await expect(button(page, '移除 第二章.txt')).toHaveCount(1);
  await page.locator('.homeComposerBody > input[type=file]').first().setInputFiles(Array.from({ length: 11 }, (_, index) => tempFile(`资料${index}.txt`)));
  await expect(card(page).getByRole('button', { name: /^移除 / })).toHaveCount(12);
  await expect.poll(uploaded).toBe(12);
  await input(page).press('@');
  await expect(option(page, /^第二章/)).toHaveCount(0);
  await expect(option(page, /^资料0\.txt$/)).toBeVisible();
  await option(page, /^资料0\.txt$/).scrollIntoViewIfNeeded();
  const beforeLimit = await layoutRects(page, homeGeometry);
  await option(page, /^资料0\.txt$/).click();
  await expect(card(page).getByRole('textbox', { name: '创作要求' })).toHaveValue('@');
  await expect(page.getByRole('alert')).toContainText('素材和引用合计最多 12 项');
  expect(await layoutRects(page, homeGeometry)).toEqual(beforeLimit);
});

test('a ready local upload can be referenced without another upload or the library', async ({ page }) => {
  const { uploaded } = await homeFixture(page);
  await page.route(PROMPT_ROUTE, (route) => {
    expect(route.request().postDataJSON()).toMatchObject({ prompt: '保留细节 @背景.txt ', upload_ids: [],
      media_references: [{ upload_id: '201', token: '@背景.txt' }], media_attachment_ids: [] });
    return route.fulfill({ status: 422, json: { error: { code: 'fixture', message: '验收结束' } } });
  });
  await page.goto('/');
  const chooser = page.waitForEvent('filechooser');
  await chooseMenu(page, '素材', '本地上传');
  await (await chooser).setFiles(tempFile('背景.txt'));
  await expect(card(page).getByText('上传中')).toHaveCount(0);
  await input(page).fill('保留细节 ');
  await input(page).press('End');
  await input(page).press('@');
  await expect(option(page, /^背景\.txt$/)).toBeVisible();
  await input(page).press('Enter');
  await expect(input(page)).toHaveValue('保留细节 @背景.txt ');
  await expect(assetDialog(page)).toHaveCount(0);
  await button(page, '移除 背景.txt').click();
  await send(page).click();
  await expect(page.getByRole('alert')).toContainText('验收结束');
  expect(uploaded()).toBe(1);
});

test('uploads inside the library reserve slots before confirmation', async ({ page }) => {
  await homeFixture(page);
  await page.goto('/');
  await input(page).fill(draft);
  const dialog = await library(page);
  await dialog.getByRole('button', { name: '雨夜站台', exact: true }).first().click();
  await dialog.getByRole('button', { name: '车辆驶过' }).click();
  const chosen = button(page, '使用已选素材');
  await expect(chosen).toBeEnabled();
  await dialog.locator('input[type=file]').setInputFiles(Array.from({ length: 11 }, (_, index) => tempFile(`附件${index}.txt`)));
  await expect(chosen).toBeDisabled();
  await expect(dialog.getByRole('alert')).toHaveText('素材和引用合计最多 12 项');
  await dialog.getByRole('button', { name: '车辆驶过' }).click();
  await chosen.click();
  await expect(input(page)).toHaveValue(draft);
  await expect(card(page).getByRole('button', { name: /^移除 附件/ })).toHaveCount(11);
  await expect(button(page, '移除 雨夜站台')).toBeVisible();
});

test('a committed launch with a lost response recovers on reload without a second POST', async ({ page }) => {
  await homeFixture(page);
  let posts = 0;
  let checks = 0;
  let key = '';
  await page.route(PROMPT_ROUTE, (route) => {
    const request = route.request();
    const supplied = request.headers()['idempotency-key'];
    if (request.method() === 'POST') { posts++; key = supplied; return route.abort('timedout'); }
    expect(supplied).toBe(key);
    return ++checks === 1 ? route.fulfill({ status: 404, json: { error: { code: 'prompt_receipt_missing' } } })
      : route.fulfill({ json: assistantReceipt });
  });
  await page.goto('/');
  await mode(page, '短剧');
  await input(page).fill(draft);
  await send(page).click();
  await expect(card(page)).toHaveAttribute('aria-busy', 'false');
  await expect(page.getByRole('alert').filter({ hasText: '未查到上次提交' })).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem('short-drama:home-prompt:1'))).toBe(key);
  await page.reload();
  await expect(page).toHaveURL('/projects/10/source?workspace=20&assistant=open&conversation=902');
  expect(posts).toBe(1);
  expect(await page.evaluate(() => sessionStorage.getItem('short-drama:home-prompt:1'))).toBeNull();
});

test('a late original receipt wins after edits instead of creating a second project', async ({ page }) => {
  await homeFixture(page);
  let pendingKey = '';
  let posts = 0;
  let polls = 0;
  await page.route(PROMPT_ROUTE, (route) => {
    const request = route.request();
    const key = request.headers()['idempotency-key'];
    if (request.method() === 'POST' && ++posts === 1) {
      pendingKey = key;
      expect(request.postDataJSON().prompt).toBe(draft);
      return route.abort('timedout');
    }
    expect(key).toBe(pendingKey);
    if (request.method() === 'POST') {
      expect(request.postDataJSON().prompt).toBe('后来输入的草稿');
      return route.fulfill({ status: 409, json: { error: { code: 'idempotency_conflict' } } });
    }
    return ++polls <= 2 ? route.fulfill({ status: 404, json: { error: { code: 'prompt_receipt_missing' } } })
      : route.fulfill({ json: assistantReceipt });
  });
  await page.goto('/');
  await mode(page, '短剧');
  await input(page).fill(draft);
  await send(page).click();
  await expect(button(page, '核对结果')).toBeVisible();
  await input(page).fill('后来输入的草稿');
  await send(page).click();
  await expect(page).toHaveURL('/projects/10/source?workspace=20&assistant=open&conversation=902');
  expect([posts, polls]).toEqual([2, 3]);
});

test('directory errors retry and configuration refreshes without clearing the draft', async ({ page }) => {
  await homeFixture(page);
  let reads = 0;
  await page.route('**/api/v1/canvas-runtime/workspace/model-config', (route) => {
    reads++;
    if (reads === 1) return route.fulfill({ status: 503, json: { error: { code: 'fixture', message: '暂时不能读取模型' } } });
    return route.fulfill({ json: { models: reads === 2 ? [] : [model('95', '朗读', 'audio')], preferences: {} } });
  });
  await page.goto('/');
  await input(page).fill(draft);
  await chooseMenu(page, /^创作类型：/, '音频生成');
  await button(page, '重新读取模型').click();
  await expect(page.getByRole('link', { name: '去配置模型' })).toHaveAttribute('target', '_blank');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(button(page, '音频模型')).toHaveText('朗读');
  await expect(input(page)).toHaveValue(draft);
});


test('short-drama idea stays plain text and is sent as typed', async ({ page }) => {
  await homeFixture(page);
  let body: Record<string, unknown> | undefined;
  await page.route(PROMPT_ROUTE, route => {
    body = route.request().postDataJSON();
    return route.fulfill({ status: 201, json: assistantReceipt });
  });
  await page.goto('/');
  await mode(page, '短剧');
  await input(page).fill('我');
  await expect(button(page, '把这个想法写成故事梗概')).toHaveCount(0);
  const idea = '药剂师收到明天的处方。';
  await input(page).fill(idea);
  await expect(input(page)).toBeFocused();
  await expect(page.getByText('故事想法', { exact: true })).toHaveCount(0);
  await send(page).click();
  await expect.poll(() => body).toMatchObject({ workspace_mode: 'standard', prompt: idea,
    format_explicit: false, count_explicit: false,
  });
  expect(body).not.toHaveProperty('source_text');
});


test('composer has no empty footer and missing model feedback does not move the following projects', async ({ page }, info) => {
  await homeFixture(page);
  await page.goto('/');
  const composer = card(page);
  const toolbar = composer.getByRole('group', { name: '创作工具' });
  await expect(toolbar).toBeVisible();
  const bottomGap = await toolbar.evaluate(el => el.closest('.homeComposerCard')!.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom);
  expect(bottomGap).toBeLessThanOrEqual(13); // 12px inset plus the card border.
  await composer.screenshot({ path: info.outputPath('compact-composer.png'), animations: 'disabled' });
  await chooseMenu(page, /^创作类型：/, '音频生成');
  await expect(page.getByRole('link', { name: '去配置模型' })).toBeVisible();
  const feedback = (await composer.getByRole('alert').boundingBox())!;
  const box = (await composer.boundingBox())!;
  expect(feedback.y).toBeGreaterThanOrEqual(box.y + box.height);
  expect(feedback.y + feedback.height).toBeLessThanOrEqual((await page.locator('.homeProjects').boundingBox())!.y);
  const before = await layoutRects(page, homeGeometry);
  await page.route('**/api/v1/canvas-runtime/workspace/model-config', route => route.fulfill({ json: { models: [model('95', '朗读', 'audio')], preferences: {} } }));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(button(page, '音频模型')).toHaveText('朗读');
  expect(await layoutRects(page, homeGeometry)).toEqual(before);
});

test('recent projects failure and retry do not move the heading or reserved grid', async ({ page }) => {
  await homeFixture(page);
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  let first = true;
  await page.route('**/api/v1/projects?*', async route => {
    if (!first) return route.fallback();
    first = false;
    await hold;
    return route.fulfill({ status: 503, json: { error: { code: 'unavailable' } } });
  });
  await page.goto('/');
  await expect(page.getByRole('status', { name: '正在加载最近项目' })).toBeVisible();
  const fields = ['.homeProjects', '#homeProjectsTitle', '.homeProjectGrid'];
  const before = await layoutRects(page, fields);
  release();
  await expect(page.getByText('最近项目加载失败。')).toBeVisible();
  expect(await layoutRects(page, fields)).toEqual(before);
  await button(page, '重试').click();
  await expect(page.locator('.homeProjects .project-tile').first()).toBeVisible();
});

test('ten long names wrap twice, expand, and upload only three files at once', async ({ page }) => {
  await homeFixture(page);
  let active = 0, peak = 0, done = 0, release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route(`${PROMPT_ROUTE}/uploads`, async route => {
    active++; peak = Math.max(peak, active); await gate; active--;
    await route.fulfill({ json: { upload_id: String(++done), kind: 'text' } });
  });
  await page.goto('/');
  await input(page).focus();
  await expect.poll(() => input(page).evaluate(el => getComputedStyle(el).caretColor === getComputedStyle(el).color)).toBe(true);
  await expect.poll(() => card(page).evaluate(el => getComputedStyle(el).boxShadow)).not.toBe('none');
  await expect(input(page)).toHaveCSS('outline-style', 'none');
  const names = Array.from({ length: 10 }, (_, i) => tempFile(`故事分镜第${i}章-雨夜里的长镜头和场景参考资料.txt`));
  await page.locator('.homeComposerBody > input[type=file]').first().setInputFiles(names);
  await expect.poll(() => active).toBe(3);
  await expect(page.getByText('上传进度 0 / 10')).toBeVisible();
  const row = page.getByLabel('已添加的技能和素材');
  expect(await row.evaluate(el => el.scrollWidth <= el.clientWidth && el.clientHeight <= 68)).toBe(true);
  await page.screenshot({ path: test.info().outputPath('home-upload.png'), animations: 'disabled' });
  await row.getByRole('button', { name: /展开剩余/ }).click();
  await expect(row.getByRole('button', { name: /^移除/ })).toHaveCount(10);
  release(); await expect.poll(() => done).toBe(10); expect(peak).toBe(3);
});
