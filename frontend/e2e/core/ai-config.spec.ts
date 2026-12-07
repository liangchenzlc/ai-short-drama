import { expect, test, type Page } from '@playwright/test';
import type { AiModelConfigDto, ConfigureModelsDto, ModelConfigurationOptionsDto, ProviderConnectionDto } from '../../src/types/ai-config/api';
import type { AssistantSettings } from '../../src/types/assistant/api';
import type { MemoryItem } from '../../src/types/assistant/settings/memory';
import { fixture } from '../support/studio-fixture';

async function settingsFixture(page: Page) {
  const base = await fixture(page, true);
  const textOptions: ModelConfigurationOptionsDto = {
    interfaces: [
      { id: 'auto', label: '自动识别', api_format: 'auto', requires_secret_key: false },
      { id: 'chat-completion', label: 'OpenAI Chat Completions', api_format: 'openai', requires_secret_key: false },
      { id: 'openai-response', label: 'OpenAI Responses', api_format: 'openai', requires_secret_key: false },
      { id: 'claude-messages', label: 'Claude Messages', api_format: 'claude', requires_secret_key: false },
    ],
    providers: [{ id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', connection_base_url: 'https://api.openai.com/v1', interface_type: 'chat-completion' }], models: [],
  };
  const connection: ProviderConnectionDto = {
    id: '31', preset_key: 'openai', display_name: 'OpenAI', base_url: 'https://api.openai.com/v1', row_version: '9007199254740993',
    has_api_key: true, has_secret_key: false, needs_secret_key: false, headers: [],
  };
  const row: AiModelConfigDto = {
    connection,
    id: '78', service_type: 'text', name: '剧本模型', provider: 'openai', model_key: 'script-model',
    base_url: 'https://api.openai.com/v1', enabled: 1, is_deleted: 0, is_default: 0,
    row_version: '9007199254740993', has_api_key: true, has_secret_key: false,
    headers: [], credential_source: 'manual', runtime_profile: { version: 1, api_format: 'openai', protocol: 'chat-completion', default_options: { temperature: 0 } },
    interface_type: 'chat-completion', created_at: '2026-11-04T00:00:00Z', updated_at: '2026-11-04T00:00:00Z',
  };
  const value: AssistantSettings = { custom_instructions: null, default_instructions: '系统默认指令',
    workbench_enabled: true, media_generation_enabled: true, long_term_memory_enabled: true, settings_version: '9007199254740993' };
  const state = {
    rows: [row, { ...row, id: '77', name: '分镜出图', service_type: 'image' as const, model_key: 'render-v1', connection: { ...connection, id: '32', display_name: '团队中转', preset_key: 'custom', base_url: 'https://relay.example/v1' }, base_url: 'https://relay.example/v1' }], value, bundles: [] as unknown[], updates: [] as Record<string, unknown>[], creates: [] as { key: string; body: ConfigureModelsDto }[],
    defaults: [] as Record<string, unknown>[], patches: [] as Record<string, unknown>[], discoveries: [] as Record<string, unknown>[],
    loseCreate: false, loseTest: false, conflict: false, modelTests: [] as { key: string; body: Record<string, unknown> }[],
  };
  await page.route('**/api/v1/assistant/settings', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: state.value });
    const body = route.request().postDataJSON(); state.patches.push(body);
    if (state.conflict) {
      state.conflict = false; state.value.custom_instructions = '另一个窗口的指令';
      state.value.settings_version = String(BigInt(state.value.settings_version) + 1n);
      return route.fulfill({ status: 409, json: { error: { code: 'conflict', message: '设置版本冲突' } } });
    }
    Object.assign(state.value, body, { settings_version: String(BigInt(state.value.settings_version) + 1n) });
    return route.fulfill({ json: state.value });
  });
  await page.route('**/api/v1/ai-model-configs**', route => {
    const request = route.request(), url = new URL(request.url());
    const body: Record<string, unknown> = request.headers()['content-type']?.includes('application/json') ? request.postDataJSON() : {};
    if (url.pathname.endsWith('/counts')) return route.fulfill({ json: { text: state.rows.filter(item => item.service_type === 'text').length, image: 1 } });
    if (url.pathname.endsWith('/bundles/export')) {
      state.bundles.push(body);
      return route.fulfill({ json: { format: 'ai-short-drama.model-config', version: 1, mode: body.mode,
        ...(body.mode === 'encrypted' ? { encryption: { suite: 'argon2id-v19-aes256gcm-v1', salt: 'fixture-salt', nonce: 'fixture-nonce', ciphertext: 'fixture-ciphertext' } } : { providers: [] }),
      } });
    }
    if (url.pathname.endsWith('/bundles/preview')) return route.fulfill({ json: { preview: 'a'.repeat(64), mode: 'template', providers: [{
      index: 0, preset: 'custom', name: '共享中转', baseUrl: 'https://shared.example/v1', hasBundledKey: false, needsSecretKey: false, headerNames: [], candidates: [],
      models: [{ index: 0, type: 'text', displayName: '共享文本', requestModel: 'model-1', protocol: 'chat-completion', baseUrl: 'https://shared.example/v1', matches: {} }],
    }] } });
    if (url.pathname.endsWith('/bundles/import')) {
      state.bundles.push(request.postData());
      return route.fulfill({ json: { model_ids: ['231'], pending: 1, skipped: 0 } });
    }
    if (url.pathname.endsWith('/options')) return route.fulfill({ json: textOptions });
    if (url.pathname.endsWith('/discover-models')) { state.discoveries.push(body); return route.fulfill({ json: { items: [{ id: 'gpt-5' }, { id: 'gpt-5-mini' }], truncated: false, status: 'available', source: 'provider' } }); }
    if (url.pathname.endsWith('/default')) {
      state.defaults.push(body); row.is_default = 1; row.row_version = String(BigInt(row.row_version) + 1n);
      return route.fulfill({ json: row });
    }
    if (request.method() === 'PATCH') {
      state.updates.push(body); Object.assign(row, body, { row_version: String(BigInt(row.row_version) + 1n) });
      if ('apikey' in body) row.has_api_key = body.apikey !== null;
      return route.fulfill({ json: row });
    }
    if (url.pathname.endsWith('/configure')) {
      const key = request.headers()['idempotency-key'];
      const draft = request.postDataJSON() as ConfigureModelsDto;
      const first = !state.creates.find(item => item.key === key);
      state.creates.push({ key, body: draft });
      const picked = state.rows.find(item => item.connection.id === draft.connection.id)?.connection;
      const configured = picked ?? { ...connection, id: '91', display_name: draft.connection.display_name || 'OpenAI', preset_key: draft.connection.preset_key || 'openai', base_url: draft.connection.base_url || connection.base_url };
      const saved = draft.models.map((model, index) => ({ id: model.id || String(79 + index), row_version: '9007199254740994' }));
      if (first) {
        if ('apikey' in draft.connection) configured.has_api_key = Boolean(draft.connection.apikey);
        draft.models.forEach((model, index) => {
          const target = state.rows.find(item => item.id === model.id);
          const rowDraft = { ...model, ...saved[index], connection: configured, has_api_key: configured.has_api_key, base_url: configured.base_url };
          if (target) Object.assign(target, rowDraft); else state.rows.push({ ...row, ...rowDraft });
        });
      }
      if (state.loseCreate) { state.loseCreate = false; return route.abort('failed'); }
      return route.fulfill({ json: { connection: configured, models: saved } });
    }
    if (url.pathname.endsWith('/78')) return route.fulfill({ json: row });
    const type = url.searchParams.get('service_type');
    const rows = state.rows.filter(item => !type || item.service_type === type);
    return route.fulfill({ json: { items: rows, total: rows.length, offset: 0, limit: 20 } });
  });
  await page.route('**/api/v1/canvas-runtime/model-tests', route => {
    state.modelTests.push({ key: route.request().headers()['idempotency-key'], body: route.request().postDataJSON() });
    if (state.loseTest) { state.loseTest = false; return route.abort('failed'); }
    return route.fulfill({ status: 202, json: { id: '501', status: 'succeeded', canCancel: false, result: { text: 'OK' } } });
  });
  return { ...base, state };
}

for (const width of [1280, 1440]) test(`四类模型卡片、一次勾选多个型号与取消零写 ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const { state, errors } = await settingsFixture(page);
  await page.goto('/settings/models');
  await expect(page.getByRole('navigation', { name: '配置导航' })).toBeVisible();
  await expect(page.getByRole('button', { name: '编辑模型：剧本模型' })).toBeVisible();
  await page.getByRole('link', { name: '图片 1' }).click();
  await expect(page.getByRole('button', { name: '编辑模型：分镜出图' })).toBeVisible();
  await page.getByRole('link', { name: '视频 0' }).click();
  await expect(page.getByRole('heading', { name: '还没有视频模型' })).toBeVisible();
  await page.getByRole('link', { name: '音频 0' }).click();
  await expect(page.getByRole('heading', { name: '还没有音频模型' })).toBeVisible();
  await page.getByRole('link', { name: '文本 1' }).click();
  const configure = page.getByRole('button', { name: '配置模型', exact: true });
  await configure.click();
  const fresh = page.getByRole('dialog', { name: '配置模型', exact: true });
  const provider = fresh.getByRole('combobox', { name: '供应商', exact: true });
  await expect(fresh.getByLabel('供应商名称')).toBeVisible();
  expect(await provider.locator('option').allTextContents()).toEqual(['OpenAI', '自定义供应商']);
  await provider.selectOption('openai');
  await expect(fresh.getByLabel('供应商名称')).toHaveCount(0);
  if (width === 1440) {
    await fresh.getByRole('button', { name: '取消' }).click();
    await page.getByRole('button', { name: '更多操作：剧本模型' }).click();
    await page.getByRole('menuitem', { name: '添加同供应商模型' }).click();
  }
  const dialog = width === 1280 ? fresh : page.getByRole('dialog', { name: '添加模型', exact: true });
  await expect(dialog.getByLabel('请求地址')).toHaveValue('https://api.openai.com/v1');
  await dialog.getByRole('button', { name: '获取模型', exact: true }).click();
  await dialog.getByRole('checkbox', { name: 'gpt-5', exact: true }).check();
  await dialog.getByRole('checkbox', { name: 'gpt-5-mini', exact: true }).check();
  await dialog.getByRole('button', { name: '加入所选 (2)' }).click();
  await expect(dialog.getByLabel('实际请求模型 2')).toHaveValue('gpt-5-mini');
  await dialog.getByLabel('菜单显示名 2').fill('快速改稿');
  await page.screenshot({ animations: 'disabled', path: info.outputPath(`model-dialog-${width}.png`) });
  if (width === 1280) {
    await dialog.getByRole('button', { name: '取消' }).click();
    expect(state.creates).toHaveLength(0);
  } else {
    await dialog.getByRole('button', { name: '保存 2 个模型' }).click();
    await expect(page.getByRole('button', { name: '编辑模型：快速改稿' })).toBeVisible();
    expect(state.creates[0].body.models).toHaveLength(2);
    expect(state.creates[0].body.connection).toEqual({ id: '31', row_version: '9007199254740993' });
  }
  await expect(dialog).not.toBeVisible();
  if (width === 1280) await expect(configure).toBeFocused();
  await page.screenshot({ animations: 'disabled', path: info.outputPath(`model-cards-${width}.png`) });
  expect(state.discoveries[0]).toEqual({ service_type: 'text', interface_type: 'chat-completion', base_url: 'https://api.openai.com/v1',
    ...(width === 1440 ? { connection_id: '31' } : {}),
  });
  expect(errors).toEqual([]);
});

test('卡片悬停保留名称；开关保存状态而不打开编辑', async ({ page }) => {
  const { state } = await settingsFixture(page);
  await page.goto('/settings/models');
  const edit = page.getByRole('button', { name: '编辑模型：剧本模型' });
  await edit.hover();
  await expect(edit).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
  await expect(edit.getByText('剧本模型', { exact: true })).toBeVisible();
  await expect(edit.getByText('OpenAI · script-model', { exact: true })).toBeVisible();
  const enabled = page.getByRole('switch', { name: '启用模型：剧本模型' });
  await expect(enabled).toBeChecked();
  await enabled.click();
  await expect(enabled).not.toBeChecked();
  await enabled.focus();
  await enabled.press('Space');
  await expect(enabled).toBeChecked();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(state.updates).toEqual([
    { row_version: '9007199254740993', enabled: 0 },
    { row_version: '9007199254740994', enabled: 1 },
  ]);
});

test('共享密钥清除、保留隐藏参数、默认项和幂等核对', async ({ page }) => {
  const { state } = await settingsFixture(page); state.loseCreate = true;
  await page.goto('/settings/models');
  await page.getByRole('button', { name: '编辑模型：剧本模型' }).click();
  const dialog = page.getByRole('dialog', { name: '编辑模型', exact: true });
  await dialog.getByLabel('菜单显示名 1').fill('新模型');
  await dialog.getByLabel('API Key', { exact: true }).press('Backspace');
  await dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect(state.creates[0].key).toBe(state.creates[1].key);
  expect(state.creates[0].body.connection).toMatchObject({ id: '31', apikey: null });
  expect(state.creates[0].body.models[0]).not.toHaveProperty('runtime_profile');
  await page.getByRole('button', { name: '更多操作：新模型' }).click();
  await page.getByRole('menuitem', { name: '设为默认' }).click();
  expect(state.defaults[0].row_version).toBe('9007199254740994');
  state.loseTest = true;
  await page.getByRole('button', { name: '更多操作：新模型' }).click();
  await page.getByRole('menuitem', { name: '测试模型' }).click();
  await page.getByRole('button', { name: '开始模型测试' }).click();
  await page.getByRole('button', { name: '核对原测试' }).click();
  await expect(page.getByText('OK', { exact: true })).toBeVisible();
  expect(state.modelTests[0].key).toBe(state.modelTests[1].key);
  expect(state.modelTests[0].body).toMatchObject({ config_id: '78' });
});

for (const width of [1280, 1440]) test(`导出跨类型勾选不丢失；文件先预览地址再提交导入 ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const { state } = await settingsFixture(page);
  await page.goto('/settings/models');
  const exportTrigger = page.getByRole('button', { name: '导出配置' });
  await exportTrigger.click();
  const exported = page.getByRole('dialog', { name: '导出模型配置' });
  await exported.getByRole('checkbox', { name: /剧本模型/ }).check();
  await expect(exported.locator('.ant-checkbox-checked .ant-checkbox-inner').first()).toHaveCSS('background-color', 'rgb(21, 128, 61)');
  await exported.getByLabel('搜索要导出的模型').fill('分镜出图');
  await exported.getByRole('checkbox', { name: '全选筛选结果' }).check();
  await exported.getByLabel('搜索要导出的模型').clear();
  await expect(exported.getByText('已选 2 项')).toBeVisible();
  await expect(exported.getByRole('radio', { name: '不含密钥' })).toBeChecked();
  if (width === 1280) {
    const passphrase = 'fixture-only-passphrase';
    await exported.getByRole('radio', { name: '包含密钥（口令加密）' }).check();
    await exported.getByLabel('分享口令', { exact: true }).fill(passphrase);
    await exported.getByLabel('确认口令', { exact: true }).fill('fixture-only-mismatch');
    await exported.getByRole('button', { name: '导出 JSON' }).click();
    await expect(exported.getByRole('alert')).toHaveText('两次输入的口令不一致。');
    expect(state.bundles).toHaveLength(0);
    await exported.getByLabel('确认口令', { exact: true }).fill(passphrase);
    await expect(exported.getByRole('alert')).toHaveCount(0);
  }
  await page.screenshot({ animations: 'disabled', path: info.outputPath(`model-export-${width}.png`) });
  const download = page.waitForEvent('download');
  await exported.getByRole('button', { name: '导出 JSON' }).click();
  expect((await download).suggestedFilename()).toBe('model-config-v1.json');
  expect(state.bundles[0]).toEqual(width === 1280
    ? { mode: 'encrypted', modelIds: ['78', '77'], passphrase: 'fixture-only-passphrase' }
    : { mode: 'template', modelIds: ['78', '77'] });
  await expect(exportTrigger).toBeFocused();
  const importTrigger = page.getByRole('button', { name: '导入配置' });
  await importTrigger.click();
  const imported = page.getByRole('dialog', { name: '导入模型配置' });
  await expect(imported.getByRole('button', { name: /选择 JSON 文件/ })).toBeFocused();
  await expect(imported.getByRole('button', { name: '预览配置' })).toBeDisabled();
  await expect(imported.getByLabel('配置文件')).toBeHidden();
  await imported.getByLabel('配置文件').setInputFiles({ name: 'fixture.json', mimeType: 'application/json', buffer: Buffer.from('{}') });
  await imported.getByRole('button', { name: '预览配置' }).click();
  await expect(imported.getByText('https://shared.example/v1')).toBeVisible();
  await expect(imported.getByText('1 个供应商 · 1 个模型')).toBeVisible();
  await expect(imported.getByText('待补凭据', { exact: true })).toBeVisible();
  expect(state.bundles).toHaveLength(1);
  await page.screenshot({ animations: 'disabled', path: info.outputPath(`model-import-${width}.png`) });
  await imported.getByRole('button', { name: '确认导入' }).click();
  await expect(imported).not.toBeVisible();
  await expect(importTrigger).toBeFocused();
  expect(state.bundles).toHaveLength(2);
});

test('助手父子开关和指令跨页静默自动保存，仅提交改动字段', async ({ page }) => {
  const { state } = await settingsFixture(page); await page.goto('/settings/assistant/general');
  await page.getByRole('switch', { name: '工作台操作', exact: true }).click();
  await expect(page.getByRole('switch', { name: '允许生成图片、视频、音频' })).toHaveCount(0);
  await expect.poll(() => state.patches.length).toBe(1);
  expect(state.patches[0]).toEqual({ settings_version: '9007199254740993', workbench_enabled: false });
  await page.getByRole('link', { name: '个性化指令', exact: true }).click();
  await page.getByRole('textbox').fill('对白保持简短');
  await page.getByRole('link', { name: '长期记忆', exact: true }).click();
  await expect.poll(() => state.value.custom_instructions).toBe('对白保持简短');
  await expect(page.getByRole('button', { name: '保存', exact: true })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: '长期记忆', exact: true })).toHaveCount(0);
  expect(state.patches[1]).not.toHaveProperty('workbench_enabled');
});

test('指令冲突保留输入且关闭核对不自动选择', async ({ page }) => {
  const { state } = await settingsFixture(page); state.conflict = true;
  await page.goto('/settings/assistant/instructions');
  const input = page.getByRole('textbox'); await input.fill('我的创作偏好');
  const review = page.getByRole('dialog', { name: '核对设置变更' }); await expect(review).toBeVisible();
  await review.getByRole('button', { name: '关闭弹窗' }).click();
  await expect(input).toHaveValue('我的创作偏好'); expect(state.patches).toHaveLength(1);
  await page.getByRole('button', { name: /提示详情/ }).click();
  await page.getByRole('button', { name: '核对变更', exact: true }).click();
  await review.getByRole('button', { name: '保留我的输入' }).click();
  await expect.poll(() => state.patches.length).toBe(2);
  expect(state.patches[1]).toMatchObject({ settings_version: '9007199254740994', custom_instructions: '我的创作偏好' });
});

test('账号记忆自动保存，关闭重开保留失败草稿，删除使用当前版本', async ({ page }) => {
  await settingsFixture(page);
  const item: MemoryItem = {
    id: '801', kind: 'preference', memory_key: 'dialogue-style', title: '对白偏好', content: '对白保持简短',
    aliases: [], tags: [], pinned: false, state: 'active', origin: 'explicit', content_version: '9007199254740993',
    created_at: '2026-11-04T00:00:00Z', updated_at: '2026-11-04T00:00:00Z',
  };
  let failNext = false;
  const writes: Record<string, unknown>[] = [];
  await page.route('**/api/v1/assistant/memory**', route => {
    const request = route.request();
    const body = request.postDataJSON() ?? {};
    if (request.method() === 'PATCH') {
      writes.push(body);
      if (failNext) {
        failNext = false;
        return route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '暂时无法同步' } } });
      }
      Object.assign(item, body, { content_version: String(BigInt(item.content_version) + 1n) });
    }
    if (request.method() === 'DELETE') {
      expect(body).toEqual({ content_version: item.content_version });
      item.state = 'forgotten';
    }
    return route.fulfill({ json: new URL(request.url()).pathname.endsWith('/801') ? item : {
      items: item.state === 'active' ? [item] : [], total: item.state === 'active' ? 1 : 0, offset: 0, limit: 20,
    } });
  });
  await page.goto('/settings/assistant/memory');
  await page.getByRole('button', { name: '管理记忆', exact: true }).click();
  await page.getByRole('button', { name: '编辑记忆：对白偏好', exact: true }).click();
  const editor = page.getByRole('dialog', { name: '编辑记忆', exact: true });
  await editor.getByRole('textbox', { name: '记忆内容' }).fill('每句对白尽量不超过二十字');
  await expect.poll(() => item.content).toBe('每句对白尽量不超过二十字');
  expect(writes[0]).toMatchObject({ content_version: '9007199254740993' });
  failNext = true;
  await editor.getByRole('textbox', { name: '记忆内容' }).fill('让人物用行动表达情绪');
  await expect(editor.getByRole('button', { name: /提示详情/ })).toBeVisible();
  await editor.getByRole('button', { name: '关闭弹窗' }).click();
  await page.getByRole('navigation', { name: '主导航' }).getByRole('link', { name: '项目', exact: true }).click();
  await page.getByRole('navigation', { name: '主导航' }).getByRole('link', { name: '配置', exact: true }).click();
  await page.getByRole('navigation', { name: '配置导航' }).getByRole('link', { name: '长期记忆', exact: true }).click();
  await page.getByRole('button', { name: '管理记忆', exact: true }).click();
  await expect(editor.getByRole('textbox', { name: '记忆内容' })).toHaveValue('让人物用行动表达情绪');
  expect(item.content).toBe('每句对白尽量不超过二十字');
  await editor.getByRole('button', { name: /提示详情/ }).click();
  await editor.getByRole('button', { name: '重新核对', exact: true }).click();
  await expect.poll(() => item.content).toBe('让人物用行动表达情绪');
  await editor.getByRole('button', { name: '返回记忆', exact: true }).click();
  const manager = page.getByRole('dialog', { name: '管理记忆', exact: true });
  await manager.getByRole('button', { name: '删除记忆：对白偏好', exact: true }).click();
  await page.getByRole('dialog', { name: '删除记忆', exact: true }).getByRole('button', { name: '删除', exact: true }).click();
  await expect(manager.getByText('还没有长期记忆', { exact: true })).toBeVisible();
  await expect(manager.getByRole('button', { name: '保存', exact: true })).toHaveCount(0);
});

test('管理记忆支持手动新建与置顶排序', async ({ page }) => {
  await settingsFixture(page);
  const items: MemoryItem[] = [
    {
      id: '901', kind: 'preference', memory_key: 'voice-style', title: '配音风格', content: '旁白保持克制低沉',
      aliases: [], tags: [], pinned: false, state: 'active', origin: 'explicit', content_version: '1',
      created_at: '2026-12-06T00:00:00Z', updated_at: '2026-12-06T00:00:00Z',
    },
  ];
  let createdHeader = '';
  await page.route('**/api/v1/assistant/memory**', route => {
    const request = route.request();
    const body = request.postDataJSON() ?? {};
    const url = new URL(request.url());
    if (request.method() === 'POST') {
      createdHeader = request.headers()['idempotency-key'] ?? '';
      const created: MemoryItem = {
        id: '902', kind: body.kind, memory_key: body.memory_key, title: body.title, content: body.content,
        aliases: [], tags: [], pinned: !!body.pinned, state: 'active', origin: 'explicit', content_version: '1',
        created_at: '2026-12-07T00:00:00Z', updated_at: '2026-12-07T00:00:00Z',
      };
      items.push(created);
      return route.fulfill({ status: 201, json: created });
    }
    if (request.method() === 'PATCH') {
      const id = url.pathname.split('/').pop();
      const target = items.find(row => row.id === id)!;
      Object.assign(target, body, { content_version: String(Number(target.content_version) + 1) });
      return route.fulfill({ json: target });
    }
    const sorted = [...items].sort((a, b) => Number(b.pinned) - Number(a.pinned));
    return route.fulfill({ json: { items: sorted, total: sorted.length, offset: 0, limit: 20 } });
  });
  await page.goto('/settings/assistant/memory');
  await page.getByRole('button', { name: '管理记忆', exact: true }).click();
  const manager = page.getByRole('dialog', { name: '管理记忆', exact: true });
  await manager.getByRole('button', { name: '新建', exact: true }).click();
  const creator = page.getByRole('dialog', { name: '新建记忆', exact: true });
  await creator.getByRole('textbox', { name: '记忆标题' }).fill('画风与画幅');
  await creator.getByRole('textbox', { name: '记忆内容' }).fill('国漫赛博写实风格，默认 16:9 横屏');
  await creator.getByRole('button', { name: '置顶', exact: true }).click();
  await creator.getByRole('button', { name: '保存', exact: true }).click();
  await expect(manager.getByRole('heading', { name: '画风与画幅', exact: true })).toBeVisible();
  expect(createdHeader).toMatch(/^mem-/);
  await expect(manager.getByRole('button', { name: '取消置顶：画风与画幅', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await manager.getByRole('button', { name: '取消置顶：画风与画幅', exact: true }).click();
  await expect(manager.getByRole('button', { name: '置顶记忆：画风与画幅', exact: true })).toHaveAttribute('aria-pressed', 'false');
});
