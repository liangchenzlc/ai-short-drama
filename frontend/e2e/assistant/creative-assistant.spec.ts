import { createHash } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';
import { fixture, root } from '../support/studio-fixture';
import { checkPrimaryButtonContrast } from '../support/button-contrast';
import { operationView } from '../support/assistant-operation';
import type { DirectorApproval, DirectorPlan, DirectorResult } from '../../src/types/assistant/director';

const time = '2026-10-06T12:00:00Z';
const assistantSurface = '/e2e/assistant/fixtures/assistant-presentation-fixture.html';

async function chooseAssistantModel(page: Page, label: string) {
  await page.getByRole('button', { name: '助手模型', exact: true }).click();
  await page.getByRole('menuitem', { name: /供应商乙/ }).click();
  await page.getByRole('menuitemradio').filter({ hasText: label }).click();
}

async function openAssistantFeedback(page: Page) {
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const trigger = panel.getByRole('button', { name: /^提示详情：/ });
  await expect(trigger).toBeVisible();
  if ((await trigger.getAttribute('aria-expanded')) !== 'true') await trigger.click();
  const details = panel.locator('.studio-feedback-details');
  await expect(details).toBeVisible();
  return details;
}

test('assistant model menu sends only the selected ID when names collide', async ({ page }, info) => {
  const state = await assistantFixture(page);
  await page.route('**/api/v1/agent/models', route => route.fulfill({ json: { items: [
    { id: '71', connection_id: '31', connection_name: '供应商甲', name: '对话模型', model_key: 'fixture-a', verified: true },
    { id: '72', connection_id: '32', connection_name: '供应商乙', name: '对话模型', model_key: 'fixture-b', verified: true },
  ], preferred_id: '71' } }));
  await page.goto(`${assistantSurface}?layout=standard`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const button = panel.getByRole('button', { name: '助手模型', exact: true });
  await button.click();
  await page.getByRole('menuitem', { name: /供应商乙/ }).click();
  const selected = page.getByRole('menuitemradio', { name: /对话模型.*fixture-b/ });
  await expect(selected).toBeVisible();
  await page.screenshot({ path: info.outputPath('assistant-model-menu.png'), animations: 'disabled' });
  await selected.click();
  await expect(button).toBeFocused();
  await panel.getByRole('textbox', { name: '给助手的消息' }).fill('继续梳理角色动机。');
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))?.body?.model_config_id).toBe('72');
});

for (const [layout, width, historySize] of [
  ['standard', 1280, 0], ['standard', 1440, 0], ['canvas', 1280, 0], ['canvas', 1440, 0], ['standard', 1440, 24],
] as const) {
  test(`slow-send shows one immediate message and no process copy in ${layout} at ${width}px${historySize ? ' with conversation history' : ''}`, async ({ page }, info) => {
    const state = await assistantFixture(page);
    state.messages['301'].push(...Array.from({ length: historySize }, (_, i) => ({ id: String(5000 + i), seq: i + 1,
      role: i % 2 ? 'assistant' : 'user', content: i % 2 ? `## 第 ${i} 段\n\n先推近。再切到**人物反应**。\n\n- 全景\n- 近景` : `讨论第 ${i} 段`,
      references: [], artifacts: [], created_at: time,
    })));
    state.delayNextSend(2_000);
    await page.setViewportSize({ width, height: 900 });
    await page.goto(layout === 'standard' ? `${assistantSurface}?layout=standard` : assistantSurface);
    const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
    const input = panel.getByRole('textbox', { name: '给助手的消息' });
    const log = panel.getByLabel('助手消息');
    const text = '第 3 集第 12 镜：把动作描述改得更克制。';
    await input.fill(text);
    await expect(panel.locator('.ai-assistant-field-mirror')).toHaveCount(0);
    const button = panel.getByRole('button', { name: '发送', exact: true });
    await expect(button).toBeEnabled();
    const inputNode = await input.elementHandle();
    const attachmentReads = () => state.calls.filter(call => call.path.endsWith('/301/attachments')).length;
    const readsBeforeSend = attachmentReads();
    const posted = page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/messages'));
    const elapsed = await button.evaluate(button => new Promise<number>(resolve => {
      const start = performance.now();
      const observer = new MutationObserver(() => {
        if (!document.querySelector('[data-assistant-local-message="pending"]')) return;
        observer.disconnect();
        resolve(performance.now() - start);
      });
      observer.observe(document.querySelector('.ai-assistant-log')!, { childList: true, subtree: true });
      button.click(); button.click();
    }));
    info.annotations.push({ type: 'pending-dom-ms', description: elapsed.toFixed(1) });
    expect(elapsed).toBeLessThanOrEqual(100);
    await expect(log.getByText(text, { exact: true })).toHaveCount(1);
    await expect(panel.locator('.studio-feedback-indicator')).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('pending.png') });
    // The durable snapshot can arrive before the POST acknowledgement.
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(log.locator(`[data-message-id="${1001 + historySize}"]`)).toBeVisible();
    await expect(log.getByText(text, { exact: true })).toHaveCount(1);
    await posted;
    await expect(log.locator('[data-assistant-local-message]')).toHaveCount(0);
    await expect(log.getByText(text, { exact: true })).toHaveCount(1);
    await expect(log).not.toContainText(/正在(?:保存|核对|继续生成|整理上下文|处理 \d+ 项|收尾|恢复连接)|已等待 \d+ 秒/);
    await expect(panel.locator('.studio-feedback-indicator')).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('settled.png') });
    expect(await input.evaluate((node, before) => node === before, inputNode)).toBe(true);
    expect(attachmentReads()).toBe(readsBeforeSend);
    const sent = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
    expect(sent).toHaveLength(1);
    expect(sent[0].body).not.toHaveProperty('director');
    expect(state.errors).toEqual([]);
  });
}

for (const layout of ['standard', 'canvas'] as const) for (const width of [1280, 1600]) {
  test(`director phase two reviews and recovers the same approval in ${layout} at ${width}px`, async ({ page }, info) => {
    test.setTimeout(75_000);
    page.setDefaultTimeout(9000);
    const state = await assistantFixture(page);
    state.messages['301'].push({ id: '1101', task_id: '501', seq: 1, role: 'user', content: '女主在站台发现钥匙，拍成六镜。',
      references: [], artifacts: [], created_at: time });
    state.beginReply();
    state.finishReply('这次先让观众看到她突然停住，第三镜再揭示钥匙。');
    Object.assign(state.tasks[0], { director: true, execution_target: layout === 'standard'
      ? { mode: 'standard', project_id: '10', workspace_id: '20', episode_id: '40' }
      : { mode: 'infinite_canvas', project_id: '10', canvas_id: 'canvas-key' } });
    const longPrompt = '候车厅阴天散射光，留住金属表面反光，随后沿女主下移的视线缓慢推进。'.repeat(9);
    const plan: DirectorPlan = {
      revision: '1', mode: 'manual', pending: false, skill: { id: 'director_reaction.v1', name: '对白反应', content_version: '1' },
      scene: { revision: '1', reference_ids: [], direction: '' }, proposal: null,
      references: [{ id: '60', name: '女主参考图', preview_url: '/director-reference.svg' }],
      models: [
        { id: '71', name: '测试视频模型', kind: 'video', revision: '2', reference_images: true, first_frame: true },
        { id: '72', name: '测试图片模型', kind: 'image', revision: '1', reference_images: false, first_frame: false },
      ],
      shots: ['建立站台', '女主突然停住', '长椅下的钥匙', '回头看往候车厅', '座位空了', '把钥匙握紧'].map((title, index) => ({
        id: String(21 + index), revision: '1', title, shot_size: index === 2 ? 'extreme_close_up' : 'close_up',
        action: '女主俯身，目光沿着长椅脚移动。', camera: '缓慢推近', duration_seconds: 5,
        reason: '先交代注意力落点，再把线索交给观众。', image_prompt: '候车厅，阴天，冷灰反光。', video_prompt: longPrompt,
        reference_ids: index === 2 ? ['60'] : [], inherit_scene_references: index !== 3 && index !== 5, first_frame_id: null,
        built: false, target_id: null, pending: false, error: null, results: [], steps: [], adopted_video: null,
      })),
    };
    const confirmations: { key: string; body: DirectorApproval }[] = [];
    const media = '/e2e/media/fixtures/asset-preview.mp4';
    const destination = (shot: number) => layout === 'standard' ? state.shots[shot - 1].id : `take-${shot}`;
    const result = (id: string, shot: number, failed: boolean, version = 1): DirectorResult => ({ generation_id: id, kind: 'video',
      version, revision: '1', status: failed ? 'failed' : 'succeeded', destination_id: destination(shot), adopted: false,
      can_redo: true, media_id: failed ? null : id, preview_url: failed ? null : `${media}?take=${id}`,
      duration_ms: failed ? null : 2000, error: failed ? '生成失败' : null });
    const original = { media_id: '90', destination_id: destination(2), preview_url: `${media}?take=90`, duration_ms: 2000 };
    const proposals: string[] = [];
    if (layout === 'standard') await page.route(`**/shots/${destination(2)}/videos?**`, route => route.fulfill({ json: {
      items: [original.media_id, '81'].map((id, index) => ({ id: String(900 + index), project_id: '10', shot_id: destination(2),
        media_id: id, is_current: index === 0, media: { id, mime_type: 'video/mp4', width: 320, height: 180, duration_ms: 2000 },
        url: `${media}?take=${id}`, record_id: index ? '810' : null, request_duration_ms: 5000 })), total: 2, offset: 0, limit: 20,
    } }));
    await page.route('**/director-reference.svg', route => route.fulfill({ contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 48"><rect width="64" height="48" fill="#3b5360"/><circle cx="32" cy="18" r="8" fill="#dfb18d"/><rect x="21" y="28" width="22" height="20" rx="6" fill="#84716a"/></svg>' }));
    let priorShot: DirectorPlan['shots'][number] | undefined;
    await page.route('**/api/v1/assistant/tasks/501/director**', async route => {
      const request = route.request();
      const suffix = new URL(request.url()).pathname.split('/director')[1];
      if (!suffix) {
        const lastEdit = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)?.body?.director_edit;
        if (lastEdit && !plan.proposal && !proposals.length) {
          plan.proposal = { id: '120', before: Object.fromEntries(plan.shots.map(shot => [shot.id, { ...shot }])), edits: lastEdit.shots.map(({ shot_id, revision }: { shot_id: string; revision: string }) => ({
            shot_id, revision, values: { ...plan.shots.find(shot => shot.id === shot_id)!, camera: '极慢推近' },
          })) };
          plan.revision = String(Number(plan.revision) + 1);
        }
        return route.fulfill({ json: plan });
      }
      const body = request.postDataJSON();
      plan.revision = String(Number(plan.revision) + 1);
      if (suffix === '/shot') {
        const shot = plan.shots.find(item => item.id === body.shot_id)!;
        priorShot = { ...shot };
        Object.assign(shot, body.values, { revision: String(Number(shot.revision) + 1) });
        plan.draft_undo = { id: '130', shots: [{ shot_id: shot.id, revision: shot.revision }] };
      } else if (suffix === '/scene') plan.scene = { ...body, revision: '2' };
      else if (suffix === '/proposal' && body.decision === 'undo') {
        expect(body.proposal_id).toBe('130');
        const shot = plan.shots.find(item => item.id === priorShot?.id)!;
        Object.assign(shot, priorShot, { revision: String(Number(shot.revision) + 1) });
        plan.draft_undo = null;
      } else if (suffix === '/proposal') {
        proposals.push(body.decision);
        if (body.decision === 'apply') {
          for (const edit of plan.proposal!.edits) {
            const shot = plan.shots.find(item => item.id === edit.shot_id)!;
            Object.assign(shot, edit.values, { revision: '2' });
          }
        }
        plan.proposal = null;
      } else if (suffix === '/build') {
        for (const item of body.shots) {
          const index = plan.shots.findIndex(shot => shot.id === item.shot_id);
          Object.assign(plan.shots[index], { built: true, target_id: destination(index + 1) });
        }
        plan.shots[1].adopted_video = original;
      } else if (suffix === '/approve') {
        confirmations.push({ key: request.headers()['idempotency-key'], body });
        if (confirmations.length === 1) {
          plan.shots[1].results.push(result('81', 2, false)); plan.shots[3].results.push(result('82', 4, true));
          return route.abort('timedout');
        }
        if (body.steps[0].redo_generation_id === '82') plan.shots[3].results.push(result('83', 4, false, 2));
        if (body.steps.some((step: { after_image_shot_id?: string }) => step.after_image_shot_id)) {
          plan.shots[5].steps = [{ kind: 'video', status: 'blocked', message: '前置图片生成失败，请重新确认' }];
        }
      } else if (suffix === '/adopt') {
        const shot = plan.shots.find(item => item.id === body.shot_id)!;
        const take = shot.results.find(item => item.generation_id === body.generation_id)!;
        take.adopted = true;
        shot.adopted_video = { media_id: take.media_id!, destination_id: take.destination_id, preview_url: take.preview_url, duration_ms: take.duration_ms };
      } else throw Error(`Unexpected director route ${suffix}`);
      return route.fulfill({ json: plan });
    });
    await page.setViewportSize({ width, height: 900 });
    await page.goto(layout === 'standard' ? `${root}/storyboard?assistant=open&episode=40` : `${assistantSurface}?layout=${layout}&director=1`, { waitUntil: 'domcontentloaded', timeout: 30000 });
    const card = page.getByRole('region', { name: '拍摄计划', exact: true });
    const third = card.getByRole('button', { name: /03.*长椅下的钥匙/ });
    await third.focus(); await third.press('Enter');
    await expect(third).toHaveAttribute('aria-expanded', 'true');
    const prompt = card.getByRole('textbox', { name: '视频提示词', exact: true });
    await expect(prompt).toHaveValue(longPrompt);
    const reference = card.getByRole('img', { name: '女主参考图', exact: true });
    await expect.poll(() => reference.evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    await prompt.scrollIntoViewIfNeeded();
    await expect(card.locator('.directorFooter')).toBeInViewport();
    await card.screenshot({ path: info.outputPath('shot-editor.png'), animations: 'disabled' });
    await prompt.fill('仅更新第三镜。');
    await card.getByRole('button', { name: '保存此镜' }).click();
    await expect(third).toBeFocused();
    await expect(prompt).toHaveValue('仅更新第三镜。');
    expect(plan.shots.filter(shot => shot.revision === '2').map(shot => shot.id)).toEqual(['23']);
    await third.press('Enter');
    await expect(prompt).not.toBeVisible();
    const undo = card.getByRole('button', { name: '撤销改镜' });
    await undo.click();
    await expect(undo).not.toBeVisible();
    expect(plan.shots[2].video_prompt).toBe(longPrompt);
    expect(plan.shots.filter(shot => shot.revision !== '1').map(shot => shot.id)).toEqual(['23']);
    if (layout === 'standard' && width === 1280) {
      const box = card.getByRole('checkbox', { name: '选择第 2 镜' });
      await box.check();
      const refine = page.getByRole('button', { name: '只优化所选镜头的提示词' });
      await expect(refine).toBeVisible();
      await page.getByRole('button', { name: '剧本创作', exact: true }).click();
      await expect(refine).toBeHidden();
      await page.getByRole('button', { name: '分镜制作', exact: true }).click();
      await expect(card).toBeVisible();
      if (await box.isChecked()) await box.uncheck();
    }
    for (const index of [2, 4]) {
      const box = card.getByRole('checkbox', { name: `选择第 ${index} 镜` });
      await box.focus(); await box.press('Space'); await expect(box).toBeChecked();
    }
    await card.getByRole('button', { name: '只建分镜', exact: true }).click();
    expect(confirmations).toHaveLength(0);
    await card.getByRole('button', { name: '生成 2 条视频', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '生成 2 条视频' });
    await expect(dialog).toContainText('02 · 测试视频模型'); await expect(dialog).toContainText('04 · 测试视频模型');
    await expect(dialog.getByLabel('生成清单')).not.toContainText('张图片');
    await page.screenshot({ path: info.outputPath('approval.png'), animations: 'disabled' });
    const confirm = dialog.getByRole('button', { name: '确认生成', exact: true });
    await confirm.evaluate(button => { button.click(); button.click(); });
    const recover = dialog.getByRole('button', { name: '核对原确认' });
    await expect(recover).toBeEnabled(); expect(confirmations).toHaveLength(1);
    await page.reload();
    await card.getByRole('button', { name: '核对原确认' }).click();
    await recover.click(); await expect(dialog).not.toBeVisible();
    expect(confirmations[1]).toEqual(confirmations[0]);
    expect(confirmations[1].body.mode).toBe('automatic');
    expect(confirmations[1].body.steps.map(shot => [shot.shot_id, shot.kind])).toEqual([['22', 'video'], ['24', 'video']]);
    const failed = card.getByRole('button', { name: /04.*回头看往候车厅.*失败/ });
    await failed.click();
    await expect(card.getByRole('button', { name: '重试', exact: true })).toBeVisible();
    await card.screenshot({ path: info.outputPath('failed-take.png'), animations: 'disabled' });
    await card.getByRole('button', { name: '重试', exact: true }).click();
    await page.getByRole('dialog', { name: '生成 1 条视频' }).getByRole('button', { name: '确认生成', exact: true }).click();
    await expect.poll(() => confirmations.length).toBe(3);
    expect(confirmations[2].body.steps.map(step => [step.shot_id, step.redo_generation_id])).toEqual([['24', '82']]);
    await page.reload();
    const play = card.getByRole('button', { name: '连播', exact: true });
    await play.click();
    const review = page.getByRole('dialog', { name: '拍摄计划 · 连播' });
    await expect(review.getByRole('button', { name: /03.*缺片/ })).toBeVisible();
    const player = review.getByRole('region', { name: '导演连播' });
    await expect(player.locator('video.is-active')).toHaveAttribute('src', /take=90/);
    await review.getByRole('button', { name: 'B 候选' }).click();
    await expect(player.locator('video.is-active')).toHaveAttribute('src', /take=81/);
    expect(plan.shots[1].adopted_video).toEqual(original);
    await expect(player.getByText('正在准备画面…')).not.toBeVisible();
    await page.screenshot({ path: info.outputPath('review.png'), animations: 'disabled' });
    if (layout === 'standard') {
      await review.getByRole('button', { name: '定位', exact: true }).click();
      const history = page.getByRole('dialog', { name: '视频生成记录' });
      const row = history.locator('article', { has: page.locator('video[src*="take=81"]') });
      await expect(row).toBeFocused();
      await expect(page).toHaveURL(new RegExp(`[?&]shot=${destination(2)}(?:&|$)`));
      await history.getByRole('button', { name: '关闭', exact: true }).last().click();
      await play.click();
    }
    await review.getByRole('button', { name: 'A 已采用' }).click();
    await expect(player.locator('video.is-active')).toHaveAttribute('src', /take=90/);
    await review.getByRole('button', { name: 'B 候选' }).click();
    await review.getByRole('button', { name: '采用 B' }).click();
    await expect(review).toContainText('只替换第 02 镜');
    await review.getByRole('button', { name: '确认采用' }).click();
    await expect.poll(() => plan.shots[1].adopted_video?.media_id).toBe('81');
    expect(plan.shots.filter(shot => shot.adopted_video).map(shot => shot.id)).toEqual(['22']);
    await page.keyboard.press('Escape');
    await expect(play).toBeFocused();
    {
      await card.getByText('本场参考 · 0', { exact: true }).click();
      const sceneRef = card.getByRole('combobox', { name: '本场参考图' });
      await sceneRef.press('ArrowDown'); await sceneRef.press('Enter'); await sceneRef.press('Escape');
      await card.getByRole('textbox', { name: '拍摄约束' }).fill('低饱和；镜头始终以目光为起点。');
      await card.getByRole('button', { name: '保存本场参考' }).click();
      await expect(card.getByText('本场参考 · 1', { exact: true })).toBeVisible();
      await card.getByText('本场参考 · 1', { exact: true }).click();
      if (layout === 'standard') {
        await card.getByRole('button', { name: '从工作区选镜' }).click();
        const second = page.locator(`[data-open-item="${destination(2)}"]`);
        const fourth = page.locator(`[data-open-item="${destination(4)}"]`);
        await second.focus(); await second.press('Space'); await fourth.click();
        await expect(fourth).toHaveAttribute('aria-pressed', 'true');
        await card.getByRole('button', { name: '修改工作区已选 2 镜' }).click();
        await second.click();
      } else {
        for (const index of [2, 4]) await card.getByRole('checkbox', { name: `选择第 ${index} 镜` }).check();
        await card.getByRole('button', { name: '镜头操作' }).click();
        await page.getByRole('menuitem', { name: '用助手修改所选镜头' }).click();
      }
      const composer = page.getByRole('textbox', { name: '给助手的消息' });
      const editScope = page.getByRole('group', { name: '定点修改' });
      await expect(editScope).toContainText('02'); await expect(editScope).toContainText('04');
      await composer.fill('这两镜慢一点。');
      await page.getByRole('button', { name: '发送', exact: true }).click();
      await expect.poll(() => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)?.body)
        .toMatchObject({ task_id: '501', director_edit: { prompts_only: false, shots: [{ shot_id: '22', revision: '1' }, { shot_id: '24', revision: '1' }] } });
      await expect(composer).toHaveValue('');
      const diff = card.getByRole('list', { name: '待审镜头差异' });
      await expect(diff).toContainText('极慢推近');
      await expect(diff.locator('ins').first()).toBeInViewport({ ratio: 1 });
      expect(await diff.locator('.directorProposal').first().evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
      expect(plan.shots[1].camera).toBe('缓慢推近'); expect(proposals).toHaveLength(0);
      await page.screenshot({ path: info.outputPath('proposal.png'), animations: 'disabled' });
      await page.reload();
      await expect(diff).toContainText('极慢推近');
      await card.getByRole('button', { name: '应用 2 镜' }).click();
      await expect(diff).not.toBeVisible();
      expect(plan.shots.filter(shot => shot.camera === '极慢推近').map(shot => shot.id)).toEqual(['22', '24']);
      expect(confirmations).toHaveLength(3);
      await card.getByRole('checkbox', { name: '选择第 6 镜' }).check();
      await card.getByRole('button', { name: '生成 1 条视频', exact: true }).click();
      const mixed = page.getByRole('dialog', { name: '生成 1 条视频' });
      await expect(mixed).toContainText('同时建立清单中尚未创建的分镜');
      await mixed.getByText('加生成一张关键帧（可选）', { exact: true }).click();
      await mixed.getByRole('combobox', { name: '本批新首帧' }).click();
      await page.getByText('05 · 座位空了', { exact: true }).click();
      const mixedDialog = page.getByRole('dialog', { name: '生成 1 张图片、1 条视频' });
      await mixedDialog.getByRole('checkbox', { name: '06' }).check();
      await expect(mixedDialog.getByLabel('生成清单')).toContainText('首帧用 05 的图片');
      await mixedDialog.getByRole('button', { name: '确认生成', exact: true }).click();
      await expect.poll(() => confirmations.length).toBe(4);
      expect(confirmations[3].body.steps).toMatchObject([{ shot_id: '25', kind: 'image' }, { shot_id: '26', kind: 'video', after_image_shot_id: '25' }]);
      await card.getByRole('button', { name: /06.*把钥匙握紧/ }).click();
      await expect(card.getByText('视频 · 前置图片生成失败，请重新确认')).toBeVisible();
      await card.screenshot({ path: info.outputPath('dependency-failed.png'), animations: 'disabled' });
      plan.references = [];
      plan.shots[3].first_frame_id = '60';
      plan.shots.push(...Array.from({ length: 10 }, (_, index) => ({ ...plan.shots[0], id: String(31 + index), title: `续镜 ${7 + index}` })));
      await page.reload();
      await expect(card.getByRole('button', { name: /拍摄计划 · 16 镜/ })).toBeVisible();
      await card.getByRole('button', { name: /04.*回头看往候车厅/ }).click();
      await expect(card.getByText('参考已失效', { exact: true })).toBeVisible();
      await expect(card.locator('.directorFooter')).toBeInViewport();
      await card.screenshot({ path: info.outputPath('sixteen-shots.png'), animations: 'disabled' });
    }
    expect(await card.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    expect(state.errors).toEqual([]);
  });
}

for (const existing of [false, true]) test(`空设置或设置草稿不阻止助手发送（已有会话：${existing}）`, async ({ page }) => {
  const state = await assistantFixture(page);
  if (!existing) state.conversations.splice(0);
  const settings = { workspace_id: '20', row_version: '1', origin: null, source_text: '', format: 'single',
    planned_episode_count: 1, target_episode_duration_seconds: null, aspect_ratio: '9:16', genre: '', visual_style: '', audience_gender: 'all', audience_age: 'young' };
  const writes: string[] = [];
  await page.route('**/workspaces/20/settings', route => {
    if (route.request().method() !== 'GET') writes.push(route.request().method());
    return route.fulfill({ json: settings });
  });
  await page.route('**/workspaces/20/episodes?**', route => route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100, episodes_version: '1' } }));
  await page.goto(`${root}/source?setup=open&assistant=open`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled();
  if (existing) await page.getByRole('radio', { name: '国风水墨' }).check();
  const text = '雨夜的候车厅里，她捡到一把钥匙。';
  await panel.getByRole('textbox', { name: '给助手的消息' }).fill(text);
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect(panel.locator('[data-message-id="1001"]')).toHaveText(text);
  const posts = state.calls.filter(call => call.method === 'POST');
  expect(posts.filter(call => call.path === '/global/conversations')).toHaveLength(existing ? 0 : 1);
  expect(posts.filter(call => call.path.endsWith('/messages')).map(call => call.body.content)).toEqual([text]);
  if (existing) await expect(page.getByRole('radio', { name: '国风水墨' })).toBeChecked();
  expect(writes).toEqual([]);
});

test('canvas director entry sends no empty request and starts without a Skill', async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.conversations.splice(0);
  await page.route('**/api/v1/assistant/tasks/501/director', route => route.fulfill({ json: null }));
  await page.goto(assistantSurface);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const start = panel.getByRole('button', { name: '导演执导' });
  const input = panel.getByRole('textbox', { name: '给助手的消息', exact: true });
  await start.click();
  await expect(start).toHaveAttribute('aria-pressed', 'true');
  await expect(input).toBeFocused();
  await expect(input).toHaveAttribute('placeholder', '粘贴剧本，然后发送');
  const sends = () => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends()).toHaveLength(0);
  await panel.screenshot({ path: info.outputPath('director-entry.png'), animations: 'disabled' });
  await input.fill('女主在站台发现钥匙，拆成六镜。');
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => sends().at(-1)?.body).toMatchObject({ director: true, new_task: true,
    execution_target: { mode: 'infinite_canvas', project_id: '10', canvas_id: 'canvas-key' } });
  expect(sends()[0].body).not.toHaveProperty('skills');
  expect(state.errors).toEqual([]);
});

const directorEpisode = (id: string, position: number, has_script = false) => ({
  id, workspace_id: '20', position, title: `车站 ${position}`, outline_excerpt: '',
  has_outline: false, has_script, has_storyboard: false, row_version: '1', shots_version: '1',
});

test('计划改为单集后仍在实际第 2 集，助手使用第 2 集作为新指令目标', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const state = await assistantFixture(page); state.conversations.splice(0);
  Object.assign(state.workspaceSettings, { origin: 'idea', format: 'series', planned_episode_count: 3 });
  const items = [directorEpisode('40', 1), directorEpisode('41', 2), directorEpisode('42', 3)];
  await page.route('**/workspaces/20/episodes?**', r => r.fulfill({ json: { items, total: 3, offset: 0, limit: 100, episodes_version: '1' } }));
  await page.route('**/workspaces/20/episodes/41', route => route.fulfill({ json: { ...items[1], outline: '', script: '' } }));
  await page.goto(`${root}/source?writing=script&episode=41&assistant=open`);
  await expect(page.getByRole('textbox', { name: '剧本正文', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '作品设置', exact: true }).click();
  await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeInViewport();
  expect(await page.locator('.writingSetupContent').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: info.outputPath('settings-1280-assistant.png'), animations: 'disabled' });
  await page.getByRole('radio', { name: '单集', exact: true }).check(); await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByRole('button', { name: '切换当前集' })).toContainText('第 02 集');
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('整理本集梗概'); await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => state.calls.find(r => r.method === 'POST' && r.path.endsWith('/messages'))?.body.active_subject)
    .toMatchObject({ workspace_id: '20', episode_id: '41', field: 'script' });
  expect(state.workspaceSettings.planned_episode_count).toBe(1);
});

for (const width of [1280, 1440]) test(`context suggestions prepare without sending and keep the selected episode at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const state = await assistantFixture(page);
  Object.assign(state.workspaceSettings, { origin: 'idea', format: 'series', planned_episode_count: 2 });
  const episodes = [directorEpisode('40', 1, true), directorEpisode('41', 2, true)];
  await page.route('**/workspaces/20/episodes?**', route => route.fulfill({ json: {
    items: episodes, total: 2, offset: 0, limit: 100, episodes_version: '2',
  } }));
  for (const episode of episodes) await page.route(`**/workspaces/20/episodes/${episode.id}`, route => route.fulfill({ json: {
    ...episode, outline: '', script: `01-01 夜 内 药房\n林夏说：第 ${episode.position} 集。`,
  } }));
  await page.goto(`${root}/source?writing=script&episode=40&assistant=open&conversation=301`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const input = panel.getByRole('textbox', { name: '给助手的消息', exact: true });
  const suggestions = panel.getByRole('group', { name: '建议下一步' });
  const send = panel.getByRole('button', { name: '发送', exact: true });
  const posts = () => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  await expect(page.getByRole('button', { name: /^(生成.*正文|重新生成)$/ })).toHaveCount(0);
  const screenplay = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await expect(screenplay).toContainText('林夏说');
  await screenplay.press('Control+Home');
  await screenplay.press('Shift+End');
  await expect(suggestions.getByRole('button', { name: '精简选中对白' })).toBeVisible();
  await expect(suggestions.getByRole('button', { name: '把第 1 集拆成分镜' })).toHaveCount(0);
  await expect(page.getByRole('toolbar', { name: '选区操作' }).getByRole('button', { name: '精简' })).toBeVisible();
  await screenplay.press('ArrowRight');
  await suggestions.getByRole('button', { name: '把第 1 集拆成分镜' }).click();
  await expect(input).toBeFocused();
  await expect(input).toHaveValue('把这一集拆成分镜。');
  expect(posts()).toHaveLength(0);
  const chip = panel.getByRole('button', { name: '移除素材第 1 集 · 正文' });
  await expect(chip).toBeVisible();
  await expect(chip).toHaveCSS('opacity', '1');
  await page.getByRole('button', { name: '切换当前集' }).click();
  await page.getByRole('menuitem', { name: '第 02 集 · 车站 2' }).click();
  await expect(suggestions.getByRole('button', { name: '把第 2 集拆成分镜' })).toBeVisible();
  await expect(chip).toBeVisible();
  await input.fill('只点评这集的节奏。');
  await page.screenshot({ path: info.outputPath('pinned-episode.png'), animations: 'disabled' });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await send.click();
  await expect.poll(() => posts()[0]?.body).toMatchObject({
    creative: true, content: '只点评这集的节奏。', active_subject: { episode_id: '41' },
    subject_selection: { subjects: [{ id: '40', episode_id: '40', field: 'script' }] },
  });
  expect(posts()[0].body).not.toHaveProperty('director');
  await expect(input).toHaveValue('');
  await expect(screenplay).toContainText('第 2 集');
  await screenplay.press('Control+Home');
  await screenplay.press('Shift+End');
  await suggestions.getByRole('button', { name: '精简选中对白' }).click();
  await panel.getByRole('button', { name: '移除素材第 2 集 · 选中正文' }).click();
  await input.fill('只点评当前页。');
  await send.click();
  await expect.poll(() => posts()[1]?.body).toMatchObject({ creative: true,
    subject_selection: { subjects: [], retain_keys: [] }, active_subject: { episode_id: '41' },
  });
  expect(posts()[1].body.active_subject).not.toHaveProperty('selection');
});

test('standard attachment menu pins current writing without changing the draft', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${root}/source?writing=script&episode=40&assistant=open&conversation=301`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('只点评这集的节奏。');
  await page.getByRole('button', { name: '添加附件', exact: true }).click();
  await expect(page.getByRole('menuitem', { name: /引用画布选中节点/ })).toHaveCount(0);
  await page.getByRole('menuitem', { name: '引用当前内容', exact: true }).click();
  await expect(page.getByRole('button', { name: '移除素材第 1 集 · 正文', exact: true })).toBeVisible();
  await expect(input).toHaveValue('只点评这集的节奏。');
  await expect(input).toBeFocused();
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  expect(state.calls.find(call => call.path === '/subjects/metadata')?.body.subjects).toMatchObject([
    { kind: 'episode', id: '40', field: 'script' },
  ]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('whole-script rewrite opens the exact archive and does not require adoption or a diff', async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.beginReply();
  state.startOperation();
  Object.assign(state.operations[0], {
    tool_name: 'workbench__apply_standard_patch',
    result_refs: [{ kind: 'episode', id: '40', project_id: '10', workspace_id: '20', row_version: '2',
      creative_change: { episode: 1, fields: ['script'], archive_id: '210' } }],
  });
  state.finishOperation();
  state.finishReply('重写完成。');
  const original = '原稿：药剂师收到明天的处方。';
  await page.route('**/projects/10/workspaces/20/episodes/40/script-revisions/210', route => route.fulfill({ json: {
    id: '210', episode_id: '40', before_version: '1', after_version: '2', source: 'assistant',
    before_content: original, after_content: '新稿：处方上是她的名字。', created_at: time,
  } }));
  await page.goto(`${root}/source?assistant=open&conversation=301`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  await expect(panel.getByText('已重写第 1 集正文，原稿已归档')).toBeVisible();
  await expect(panel.getByRole('button', { name: '撤销', exact: true })).toBeVisible();
  await expect(panel.getByRole('button', { name: /^(查看改动|采用)$/ })).toHaveCount(0);
  await panel.getByRole('button', { name: '查看原稿' }).click();
  const archive = page.getByRole('dialog', { name: '第 1 集正文 · 原稿' });
  await expect(archive.getByText(original)).toBeVisible();
  await expect(archive.getByText('新稿：处方上是她的名字。')).toHaveCount(0);
  await expect(archive).toHaveCSS('opacity', '1');
  await page.screenshot({ path: info.outputPath('script-archive.png'), animations: 'disabled' });
});

test('director uses a selected canvas script without asking for an episode', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.route('**/api/v1/assistant/tasks/501/director', route => route.fulfill({ json: null }));
  await page.goto(`${assistantSurface}?mentions=nodes&selectedNode=rain&script=rain`);
  await page.getByRole('button', { name: '导演执导' }).click();
  await expect.poll(() => state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))?.body)
    .toMatchObject({ director: true, execution_target: { mode: 'infinite_canvas', canvas_id: 'canvas-key' },
      subject_selection: { subjects: [{ kind: 'node', id: 'rain', source_id: 'canvas-key' }] } });
  await expect(page.getByRole('combobox', { name: '选择执导分集' })).toHaveCount(0);
});


test('queue cancel does not take the stop button off the running task', async ({ page }) => {
  const state = await assistantFixture(page);
  state.beginReply('正在创作的 A');
  state.queue('502', '排队中的 B');
  state.queue('503', '排队中的 C');
  state.messages['301'].push(...['502', '503'].map((id, index) => ({ id: `queued-${id}`, task_id: id,
    seq: index + 2, event_seq: index + 2, role: 'user', content: `第 ${index + 2} 条请求`, references: [], artifacts: [], created_at: time })));
  // The last send target and the actual running stop target need not match.
  state.tasks[1].interruptions.stop = false;
  await page.addInitScript(() => localStorage.setItem(
    'short-drama:user:9007199254740993:assistant-draft:v1:301',
    JSON.stringify({ version: 1, text: '下一个方向', skills: [], taskId: '502' }),
  ));
  await page.goto(`${assistantSurface}?layout=standard`);
  const main = page.locator('.ai-assistant-sender .ai-assistant-send');
  await expect(main).toHaveCount(1);
  await expect(main).toHaveAccessibleName('停止当前回复');
  await expect(main).toBeEnabled();
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.locator('.ai-assistant-queued')).toHaveCount(0);
  await expect(log).not.toContainText(/正在排队|排队中的 B|排队中的 C/);
  await log.locator('[data-message-id="queued-502"]').getByRole('button', { name: '取消排队：排队中的 B', exact: true }).press('Enter');
  await expect(page.getByRole('button', { name: '取消排队：排队中的 B', exact: true })).toHaveCount(0);
  await expect(main).toHaveAccessibleName('停止当前回复');
  await main.click();
  await expect(main).toHaveAccessibleName('发送');
  await expect(page.getByRole('button', { name: '取消排队：排队中的 C', exact: true })).toBeVisible();
  expect(state.calls.filter(call => call.path.endsWith('/control')).map(call => [call.path, call.body])).toEqual([
    ['/tasks/502/control', { kind: 'stop', queued_run_id: '902' }], ['/tasks/501/control', { kind: 'stop' }],
  ]);
});

test('a lost send response recovers with one read and does not overwrite a newer draft', async ({ page }) => {
  const state = await assistantFixture(page);
  state.abortNextSend();
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/messages/receipt', async route => { await held; return route.fallback(); });
  await page.goto(`${assistantSurface}?layout=standard`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await input.fill('已受理但响应丢失');
  const checking = page.waitForRequest('**/messages/receipt');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const query = await checking;
  try {
    await expect(page.locator('[data-assistant-local-message="pending"]')).toBeVisible();
    await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
    await input.fill('稍后发送的另外一条');
  } finally { release(); }
  await expect(page.locator('[data-assistant-local-message]')).toHaveCount(0);
  await expect(input).toHaveValue('稍后发送的另外一条');
  const sends = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends).toHaveLength(1);
  expect(query.method()).toBe('GET');
  expect(query.headers()['idempotency-key']).toBe(sends[0].key);
  expect(state.calls.filter(call => call.path.endsWith('/messages/receipt'))).toHaveLength(1);
  expect(state.errors).toEqual([]);
});

test('a definitive model rejection leaves a failed bubble and a reusable draft', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.route('**/messages', route => route.request().method() !== 'POST' ? route.fallback() : route.fulfill({
    status: 422, json: { error: { code: 'agent_model_unavailable', message: '文本模型已不可用，请选择其他模型后发送' } },
  }));
  await page.goto(`${assistantSurface}?layout=standard`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await input.fill('保留这条草稿');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const failed = page.locator('[data-assistant-local-message="failed"]');
  await expect(failed).toContainText('文本模型已不可用');
  await expect(failed.getByRole('button', { name: '重试', exact: true })).toBeEnabled();
  await input.fill('另一条新草稿');
  await failed.getByRole('button', { name: '收回', exact: true }).click();
  await expect(failed).toHaveCount(0);
  await expect(input).toHaveValue('保留这条草稿\n\n另一条新草稿');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  expect(state.calls.filter(call => call.path.endsWith('/messages/receipt'))).toHaveLength(0);
});

test('sending before attachments load shows one action and leaves the original draft untouched', async ({ page }) => {
  const state = await assistantFixture(page);
  let stalled = true;
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/assistant/conversations/301/attachments?**', async route => {
    if (stalled) await held;
    return route.fallback();
  });
  await page.goto(`${assistantSurface}?layout=standard`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  const send = page.getByRole('button', { name: '发送', exact: true });
  const writes = () => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  try {
    await input.fill('等引用可用再发送');
    await send.click();
    const details = await openAssistantFeedback(page);
    await expect(input).toHaveValue('等引用可用再发送');
    expect(writes()).toHaveLength(0);
    stalled = false;
    await details.getByRole('button', { name: '重新载入附件', exact: true }).click();
    await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '添加附件', exact: true })).toBeEnabled();
    await send.click();
    await expect(page.getByLabel('助手消息')).toContainText('等引用可用再发送');
    expect(writes()).toHaveLength(1);
  } finally { release(); }
});

for (const sendFirst of [true, false]) test(`missing receipt and pending history reconcile independently (send first: ${sendFirst})`, async ({ page }) => {
  const state = await assistantFixture(page);
  state.beginReply(); state.finishReply('上一轮的回复');
  state.messages['301'].unshift({ id: '1001', task_id: '501', seq: 0, role: 'user', content: '上一轮的讨论', references: [], artifacts: [], created_at: time });
  const historyBody = { kind: 'edit', row_version: '1', content: '保留的讨论修订' };
  const sendBody = { content: '保留的发送', new_task: true, model_config_id: '71' };
  const prefix = 'short-drama:user:9007199254740993:assistant-';
  const sendKey = `${prefix}pending-send:v1:301`;
  const historyKey = `${prefix}history:v1:301`;
  await page.addInitScript(({ sendKey, historyKey, historyBody, sendBody }) => {
    localStorage.setItem(sendKey, JSON.stringify({ version: 1, key: 'original-send', body: sendBody, draft: sendBody.content }));
    localStorage.setItem(historyKey, JSON.stringify({ version: 1, key: 'original-history', body: historyBody, messageId: '1001', pending: true }));
  }, { sendKey, historyKey, historyBody, sendBody });
  await page.goto(`${assistantSurface}?layout=standard`);
  const dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  const continueSend = page.getByRole('button', { name: '继续提交原消息', exact: true });
  const verifyHistory = dialog.getByRole('button', { name: '使用原请求核对', exact: true });
  const writes = () => state.calls.filter(call => call.method === 'POST' && /\/(messages|revisions)$/.test(call.path));
  await expect(verifyHistory).toBeEnabled();
  expect(writes()).toHaveLength(0);
  if (sendFirst) {
    await dialog.getByRole('button', { name: '关闭并保留', exact: true }).click();
    const details = await openAssistantFeedback(page);
    await details.getByRole('button', { name: '继续提交原消息', exact: true }).click();
    await expect(continueSend).toHaveCount(0);
    await page.getByRole('button', { name: '核对历史修订', exact: true }).click();
    await verifyHistory.click();
  } else {
    await verifyHistory.click();
    await expect(dialog).not.toBeVisible();
    const details = await openAssistantFeedback(page);
    await details.getByRole('button', { name: '继续提交原消息', exact: true }).click();
  }
  await expect(dialog).not.toBeVisible();
  await expect(continueSend).toHaveCount(0);
  await expect.poll(() => page.evaluate(keys => keys.map(key => localStorage.getItem(key)), [sendKey, historyKey])).toEqual([null, null]);
  expect(writes().find(call => call.key === 'original-send')?.body).toEqual(sendBody);
  expect(writes().find(call => call.key === 'original-history')?.body).toEqual(historyBody);
  expect(writes()).toHaveLength(2);
});

for (const [layout, width] of [['standard', 560], ['standard', 320], ['canvas', 360]] as const) test(`fresh ${layout} composer at ${width}px carries the chosen Skill and upload into the first message`, async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.conversations.splice(0);
  await page.setViewportSize(width === 560 ? { width: 1440, height: 900 } : { width: 1280, height: 660 });
  await page.route('**/api/v1/assistant/conversations/301/attachments/uploads', route => {
    expect(route.request().postData()).toContain('opening.md');
    const file = { id: '7001', kind: 'text', name: 'opening.md', mime_type: 'text/markdown', byte_size: 7,
      media_id: null, url: null, text_preview: 'opening', checksum_sha256: 'b'.repeat(64), pending: true, metadata: {} };
    state.attachments.push(file);
    return route.fulfill({ status: 201, json: file });
  });
  await page.goto(layout === 'standard' ? `${root}/source?assistant=open${width === 320 ? '&episode=40' : ''}` : assistantSurface);
  if (layout === 'standard') await page.getByRole('separator', { name: '调整助手宽度' }).press(width === 560 ? 'End' : 'Home');
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const input = panel.getByRole('textbox', { name: '给助手的消息' });
  const skills = panel.getByRole('button', { name: '选择 Skill', exact: true });
  const add = panel.getByRole('button', { name: '添加附件', exact: true });
  await expect(skills).toBeInViewport();
  await expect(add).toBeInViewport();
  await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeDisabled();
  await panel.getByRole('heading', { name: '你想创作什么？' }).click();
  if (width !== 560) {
    for (const label of [panel.locator('.assistantDirectorToggle span').last(), panel.getByRole('button', { name: '助手模型', exact: true }).locator(':scope > span').first()]) {
      await expect(label).toBeVisible();
      expect(await label.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    }
  }
  await panel.screenshot({ path: info.outputPath(`welcome-${layout}-${width}.png`), animations: 'disabled' });
  for (const control of [add, skills, panel.getByRole('button', { name: '助手模型', exact: true }), panel.getByRole('button', { name: '发送', exact: true })]) {
    await expect(control).toBeInViewport({ ratio: 1 });
  }
  expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await input.fill('保留我的故事设定');
  await skills.click();
  await page.getByRole('checkbox', { name: '人物连续性', exact: true }).check();
  await page.keyboard.press('Escape');
  await panel.getByRole('button', { name: '构思开场', exact: true }).click();
  await expect(input).toBeFocused();
  const draft = await input.inputValue();
  expect(draft).toContain('保留我的故事设定');
  expect(draft).toContain('/人物连续性');
  expect(draft).toContain('开场');
  await add.click();
  const picking = page.waitForEvent('filechooser');
  await page.getByRole('menuitem', { name: '文本', exact: true }).click();
  const chooser = await picking;
  expect(state.conversations).toHaveLength(0);
  await chooser.setFiles({ name: 'opening.md', mimeType: 'text/markdown', buffer: Buffer.from('opening') });
  await expect(panel.getByLabel('本次消息素材')).toContainText('opening.md');
  await expect(input).toHaveValue(draft);
  const send = panel.getByRole('button', { name: '发送', exact: true });
  await expect(send).toBeEnabled();
  await input.press('Enter');
  await expect(panel.locator('[data-message-id="1001"]')).toHaveText(draft.trim());
  const posts = state.calls.filter(call => call.method === 'POST');
  expect(posts.filter(call => call.path === '/global/conversations')).toHaveLength(1);
  expect(posts.filter(call => call.path.endsWith('/messages')).map(call => call.body)).toEqual([
    expect.objectContaining({ content: draft.trim(), model_config_id: '71', attachment_ids: ['7001'],
      skills: [{ id: state.skills[0].id, content_version: '1' }], new_task: true }),
  ]);
  await expect(panel.getByRole('button', { name: '构思开场' })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('first slash Skill survives a failed conversation creation and can be retried once', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations.splice(0);
  await page.route('**/assistant/global/conversations', route => route.request().method() === 'POST'
    ? route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '暂时无法创建对话' } } }) : route.fallback(), { times: 1 });
  await page.goto(assistantSurface);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await input.fill('润色对白 /人物');
  await page.getByText('人物连续性', { exact: true }).click();
  await expect(input).toHaveValue('润色对白 /人物连续性 ');
  await input.press('Enter');
  const failed = page.locator('[data-assistant-local-message="failed"]');
  await expect(failed).toBeVisible();
  await expect(input).toHaveValue('润色对白 /人物连续性 ');
  expect(state.conversations).toHaveLength(0);
  await failed.getByRole('button', { name: '重试' }).click();
  await expect(page.locator('[data-message-id="1001"]')).toHaveText('润色对白 /人物连续性');
  expect(state.conversations).toHaveLength(1);
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).map(call => call.body.skills))
    .toEqual([[{ id: state.skills[0].id, content_version: '1' }]]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a read-only empty assistant cannot start a conversation or attach files', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations.splice(0);
  await page.goto(`${assistantSurface}?layout=standard&readOnly`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  await expect(panel.getByRole('heading', { name: '还没有对话' })).toBeVisible();
  await expect(panel.getByRole('group', { name: '创作起点' })).toHaveCount(0);
  for (const name of ['添加附件', '选择 Skill', '发送', '新对话']) await expect(panel.getByRole('button', { name, exact: true })).toBeDisabled();
  await expect(panel.getByRole('textbox', { name: '给助手的消息' })).toBeDisabled();
  expect(state.conversations).toHaveLength(0); expect(state.unexpected).toEqual([]);
});

test('the first message is visible before the conversation has been created', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations[0].status = 'deleted';
  await page.route('**/assistant/global/conversations', async route => {
    if (route.request().method() === 'POST') await new Promise(resolve => setTimeout(resolve, 2_000));
    return route.fallback();
  });
  await page.goto(assistantSurface);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await input.fill('新对话的第一条消息');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const pending = page.locator('[data-assistant-local-message="pending"]');
  await expect(pending).toContainText('新对话的第一条消息', { timeout: 1_000 });
  await expect(input).toHaveValue('');
  await expect(pending).toHaveCount(0);
  await expect(page.locator('[data-message-id="1001"]')).toHaveText('新对话的第一条消息');
});

test('ordinary recovery is silent before and after refresh', async ({ page }) => {
  const state = await assistantFixture(page);
  const run = state.beginReply('');
  Object.assign(run, { recovery_states: [
    { scope_id: 'root', model_call_id: 'continued', kind: 'output_continuation' },
    { scope_id: 'child', model_call_id: 'summary', kind: 'context_compaction' },
  ] });
  await page.goto(`${assistantSurface}?layout=standard`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  await expect(panel.getByText('正在继续生成', { exact: true })).toHaveCount(0);
  await expect(panel.getByText('正在整理上下文', { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(panel.getByText('正在继续生成', { exact: true })).toHaveCount(0);
  state.finishReply('完整接续结果');
  state.emit('run.finished', { status: 'succeeded' });
  await expect(panel.getByText('正在继续生成', { exact: true })).toHaveCount(0);
  await expect(panel.getByText('正在整理上下文', { exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

async function expandAssistantProcesses(page: Page) {
  const summaries = page.getByRole('region', { name: '执行详情', exact: true }).locator('.assistant-process-summary');
  await expect(summaries.first()).toBeVisible();
  for (const summary of await summaries.all()) {
    if (await summary.getAttribute('aria-expanded') === 'false') await summary.click();
  }
}

test('Task5 corrupt recovery records can be reread and cleared while the copyable draft survives', async ({ page }, info) => {
  await assistantFixture(page);
  await page.addInitScript(() => {
    localStorage.setItem('short-drama:user:9007199254740993:assistant-pending-send:v1:301', '{broken');
    localStorage.setItem('short-drama:user:9007199254740993:assistant-pending-control:v1:301', '{broken');
    localStorage.setItem('short-drama:user:9007199254740993:assistant-draft:v1:301', JSON.stringify({ version: 1, text: '可复制的草稿', skills: [] }));
  });
  await page.goto(`${assistantSurface}?layout=standard`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await expect(input).toHaveValue('可复制的草稿');
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.screenshot({ path: info.outputPath(`recovery-${width}.png`) });
  }
  const details = await openAssistantFeedback(page);
  await details.getByRole('button', { name: '重新读取', exact: true }).click();
  await expect(details.getByRole('button', { name: '清理本机记录', exact: true })).toBeVisible();
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
  await expect(input).toHaveValue('可复制的草稿');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
});

test('Task5 accepted sends report local cleanup failure and recover without creating a second request', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.addInitScript(() => {
    const remove = Storage.prototype.removeItem;
    Storage.prototype.removeItem = function(key) {
      if (key.includes('assistant-pending-send') && !sessionStorage.getItem('allow-cleanup')) throw new Error('storage denied');
      return remove.call(this, key);
    };
  });
  await page.goto(`${assistantSurface}?layout=standard`);
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('确认一次');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const details = await openAssistantFeedback(page);
  await expect(details.getByText('请求已受理，请清理本机记录。', { exact: true })).toBeVisible();
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(details.getByText('本机记录清理失败，请允许浏览器存储后重试。', { exact: true })).toBeVisible();
  await page.evaluate(() => sessionStorage.setItem('allow-cleanup', '1'));
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(1);
});

test('Task5 pending control gives a nearby reason when selecting an at-mention material', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('正在处理');
  await page.addInitScript(() => localStorage.setItem('short-drama:user:9007199254740993:assistant-pending-control:v1:301', JSON.stringify({ version: 1, kind: 'control', targetId: '501', key: 'original-stop', body: { kind: 'stop' } })));
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('@林');
  await page.getByRole('menuitemcheckbox', { name: '林晚 素材', exact: true }).click();
  await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true }).getByText('停止操作的结果还未确认，请先核对这次操作，再添加素材。', { exact: true })).toBeVisible();
});

test('Task5 accepted controls clean a failed local removal without repeating the control', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('正在处理');
  await page.addInitScript(() => {
    const remove = Storage.prototype.removeItem;
    Storage.prototype.removeItem = function(key) {
      if (key.includes('assistant-pending-control') && !sessionStorage.getItem('allow-control-cleanup')) throw new Error('storage denied');
      return remove.call(this, key);
    };
  });
  await page.goto(`${root}/source?assistant=open`);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  const details = await openAssistantFeedback(page);
  await expect(details.getByText('操作已受理，本机记录清理失败；清理完成后才能继续。', { exact: true })).toBeVisible();
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(details.getByText('本机记录清理失败，请允许浏览器存储后重试。', { exact: true })).toBeVisible();
  await page.evaluate(() => sessionStorage.setItem('allow-control-cleanup', '1'));
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
  expect(state.calls.filter(call => call.path.endsWith('/control'))).toHaveLength(1);
});

test('Task5 interrupted text and safe failed-run message survive refresh with safe external links', async ({ page }) => {
  const state = await assistantFixture(page);
  const run = state.beginReply(''); Object.assign(run, { status: 'failed', error: { code: 'agent_checkpoint_corrupt', message: '运行记录无法恢复，请开启新任务。' } });
  state.messages['301'].push({ id: '5001', run_id: '901', seq: 1, event_seq: 2, role: 'assistant', kind: 'narration', interrupted: true, interruption_reason: 'failed', content: '完整保留的中断正文 [来源](https://example.test/story) [定位](#story)', references: [{ type: 'interrupted_response', turn_id: 'a' }], artifacts: [], created_at: time });
  state.messages['301'].push({ id: '5002', run_id: '901', seq: 2, event_seq: 3, role: 'assistant', kind: 'notice', content: '运行记录无法恢复，请开启新任务。', references: [], artifacts: [], created_at: time });
  await page.goto(`${assistantSurface}?layout=standard`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByText('回复因执行失败未写完', { exact: true })).toBeVisible();
  await expect(log).toContainText('完整保留的中断正文');
  await expect(log).toContainText('运行记录无法恢复，请开启新任务。');
  await expect(log.getByLabel('消息引用资料')).toHaveCount(0);
  await expect(log.getByRole('link', { name: '来源', exact: true })).toHaveAttribute('target', '_blank');
  await expect(log.getByRole('link', { name: '来源', exact: true })).toHaveAttribute('rel', 'noopener noreferrer');
  await expect(log.getByRole('link', { name: '定位', exact: true })).not.toHaveAttribute('target', '_blank');
  await page.reload(); await expect(log.getByText('回复因执行失败未写完', { exact: true })).toBeVisible();
  const delayed = state.delaySnapshot();
  state.emit('message.created', { id: '5003', role: 'assistant', seq: 3, kind: 'narration', interrupted: true, interruption_reason: 'server_interrupted', content: '增量中断正文', references: [{ type: 'interrupted_response', turn_id: 'b' }], text_parts: [{ turn_id: 'b', event_seq: 4, content: '增量中断正文' }] });
  try { await expect(log.getByText('增量中断正文', { exact: true })).toBeVisible(); await expect(log.getByText('服务中断，回复未写完', { exact: true })).toHaveCount(1); }
  finally { delayed.release(); }
});

test('wait counters and stopping chatter stay silent while queue cancel remains available', async ({ page }) => {
  const state = await assistantFixture(page);
  const run = state.beginReply('正在处理');
  Object.assign(run, { status: 'waiting_input', wait_summary: { pending_questions: 2, media_batches: 1, generation_tasks: 3, since: time, elapsed_seconds: 83, message: '等待 2 组回答及 1 批媒体（3 项生成任务）' }, stopping: true });
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: 1, resume_cursor: 0, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks: state.tasks, runs: [run, { ...run, id: '902', task_id: '502', status: 'queued', queue_position: 0, wait_summary: null, stopping: false, waiting_reason: '等待前序任务“保存分镜”完成' }], operations: [], inputs: [], trace_blocks: [], pending_questions: [], has_more_trace: false, trace_before_seq: null, has_more_tasks: false, has_more_operations: false } }));
  await page.goto(`${assistantSurface}?layout=standard`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByRole('button', { name: /^取消排队/ })).toHaveCount(1);
  for (const text of ['等待 2 组回答', '已等待 83 秒', '正在收尾', '排队位置']) await expect(log).not.toContainText(text);
});

test('Task5 rereading a storage failure protects a valid unknown original request', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.addInitScript(() => {
    const key = 'short-drama:user:9007199254740993:assistant-pending-send:v1:301';
    localStorage.setItem(key, JSON.stringify({ version: 1, key: 'original-unknown', draft: '原请求草稿', body: { content: '原请求草稿', model_config_id: '71', new_task: true } }));
    const get = Storage.prototype.getItem;
    Storage.prototype.getItem = function(item) {
      if (item === key && !get.call(sessionStorage, 'allow-read')) throw new Error('storage denied');
      return get.call(this, item);
    };
  });
  await page.goto(`${assistantSurface}?layout=standard`);
  const details = await openAssistantFeedback(page);
  await expect(details.getByRole('button', { name: '清理本机记录', exact: true })).toBeVisible();
  await page.evaluate(() => sessionStorage.setItem('allow-read', '1'));
  await details.getByRole('button', { name: '清理本机记录', exact: true }).click();
  await expect(details.getByRole('button', { name: '继续提交原消息', exact: true })).toBeVisible();
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('short-drama:user:9007199254740993:assistant-pending-send:v1:301')!).key)).toBe('original-unknown');
  await details.getByRole('button', { name: '继续提交原消息', exact: true }).click();
  await expect.poll(() => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).length).toBe(1);
  expect(state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!.key).toBe('original-unknown');
});

test('Task5 resync never blanks displayed text while the replacement snapshot is delayed', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('不能闪空的正文');
  await page.goto(`${root}/source?assistant=open`);
  const text = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(text).toHaveText('不能闪空的正文');
  const delayed = state.delaySnapshot();
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n');
  await delayed.requested;
  try { await expect(text).toHaveText('不能闪空的正文'); }
  finally { delayed.release(); }
  await expect.poll(() => state.cursors.filter(cursor => cursor === 0).length).toBeGreaterThanOrEqual(2);
  await expect(text).toHaveText('不能闪空的正文');
});

test('Task5 operation history fills gaps once, applies live tail updates and discovers missed completion after resync', async ({ page }) => {
  const state = await assistantFixture(page); const run = state.beginReply('');
  state.tasks.push({ ...state.tasks[0], id: '502', status: 'succeeded' });
  let watermark = 1;
  const operations = Array.from({ length: 230 }, (_, i) => ({ id: String(i + 1), task_id: i < 200 ? '501' : '502', run_id: '901', call_id: String(i + 1), tool_name: 'read_task_results', state_version: '1', plan_revision: '1', tool_version: '1', phase: 'tool_running', outcome: 'running', trace_visibility: i === 219 ? 'visible' : 'hidden', label: `尾页步骤${i + 1}`, result_refs: [], undo_receipts: [], error: null, created_at: time, finished_at: null }));
  const pages: string[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: watermark, resume_cursor: watermark, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks: state.tasks, runs: [run], operations: operations.slice(0, 200), inputs: [], trace_blocks: [], pending_questions: [], has_more_trace: false, trace_before_seq: null, has_more_tasks: false, has_more_operations: true } }));
  await page.route('**/api/v1/assistant/tasks/*/operations?**', route => {
    const url = new URL(route.request().url()); const taskId = url.pathname.split('/').at(-2)!; pages.push(taskId);
    const after = BigInt(url.searchParams.get('after_id') ?? '0');
    const remaining = operations.filter(op => op.task_id === taskId && BigInt(op.id) > after); const items = remaining.slice(0, 50);
    return route.fulfill({ json: { items, has_more: remaining.length > 50, next_after_id: remaining.length > 50 ? items.at(-1)!.id : null, snapshot_cursor: watermark } });
  });
  await page.goto(`${root}/source?assistant=open`);
  const row = page.locator('.assistant-trace-row').filter({ hasText: '尾页步骤220' });
  await expect(row).toContainText('执行中'); expect(pages).toHaveLength(2);
  watermark = state.emit('message.updated', {});
  const refresh = page.waitForResponse(response => response.url().includes('/global/conversations/301/state?'));
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated'))); await refresh;
  expect(pages).toHaveLength(2);
  Object.assign(operations[219], { state_version: '2', outcome: 'succeeded', phase: 'terminal' });
  watermark = state.emit('step.finished', { ...operations[219], operation_id: '220', trace_version: '2' });
  await expect(row).toContainText('已完成'); expect(pages).toHaveLength(2);
  operations.push({ ...operations[219], id: '231', call_id: '231', label: '断流期间完成的新步骤', trace_visibility: 'visible' });
  watermark++;
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n');
  await expect(page.locator('.assistant-trace-row').filter({ hasText: '断流期间完成的新步骤' })).toContainText('已完成');
  expect(pages).toHaveLength(4);
  operations.push({ ...operations[219], id: '232', call_id: '232', label: '手动恢复时补齐的新步骤', trace_visibility: 'visible' });
  watermark++;
  const details = await openAssistantFeedback(page);
  await details.getByRole('button', { name: '重新连接', exact: true }).click();
  await expect(page.locator('.assistant-trace-row').filter({ hasText: '手动恢复时补齐的新步骤' })).toContainText('已完成');
  expect(pages).toHaveLength(6);
});

const runtimeTraceBlock = (id: string, patch: Record<string, unknown> = {}) => ({
  block_id: id, block_version: '9007199254740993', run_id: '901', execution_scope_id: '701', parent_call_id: null,
  tool_call_id: id, subtask_id: null, operation_id: id, tool_name: 'read_skill_resource', kind: 'skill', source: 'assistant', trace_visibility: 'visible',
  status: 'succeeded', started_seq: Number(id), started_at: time, updated_at: time, finished_at: time, duration_ms: 32,
  action: typeof patch.title === 'string' ? patch.title : '读取创作方法', title: '读取创作方法', target: { kind: 'skill', id: '11', display_name: '节奏方法', version: '7', path: 'references/节奏.md', offset: 0, length: 4000 },
  channels: { input: { preview: '{"offset":0}', offset: 0, total_bytes: 12, truncated: false }, output: { preview: '本次实际片段', offset: 0, total_bytes: 18, truncated: false } }, resources: [], result_refs: [], ...patch,
});

for (const firstRole of ['user', 'assistant']) test(`Task5 prepend preserves expanded historical processes, sandbox details and the reading anchor when the latest page starts with ${firstRole}`, async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply(''); state.finishReply('已完成');
  state.messages['301'].splice(0, state.messages['301'].length, ...Array.from({ length: firstRole === 'assistant' ? 53 : 52 }, (_, index) => ({
    id: String(2000 + index), seq: index + 1, event_seq: index + 1,
    role: index % 2 ? 'assistant' : 'user', ...(index === 3 ? { run_id: '901' } : {}),
    content: `第 ${index + 1} 条历史讨论。${'保留人物动机与故事冲突。'.repeat(8)}`,
    references: [], artifacts: [], created_at: time,
  })));
  state.traceBlocks.push(runtimeTraceBlock('4', { kind: 'sandbox', action: '历史执行', started_seq: 4,
    target: { kind: 'command', id: '4', display_name: 'python' },
    channels: { stdout: { preview: '历史输出应保留', offset: 0, total_bytes: 21, truncated: false } } }));
  await page.goto(`${root}/source?assistant=open`);
  const log = page.getByLabel('助手消息', { exact: true });
  const process = log.getByRole('region', { name: '执行详情', exact: true });
  const summary = process.locator('.assistant-process-summary');
  await expect(summary).toHaveAttribute('aria-expanded', 'false'); await summary.click();
  const details = process.locator('.assistant-sandbox-activity');
  await details.locator('summary').click(); await expect(details).toHaveAttribute('open', '');
  await expect(details.getByText('历史输出应保留', { exact: true })).toBeVisible();
  await log.evaluate(node => { node.scrollTop = 0; node.dispatchEvent(new Event('scroll')); });
  const anchor = log.locator(`[data-message-id="${firstRole === 'assistant' ? '2003' : '2002'}"]`);
  const anchorBefore = (await anchor.boundingBox())!.y;
  await log.getByRole('button', { name: '载入更早', exact: true }).click();
  await expect(log.locator('[data-message-id="2000"]')).toHaveCount(1);
  await expect(summary).toHaveAttribute('aria-expanded', 'true');
  await expect(details).toHaveAttribute('open', '');
  await expect(details.getByText('历史输出应保留', { exact: true })).toBeVisible();
  expect(Math.abs((await anchor.boundingBox())!.y - anchorBefore)).toBeLessThanOrEqual(1);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('compact trace shows action target and status while keeping child reasoning and business results', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const state = await assistantFixture(page); state.beginReply('');
  state.traceBlocks.push(runtimeTraceBlock('201', { action: '查看 Skill', title: '查看 Skill · v7 / references/节奏.md' }),
    runtimeTraceBlock('202', { action: '查看 Skill', target: { kind: 'skill', id: '12', display_name: '对白方法', version: '9', path: 'scripts/dialogue.py' } }),
    runtimeTraceBlock('203', { kind: 'subtask', action: '执行子任务', tool_name: 'task', target: { kind: 'subtask', id: '203', display_name: '核对角色动机' } }),
    runtimeTraceBlock('204', { kind: 'reasoning', parent_call_id: '203', execution_scope_id: '702', title: '思考', target: { kind: 'model', id: '204', display_name: '文本模型' }, channels: { reasoning: { preview: '实际公开思考：角色需要动机。', offset: 0, total_bytes: 42, truncated: false } } }),
    runtimeTraceBlock('205', { kind: 'sandbox', action: '执行代码', tool_name: 'execute', target: { kind: 'command', id: '205', display_name: 'python scripts/dialogue.py --secret hidden' }, channels: { stdout: { preview: '内部日志不应展示', offset: 0, total_bytes: 27, truncated: false } } }));
  await page.goto(`${root}/source?assistant=open`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log).toBeVisible({ timeout: 15000 });
  await expandAssistantProcesses(page);
  await expect(log.getByText('查看 Skill《节奏方法》', { exact: true })).toBeVisible();
  await expect(log.getByText('查看 Skill《对白方法》', { exact: true })).toBeVisible();
  await expect(log.locator('.assistant-trace-row')).toHaveCount(4);
  await expect(log).not.toContainText('版本 7'); await expect(log).not.toContainText('references/节奏.md');
  await expect(log.getByText('内部日志不应展示', { exact: true })).toBeHidden();
  await log.locator('.assistant-sandbox-activity summary').click();
  await expect(log.getByText('内部日志不应展示', { exact: true })).toBeVisible(); await expect(log).not.toContainText('--secret');
  await expect(log.getByText('参数', { exact: true })).toHaveCount(0); await expect(log.getByText('结果', { exact: true })).toHaveCount(0);
  await expect(log.getByRole('button', { name: /查看冻结|读取完整归档/ })).toHaveCount(0);
  const child = log.getByLabel('子任务轨迹', { exact: true });
  await expect(child.getByText('实际公开思考：角色需要动机。', { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath('compact-trace-desktop.png') });
  await page.reload(); await expandAssistantProcesses(page); await expect(log.getByText('查看 Skill《节奏方法》', { exact: true })).toHaveCount(1);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

const choiceFields = () => [
  { key: 'direction', label: '选择反转方向', type: 'single_select', required: true, placeholder: null, options: [{ value: 'warm', label: '温情反转', recommended: true, description: '保留人物关系的温度' }, { value: 'dark', label: '惊悚反转', recommended: false }] },
  { key: 'mood', label: '选择画面氛围', type: 'multi_select', required: true, placeholder: null, options: [{ value: 'rain', label: '雨夜', recommended: true }, { value: 'shadow', label: '暗影', recommended: true }, { value: 'bright', label: '明亮', recommended: false }] },
  { key: 'ending', label: '选择结尾', type: 'single_select', required: true, placeholder: null, options: [{ value: 'open', label: '开放结尾', recommended: true }, { value: 'closed', label: '完整收束', recommended: false }] },
];

test('docked questions retain single multi other and question switching across refresh then disappear after answers', async ({ page }, info) => {
  const state = await assistantFixture(page); state.beginReply(''); Object.assign(state.tasks[0], { status: 'waiting_input', phase: 'waiting_input' });
  const question = (id: string, fields = choiceFields()) => ({ operation_id: id, run_id: '901', scope_id: id, parent_tool_call_id: '203', question_version: '9007199254740993', status: 'pending', can_answer: true, answer_message_id: null, answered_at: null, request: { title: `子任务问题${id}`, question: '请确认创作方向', allow_skip: true, fields } });
  state.pendingQuestions.push(question('211'), question('212', choiceFields().slice(0, 1)));
  const answers: { key: string | undefined; body: any }[] = []; let lost = true;
  await page.route('**/api/v1/assistant/operations/*/answer', async route => {
    const id = new URL(route.request().url()).pathname.split('/').at(-2)!; const item = state.pendingQuestions.find(item => item.operation_id === id)!;
    const body = route.request().postDataJSON(); answers.push({ key: route.request().headers()['idempotency-key'], body });
    item.status = body.outcome; item.can_answer = false; item.answer_message_id = '6001';
    if (lost) { lost = false; return route.abort('failed'); }
    return route.fulfill({ json: { operation_id: id, answer_message_id: '6001', run_id: '901', cursor: 1 } });
  });
  await page.goto(`${root}/source?assistant=open`);
  const dock = page.getByRole('complementary', { name: '待答问题', exact: true });
  const first = dock.getByRole('region', { name: '子任务问题211', exact: true });
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByRole('region', { name: '子任务问题211', exact: true })).toHaveCount(0);
  await expect(page.locator('.ai-assistant-task-context')).toHaveCount(0);
  await expect(first.getByRole('radio', { name: '温情反转', exact: true })).not.toBeChecked();
  await first.getByRole('radio', { name: '惊悚反转', exact: true }).check();
  await first.getByRole('button', { name: '下一题', exact: true }).click();
  await first.getByRole('checkbox', { name: '雨夜', exact: true }).check(); await first.getByRole('checkbox', { name: '暗影', exact: true }).check();
  await first.getByRole('checkbox', { name: '其他', exact: true }).check(); await first.getByRole('textbox', { name: '选择画面氛围：其他回答', exact: true }).fill('铜钥匙🙂');
  await first.getByRole('button', { name: '上一题', exact: true }).click(); await expect(first.getByRole('radio', { name: '惊悚反转', exact: true })).toBeChecked();
  await first.getByRole('button', { name: '下一题', exact: true }).click(); await first.getByRole('button', { name: '下一题', exact: true }).click();
  await first.getByRole('radio', { name: '开放结尾', exact: true }).check();
  await page.reload(); await expect(first).toContainText('3 / 3'); await expect(first.getByRole('radio', { name: '开放结尾', exact: true })).toBeChecked();
  await first.getByRole('button', { name: '上一题', exact: true }).click(); await expect(first.getByRole('checkbox', { name: '暗影', exact: true })).toBeChecked(); await expect(first.getByRole('textbox')).toHaveValue('铜钥匙🙂');
  for (const viewport of [{ width: 1280, height: 720 }, { width: 1440, height: 900 }]) {
    await page.setViewportSize(viewport);
    const before = (await dock.boundingBox())!; await log.evaluate(node => { node.scrollTop = 0; });
    expect(Math.abs((await dock.boundingBox())!.y - before.y)).toBeLessThanOrEqual(1);
    const sender = (await page.locator('.ai-assistant-sender').boundingBox())!;
    expect(before.y + before.height).toBeLessThanOrEqual(sender.y);
    expect(sender.y + sender.height).toBeLessThanOrEqual(viewport.height);
    await page.screenshot({ path: info.outputPath(`docked-questions-${viewport.width}.png`) });
  }
  await dock.getByRole('button', { name: '问题组 2', exact: true }).click();
  const second = dock.getByRole('region', { name: '子任务问题212', exact: true });
  await second.getByRole('radio', { name: '其他', exact: true }).check(); await second.getByRole('textbox').fill('保留第二组草稿');
  await dock.getByRole('button', { name: '问题组 1', exact: true }).click();
  await first.getByRole('button', { name: '下一题', exact: true }).click(); await first.getByRole('button', { name: '提交回答', exact: true }).click();
  await expect(first).toHaveCount(0); await expect(second.getByRole('textbox')).toHaveValue('保留第二组草稿');
  expect(answers[0].body).toEqual({ question_version: '9007199254740993', outcome: 'answered', values: { direction: 'dark', mood: ['rain', 'shadow', '铜钥匙🙂'], ending: 'open' }, additional_text: '' });
  expect(answers[0].key).toBeTruthy();
  await second.getByRole('button', { name: '跳过', exact: true }).click(); await expect(dock).toHaveCount(0);
  await page.reload(); await expect(dock).toHaveCount(0);
  expect(answers[1].body).toEqual({ question_version: '9007199254740993', outcome: 'skipped', values: {}, additional_text: '' });
  state.pendingQuestions.push(question('213', choiceFields().slice(0, 1))); await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  const third = dock.getByRole('region', { name: '子任务问题213', exact: true }); await expect(third).toBeVisible();
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(third.getByRole('button', { name: '提交回答', exact: true })).toBeDisabled(); expect(answers).toHaveLength(2);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('uncertain docked answers retain their exact request across refresh and conflicts keep other text', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('');
  const item = { operation_id: '211', run_id: '901', scope_id: '701', parent_tool_call_id: null, question_version: '7', status: 'pending', can_answer: true, answer_message_id: null, answered_at: null, request: { title: '核对创作方向', question: '请选择方向', allow_skip: false, fields: choiceFields().slice(0, 1) } };
  state.pendingQuestions.push(item);
  const attempts: { key: string; body: any }[] = [];
  await page.route('**/api/v1/assistant/operations/211/answer', route => {
    attempts.push({ key: route.request().headers()['idempotency-key'], body: route.request().postDataJSON() });
    if (attempts.length === 1) return route.abort('failed');
    return route.fulfill({ status: 409, json: { error: { code: 'conflict', message: '问题已处理' } } });
  });
  await page.goto(`${root}/source?assistant=open`); const card = page.getByRole('region', { name: '核对创作方向', exact: true });
  await expect(card.locator('.assistant-question-head strong')).toHaveText('选择反转方向');
  await expect(card.locator('.assistant-question-context')).toHaveText('请选择方向');
  await expect(card.getByRole('radio', { name: '温情反转', exact: true })).not.toBeChecked();
  await card.getByRole('radio', { name: '其他', exact: true }).check(); await card.getByRole('textbox').fill('保留雨夜草稿'); await card.getByRole('button', { name: '提交回答', exact: true }).click();
  await expect(card.getByRole('button', { name: '重试原回答', exact: true })).toBeEnabled();
  await page.reload(); await expect(card.getByRole('textbox')).toHaveValue('保留雨夜草稿');
  await card.getByRole('button', { name: '重试原回答', exact: true }).click();
  await expect(card).toContainText('回答草稿已保留'); await expect(card.getByRole('textbox')).toHaveValue('保留雨夜草稿');
  expect(attempts).toHaveLength(2); expect(attempts[1]).toEqual(attempts[0]);
  await expect(card.getByRole('button', { name: '跳过', exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('docked answer retry unlocks when a later status check confirms the original question is answerable', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('');
  state.pendingQuestions.push({ operation_id: '211', run_id: '901', scope_id: '701', parent_tool_call_id: null, question_version: '7', status: 'pending', can_answer: true, answer_message_id: null, answered_at: null, request: { title: '核对网络恢复', question: '请选择方向', allow_skip: false, fields: choiceFields().slice(0, 1) } });
  let unavailable = false;
  const attempts: { key: string; body: any }[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => unavailable ? route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '暂时无法读取' } } }) : route.fallback());
  await page.route('**/api/v1/assistant/operations/211', route => route.fulfill({ json: { result: null, error: null } }));
  await page.route('**/api/v1/assistant/operations/211/answer', route => {
    attempts.push({ key: route.request().headers()['idempotency-key'], body: route.request().postDataJSON() });
    if (attempts.length === 1) { unavailable = true; return route.abort('failed'); }
    state.pendingQuestions[0].status = 'answered'; state.pendingQuestions[0].can_answer = false;
    return route.fulfill({ json: { operation_id: '211', answer_message_id: '6001', run_id: '901', cursor: 1 } });
  });
  await page.goto(`${root}/source?assistant=open`);
  const card = page.getByRole('region', { name: '核对网络恢复', exact: true });
  await card.getByRole('radio', { name: '其他', exact: true }).check(); await card.getByRole('textbox').fill('网络恢复后保留原回答');
  await card.getByRole('button', { name: '提交回答', exact: true }).click();
  await expect(card).toContainText('回答结果尚不能确认');
  await expect(card.getByRole('button', { name: '重试原回答', exact: true })).toHaveCount(0);
  unavailable = false;
  await card.getByRole('button', { name: '核对回答状态', exact: true }).click();
  await expect(card).toContainText('可使用原请求重试');
  await card.getByRole('button', { name: '重试原回答', exact: true }).click();
  await expect(card).toHaveCount(0); expect(attempts).toHaveLength(2); expect(attempts[1]).toEqual(attempts[0]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('image settings slow read shows one honest wait status and clears when the read finishes', async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.beginReply();
  const settingsRead = runtimeTraceBlock('201', {
    kind: 'tool', tool_name: 'workbench__read_standard_workspace', action: '读取工作台内容',
    target: { kind: 'image_generation_settings', id: '10', display_name: '测试项目' },
    status: 'running', block_version: '1', finished_at: null,
  });
  state.traceBlocks.push(settingsRead);
  await page.clock.install();
  await page.goto(`${assistantSurface}?layout=standard`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByRole('button', { name: '执行详情', exact: true })).toBeVisible();
  const wait = log.getByText('正在核对图片设置，尚未提交生图', { exact: true });
  await expect(wait).toHaveCount(0);
  await page.clock.fastForward(8_100);
  await expect(wait).toHaveCount(1);
  const screenshot = info.outputPath('single-settings-wait.png');
  await log.screenshot({ path: screenshot });
  await info.attach('single-settings-wait', { path: screenshot, contentType: 'image/png' });
  Object.assign(settingsRead, { status: 'succeeded', block_version: '2', finished_at: time });
  state.emit('trace.block', settingsRead);
  await page.clock.runFor(2_000);
  await expect(wait).toHaveCount(0);
  expect(state.calls.filter(call => call.method !== 'GET')).toHaveLength(0);
  expect(state.errors).toEqual([]);
});

test('live trace burst preserves the reading anchor and groups 57 reads outside the reply', async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.beginReply();
  state.messages['301'].push(...Array.from({ length: 16 }, (_, i) => ({
    id: String(1000 + i), seq: i + 1, event_seq: i + 1, role: 'user',
    content: `此前的创作讨论 ${i + 1}：` + '保留上下文。'.repeat(15),
    references: [], artifacts: [], created_at: time,
  })));
  const log = page.getByLabel('助手消息', { exact: true });
  await page.goto(`${assistantSurface}?layout=standard`);
  await expect.poll(() => state.cursors.length).toBeGreaterThan(0);
  await expect(log.getByText(/此前的创作讨论 16：/)).toBeAttached();
  await log.evaluate(node => { node.scrollTop = 48; node.dispatchEvent(new Event('scroll')); });
  for (let read = 0; read < 57; read++) {
    for (let version = 1; version <= 11; version++) {
      state.emit('trace.block', runtimeTraceBlock(String(201 + read), {
        kind: 'tool', tool_name: 'workbench__read_standard_workspace', action: '读取工作台内容',
        target: { kind: 'project', id: '10', display_name: '测试项目' },
        block_version: String(version), status: version < 11 ? 'running' : 'succeeded',
      }));
    }
  }
  state.emit('trace.block', runtimeTraceBlock('300', {
    kind: 'tool', tool_name: 'workbench__apply_standard_patch', action: '保存到正文', status: 'failed',
    error: { code: 'invalid_tool_arguments', message: 'input_value=不应上屏的原始参数' },
  }));
  state.emit('trace.block', runtimeTraceBlock('301', {
    kind: 'tool', tool_name: 'workbench__apply_standard_patch', action: '保存到正文', status: 'succeeded',
  }));
  for (let version = 1; version < 10; version++) {
    state.emit('trace.block', runtimeTraceBlock('302', { kind: 'tool', action: '完成检查', block_version: String(version) }));
  }
  await expect(log.locator('.ai-assistant-agent-turn > div').getByText('保存到正文《节奏方法》', { exact: true })).toHaveCount(1);
  expect(await log.evaluate(node => node.scrollTop)).toBe(48);
  await expect(page.getByRole('button', { name: '查看最新消息' })).toHaveCount(0);
  const details = log.getByRole('button', { name: '执行详情', exact: true });
  await expect(details).toHaveAttribute('aria-expanded', 'true');
  await expect(log.getByText('读取工作台内容 · 57 次', { exact: true })).toHaveCount(1);
  await expect(log.getByText('读取工作台内容《测试项目》', { exact: true })).toHaveCount(0);
  await expect(log.getByText('这一步的内容格式有误，没有保存。')).toHaveCount(1);
  await expect(log).not.toContainText('input_value=');
  const screenshot = info.outputPath('grouped-workbench-reads.png');
  await log.screenshot({ path: screenshot });
  await info.attach('grouped-workbench-reads', { path: screenshot, contentType: 'image/png' });
  expect(state.errors).toEqual([]);
});

test('image receipts distinguish submission, saved candidates, adoption and verification', async ({ page }, info) => {
  const state = await assistantFixture(page);
  state.beginReply();
  state.startOperation();
  Object.assign(state.operations[0], {
    tool_name: 'workbench__submit_generation_batch', outcome: 'succeeded', phase: 'terminal',
    label: '生成媒体', state_version: '2', finished_at: time,
    result_refs: [{ kind: 'generation', id: '601' }],
  });
  await page.goto(`${assistantSurface}?layout=standard`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByText('已提交', { exact: true })).toBeVisible();
  const wait = { ...state.operations[0], id: '802', tool_name: 'runtime__wait_generation', label: '生成结果', result_refs: [] };
  state.operations.push(wait);
  const ref = { kind: 'generation', id: '601', image_group_id: '6201' };
  async function receive(status: string, generated_count: number, adopted: boolean) {
    wait.result_refs = [{ ...ref, status, generated_count, adopted }];
    wait.state_version = String(Number(wait.state_version) + 1);
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  }
  await receive('needs_review', 0, false);
  await expect(log.getByText('结果待核实', { exact: true })).toBeVisible();
  await expect(log.getByText('请查看原生成任务，无需重新提交。')).toBeVisible();
  await receive('partial', 1, false);
  await expect(log.getByText('部分完成', { exact: true })).toBeVisible();
  await expect(log.getByText('已保存 1 张图片，未设为主图')).toBeVisible();
  await receive('adopted', 2, true);
  await expect(log.getByText('已保存 2 张图片，已设为主图')).toBeVisible();
  await log.screenshot({ path: info.outputPath('image-delivery-receipt.png') });
  expect(state.calls.filter(call => call.method !== 'GET')).toHaveLength(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 trace history pages and reconnect replay keep one byte-accurate reasoning block', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const state = await assistantFixture(page); state.beginReply(''); state.tracePaging.more = true; state.tracePaging.before = 201;
  state.traceBlocks.push(...Array.from({ length: 49 }, (_, index) => runtimeTraceBlock(String(201 + index), { kind: 'tool', title: `读取目标 ${index + 1}` })));
  const reasoning = runtimeTraceBlock('250', { kind: 'reasoning', title: '思考', status: 'running', block_version: '1', finished_at: null, target: { kind: 'model', id: '250', display_name: '文本模型' }, channels: { reasoning: { preview: '雨🙂', offset: 0, total_bytes: 7, truncated: false } } }); state.traceBlocks.push(reasoning);
  let pages = 0;
  await page.route('**/api/v1/assistant/conversations/301/runs/901/trace?**', route => {
    expect(new URL(route.request().url()).searchParams.get('before_seq')).toBe('201'); pages++;
    return route.fulfill({ json: { items: [runtimeTraceBlock('150', { title: '最早的目标记录' })], has_more: false, next_before_seq: null, snapshot_cursor: 1 } });
  });
  await page.goto(`${root}/source?assistant=open`); const log = page.getByLabel('助手消息', { exact: true });
  await log.getByRole('button', { name: '载入更早', exact: true }).click(); await expandAssistantProcesses(page);
  await expect(log.getByText('最早的目标记录《节奏方法》', { exact: true })).toBeVisible(); expect(pages).toBe(1);
  const thinking = log.locator('summary').filter({ hasText: /^思考$/ }); await expect(log.getByText('雨🙂', { exact: true })).toBeVisible();
  await expect.poll(() => state.cursors.length).toBeGreaterThan(0);
  const chunk = '🙂'.repeat(2048);
  const fullText = `雨🙂${chunk}${chunk}`;
  const payloads = [7, 7 + Buffer.byteLength(chunk)].map(offset => ({ block_id: '250', block_version: '2', execution_scope_id: '701', parent_call_id: null, source: 'assistant', channel: 'reasoning', offset, delta: chunk }));
  const channel = { preview: '', offset: 0, total_bytes: Buffer.byteLength(fullText), truncated: false };
  const metadata = { ...reasoning, block_version: '2', channels: { reasoning: channel } };
  const frame = (seq: number, event_type: string, payload: unknown) => `data: ${JSON.stringify({ seq, event_type, run_id: '901', payload, created_at: time })}\n\n`;
  const frames = payloads.map((payload, index) => frame(index + 2, 'trace.delta', payload));
  // Keep the earlier snapshot watermark until the live deltas and block update are verified.
  state.nextStream(frames[0] + frames.join('') + frame(4, 'trace.block', metadata));
  const reasoningText = log.locator('.assistant-reasoning-block pre');
  await expect(reasoningText).toBeVisible(); await expect(reasoningText).toHaveText(fullText);
  await expect(thinking).toHaveCount(1);
  Object.assign(reasoning, { ...metadata, channels: { reasoning: { ...channel, preview: fullText } } });
  for (const payload of payloads) state.emit('trace.delta', payload);
  state.emit('trace.block', metadata);
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n'); await expect.poll(() => state.cursors.filter(value => value === 0).length).toBeGreaterThanOrEqual(2);
  await page.reload(); await expect(reasoningText).toBeVisible(); await expect(reasoningText).toHaveText(fullText);
  expect(state.calls.filter(call => call.method !== 'GET')).toHaveLength(0); expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('助手刷新恢复输入，发送不再携带媒体数量配置', async ({ page }) => {
  const state = await assistantFixture(page); await page.goto(`${root}/source?assistant=open`);
  await expect(page.getByRole('button', { name: '媒体数量', exact: true })).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true }); await input.fill('讨论角色动机'); await page.reload(); await page.getByRole('button', { name: '发送', exact: true }).click(); await expect(input).toHaveValue('');
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)!.body).not.toHaveProperty('media_limits');
  await input.fill('补充角色关系'); await page.getByRole('button', { name: '发送', exact: true }).click(); await expect(input).toHaveValue('');
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)!.body).not.toHaveProperty('media_limits');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 fix1 trace history keeps per-run cursors and discovers runs beyond twenty tasks', async ({ page }) => {
  const state = await assistantFixture(page); const sampleRun = state.beginReply(''); const sampleTask = state.tasks[0];
  state.tasks.splice(0, 1, ...Array.from({ length: 21 }, (_, index) => ({ ...sampleTask, id: String(501 + index), status: 'succeeded' })));
  const runs = ['899', '900', '901'].map((id, index) => ({ ...sampleRun, id, task_id: ['501', '520', '521'][index], status: 'succeeded' }));
  const blocks = Array.from({ length: 305 }, (_, index) => runtimeTraceBlock(String(index + 1), { run_id: index < 55 ? '899' : index < 155 ? '900' : '901', title: `分页轨迹 ${index + 1}` }));
  const traceRequests: { run: string; before: number | null }[] = []; const taskRequests: (string | null)[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => {
    const before = new URL(route.request().url()).searchParams.get('before_task_id'); taskRequests.push(before);
    const tasks = state.tasks.filter(item => !before || BigInt(item.id) < BigInt(before)).slice(-20);
    return route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: 1, resume_cursor: 0, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks, runs: runs.filter(run => tasks.some(task => task.id === run.task_id)), operations: [], inputs: [], trace_blocks: blocks.slice(-50), pending_questions: [], has_more_trace: true, trace_before_seq: 256, has_more_tasks: tasks[0]?.id !== '501', has_more_operations: false } });
  });
  await page.route('**/api/v1/assistant/conversations/301/runs/*/trace?**', route => {
    const url = new URL(route.request().url()); const run = url.pathname.split('/').at(-2)!; const before = url.searchParams.has('before_seq') ? Number(url.searchParams.get('before_seq')) : null;
    traceRequests.push({ run, before });
    const remaining = blocks.filter(block => block.run_id === run && (before === null || block.started_seq < before)).reverse(); const items = remaining.slice(0, 50); const has_more = remaining.length > 50;
    return route.fulfill({ json: { items, has_more, next_before_seq: has_more ? items.at(-1)!.started_seq : null, snapshot_cursor: 1 } });
  });
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page); const log = page.getByLabel('助手消息', { exact: true });
  const earlier = log.getByRole('button', { name: /载入更早$/ });
  await expect(log.locator('.assistant-trace-title').filter({ hasText: /^分页轨迹 / })).toHaveCount(50);
  for (const expectedCount of [150, 250, 250, 300, 305]) {
    await log.evaluate(node => { node.scrollTop = 0; node.dispatchEvent(new Event('scroll')); });
    const anchor = log.getByText('分页轨迹 256《节奏方法》', { exact: true }); const anchorBefore = (await anchor.boundingBox())!.y;
    const loaded = page.waitForResponse(response => /\/assistant\/(?:global\/conversations\/301\/state|conversations\/301\/runs\/\d+\/trace)\?/.test(response.url()));
    await earlier.click(); await loaded;
    await expect(log.locator('.ant-btn-loading')).toHaveCount(0);
    expect(Math.abs((await anchor.boundingBox())!.y - anchorBefore)).toBeLessThanOrEqual(1);
    await expandAssistantProcesses(page);
    await expect(log.locator('.assistant-trace-title').filter({ hasText: /^分页轨迹 / })).toHaveCount(expectedCount);
  }
  const titles = await log.locator('.assistant-trace-title').filter({ hasText: /^分页轨迹 / }).allTextContents();
  expect(titles).toHaveLength(305); expect(new Set(titles).size).toBe(305); await expect(earlier).toHaveCount(0);
  expect(traceRequests.filter(item => item.run === '900').map(item => item.before)).toEqual([256, 106]);
  expect(traceRequests.filter(item => item.run === '901').map(item => item.before)).toEqual([256, 206]);
  expect(traceRequests.filter(item => item.run === '899').map(item => item.before)).toEqual([256, 6]);
  expect(taskRequests.filter(Boolean)).toEqual(['502']);
  const refreshes = taskRequests.length; await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect.poll(() => taskRequests.length).toBeGreaterThan(refreshes); await expect(earlier).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 fix1 resync recovers a known run gap larger than the snapshot page', async ({ page }) => {
  test.setTimeout(45000);
  const state = await assistantFixture(page); const run = state.beginReply('');
  const blocks = Array.from({ length: 50 }, (_, index) => runtimeTraceBlock(String(index + 1), { title: `断流轨迹 ${index + 1}` })); const cursors: number[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: blocks.length, resume_cursor: blocks.length, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks: state.tasks, runs: [run], operations: [], inputs: [], trace_blocks: blocks.slice(-50), pending_questions: [], has_more_trace: blocks.length > 50, trace_before_seq: blocks.length > 50 ? blocks.at(-50)!.started_seq : null, has_more_tasks: false, has_more_operations: false } }));
  await page.route('**/api/v1/assistant/conversations/301/runs/901/trace?**', route => {
    const before = Number(new URL(route.request().url()).searchParams.get('before_seq')); cursors.push(before);
    const remaining = blocks.filter(block => block.started_seq < before).reverse(); const items = remaining.slice(0, 50); const has_more = remaining.length > 50;
    return route.fulfill({ json: { items, has_more, next_before_seq: has_more ? items.at(-1)!.started_seq : null, snapshot_cursor: blocks.length } });
  });
  await page.goto(`${root}/source?assistant=open`); const log = page.getByLabel('助手消息', { exact: true }); const earlier = log.getByRole('button', { name: /载入更早$/ });
  await expandAssistantProcesses(page);
  await expect(log.locator('.assistant-trace-title').filter({ hasText: /^断流轨迹 / })).toHaveCount(50); await expect(earlier).toHaveCount(0);
  blocks.push(...Array.from({ length: 101 }, (_, index) => runtimeTraceBlock(String(index + 51), { title: `断流轨迹 ${index + 51}` })));
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n');
  await expect(log.getByText('断流轨迹 151《节奏方法》', { exact: true })).toHaveCount(1); await expect.poll(() => state.cursors.includes(151)).toBe(true);
  await expect(log.locator('.assistant-trace-title').filter({ hasText: /^断流轨迹 / })).toHaveCount(100); await expect(earlier).toBeVisible();
  for (const expectedCount of [150, 151, 151]) {
    const loaded = page.waitForResponse(response => response.url().includes('/runs/901/trace?'));
    await earlier.click(); await loaded; await expandAssistantProcesses(page); await expect(log.locator('.assistant-trace-title').filter({ hasText: /^断流轨迹 / })).toHaveCount(expectedCount); await expect(log.locator('.ant-btn-loading')).toHaveCount(0);
  }
  const titles = await log.locator('.assistant-trace-title').filter({ hasText: /^断流轨迹 / }).allTextContents();
  expect(new Set(titles).size).toBe(151); expect(cursors).toEqual([102, 52, 2]); await expect(earlier).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 fix1 resync discovers a new run in an already loaded older task', async ({ page }) => {
  test.setTimeout(45000);
  const state = await assistantFixture(page); const sampleRun = state.beginReply(''); const sampleTask = state.tasks[0];
  state.tasks.splice(0, 1, ...Array.from({ length: 21 }, (_, index) => ({ ...sampleTask, id: String(501 + index), status: 'succeeded' })));
  const runs = [{ ...sampleRun, id: '899', task_id: '501', status: 'cancelled' }, { ...sampleRun, id: '901', task_id: '521', status: 'succeeded' }];
  const blocks = Array.from({ length: 50 }, (_, index) => runtimeTraceBlock(String(index + 1), { title: `旧任务续跑轨迹 ${index + 1}` }));
  const taskRequests: (string | null)[] = []; const oldRunCursors: number[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', route => {
    const before = new URL(route.request().url()).searchParams.get('before_task_id'); taskRequests.push(before);
    const eligible = state.tasks.filter(task => !before || BigInt(task.id) < BigInt(before)); const tasks = eligible.slice(-20);
    return route.fulfill({ json: { conversation_id: '301', title: '新对话', conversation_version: '1', snapshot_cursor: blocks.length, resume_cursor: blocks.length, messages: { items: [], total: 0, offset: 0, limit: 50 }, tasks, runs: runs.filter(run => tasks.some(task => task.id === run.task_id)), operations: [], inputs: [], trace_blocks: blocks.slice(-50), pending_questions: [], has_more_trace: blocks.length > 50, trace_before_seq: blocks.length > 50 ? blocks.at(-50)!.started_seq : null, has_more_tasks: eligible.length > 20, has_more_operations: false } });
  });
  await page.route('**/api/v1/assistant/conversations/301/runs/*/trace?**', route => {
    const url = new URL(route.request().url()); const run = url.pathname.split('/').at(-2)!; const before = Number(url.searchParams.get('before_seq')); if (run === '898') oldRunCursors.push(before);
    const remaining = blocks.filter(block => block.run_id === run && block.started_seq < before).reverse(); const items = remaining.slice(0, 50); const has_more = remaining.length > 50;
    return route.fulfill({ json: { items, has_more, next_before_seq: has_more ? items.at(-1)!.started_seq : null, snapshot_cursor: blocks.length } });
  });
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page); const log = page.getByLabel('助手消息', { exact: true }); const earlier = log.getByRole('button', { name: /载入更早$/ });
  await earlier.click(); await expect(earlier).toHaveCount(0); expect(taskRequests.filter(Boolean)).toEqual(['502']);
  runs.push({ ...sampleRun, id: '898', task_id: '501', status: 'succeeded' }, { ...sampleRun, id: '902', task_id: '521', status: 'running' });
  blocks.push(...Array.from({ length: 120 }, (_, index) => runtimeTraceBlock(String(index + 51), { run_id: index < 60 ? '898' : '902', title: `旧任务续跑轨迹 ${index + 51}` })));
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n');
  await expect.poll(() => state.cursors.includes(170)).toBe(true);
  await expect(log.locator('[data-run-id="902"]').getByRole('button', { name: '执行详情', exact: true })).toBeVisible();
  await expandAssistantProcesses(page);
  await expect(log.getByText('旧任务续跑轨迹 170《节奏方法》', { exact: true })).toHaveCount(1);
  for (const expectedCount of [110, 110, 160, 170]) {
    await expect(earlier).toBeVisible(); const loaded = page.waitForResponse(response => /\/assistant\/(?:global\/conversations\/301\/state|conversations\/301\/runs\/\d+\/trace)\?/.test(response.url()));
    await earlier.click(); await loaded; await expandAssistantProcesses(page); await expect(log.locator('.assistant-trace-title').filter({ hasText: /^旧任务续跑轨迹 / })).toHaveCount(expectedCount); await expect(log.locator('.ant-btn-loading')).toHaveCount(0);
  }
  expect(taskRequests.filter(Boolean)).toEqual(['502', '502']); expect(oldRunCursors).toEqual([121, 61]);
  const titles = await log.locator('.assistant-trace-title').filter({ hasText: /^旧任务续跑轨迹 / }).allTextContents(); expect(new Set(titles).size).toBe(170); await expect(earlier).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('移除媒体数量后，活动补充和停止续聊仍保持原请求身份', async ({ page }) => {
  const state = await assistantFixture(page); state.holdNextReply(); await page.goto(`${assistantSurface}?layout=standard`);
  await expect(page.getByRole('button', { name: '媒体数量', exact: true })).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true }); await input.fill('按角色动机创作'); await page.reload();
  state.abortNextSend(); await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sends = () => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends()).toHaveLength(1); expect(sends()[0].body).not.toHaveProperty('media_limits');
  expect(state.calls.find(call => call.path.endsWith('/messages/receipt'))?.key).toBe(sends()[0].key); expect(state.tasks).toHaveLength(1);
  await input.fill('补充当前任务的角色动机'); await input.press('Enter');
  await expect.poll(() => sends().length).toBe(2); expect(sends()[1].body.task_id).toBe('501'); expect(sends()[1].body).not.toHaveProperty('media_limits'); await expect(input).toHaveValue('');
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click(); await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible(); await page.reload();
  await input.fill('停止后继续这个任务'); await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => sends().length).toBe(3); expect(sends()[2].body.task_id).toBe('501'); expect(sends()[2].body).not.toHaveProperty('media_limits'); await expect(input).toHaveValue('');
  await page.getByRole('button', { name: '取消排队', exact: false }).click(); await page.getByRole('button', { name: '新对话', exact: true }).click();
  await input.fill('新任务使用三张图片'); await page.getByRole('button', { name: '发送', exact: true }).click(); await expect(input).toHaveValue('');
  expect(sends()[3].body).toMatchObject({ new_task: true }); expect(sends()[3].body).not.toHaveProperty('media_limits'); expect(sends()[3].body).not.toHaveProperty('task_id');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 fix1 trace history ends access and clears prior data after permission loss', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply(''); state.tracePaging.more = true; state.tracePaging.before = 201;
  state.traceBlocks.push(runtimeTraceBlock('201', { title: '失权后不可保留的轨迹' }));
  await page.route('**/api/v1/assistant/conversations/301/runs/901/trace?**', route => route.fulfill({ status: 403, json: { error: { code: 'forbidden', message: '对话访问已结束' } } }));
  await page.goto(`${root}/source?assistant=open`); const log = page.getByLabel('助手消息', { exact: true });
  await expandAssistantProcesses(page);
  await expect(log.getByText('失权后不可保留的轨迹《节奏方法》', { exact: true })).toBeVisible(); await log.getByRole('button', { name: '载入更早', exact: true }).click();
  await expect(log.getByText('失权后不可保留的轨迹《节奏方法》', { exact: true })).toHaveCount(0); await expect(log.getByRole('button', { name: '载入更早', exact: true })).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '给助手的消息', exact: true })).toBeDisabled();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 trace replacement retains historical null-target messages and native result access', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const state = await assistantFixture(page); state.beginReply(''); state.startOperation();
  const refs = [{ kind: 'asset', id: '501', project_id: '10', name: '林晚', status: 'adopted', row_version: '2', media_role: 'character_voice', media_kind: 'audio', media_id: '701', generation_id: '601', voice_version: '2' }];
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', trace_visibility: 'visible', label: '保存素材林晚', target: null, result_refs: refs }); state.finishOperation();
  await page.route('**/api/v1/projects/10/characters/501/voice', route => route.fulfill({ json: { row_version: 2, record_id: 'saved-voice', candidates: [{ record_id: 'saved-voice', task_id: '601', status: 'succeeded', can_resume: false, voice_id: null, media_id: '701', duration_ms: 3200, url: 'data:audio/wav;base64,UklGRg==', description: '本次保存的林晚音色', preview_text: '请继续讲这个故事', adoptable: true }] } }));
  state.messages['301'].push({ id: 'historical-user', seq: 1, role: 'user', content: '历史要求仍可读', references: [], artifacts: [], created_at: time }, { id: 'historical-reply', seq: 2, role: 'assistant', content: '历史答复仍可读', references: [], artifacts: [], created_at: time });
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page); const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByText('历史要求仍可读', { exact: true })).toBeVisible(); await expect(log.getByText('历史答复仍可读', { exact: true })).toBeVisible();
  const result = log.getByRole('article', { name: '素材成果：林晚', exact: true }); await expect(result).toBeVisible();
  state.traceBlocks.push(runtimeTraceBlock('801', { kind: 'tool', tool_name: 'workbench__submit_generation_batch', trace_visibility: 'visible', title: '保存素材林晚', target: { kind: 'asset', id: '501', display_name: '林晚', version: '2' }, result_refs: refs }));
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect(log.locator('.assistant-trace-row').filter({ hasText: '保存素材林晚' })).toBeVisible();
  await expect(result).toHaveCount(1); await expect(result.getByRole('link', { name: '林晚', exact: true })).toHaveAttribute('href', '/projects/10/assets?asset=501');
  await expect(log.locator('.ai-assistant-artifact')).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page); await expect(log.locator('.assistant-trace-row').filter({ hasText: '保存素材林晚' })).toBeVisible(); await expect(result).toHaveCount(1);
  await page.screenshot({ path: info.outputPath('task11-native-result-desktop.png') });
  await result.getByRole('button', { name: '试听生成音色', exact: true }).click();
  const preview = page.getByRole('dialog', { name: '试听生成音色', exact: true }); await expect(preview).toContainText('本次保存的林晚音色');
  await expect(preview.getByLabel('试听本次生成音色')).toHaveAttribute('src', 'data:audio/wav;base64,UklGRg==');
  await preview.getByRole('button', { name: '关闭', exact: true }).click();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const parent of [null, 'earlier-parent', 'loaded-parent']) test(`Task11 canonical artifact keeps batch undo in ${parent === 'loaded-parent' ? 'its nested child trace' : parent ? 'a paged child trace' : 'its root trace'}`, async ({ page }) => {
  const state = await undoFixture(page); state.operations[0].tool_name = 'workbench__apply_standard_patch';
  if (parent === 'loaded-parent') state.traceBlocks.push(runtimeTraceBlock('802', { kind: 'subtask', tool_name: 'task', tool_call_id: parent, operation_id: null, title: '核对生成成果', target: { kind: 'subtask', id: '802', display_name: '核对生成成果' } }));
  state.traceBlocks.push(runtimeTraceBlock('801', { kind: 'tool', parent_call_id: parent, operation_id: state.operations[0].id, tool_name: 'workbench__apply_standard_patch', trace_visibility: 'visible', title: '保存到正文' }));
  const dialog = await openUndo(page);
  await expect(dialog.getByRole('checkbox', { name: '新角色', exact: true })).toBeEnabled();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 canonical script proposal remains visibly reviewable', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply(''); state.startOperation();
  state.messages['301'].push({ id: 'proposal-request', task_id: '501', seq: 1, role: 'user', content: '请建议修改这段剧本', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { tool_name: 'runtime__propose_script_patch', label: '准备剧本修改建议', result_refs: [{ kind: 'script_proposal', id: '801', project_id: '10', name: '剧本修改建议', status: 'pending_review' }] }); state.finishOperation();
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
  await expect(page.getByRole('button', { name: '审阅剧本修改', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '审阅剧本修改', exact: true })).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('Task11 canonical saved receipts notify the open project once across snapshot replay', async ({ page }) => {
  await page.addInitScript(() => {
    (window as any).__businessChanges = [];
    window.addEventListener('assistant-business-changed', event => (window as any).__businessChanges.push((event as CustomEvent).detail));
  });
  const state = await assistantFixture(page); state.beginReply(''); state.startOperation();
  Object.assign(state.operations[0], { tool_name: 'workbench__apply_standard_patch', result_refs: [{ kind: 'asset', id: '501', project_id: '10', name: '林晚', status: 'updated' }] }); state.finishOperation();
  await page.goto(`${root}/source?assistant=open`);
  await expect.poll(() => page.evaluate(() => (window as any).__businessChanges)).toEqual([{ projectId: '10', kinds: ['asset'] }]);
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect(page.getByText('已停止回复。', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => (window as any).__businessChanges)).toEqual([{ projectId: '10', kinds: ['asset'] }]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`Skill selection uses the single management route at ${width}px`, async ({ page }) => {
  const state = await assistantFixture(page);
  state.skills.push({ ...state.skills[0], id: '801', name: '我的对白方法', builtin: false });
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/e2e/assistant/fixtures/assistant-presentation-fixture.html?layout=standard');
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  const picker = page.getByRole('region', { name: '选择 Skill', exact: true });
  await expect(picker.getByRole('textbox', { name: '搜索 Skill' })).toHaveAttribute('placeholder', '搜索名称或用途');
  await expect(picker.getByRole('link', { name: '管理 Skill' })).toHaveAttribute('href', '/settings/skills');
  await expect(picker.getByRole('button', { name: /上传|编辑|停用|删除/ })).toHaveCount(0);
  await picker.getByRole('checkbox', { name: '我的对白方法', exact: true }).check();
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  await expect(picker.getByRole('checkbox', { name: '我的对白方法', exact: true })).toBeChecked();
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

async function assistantFixture(page: Page) {
  const base = await fixture(page, true, new URL(test.info().project.use.baseURL!).origin);
  await page.route('**/api/v1/auth/capabilities', route => route.fulfill({ json: { enabled: true } }));
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: { user: { id: '9007199254740993', username: 'creator', display_name: '创作者', email: 'creator@example.test', email_verified: true } } }));
  const conversation = (id: string, project_id = '10') => ({ id, project_id, title: id === '301' ? '故事讨论' : '新对话', scope_version: 3, stage: null, subject_type: null, subject_id: null, task_type: null, row_version: '1', status: 'active', archived: false, last_run_status: null, created_at: time, updated_at: time });
  const conversations = [conversation('301')];
  const messages: Record<string, any[]> = { '301': [] };
  const attachments: any[] = []; const tasks: any[] = []; const operations: any[] = []; const inputs: any[] = [];
  const traceBlocks: any[] = []; const pendingQuestions: any[] = [];
  const tracePaging = { more: false, before: null as number | null };
  const subjectOptions: any[] = [{ project_id: '10', source_kind: 'project', source_id: '10', kind: 'asset', id: '501', revision: '1', name: '林晚', project_name: '测试项目', source_name: '测试项目' }];
  const subject = (item: any) => ({ ...item, subject_key: `subject:${item.id.padStart(64, '0')}`, snapshot_id: 'b'.repeat(64), checksum: 'a'.repeat(64), allowed_fields: ['name', 'description'], availability: 'current', current_revision: item.revision, current_checksum: 'a'.repeat(64) });
  const deletionMemories: any[] = [];
  const calls: { path: string; method: string; body: any; key: string }[] = [];
  const receipts = new Map<string, any>();
  const sendReceipt = (id: string, key: string) => {
    const hash = (value: string) => createHash('sha256').update(value).digest('hex');
    return hash(`assistant-send:${id}:${hash(key)}`);
  };
  const discussionRevisions: any[] = [];
  let abortRevision = false; let conflictRevision = false; let historyDenied = false;
  let abortSend = false; let abortControl = false; let abortDeletion = false; let holdReply = false; let activeRun: any = null; let latestRun: any = null;
  const queuedRuns: any[] = []; const events: any[] = [];
  const pastRuns: any[] = [];
  const cursors: number[] = [];
  let nextStreamFrames: string | null = null;
  let nextStreamStatus = 200;
  let snapshotGate: { started: () => void; wait: Promise<void> } | null = null;
  let sendDelay = 0;
  const run = (id: string, status: string, task_id = '501', queue_position = 0) => ({ id, task_id, conversation_id: '301', status, phase: status === 'succeeded' ? 'finished' : 'model', row_version: '1', mode: 'discuss', model_config_id: '71', model_name: '对话模型', error: null, usage: {}, budget: {}, recovery_states: [], awaiting_artifact_ids: [], created_at: time, updated_at: time, finished_at: status === 'succeeded' ? time : null, queue_position, waiting_reason: null });
  const task = (id = '501', goal = '讨论故事', status = 'running', conversation_id = '301') => ({ id, conversation_id, goal, status, phase: status === 'succeeded' ? 'terminal' : 'deciding', row_version: '1', plan_revision: '1', input_revision: '1', applied_input_revision: '1', control_seq: '0', applied_control_seq: '0', control_state: 'none', interruptions: { stop: true, redirect: false, resume: false }, plan: { revision: '1', steps: [] }, execution_target: { mode: 'standard', project_id: '10', workspace_id: '10' }, source_context: null, selected_subjects: [], skills: [], media_usage: {}, active_operation: null, error: null, created_at: time, updated_at: time });
  const skills = [{ id: 'builtin:continuity', name: '人物连续性', builtin: true, content_version: '1', row_version: null, enabled: true, filename: null, checksum_sha256: 'a'.repeat(64), package_checksum: 'b'.repeat(64), slug: 'continuity', description: '核对人物动机与连续性。', tags: [], modes: ['standard', 'infinite_canvas'], exclusions: '', required_tools: [], source: '', settings_version: '0', compatible: true, issues: [], resource_count: 0, updated_at: time }];
  const emit = (event_type: string, payload: any, run_id = '901') => events.push({ seq: events.length + 1, event_type, run_id, payload, created_at: time });
  await page.route('**/api/v1/agent/**', route => {
    const path = new URL(route.request().url()).pathname.slice('/api/v1/agent'.length);
    if (path === '/status') return route.fulfill({ json: { enabled: true, schema_ready: true } });
    if (path === '/models') return route.fulfill({ json: { items: [{ id: '71', connection_id: '31', connection_name: '供应商甲', name: '对话模型', row_version: '1', model_key: 'fixture', protocol: 'chat', verified: false, preferred: true }], preferred_id: '71' } });
    if (path === '/skills') {
      const params = new URL(route.request().url()).searchParams;
      const filtered = skills.filter(item => (!params.get('query') || item.name.includes(params.get('query')!) || item.description.includes(params.get('query')!))
        && (!params.get('source') || item.builtin === (params.get('source') === 'builtin')));
      const offset = Number(params.get('offset') ?? 0);
      return route.fulfill({ json: { items: filtered.slice(offset, offset + 50), offset, limit: 50, total: filtered.length } });
    }
    return route.fallback();
  });
  await page.route('**/api/v1/assistant/**', async route => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname.slice('/api/v1/assistant'.length);
    const method = request.method(); const body = ['POST', 'PATCH', 'DELETE'].includes(method) && request.headers()['content-type']?.includes('application/json') ? request.postDataJSON() : null;
    const key = request.headers()['idempotency-key']; calls.push({ path, method, body, key });
    const reply = (json: any, status = 200) => route.fulfill({ json, status });
    if (path === '/workbench-sources' && method === 'GET') return route.fallback();
    if (path === '/subjects/metadata') return reply(body.subjects.map((item: any) => ({ ...item, checksum: 'a'.repeat(64), ...(item.kind === 'node' ? { content_revision: item.revision } : {}) })));
    if (path === '/subjects') {
      const filtered = subjectOptions.filter(item => item.project_id === url.searchParams.get('project_id') && item.kind === url.searchParams.get('kind') && (!url.searchParams.get('query') || item.name.includes(url.searchParams.get('query'))));
      const offset = Number(url.searchParams.get('offset') ?? 0);
      return reply({ items: filtered.slice(offset, offset + 20), total: filtered.length, offset, limit: 20 });
    }
    if (path === '/global/conversations' && method === 'POST') { const next = conversation(String(301 + conversations.length), body.project_id); conversations.push(next); messages[next.id] = []; return reply(next, 201); }
    if (path === '/global/conversations') { const items = conversations.filter(item => item.status !== 'deleted' && item.project_id === url.searchParams.get('project_id') && (!url.searchParams.get('query') || item.title.includes(url.searchParams.get('query')!))); return reply({ items, total: items.length, offset: 0, limit: 20 }); }
    if (path === '/global/history') return reply({ items: [], total: 0, offset: 0, limit: 20 });
    const parts = path.split('/'); const id = path.startsWith('/global/') ? parts[3] : parts[2];
    if (/\/messages\/\d+\/revision-eligibility$/.test(path)) {
      const source = messages[id].find(item => item.id === parts[5]);
      return reply({ allowed: !historyDenied, code: historyDenied ? 'assistant_history_dependency' : null, reason: historyDenied ? '此讨论已有工具或已保存记忆依赖，请发送新消息纠正' : null, row_version: source.row_version ?? '1', current_content: source.content });
    }
    if (/\/messages\/\d+\/revisions$/.test(path)) {
      const source = messages[id].find(item => item.id === parts[5]);
      if (method === 'GET') {
        const all = discussionRevisions.filter(item => item.message_id === source.id); const offset = Number(url.searchParams.get('offset') ?? 0);
        return reply({ items: all.slice(offset, offset + 30), total: all.length, offset, limit: 30 });
      }
      if (receipts.has(key)) return reply(receipts.get(key), 201);
      if (conflictRevision) { conflictRevision = false; source.row_version = '2'; source.content = '其他标签页保存的新版本'; }
      if (body.row_version !== (source.row_version ?? '1')) return reply({ error: { code: 'assistant_history_changed', message: '消息版本已变化，请保留草稿并重新核对' } }, 409);
      if (historyDenied) return reply({ error: { code: 'assistant_history_dependency', message: '请发送新消息纠正' } }, 409);
      const answer = messages[id].find(item => item.task_id === source.task_id && item.role === 'assistant' && item.seq > source.seq);
      const previousSource = { ...source }; const previousReply = { ...answer };
      if (body.kind === 'edit') { source.content = body.content; source.row_version = String(BigInt(source.row_version ?? '1') + 1n); }
      answer.content = '修订后的讨论回复'; answer.row_version = String(BigInt(answer.row_version ?? '1') + 1n);
      const current = tasks.find(item => item.id === source.task_id); current.status = 'succeeded'; current.goal = source.content; current.row_version = String(BigInt(current.row_version) + 1n);
      latestRun = run(String(10000 + discussionRevisions.length), 'succeeded', current.id);
      for (const message of [previousSource, previousReply]) discussionRevisions.unshift({ id: String(20000 + discussionRevisions.length), message_id: message.id, kind: body.kind, row_version: message.row_version ?? '1', content: message.content, source_message_id: source.id, source_version: source.row_version ?? '1', run_id: latestRun.id, created_at: time });
      emit('message.updated', { id: answer.id, row_version: answer.row_version }, latestRun.id);
      const result = { message: source, task: { ...current, active_operation: current.active_operation ? operationView(current.active_operation) : null }, run: latestRun, cursor: events.length }; receipts.set(key, result);
      if (abortRevision) { abortRevision = false; return route.abort('failed'); }
      return reply(result, 201);
    }
    if (path.endsWith('/deletion-memory')) return reply({ conversation_id: id, row_version: conversations.find(item => item.id === id)!.row_version, items: deletionMemories, total: deletionMemories.length, offset: 0, limit: 30 });
    if (/^\/global\/conversations\/\d+$/.test(path)) {
      if (method === 'DELETE' && receipts.has(key)) return reply(receipts.get(key));
      const item = conversations.find(item => item.id === id)!;
      if (!item || item.status === 'deleted') return reply({ error: { code: 'not_found', message: '对话不存在' } }, 404);
      if (method === 'PATCH') Object.assign(item, body, { row_version: String(BigInt(item.row_version) + 1n) });
      if (method === 'DELETE') {
        if ((body.memory_selections ?? []).some((selection: any) => !deletionMemories.some(item => item.id === selection.id && item.content_version === selection.content_version))) return reply({ error: { code: 'conflict', message: '待清理记忆已变化，请重新预览并明确选择；对话尚未删除' } }, 409);
        item.status = operations.some(op => ['running', 'waiting_media', 'reconciling'].includes(op.outcome)) ? 'deleting' : 'deleted'; receipts.set(key, item);
        if (abortDeletion) { abortDeletion = false; return route.abort('failed'); }
      }
      return reply(item);
    }
    if (path.endsWith('/events')) {
      const cursor = Number(url.searchParams.get('cursor') ?? 0); cursors.push(cursor);
      if (nextStreamFrames !== null) {
        const body = nextStreamFrames; const status = nextStreamStatus; nextStreamFrames = null;
        return route.fulfill({ status, contentType: status === 200 ? 'text/event-stream' : 'application/json', body });
      }
      return route.fulfill({ contentType: 'text/event-stream', body: events.filter(event => event.seq > cursor).map(event => `data: ${JSON.stringify(event)}\n\n`).join('') || ': heartbeat\n\n' });
    }
    if (path.endsWith('/state')) {
      const all = messages[id] ?? []; const runs = [...new Map([...pastRuns, activeRun, ...queuedRuns, latestRun].filter(Boolean).map(value => [value.id, value])).values()];
      const body = JSON.stringify({ conversation_id: id, title: conversations.find(item => item.id === id)!.title, conversation_version: conversations.find(item => item.id === id)!.row_version, snapshot_cursor: events.length, resume_cursor: 0, messages: { items: all.slice(-50), total: all.length, offset: 0, limit: 50 }, tasks: tasks.filter(item => item.conversation_id === id).map(item => ({ ...item, active_operation: item.active_operation ? operationView(item.active_operation) : null })), runs, operations: operations.map(operationView), inputs, trace_blocks: traceBlocks, pending_questions: pendingQuestions, has_more_trace: tracePaging.more, trace_before_seq: tracePaging.before, has_more_tasks: false, has_more_operations: false });
      if (snapshotGate) { const gate = snapshotGate; snapshotGate = null; gate.started(); await gate.wait; }
      return route.fulfill({ contentType: 'application/json', body });
    }
    if (/^\/tasks\/\d+\/operations$/.test(path)) return reply({ items: operations.filter(item => item.task_id === id).map(operationView), has_more: false, next_after_id: null, snapshot_cursor: events.length });
    if (/^\/tasks\/\d+\/subjects$/.test(path)) {
      const item = tasks.find(item => item.id === id)!;
      return reply({ task_id: id, input_revision: item.input_revision, applied_input_revision: item.applied_input_revision, pending: false, items: item.selected_subjects });
    }
    if (/^\/tasks\/\d+\/attachments$/.test(path)) {
      const item = tasks.find(item => item.id === id)!;
      return reply({ task_id: id, input_revision: item.input_revision, applied_input_revision: item.applied_input_revision, pending: false, items: item.task_attachments ?? [] });
    }
    if (/^\/operations\/\d+$/.test(path)) return reply({ ...operations.find(item => item.id === id), result: { target: null, write_authorized: false } });
    if (/^\/tasks\/\d+\/control$/.test(path)) {
      if (receipts.has(key)) return reply(receipts.get(key));
      const item = tasks.find(item => item.id === id)!;
      if (body.kind !== 'stop') return reply({ error: { code: 'assistant_control_unavailable' } }, 409);
      if (body.queued_run_id) {
        const index = queuedRuns.findIndex(run => run.id === body.queued_run_id && run.task_id === id && run.status === 'queued');
        if (index < 0) return reply({ error: { code: 'assistant_queue_changed', message: '此请求已不在队列中' } }, 409);
        const cancelled = queuedRuns.splice(index, 1)[0];
        Object.assign(cancelled, { status: 'cancelled', error: { code: 'agent_queue_cancelled' } });
        item.status = 'stopped'; pastRuns.push(cancelled);
        const result = { task: item, run: cancelled, control_id: '1102', cursor: events.length };
        receipts.set(key, result);
        return reply(result);
      }
      item.control_seq = String(BigInt(item.control_seq) + 1n); item.row_version = String(BigInt(item.row_version) + 1n);
      const started = operations.find(op => op.task_id === id && ['running', 'waiting_media', 'reconciling'].includes(op.outcome));
      item.control_state = started ? 'stop_pending' : 'none'; item.status = started ? item.status : 'stopped'; item.can_change_model = !started; if (!started) { latestRun = { ...run(activeRun?.id ?? '901', 'cancelled', id), error: { code: 'agent_stopped' } }; activeRun = null; }
      const result = { task: item, run: latestRun ?? activeRun, control_id: '1101', cursor: events.length }; receipts.set(key, result);
      if (abortControl) { abortControl = false; return route.abort('failed'); }
      return reply(result);
    }
    if (path.endsWith('/attachments') && method === 'GET') return reply({ items: attachments.filter(item => item.pending), total: attachments.filter(item => item.pending).length, offset: 0, limit: 50 });
    if (path.endsWith('/attachments/references')) {
      const item = { id: '7001', name: '林晚', kind: 'text', mime_type: 'text/plain', byte_size: 20, media_id: null, url: null, text_preview: '角色参考', checksum_sha256: 'b'.repeat(64), pending: true, metadata: { source_id: body.source_id } }; attachments.push(item); return reply(item, 201);
    }
    if (path.endsWith('/messages/receipt')) {
      return reply((messages[id] ?? []).find(message => message.send_receipt === sendReceipt(id, key)) ?? null);
    }
    if (path.endsWith('/messages') && method === 'GET') {
      const all = messages[id] ?? []; const offset = Number(url.searchParams.get('offset') ?? 0);
      return reply({ items: all.slice(Math.max(0, all.length - offset - 50), all.length - offset), total: all.length, offset, limit: 50 });
    }
    if (path.endsWith('/messages') && method === 'POST') {
      if (receipts.has(key)) return reply(receipts.get(key), 201);
      let current = body.task_id ? tasks.find(item => item.id === body.task_id) : null;
      if (current?.control_state === 'stop_pending') return reply({ error: { code: 'assistant_task_stopping', message: '正在停止当前操作，请等待结算后发送补充要求' } }, 409);
      if (!current) { current = task(String(501 + tasks.length), body.content, activeRun ? 'queued' : 'running', id); tasks.push(current); }
      else current.input_revision = String(BigInt(current.input_revision) + 1n);
      if (body.attachment_selection) current.task_attachments = (current.task_attachments ?? []).filter((item: any) => body.attachment_selection.retain_ids.includes(item.id));
      if (body.attachment_ids?.length) {
        current.task_attachments = [...(current.task_attachments ?? []), ...attachments.filter(item => body.attachment_ids.includes(item.id)).map(item => ({ id: item.id, kind: item.kind, name: item.name, checksum_sha256: item.checksum_sha256, available: true }))];
        attachments.forEach(item => { if (body.attachment_ids.includes(item.id)) item.pending = false; });
      }
      if ('execution_target' in body) current.execution_target = body.execution_target;
      if (body.director) {
        current.director = true;
        if (current.execution_target?.mode === 'standard' && !current.execution_target.episode_id) current.execution_target = { ...current.execution_target, episode_id: '40' };
      }
      if ('skills' in body) current.skills = body.skills.map((reference: any) => ({ ...(current.skills.find((item: any) => item.id === reference.id && item.content_version === reference.content_version) ?? skills.find(item => item.id === reference.id)), ...reference }));
      if (body.subject_selection) current.selected_subjects = [
        ...current.selected_subjects.filter((item: any) => body.subject_selection.retain_keys.includes(item.subject_key)),
        ...body.subject_selection.subjects.map((item: any) => subject({ ...subjectOptions.find(candidate => candidate.id === item.id), ...item })),
      ];
      const message = { id: String(1001 + messages[id].length), send_receipt: sendReceipt(id, key), task_id: current.id, seq: messages[id].length + 1, role: 'user', content: body.content, references: [], artifacts: [], created_at: time };
      messages[id].push(message); inputs.push({ task_id: current.id, message_id: message.id, input_revision: current.input_revision, applied_plan_revision: activeRun ? null : '1' });
      if (!activeRun && ['stopped', 'paused_error', 'paused_budget'].includes(current.status)) {
        current.status = 'queued'; current.phase = 'at_boundary'; current.can_change_model = false;
        activeRun = run('903', 'queued', current.id); latestRun = activeRun;
        if (body.model_config_id) activeRun.model_config_id = body.model_config_id;
      }
      if (holdReply && !activeRun) { holdReply = false; activeRun = run('901', 'running', current.id); latestRun = activeRun; }
      if (activeRun) {
        let acceptedRun = activeRun;
        if (body.new_task && activeRun.task_id !== current.id) { acceptedRun = run(String(902 + queuedRuns.length), 'queued', current.id, queuedRuns.length + 1); queuedRuns.push(acceptedRun); }
        const result = { message, run: acceptedRun, task: { ...current, active_operation: current.active_operation ? operationView(current.active_operation) : null }, cursor: events.length }; receipts.set(key, result);
        if (abortSend) { abortSend = false; return route.abort('failed'); }
        return reply(result, 201);
      }
      const replyMessage = { ...message, send_receipt: null, id: String(1002 + messages[id].length), seq: message.seq + 1, role: 'assistant', content: body.director_edit ? '把所选镜头的运镜放慢，改动如下。' : '## 创作建议\n\n保留人物的 **克制**。\n\n<script>window.__unsafe = true</script>\n\n[不安全链接](javascript:alert(1))', references: [], artifacts: [] };
      messages[id].push(replyMessage); attachments.forEach(item => { item.pending = false; }); current.status = 'succeeded';
      if (body.director_edit) {
        current.applied_input_revision = current.input_revision;
        current.row_version = String(BigInt(current.row_version) + 1n);
      }
      latestRun = run('901', 'succeeded', current.id);
      const result = { message, run: latestRun, task: { ...current, active_operation: current.active_operation ? operationView(current.active_operation) : null }, cursor: events.length }; receipts.set(key, result);
      if (abortSend) { abortSend = false; return route.abort('failed'); }
      if (sendDelay) { const delay = sendDelay; sendDelay = 0; await new Promise(resolve => setTimeout(resolve, delay)); }
      return reply(result, 201);
    }
    base.unexpected.push(`${method} assistant${path}`); return reply({ error: { code: 'UNEXPECTED' } }, 501);
  });
  return { ...base, calls, conversations, messages, attachments, tasks, operations, skills, deletionMemories, subjectOptions, subject, cursors, emit, traceBlocks, pendingQuestions, tracePaging,
    abortNextRevision: () => { abortRevision = true; }, conflictNextRevision: () => { conflictRevision = true; }, denyHistory: () => { historyDenied = true; },
    nextStream: (frames: string, status = 200) => { nextStreamFrames = frames; nextStreamStatus = status; },
    delaySnapshot: () => {
      let release!: () => void; let started!: () => void;
      const wait = new Promise<void>(resolve => { release = resolve; });
      const requested = new Promise<void>(resolve => { started = resolve; });
      snapshotGate = { started, wait }; return { requested, release };
    },
    abortNextSend: () => { abortSend = true; }, abortNextControl: () => { abortControl = true; }, abortNextDeletion: () => { abortDeletion = true; },
    holdNextReply: () => { holdReply = true; },
    delayNextSend: (ms: number) => { sendDelay = ms; },
    queue: (id: string, goal: string) => {
      tasks.push(task(id, goal, 'queued'));
      queuedRuns.push(run(String(Number(id) + 400), 'queued', id));
    },
    beginReply: (text?: string) => {
      if (!tasks.length) tasks.push(task()); activeRun = run('901', 'running'); latestRun = activeRun;
      if (text !== undefined) emit('assistant.delta', { turn_id: 'reply-901', offset: 0, delta: text });
      return activeRun;
    },
    startOperation: () => {
      const op = { id: '801', task_id: '501', run_id: '901', call_id: '601', tool_name: 'describe_creation_target', tool_version: '1', plan_revision: '1', state_version: '1', phase: 'tool_running', outcome: 'running', result_refs: [], error: null, created_at: time, finished_at: null };
      operations.push(op); tasks[0].active_operation = op; tasks[0].phase = 'tool_running';
      emit('step.started', { ...operationView(op), operation_id: op.id, trace_version: '1' });
    },
    finishOperation: () => {
      Object.assign(operations[0], { outcome: 'succeeded', phase: 'terminal', state_version: '2', finished_at: time });
      Object.assign(tasks[0], { status: 'stopped', phase: 'terminal', control_state: 'none', active_operation: null, row_version: '3' });
      emit('step.finished', { ...operationView(operations[0]), operation_id: operations[0].id, trace_version: '2' }); activeRun = null; latestRun = { ...run('901', 'cancelled'), error: { code: 'agent_stopped' } };
    },
    finishReply: (text: string) => {
      messages['301'].push({ id: 'reply-901', task_id: '501', seq: messages['301'].length + 1, role: 'assistant', content: text, references: [], artifacts: [], created_at: time });
      tasks[0].status = 'succeeded'; activeRun = null; latestRun = run('901', 'succeeded');
    },
    failReply: (acceptedUnknown = false) => {
      const error = { code: 'agent_response_timeout', message: '模型响应超时，请核对后继续。', accepted_unknown: acceptedUnknown };
      Object.assign(tasks[0], { status: 'paused_error', phase: 'terminal', can_change_model: true, error });
      latestRun = { ...run('901', 'failed'), error }; activeRun = null;
      messages['301'].push({ id: 'failure-901', task_id: '501', seq: messages['301'].length + 1, role: 'assistant', content: error.message, references: [], artifacts: [], created_at: time });
    },
    finishIndependentTask: () => {
      pastRuns.push(latestRun);
      tasks.push(task('502', '另一项独立讨论', 'succeeded'));
      activeRun = null; latestRun = run('902', 'succeeded', '502');
    },
  };
}

test.describe('assistant UX', () => {
  for (const height of [900, 600]) for (const count of [1, 8, 16]) test(`keeps ${count} attachments and sending reachable at 1280x${height}`, async ({ page }, info) => {
    await page.setViewportSize({ width: 1280, height });
    const state = await assistantFixture(page);
    state.attachments.push(...Array.from({ length: count }, (_, index) => ({ id: String(8000 + index), kind: 'text', name: `人物关系与故事背景参考文档第${index + 1}份.md`, text_preview: '参考内容', mime_type: 'text/plain', byte_size: 100, media_id: null, url: null, checksum_sha256: 'a'.repeat(64), pending: true, metadata: {} })));
    await page.route('**/api/v1/assistant/conversations/301/attachments/*', route => {
      if (route.request().method() !== 'DELETE') return route.fallback();
      const id = new URL(route.request().url()).pathname.split('/').at(-1);
      state.attachments.find(item => item.id === id)!.pending = false;
      return route.fulfill({ status: 204 });
    });
    await page.goto(`${root}/source?assistant=open`);
    const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
    const input = panel.getByRole('textbox', { name: '给助手的消息', exact: true });
    const send = panel.getByRole('button', { name: '发送', exact: true });
    await expect(panel.locator('.ai-assistant-attachment')).toHaveCount(count);
    await input.fill('参考这些资料梳理人物动机');
    await expect(send).toBeEnabled(); await expect(send).toBeInViewport({ ratio: 1 });
    const last = panel.getByRole('button', { name: `移除附件人物关系与故事背景参考文档第${count}份.md`, exact: true });
    await last.focus(); await expect(last).toBeInViewport({ ratio: 1 });
    const hitArea = await last.boundingBox();
    expect(hitArea!.width).toBeGreaterThanOrEqual(20); expect(hitArea!.height).toBeGreaterThanOrEqual(20);
    await page.screenshot({ path: info.outputPath(`assistant-materials-${count}-${height}.png`) });
    await last.press('Enter'); await expect(panel.locator('.ai-assistant-attachment')).toHaveCount(count - 1);
    await expect(send).toBeInViewport({ ratio: 1 }); await send.click(); await expect(input).toHaveValue('');
    const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
    expect(sent.body.attachment_ids ?? []).toHaveLength(count - 1);
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  test('freezes the running task model and allows switching after stop and reload', async ({ page }) => {
    const state = await assistantFixture(page); state.beginReply('正在讨论人物。');
    await page.route('**/api/v1/agent/models', route => route.fulfill({ json: { items: [{ id: '71', connection_id: '31', connection_name: '供应商甲', name: '对话模型', model_key: 'a' }, { id: '72', connection_id: '32', connection_name: '供应商乙', name: '新任务模型 B', model_key: 'b' }], preferred_id: '72' } }));
    await page.goto(`${root}/source?assistant=open`);
    const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
    const lockedModel = panel.getByRole('button', { name: '助手模型：对话模型，当前任务已锁定', exact: true });
    await expect(lockedModel).toBeVisible(); await expect(panel.getByRole('button', { name: '助手模型', exact: true })).toHaveCount(0);
    await lockedModel.focus(); await expect(page.getByRole('tooltip')).toContainText('暂停或停止并结算后可切换');
    await panel.getByRole('button', { name: '停止当前回复', exact: true }).click(); await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeVisible();
    await page.reload(); await expect(panel.getByRole('button', { name: '助手模型', exact: true })).toBeVisible();
    await chooseAssistantModel(page, '新任务模型 B');
    const input = panel.getByRole('textbox', { name: '给助手的消息', exact: true });
    await input.fill('继续完善人物动机'); await panel.getByRole('button', { name: '发送', exact: true }).click(); await expect(input).toHaveValue('');
    const continued = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
    expect(continued.body.task_id).toBe('501'); expect(continued.body.model_config_id).toBe('72');
    state.finishReply('人物动机已完善。'); await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(panel.getByRole('button', { name: '助手模型', exact: true })).toBeVisible();
    await chooseAssistantModel(page, '新任务模型 B');
    await input.fill('开始新的创作任务'); await panel.getByRole('button', { name: '发送', exact: true }).click(); await expect(input).toHaveValue('');
    const next = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)!;
    expect(next.body.new_task).toBe(true); expect(next.body.model_config_id).toBe('72');
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  test('restores connection retry status after reload without a connection wait duration', async ({ page }) => {
    const state = await assistantFixture(page);
    const run = state.beginReply();
    run.connection_retries = [{ model_call_id: 'retrying-main', retry_no: 1, max_retries: 5, timeout_seconds: 60 }];
    await page.goto(`${root}/source?assistant=open`);
    const retry = page.getByRole('status').filter({ hasText: '连接超时，正在重试 1/5' });
    await expect(retry).toHaveCount(1); await expect(retry).toHaveText('连接超时，正在重试 1/5');
    await page.reload(); await expect(retry).toHaveCount(1);
    await expect(page.getByText(/本次连接最多等待/)).toHaveCount(0);
    run.connection_retries = [];
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(retry).toHaveCount(0);
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  for (const afterIndependent of [false, true]) for (const acceptedUnknown of [false, true]) test(`shows one failure and resumes the same task with another model, unknown=${acceptedUnknown}, history=${afterIndependent}`, async ({ page }) => {
    const state = await assistantFixture(page); state.beginReply(); state.failReply(acceptedUnknown);
    if (afterIndependent) state.finishIndependentTask();
    await page.route('**/api/v1/agent/models', route => route.fulfill({ json: { items: [{ id: '71', connection_id: '31', connection_name: '供应商甲', name: '对话模型', model_key: 'a' }, { id: '72', connection_id: '32', connection_name: '供应商乙', name: '替换模型', model_key: 'b' }], preferred_id: '71' } }));
    await page.goto(`${assistantSurface}?layout=standard`);
    const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
    await expect(panel.getByText('模型响应超时，请核对后继续。', { exact: true })).toHaveCount(1);
    await expect(panel.locator('.ai-assistant-failed')).toHaveCount(0);
    await chooseAssistantModel(page, '替换模型');
    const input = panel.getByRole('textbox', { name: '给助手的消息', exact: true });
    await input.fill('保留已有成果继续');
    const send = panel.getByRole('button', { name: '发送', exact: true });
    await expect(panel.getByRole('checkbox', { name: '已核对，允许再次计费' })).toHaveCount(0);
    await expect(send).toBeEnabled();
    await send.click(); await expect(input).toHaveValue('');
    const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
    expect(sent.body.task_id).toBe('501'); expect(sent.body.model_config_id).toBe('72');
    expect(sent.body).not.toHaveProperty('confirm_unknown');
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  test('does not borrow a different task model when the current task has no matching run', async ({ page }) => {
    const state = await assistantFixture(page); state.beginReply('');
    Object.assign(state.tasks[0], { id: '502', status: 'stopped' });
    await page.goto(`${root}/source?assistant=open`);
    await expect(page.getByRole('button', { name: '助手模型：沿用当前任务模型，当前任务已锁定', exact: true })).toBeVisible();
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  for (const layout of ['standard', 'canvas']) test(`filters host mention candidates and keeps keyboard selection in ${layout}`, async ({ page }) => {
    const state = await assistantFixture(page);
    await page.goto(`/e2e/assistant/fixtures/assistant-presentation-fixture.html?mentions=nodes${layout === 'standard' ? '&layout=standard' : ''}`);
    const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
    await input.fill('@没有匹配对象'); await expect(page.getByText('没有匹配的项目素材', { exact: true })).toBeVisible();
    await expect(page.getByRole('menuitemcheckbox')).toHaveCount(0);
    await input.press('Escape'); await input.fill('@雨夜');
    await expect(page.getByRole('menuitemcheckbox')).toHaveCount(1); await expect(page.getByRole('menuitemcheckbox')).toContainText('雨夜车站');
    await input.press('Escape'); await input.fill('@hero');
    await expect(page.getByRole('menuitemcheckbox')).toHaveCount(1); await expect(page.getByRole('menuitemcheckbox')).toContainText('Hero Closeup');
    await input.press('Escape'); await input.fill('@'); await expect(page.getByRole('menuitemcheckbox')).toHaveCount(42);
    await input.fill('@雨夜');
    await expect(input).toHaveAttribute('aria-expanded', 'true'); await expect(page.getByRole('menuitemcheckbox')).toHaveCount(1);
    await input.press('ArrowDown'); await input.press('Enter');
    await expect(input).toHaveValue('@雨夜车站 '); await expect(input).toBeFocused();
    expect(state.calls.find(call => call.path === '/subjects/metadata')?.body.subjects).toEqual([expect.objectContaining({ kind: 'node', id: 'rain' })]);
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  test('safe failure messages remain visible inside a collapsible process without raw operation controls', async ({ page }, info) => {
    const state = await assistantFixture(page); state.beginReply(''); state.startOperation(); state.finishOperation();
    state.messages['301'].push({ id: 'question', seq: 1, role: 'user', content: '生成两个镜头', references: [], artifacts: [], created_at: time });
    Object.assign(state.operations[0], { trace_visibility: 'visible', label: '生成分镜图片', item_seq: 2, outcome: 'failed', state_version: '3', error: { code: 'timeout', message: '这一步没能完成。已保存的内容仍可用，可以从未完成的部分继续。' } });
    state.operations.push({ ...state.operations[0], id: '802', item_seq: 3, error: { code: 'invalid_tool_arguments', message: '这一步的内容格式有误，没有保存。' } });
    await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
    const group = page.getByRole('region', { name: '执行详情', exact: true });
    await expect(group.getByRole('listitem')).toHaveCount(2);
    await expect(group.locator('.assistant-trace-status')).toHaveText(['未完成', '未完成']);
    await expect(group.locator('.assistant-process-details').getByRole('button')).toHaveCount(0);
    await expect(group).toContainText('已保存的内容仍可用'); await expect(group).toContainText('这一步的内容格式有误，没有保存。');
    await page.screenshot({ path: info.outputPath('assistant-failures.png') });
    for (const operation of state.operations) Object.assign(operation, { outcome: 'succeeded', error: null, state_version: '4' });
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(group.locator('.assistant-trace-status')).toHaveText(['已完成', '已完成']);
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });

  test('operation rows show current outcomes and preserve reduced motion', async ({ page }, info) => {
    const state = await assistantFixture(page); state.beginReply(''); state.startOperation();
    Object.assign(state.operations[0], { trace_visibility: 'visible', label: '生成分镜视频' });
    await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
    const card = page.locator('.assistant-trace-row'); const icon = card.locator('svg');
    for (const [index, [outcome, text]] of [['running', '执行中'], ['waiting_media', '等待生成'], ['reconciling', '核实中'], ['succeeded', '已完成'], ['failed', '失败'], ['conflict', '冲突']].entries()) {
      Object.assign(state.operations[0], { outcome, state_version: String(index + 2) });
      await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
      await expect(card).toContainText(text);
      await expect(card.locator('.assistant-trace-status')).toHaveAttribute('data-status', outcome);
      if (outcome === 'waiting_media') {
        await page.emulateMedia({ reducedMotion: 'reduce' });
        await expect.poll(() => icon.evaluate(element => getComputedStyle(element).animationName)).toBe('none');
        await page.screenshot({ path: info.outputPath('assistant-waiting-artifact.png') });
      }
    }
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });
});

for (const width of [1440, 1280]) test(`composer menus offer scoped attachments and multiple Skills without configuration dialogs at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.skills.push({ ...state.skills[0], id: '801', builtin: false, name: '对白节奏' });
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('button', { name: '添加附件', exact: true }).click();
  const menu = page.getByRole('menu');
  await expect(menu.getByRole('menuitem')).toHaveCount(4);
  await expect(menu).toContainText('图片'); await expect(menu).toContainText('文本');
  await expect(menu.getByRole('menuitem', { name: '引用当前内容', exact: true })).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: /引用画布选中节点/ })).toHaveCount(0);
  await page.keyboard.press('Escape');
  const trigger = page.getByRole('button', { name: '选择 Skill', exact: true });
  await trigger.click();
  const list = page.getByRole('region', { name: '选择 Skill', exact: true });
  await list.getByRole('checkbox', { name: '人物连续性', exact: true }).check();
  await list.getByRole('checkbox', { name: '对白节奏', exact: true }).check();
  await expect(list).toBeVisible(); await expect(list).toContainText('已选择 2 / 8');
  await list.getByRole('checkbox', { name: '对白节奏', exact: true }).uncheck();
  await expect(list).toContainText('已选择 1 / 8');
  const bounds = (await list.boundingBox())!;
  expect(bounds.x).toBeGreaterThanOrEqual(0); expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
  await page.screenshot({ path: info.outputPath(`composer-menus-${width}.png`) });
  await expect(page.getByRole('dialog', { name: /Skill/ })).toHaveCount(0);
  await page.keyboard.press('Escape'); await expect(trigger).toBeFocused();
  await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true })).toBeVisible();
  await trigger.click();
  await page.getByRole('region', { name: 'AI 创作助手', exact: true }).locator('header').click({ position: { x: 70, y: 15 } });
  await expect(list).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('image and text menu actions use the existing upload channel and retain the draft', async ({ page }) => {
  const state = await assistantFixture(page);
  const uploads: { key?: string; body: string }[] = [];
  await page.route('**/api/v1/assistant/conversations/301/attachments/uploads', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    uploads.push({ key: route.request().headers()['idempotency-key'], body: route.request().postData() ?? '' });
    const image = uploads.length === 1;
    const item = { id: String(7000 + uploads.length), name: image ? '参考图.png' : '故事资料.md', kind: image ? 'image' : 'text', mime_type: image ? 'image/png' : 'text/markdown', byte_size: 20, media_id: null, url: null, text_preview: image ? null : '故事参考', checksum_sha256: 'b'.repeat(64), pending: true, metadata: {} };
    state.attachments.push(item); return route.fulfill({ status: 201, json: item });
  });
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('保留上传时的输入');
  for (const kind of ['image', 'text']) {
    await page.getByRole('button', { name: '添加附件', exact: true }).click();
    const chooserReady = page.waitForEvent('filechooser');
    await page.getByRole('menuitem', { name: kind === 'image' ? '图片' : '文本', exact: true }).click();
    const chooser = await chooserReady;
    expect(await chooser.element().getAttribute('accept')).toMatch(kind === 'image' ? /image\/png/ : /text\/markdown/);
    await chooser.setFiles({ name: kind === 'image' ? '参考图.png' : '故事资料.md', mimeType: kind === 'image' ? 'image/png' : 'text/markdown', buffer: Buffer.from(kind === 'image' ? 'fixture-png' : '# 故事参考') });
    await expect(page.getByLabel('本次消息素材', { exact: true })).toContainText(kind === 'image' ? '参考图.png' : '故事资料.md');
    await expect(input).toHaveValue('保留上传时的输入');
  }
  expect(uploads).toHaveLength(2); expect(uploads.every(item => item.key && item.body.includes('filename='))).toBe(true);
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  expect(state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!.body.attachment_ids).toEqual(['7001', '7002']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`attachment recovery restores clickable sending for a current project conversation at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  let restoreFails = true;
  await page.route('**/api/v1/assistant/conversations/301/attachments**', route => {
    if (restoreFails && route.request().method() === 'GET') return route.fulfill({ status: 409, json: { error: { code: 'assistant_legacy_readonly', message: '旧对话仅供查看' } } });
    return route.fallback();
  });
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  const send = page.getByRole('button', { name: '发送', exact: true });
  await input.fill('为当前项目梳理人物关系');
  const details = await openAssistantFeedback(page);
  await expect(details.getByText('旧对话仅供查看，请新建项目助手对话继续聊天。', { exact: true })).toBeVisible();
  await expect(send).toBeDisabled();
  restoreFails = false;
  await details.getByRole('button', { name: '重新载入附件', exact: true }).click();
  await expect(send).toBeEnabled();
  await expect(input).toHaveValue('为当前项目梳理人物关系');
  await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
  await expect(page.getByRole('combobox', { name: '消息所属任务' })).toHaveCount(0);
  await send.click();
  await expect(input).toHaveValue('');
  const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(sent.path).toBe('/global/conversations/301/messages');
  expect(sent.body.execution_target).toEqual({ mode: 'standard', project_id: '10', workspace_id: '20' });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('standard assistant width supports pointer, keyboard, viewport limits and account storage', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${root}/source?assistant=open`);
  const handle = page.getByRole('separator', { name: '调整助手宽度', exact: true });
  const sidebar = page.getByRole('complementary', { name: 'AI 创作助手区域', exact: true });
  await expect(handle).toHaveAttribute('aria-valuenow', '380');
  await handle.focus(); await page.keyboard.press('ArrowLeft');
  await expect(handle).toHaveAttribute('aria-valuenow', '396');
  const box = (await handle.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 120); await page.mouse.down();
  await page.mouse.move(box.x - 74, box.y + 120); await page.mouse.up();
  await expect(handle).toHaveAttribute('aria-valuenow', '476');
  await page.reload(); await expect(handle).toHaveAttribute('aria-valuenow', '476');
  await handle.focus(); await page.keyboard.press('End');
  await expect(handle).toHaveAttribute('aria-valuenow', '560');
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(sidebar).toBeVisible();
  await expect(handle).toHaveAttribute('aria-valuemin', '320');
  await expect(handle).toHaveAttribute('aria-valuenow', '560');
  await handle.press('Home');
  await expect(handle).toHaveAttribute('aria-valuenow', '320');
  await expect(page.getByRole('dialog', { name: 'AI 创作助手区域', exact: true })).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '剧本正文', exact: true })).toBeEditable();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('project changes restore separate conversations and drafts despite a foreign conversation URL', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations.push({ ...state.conversations[0], id: '401', project_id: '11', title: '项目二讨论' });
  state.messages['401'] = [];
  const url = '/e2e/assistant/fixtures/assistant-presentation-fixture.html?layout=standard';
  await page.goto(url);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('项目一的草稿');
  await page.goto(url + '&project=11&conversation=301');
  await expect(input).toHaveValue(''); await input.fill('项目二的草稿');
  await page.goto(url + '&project=10&conversation=401');
  await expect(input).toHaveValue('项目一的草稿');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(sent.path).toBe('/global/conversations/301/messages');
  expect(sent.body.execution_target).toEqual({ mode: 'standard', project_id: '10', workspace_id: '1' });
  await page.goto(url + '&project=11'); await expect(input).toHaveValue('项目二的草稿');
  await page.getByRole('button', { name: '新对话', exact: true }).click();
  await expect(input).toHaveValue('');
  expect(state.calls.find(call => call.method === 'POST' && call.path === '/global/conversations')!.body).toEqual({ project_id: '11' });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('shared canvas presentation uses the same anchored Skill list without standard panel classes', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${assistantSurface}?mentions=nodes`);
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  await expect(panel).not.toHaveClass(/ai-assistant-standard/);
  await panel.getByRole('button', { name: '选择 Skill', exact: true }).click();
  const list = page.getByRole('region', { name: '选择 Skill', exact: true });
  await expect(list.getByRole('checkbox', { name: '人物连续性', exact: true })).toBeVisible();
  await expect(page.getByRole('dialog', { name: /Skill/ })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(panel.getByRole('button', { name: '选择 Skill', exact: true })).toBeFocused();
  await panel.getByRole('button', { name: '添加附件', exact: true }).click();
  await expect(page.getByRole('menuitem', { name: '引用画布选中节点', exact: true })).toHaveAttribute('aria-disabled', 'true');
  await expect(page.getByRole('menuitem', { name: '引用当前内容', exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('fresh canvas attachment menu sends only selected nodes while @ searches the whole canvas', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations.splice(0);
  await page.goto(`${assistantSurface}?mentions=nodes&selectedNode=hero`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await input.fill('@雨夜');
  await expect(page.getByRole('menuitemcheckbox', { name: /雨夜车站/ })).toBeVisible();
  await input.press('Escape');
  await input.fill('只参考选中的近景');
  await page.getByRole('button', { name: '添加附件' }).click();
  const inspected = page.waitForRequest(request => request.url().endsWith('/subjects/metadata') && request.method() === 'POST');
  await page.getByRole('menuitem', { name: /画布/ }).click();
  expect((await inspected).postDataJSON().subjects).toEqual([expect.objectContaining({ kind: 'node', id: 'hero' })]);
  await expect(page.getByLabel('本次消息素材').getByRole('article', { name: 'Hero Closeup' })).toBeVisible();
  expect(state.conversations).toHaveLength(0);
  await input.press('Enter');
  await expect(input).toHaveValue('');
  const messages = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(messages).toHaveLength(1);
  expect(messages[0].body.subject_selection.subjects).toEqual([expect.objectContaining({ kind: 'node', id: 'hero' })]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`lightweight methods keep frozen versions and explicit clearing across refresh at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page); state.beginReply('保留旧方法。');
  state.tasks[0].skills = [{ id: state.skills[0].id, name: state.skills[0].name, content_version: '1', builtin: true }];
  state.skills[0].content_version = '2'; state.skills[0].enabled = false;
  state.skills.push({ ...state.skills[0], id: '801', name: '我的对白方法', builtin: false, enabled: true, content_version: '1' });
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  const dialog = page.getByRole('region', { name: '选择 Skill', exact: true });
  await expect(dialog.getByRole('textbox', { name: '搜索 Skill', exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: /上传|编辑|停用|删除/ })).toHaveCount(0);
  await expect(dialog.getByRole('link', { name: '管理 Skill', exact: true })).toHaveAttribute('href', '/settings/skills');
  await expect(dialog.getByRole('checkbox', { name: '人物连续性', exact: true })).toBeChecked();
  await expect(dialog.getByText('当前任务使用 v1，目录已更新到 v2', { exact: true })).toBeVisible();
  await dialog.getByRole('checkbox', { name: '我的对白方法', exact: true }).check();
  await page.keyboard.press('Escape');
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await page.getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible();
  // 保留已绑定的方法标记；Escape 结束斜杠候选选择后才提交正文。
  await input.fill('保留原方法，加入对白方法 /人物连续性 /我的对白方法');
  await input.press('Escape');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  expect(state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!.body.skills).toEqual([{ id: state.skills[0].id, content_version: '1' }, { id: '801', content_version: '1' }]);
  expect(state.tasks[0].status).toBe('queued');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  await dialog.getByRole('checkbox', { name: '人物连续性', exact: true }).uncheck();
  await dialog.getByRole('checkbox', { name: '我的对白方法', exact: true }).uncheck();
  await page.keyboard.press('Escape');
  await input.fill('清空手动方法后继续');
  await page.reload();
  await expect(input).toHaveValue('清空手动方法后继续');
  await expect(page.locator('.ai-assistant-field-token')).toHaveCount(0);
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sends = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends.at(-1)!.body).toMatchObject({ task_id: '501', skills: [], content: '清空手动方法后继续' });
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  await expect(dialog.getByRole('checkbox', { name: '我的对白方法', exact: true })).not.toBeChecked();
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: info.outputPath(`lightweight-methods-${width}.png`) });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('lightweight method discovery searches all pages and keeps unavailable reasons visible', async ({ page }) => {
  const state = await assistantFixture(page);
  for (let index = 0; index < 55; index++) state.skills.push({ ...state.skills[0], id: String(800 + index), name: `个人方法 ${index}`, builtin: false });
  state.skills.at(-1)!.compatible = false; state.skills.at(-1)!.issues = ['缺少未提供的工具'];
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  const dialog = page.getByRole('region', { name: '选择 Skill', exact: true });
  await expect(dialog.getByRole('checkbox', { name: '个人方法 48', exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: '加载更多 Skill', exact: true }).click();
  await expect(dialog.getByRole('checkbox', { name: '个人方法 54', exact: true })).toBeDisabled();
  await expect(dialog.getByText('缺少未提供的工具', { exact: true })).toBeVisible();
  await dialog.getByRole('textbox', { name: '搜索 Skill', exact: true }).fill('个人方法 53');
  await dialog.getByRole('checkbox', { name: '个人方法 53', exact: true }).check();
  await page.keyboard.press('Escape');
  await expect(page.locator('.ai-assistant-field-token').filter({ hasText: '/个人方法 53' })).toHaveText('/个人方法 53');
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  await expect(dialog.getByRole('checkbox', { name: '个人方法 53', exact: true })).toBeChecked();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`slash Skills confirm highlighted input tokens with real identity and restore across refresh at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.skills.splice(0, 1,
    ...['9007199254740993', '9007199254740995'].map(id => ({ ...state.skills[0], id, name: '同名对白方法', builtin: false })));
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('#同名');
  await expect(page.getByRole('menuitemcheckbox').filter({ hasText: '同名对白方法' })).toHaveCount(0);
  await input.fill('/同名');
  const choices = page.getByRole('menuitemcheckbox').filter({ hasText: '同名对白方法' });
  await expect(choices).toHaveCount(2);
  await expect(choices.nth(1)).toHaveAttribute('data-path-key', 'skill:9007199254740995:1');
  await input.press('ArrowDown'); await input.press('Enter');
  await expect(input).toHaveValue('/同名对白方法 ');
  const token = page.locator('.ai-assistant-field-token').filter({ hasText: '/同名对白方法' });
  await expect(token).toHaveText('/同名对白方法');
  await expect(choices).toHaveCount(0);
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  await page.screenshot({ path: info.outputPath(`skill-token-${width}.png`) });
  await input.fill('用所选方法分析对白 /同名对白方法');
  await page.reload();
  await expect(input).toHaveValue('用所选方法分析对白 /同名对白方法'); await expect(token).toBeVisible();
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  expect(state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!.body.skills).toEqual([{ id: '9007199254740995', content_version: '1' }]);
  await input.fill('/不存在');
  await page.getByRole('menuitemcheckbox').filter({ hasText: '浏览全部 Skill' }).click();
  const dialog = page.getByRole('region', { name: '选择 Skill', exact: true });
  await expect(dialog.getByRole('textbox', { name: '搜索 Skill', exact: true })).toBeVisible();
  await expect(dialog.getByRole('textbox', { name: '搜索 Skill', exact: true })).toBeFocused();
  await page.screenshot({ path: info.outputPath(`skill-mentions-${width}.png`) });
  await page.keyboard.press('Escape'); await expect(page.getByRole('button', { name: '选择 Skill', exact: true })).toBeFocused();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('desktop script and assistant preserve both drafts without binding the script to new messages', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`${root}/source?writing=script&episode=40`);
  const script = page.getByRole('textbox', { name: '剧本正文', exact: true });
  await script.fill('保留桌面正文里的输入');
  await page.evaluate(() => localStorage.setItem('short-drama:user:9007199254740993:assistant-draft:v1:301', JSON.stringify({
    version: 1, text: '保留助手未发送的输入', skills: [], contextKey: '10:source:', includeContext: true,
  })));
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  const sidebar = page.getByRole('complementary', { name: 'AI 创作助手区域', exact: true });
  const input = sidebar.getByRole('textbox', { name: '给助手的消息', exact: true });
  await expect(input).toHaveValue('保留助手未发送的输入');
  await expect(sidebar.getByRole('button', { name: /引用.*当前剧本/ })).toHaveCount(0);
  await expect(script).toBeEditable(); await script.focus(); await expect(script).toBeFocused();
  await page.keyboard.press('Escape'); await expect(sidebar).toBeVisible();
  await page.getByRole('button', { name: '关闭助手', exact: true }).click();
  await expect(script).toHaveText('保留桌面正文里的输入');
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  await expect(input).toHaveValue('保留助手未发送的输入');
  await script.focus(); await page.keyboard.press('ControlOrMeta+A');
  await sidebar.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(sent.body.script_reference).toBeNull();
  expect(sent.body).not.toHaveProperty('context');
  await expect(script).toHaveText('保留桌面正文里的输入');
  await page.goto(`${root}/assets?asset=501&assistant=open`);
  await expect(page.getByRole('region', { name: '素材 林晚', exact: true })).toBeVisible();
  await input.fill('@林');
  await page.getByRole('menuitemcheckbox', { name: '角色 · 林晚 素材', exact: true }).click();
  await expect(sidebar.getByRole('article', { name: '角色 · 林晚', exact: true })).toBeVisible();
  await input.fill('仅参考所选素材');
  await sidebar.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const materialSend = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).at(-1)!;
  expect(materialSend.body.script_reference).toBeNull();
  expect(materialSend.body.subject_selection.subjects).toMatchObject([{ kind: 'asset', id: '501', project_id: '10', revision: '1' }]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const fresh of [false, true]) test(`global composer freezes explicitly selected subjects, Skills and safe Markdown (fresh: ${fresh})`, async ({ page }, info) => {
  const state = await assistantFixture(page);
  if (fresh) state.conversations.splice(0);
  await page.goto(`${root}/assets?asset=501&assistant=open`);
  await expect(page.getByRole('region', { name: '素材 林晚', exact: true })).toBeVisible();
  const input = page.getByRole('textbox', { name: '给助手的消息' }); await expect(input).toBeVisible();
  await input.fill('一起分析人物动机 @林');
  await page.getByRole('menuitemcheckbox', { name: '角色 · 林晚 素材', exact: true }).click();
  await expect(page.getByLabel('本次消息素材', { exact: true })).toContainText('林晚');
  await page.getByRole('button', { name: '选择 Skill', exact: true }).click();
  const skillDialog = page.getByRole('region', { name: '选择 Skill', exact: true });
  await skillDialog.getByRole('checkbox', { name: '人物连续性' }).check();
  await page.keyboard.press('Escape');
  await expect(page.locator('.ai-assistant-field-token').filter({ hasText: '/人物连续性' })).toHaveText('/人物连续性');
  await expect(input).toHaveValue('一起分析人物动机 @角色 · 林晚 /人物连续性 ');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(sent.body).toMatchObject({ content: '一起分析人物动机 @角色 · 林晚 /人物连续性', new_task: true, model_config_id: '71', skills: [{ id: 'builtin:continuity', content_version: '1' }], subject_selection: { expected_input_revision: '0', retain_keys: [], subjects: [{ kind: 'asset', id: '501', project_id: '10', source_id: '10', revision: '1', source_kind: 'project' }] } });
  expect(sent.body).not.toHaveProperty('context');
  expect(sent.body).not.toHaveProperty('mode'); expect(sent.body).not.toHaveProperty('task');
  await expect(page.locator('.ai-assistant-reply h2')).toHaveText('创作建议');
  await expect(page.locator('.ai-assistant-reply strong')).toHaveText('克制');
  await expect(page.locator('.ai-assistant-reply script,.ai-assistant-reply a[href^="javascript:"]')).toHaveCount(0);
  expect(await page.evaluate(() => (window as any).__unsafe)).toBeUndefined();
  await input.fill('尚未发送的草稿');
  await page.getByRole('button', { name: '关闭助手', exact: true }).click();
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  await expect(input).toHaveValue('尚未发送的草稿');
  await page.screenshot({ path: info.outputPath('shared-assistant-1440.png') });
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(input).toBeVisible(); await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  await page.screenshot({ path: info.outputPath('shared-assistant-1280.png') });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

async function undoFixture(page: Page) {
  const state = await assistantFixture(page);
  state.beginReply('结构已保存。'); state.startOperation();
  state.messages['301'].push({ id: 'undo-question', task_id: '501', seq: 1, role: 'user', content: '创建两个角色', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { id: '9007199254740999', trace_visibility: 'visible', label: '保存到正文', tool_name: 'workbench__apply_standard_patch', result_refs: [{ kind: 'asset', id: '9007199254740993', project_id: '10', name: '新角色', row_version: '1', status: 'created' }] });
  state.finishOperation();
  const calls: any[] = [], receipts: any[] = []; const accepted = new Map<string, any>();
  let hash = 'a'.repeat(64), abort = false, conflict = false;
  await page.route('**/api/v1/assistant/operations/9007199254740999/undo*', async route => {
    const request = route.request(); const method = request.method();
    const body = method === 'POST' ? request.postDataJSON() : null; const key = request.headers()['idempotency-key'];
    calls.push({ method, body, key });
    if (method === 'GET') return route.fulfill({ json: {
      operation_id: '9007199254740999', preview_hash: hash, receipts,
      items: [
        { key: 'asset:9007199254740993', kind: 'asset', id: '9007199254740993', name: '新角色', allowed: !receipts.length, reason: receipts.length ? '这项内容已经撤销' : null, requires: [] },
        { key: 'asset:9007199254740995', kind: 'asset', id: '9007199254740995', name: '已被人工编辑的角色', allowed: false, reason: '对象已有后续变化', requires: [] },
      ],
    } });
    if (accepted.has(key)) return route.fulfill({ json: accepted.get(key), status: 201 });
    if (conflict) { conflict = false; hash = 'b'.repeat(64); return route.fulfill({ status: 409, json: { error: { code: 'assistant_undo_stale', message: '撤销预览已变化，输入保留，请重新核对' } } }); }
    const result = { id: '9007199254741001', operation_id: '9007199254740999', selected_keys: body.selected_keys, result_refs: [{ kind: 'asset', id: '9007199254740993', project_id: '10', name: '新角色', row_version: '2', status: 'deleted' }], created_at: time };
    receipts.push(result); accepted.set(key, result); hash = 'c'.repeat(64);
    state.operations[0].undo_receipts = [...receipts];
    if (abort) { abort = false; return route.abort('failed'); }
    return route.fulfill({ json: result, status: 201 });
  });
  return { ...state, undoCalls: calls, abortUndo: () => { abort = true; }, conflictUndo: () => { conflict = true; } };
}
async function openUndo(page: Page) {
  await page.goto(`${root}/source?assistant=open`);
  const trace = page.getByLabel('助手消息', { exact: true });
  await expect(trace.getByLabel('创作成果', { exact: true })).toBeVisible();
  await expect(trace.getByRole('button', { name: '预览批次撤销', exact: true })).toBeVisible();
  await trace.getByRole('button', { name: '预览批次撤销', exact: true }).click();
  return page.getByRole('dialog', { name: '撤销操作批次', exact: true });
}
for (const width of [1440, 1280]) test(`batch undo previews conflicts and executes only the explicit safe selection at ${width}px`, async ({ page }, info) => {
  const state = await undoFixture(page); await page.setViewportSize({ width, height: 1000 });
  const dialog = await openUndo(page);
  await expect(dialog.getByRole('checkbox', { name: '已被人工编辑的角色', exact: true })).toBeDisabled();
  await expect(dialog.getByRole('button', { name: '撤销所选内容', exact: true })).toBeDisabled();
  await dialog.getByRole('checkbox', { name: '新角色', exact: true }).check();
  await checkPrimaryButtonContrast(page, dialog.getByRole('button', { name: '撤销所选内容', exact: true }), info, `batch-undo-${width}`);
  await page.screenshot({ path: info.outputPath(`batch-undo-${width}.png`) });
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  await expect(dialog.getByRole('region', { name: '已保存的撤销回执' })).toContainText('已撤销 1 项');
  await dialog.getByRole('button', { name: '关闭并保留', exact: true }).click();
  const trace = page.getByLabel('助手消息', { exact: true });
  await expect(trace.getByLabel('批次撤销状态')).toContainText('已明确撤销 1 项变更');
  const card = trace.getByRole('article', { name: '素材成果：新角色', exact: true });
  await expect(card).toContainText('已撤销本项变更'); await expect(card.getByRole('link')).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText('保存到正文', { exact: true }).click();
  await expect(card).toContainText('已撤销本项变更'); await expect(card.getByRole('link')).toHaveCount(0);
  expect(state.undoCalls.filter(call => call.method === 'POST').map(call => call.body)).toEqual([{ preview_hash: 'a'.repeat(64), selected_keys: ['asset:9007199254740993'] }]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});
for (const kind of ['canvas_node', 'sound_line']) test(`batch undo keeps explicit native dependencies and restored ${kind} status`, async ({ page }) => {
  const state = await assistantFixture(page); await page.setViewportSize({ width: 1280, height: 1000 });
  state.beginReply('成果已保存。'); state.startOperation();
  state.messages['301'].push({ id: 'native-undo-question', task_id: '501', seq: 1, role: 'user', content: '创建内容', references: [], artifacts: [], created_at: time });
  const native = kind === 'canvas_node'; const title = native ? '更新画布' : '保存到正文';
  const ref = { kind, id: 'native_piece', project_id: '10', canvas_id: 'saved-canvas', name: native ? '雨夜节点' : '旁白 · 雨夜台词', status: 'created' };
  Object.assign(state.operations[0], { trace_visibility: 'visible', label: title, tool_name: native ? 'workbench__apply_canvas_patch' : 'workbench__apply_standard_patch', result_refs: [ref] }); state.finishOperation();
  const receipts: any[] = [], requests: any[] = [];
  await page.route('**/api/v1/assistant/operations/801/undo*', async route => {
    const request = route.request();
    if (request.method() === 'GET') return route.fulfill({ json: { operation_id: '801', preview_hash: 'a'.repeat(64), receipts, items: [
      { key: `${kind}:native_piece`, kind, id: 'native_piece', name: ref.name, allowed: !receipts.length, reason: null, requires: native ? ['canvas_edge:edge'] : [] },
      ...(native ? [{ key: 'canvas_edge:edge', kind: 'canvas_edge', id: 'edge', name: '连线：雨夜节点 → 清晨节点', allowed: !receipts.length, reason: null, requires: [] }] : []),
    ] } });
    const body = request.postDataJSON(); requests.push(body);
    if (native && !body.selected_keys.includes('canvas_edge:edge')) return route.fulfill({ status: 409, json: { error: { code: 'assistant_undo_dependencies', message: '请明确同时选择必须撤销的关联内容' } } });
    const receipt = { id: '901', operation_id: '801', selected_keys: body.selected_keys, result_refs: [{ ...ref, status: 'deleted' }], created_at: time };
    receipts.push(receipt); state.operations[0].undo_receipts = [...receipts];
    return route.fulfill({ status: 201, json: receipt });
  });
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText(title, { exact: true }).click();
  await trace.getByRole('button', { name: '预览批次撤销', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '撤销操作批次', exact: true });
  await dialog.getByRole('checkbox', { name: ref.name, exact: true }).check();
  if (native) await expect(dialog.getByText('须同时选择：连线：雨夜节点 → 清晨节点', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  if (native) {
    await expect(dialog.getByRole('checkbox', { name: ref.name, exact: true })).toBeChecked();
    await dialog.getByRole('checkbox', { name: '连线：雨夜节点 → 清晨节点', exact: true }).check();
    await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  }
  await expect(dialog.getByRole('region', { name: '已保存的撤销回执' })).toBeVisible();
  await dialog.getByRole('button', { name: '关闭并保留', exact: true }).click();
  const card = trace.getByRole('article', { name: `${native ? '节点' : '台词'}成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已撤销本项变更'); await expect(card.getByRole('link')).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText(title, { exact: true }).click();
  await expect(card).toContainText('已撤销本项变更');
  expect(requests.at(-1).selected_keys).toEqual(native ? ['canvas_node:native_piece', 'canvas_edge:edge'] : ['sound_line:native_piece']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const outcome of ['succeeded', 'failed']) test(`media batch undo restores a voice binding after ${outcome} and retains its receipt on refresh`, async ({ page }) => {
  const state = await assistantFixture(page);
  state.beginReply('已保存媒体产物。'); state.startOperation();
  state.messages['301'].push({ id: 'media-undo-question', task_id: '501', seq: 1, role: 'user', content: '生成角色音色', references: [], artifacts: [], created_at: time });
  const ref = { kind: 'asset', id: state.asset.id, project_id: '10', name: '雨夜音色', status: 'adopted', media_role: 'character_voice', media_kind: 'audio', media_id: '7001', voice_version: '1' };
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', result_refs: [ref] }); state.finishOperation();
  Object.assign(state.operations[0], { outcome, state_version: '3' });
  const receipts: any[] = [], requests: any[] = [];
  await page.route('**/api/v1/assistant/operations/801/undo*', async route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { operation_id: '801', preview_hash: 'a'.repeat(64), receipts, items: [{ key: `character_voice:${ref.id}`, kind: 'character_voice', id: ref.id, name: ref.name, allowed: !receipts.length, requires: [] }] } });
    const body = route.request().postDataJSON(); requests.push(body);
    const receipt = { id: '901', operation_id: '801', selected_keys: body.selected_keys, result_refs: [{ ...ref, media_id: null, voice_version: '2', status: 'updated' }], created_at: time };
    receipts.push(receipt); state.operations[0].undo_receipts = [...receipts];
    return route.fulfill({ status: 201, json: receipt });
  });
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('生成媒体', { exact: true }).click();
  await trace.getByRole('button', { name: '预览批次撤销', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '撤销操作批次', exact: true });
  await dialog.getByRole('checkbox', { name: ref.name, exact: true }).check();
  await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  await expect(dialog.getByRole('region', { name: '已保存的撤销回执' })).toBeVisible();
  await dialog.getByRole('button', { name: '关闭并保留', exact: true }).click();
  const card = trace.getByRole('article', { name: '素材成果：雨夜音色', exact: true });
  await expect(card).toContainText('已撤销本项变更'); await expect(card).toContainText('音色版本 2');
  await expect(card.getByRole('button', { name: '试听生成音色', exact: true })).toHaveCount(0);
  await expect(card.getByRole('link')).toHaveAttribute('href', `/projects/10/assets?asset=${ref.id}`);
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText('生成媒体', { exact: true }).click();
  await expect(card).toContainText('已撤销本项变更'); expect(requests).toHaveLength(1);
  expect(state.operations[0].outcome).toBe(outcome);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('pending history and batch undo can reconcile their original requests without mutual deadlock', async ({ page }) => {
  const state = await undoFixture(page); state.messages['301'][0].id = '1001';
  const revisions: any[] = [];
  await page.route('**/api/v1/assistant/global/conversations/301/messages/1001/revisions', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    revisions.push({ body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] });
    return route.fulfill({ status: 409, json: { error: { code: 'assistant_history_dependency', message: '此讨论已有工具依赖，请保留草稿并发送新消息纠正' } } });
  });
  await page.goto(root + '/source?assistant=open');
  await page.evaluate(() => {
    localStorage.setItem('short-drama:user:9007199254740993:assistant-history:v1:301', JSON.stringify({ version: 1, messageId: '1001', key: 'original-history', pending: true, body: { kind: 'edit', row_version: '1', content: '保留的讨论修订' } }));
    localStorage.setItem('short-drama:user:9007199254740993:assistant-undo:v1:301', JSON.stringify({ version: 1, operationId: '9007199254740999', key: 'original-undo', pending: true, body: { preview_hash: 'a'.repeat(64), selected_keys: ['asset:9007199254740993'] } }));
  });
  await page.reload();
  const undo = page.getByRole('dialog', { name: '撤销操作批次', exact: true });
  await expect(undo.getByRole('button', { name: '使用原撤销请求核对', exact: true })).toBeEnabled();
  await undo.getByRole('button', { name: '使用原撤销请求核对', exact: true }).click();
  await expect(undo.getByRole('region', { name: '已保存的撤销回执' })).toBeVisible();
  await undo.getByRole('button', { name: '关闭并保留', exact: true }).click();
  const history = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  await expect(history.getByRole('button', { name: '使用原请求核对', exact: true })).toBeEnabled();
  await history.getByRole('button', { name: '使用原请求核对', exact: true }).click();
  await expect(history.getByRole('textbox', { name: '修订讨论正文', exact: true })).toHaveValue('保留的讨论修订');
  await expect(history.getByRole('button', { name: '舍弃修订草稿', exact: true })).toBeVisible();
  expect(revisions).toEqual([{ body: { kind: 'edit', row_version: '1', content: '保留的讨论修订' }, key: 'original-history' }]);
  expect(state.undoCalls.filter(call => call.method === 'POST')[0].key).toBe('original-undo');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('an uncertain batch undo reuses its exact preview and selection after refresh', async ({ page }) => {
  const state = await undoFixture(page); let dialog = await openUndo(page);
  await dialog.getByRole('checkbox', { name: '新角色', exact: true }).check();
  state.abortUndo(); await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  await expect(dialog.getByRole('button', { name: '使用原撤销请求核对', exact: true })).toBeEnabled();
  await page.reload(); dialog = page.getByRole('dialog', { name: '撤销操作批次', exact: true });
  await expect(dialog.getByRole('checkbox', { name: '新角色', exact: true })).toBeChecked();
  await expect(dialog.getByRole('checkbox', { name: '新角色', exact: true })).toBeDisabled();
  await dialog.getByRole('button', { name: '使用原撤销请求核对', exact: true }).click();
  await expect(dialog.getByRole('region', { name: '已保存的撤销回执' })).toContainText('已撤销 1 项');
  const attempts = state.undoCalls.filter(call => call.method === 'POST');
  expect(attempts).toHaveLength(2); expect(attempts[1]).toEqual(attempts[0]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});
test('a stale batch undo keeps the selection until the user adopts a fresh preview', async ({ page }) => {
  const state = await undoFixture(page); const dialog = await openUndo(page);
  await dialog.getByRole('checkbox', { name: '新角色', exact: true }).check();
  state.conflictUndo(); await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  await dialog.getByRole('button', { name: '重新核对预览', exact: true }).click();
  await expect(dialog.getByRole('checkbox', { name: '新角色', exact: true })).toBeDisabled();
  await dialog.getByRole('button', { name: '采用新预览', exact: true }).click();
  await expect(dialog.getByRole('checkbox', { name: '新角色', exact: true })).toBeChecked();
  await dialog.getByRole('button', { name: '撤销所选内容', exact: true }).click();
  await expect(dialog.getByRole('region', { name: '已保存的撤销回执' })).toContainText('已撤销 1 项');
  const attempts = state.undoCalls.filter(call => call.method === 'POST');
  expect(attempts.map(call => call.body.preview_hash)).toEqual(['a'.repeat(64), 'b'.repeat(64)]);
  expect(attempts[1].key).not.toBe(attempts[0].key);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

async function restoreLegacyDiscussionDraft(page: Page, kind: 'edit' | 'regenerate' = 'edit') {
  const content = await page.locator('[data-message-id="1001"]').innerText();
  await page.evaluate(({ content, kind }) => localStorage.setItem('short-drama:user:9007199254740993:assistant-history:v1:301', JSON.stringify({
    version: 1, messageId: '1001', key: 'legacy-discussion-draft', pending: false,
    body: { kind, row_version: '1', ...(kind === 'edit' ? { content } : {}) },
  })), { content, kind });
  await page.reload();
}

for (const width of [1440, 1280]) test(`legacy discussion drafts can finish while user messages expose no editing actions at ${width}px`, async ({ page }, info) => {
  const state = await assistantFixture(page); await page.setViewportSize({ width, height: 1000 });
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('textbox', { name: '给助手的消息', exact: true }).fill('原始的纯讨论');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const source = page.locator('[data-message-id="1001"]');
  await expect(source.getByRole('button')).toHaveCount(0);
  await restoreLegacyDiscussionDraft(page);
  const dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  await dialog.getByRole('textbox', { name: '修订讨论正文' }).fill('只讨论前三秒冲突，保留克制的对白');
  await expect(dialog.getByRole('button', { name: '保存并重新回答', exact: true })).toBeEnabled();
  await page.screenshot({ path: info.outputPath(`discussion-edit-${width}.png`) });
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await dialog.getByRole('button', { name: '保存并重新回答', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(source).toContainText('只讨论前三秒冲突');
  await expect(page.locator('.ai-assistant-turn')).toContainText('修订后的讨论回复');
  expect(state.messages['301']).toHaveLength(2);
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(1);
  await expect(source.getByRole('button')).toHaveCount(0);
  await page.locator('.ai-assistant-turn').getByRole('button', { name: '查看讨论修订记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '讨论修订记录', exact: true });
  await history.getByText(/^编辑前 ·/).click();
  await expect(history).toContainText('创作建议');
  await history.getByRole('button', { name: '关闭并保留', exact: true }).click();
  await page.reload(); await expect(page.locator('[data-message-id="1001"]')).toContainText('只讨论前三秒冲突');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('an uncertain discussion revision survives refresh and reuses its exact original request', async ({ page }) => {
  const state = await assistantFixture(page); await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('这是一段纯讨论');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await restoreLegacyDiscussionDraft(page);
  let dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  await dialog.getByRole('textbox', { name: '修订讨论正文' }).fill('受理不明时保留的修订');
  state.abortNextRevision(); await dialog.getByRole('button', { name: '保存并重新回答', exact: true }).click();
  await expect(dialog.getByRole('button', { name: '使用原请求核对', exact: true })).toBeEnabled();
  await page.reload(); dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  await expect(dialog.getByRole('textbox', { name: '修订讨论正文' })).toHaveValue('受理不明时保留的修订');
  await expect(dialog.getByRole('textbox', { name: '修订讨论正文' })).toBeDisabled();
  await dialog.getByRole('button', { name: '使用原请求核对', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  const attempts = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/revisions'));
  expect(attempts).toHaveLength(2); expect(attempts[1]).toEqual(attempts[0]);
  expect(state.messages['301']).toHaveLength(2);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('discussion version conflicts preserve draft and require reviewing the current message', async ({ page }) => {
  const state = await assistantFixture(page); await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('原始纯讨论');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await restoreLegacyDiscussionDraft(page);
  const dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  const text = dialog.getByRole('textbox', { name: '修订讨论正文' }); await text.fill('本机修订不能丢失');
  state.conflictNextRevision(); await dialog.getByRole('button', { name: '保存并重新回答', exact: true }).click();
  await expect(text).toHaveValue('本机修订不能丢失');
  await dialog.getByRole('button', { name: '重新核对', exact: true }).click();
  await expect(dialog.getByRole('button', { name: '保存并重新回答', exact: true })).toBeDisabled();
  await dialog.getByText('核对当前消息', { exact: true }).click();
  await expect(dialog).toContainText('其他标签页保存的新版本');
  await dialog.getByRole('button', { name: '采用当前消息版本', exact: true }).click();
  await expect(text).toHaveValue('本机修订不能丢失');
  await dialog.getByRole('button', { name: '保存并重新回答', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/revisions')).map(call => call.body.row_version)).toEqual(['1', '2']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('regenerating a discussion keeps its source text and replaces only its original reply', async ({ page }) => {
  const state = await assistantFixture(page); await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('textbox', { name: '给助手的消息' }).fill('保留这条用户原文');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const source = page.locator('[data-message-id="1001"]');
  await restoreLegacyDiscussionDraft(page, 'regenerate');
  const dialog = page.getByRole('dialog', { name: '重新回答', exact: true });
  await expect(dialog).toContainText('保留用户原文');
  await expect(dialog.getByRole('textbox', { name: '修订讨论正文' })).toHaveCount(0);
  await dialog.getByRole('button', { name: '重新回答这段讨论', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(source).toContainText('保留这条用户原文');
  await expect(page.locator('.ai-assistant-turn')).toContainText('修订后的讨论回复');
  expect(state.messages['301']).toHaveLength(2);
  const revised = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/revisions'))!;
  expect(revised.body).toEqual({ kind: 'regenerate', row_version: '1' });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('protected discussions offer a new correcting message without rewriting history', async ({ page }) => {
  const state = await assistantFixture(page); await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息' }); await input.fill('已经成为执行依据的讨论');
  await page.getByRole('button', { name: '发送', exact: true }).click(); state.denyHistory();
  await restoreLegacyDiscussionDraft(page);
  const dialog = page.getByRole('dialog', { name: '编辑讨论', exact: true });
  await expect(dialog.getByRole('button', { name: '保存并重新回答', exact: true })).toBeDisabled();
  await expect(dialog).toContainText('此讨论已被后续创作使用');
  await expect(dialog).not.toContainText('记忆');
  await dialog.getByRole('button', { name: '用新消息纠正', exact: true }).click();
  await expect(dialog).not.toBeVisible(); await expect(input).toHaveValue('纠正此前讨论：已经成为执行依据的讨论');
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/revisions'))).toHaveLength(0);
  expect(state.messages['301'][0].content).toBe('已经成为执行依据的讨论');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a saved receipt clears the original send after refreshing a failed lookup', async ({ page }) => {
  const state = await assistantFixture(page); state.abortNextSend();
  await page.route('**/messages/receipt', route => route.fulfill({ status: 503, json: {} }), { times: 1 });
  await page.goto(`${assistantSurface}?layout=standard`);
  const input = page.getByRole('textbox', { name: '给助手的消息' }); await expect(input).toBeVisible();
  await input.fill('普通问答');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
  const details = await openAssistantFeedback(page);
  await expect(details.getByRole('button', { name: '核对发送结果', exact: true })).toBeVisible();
  await expect(panel.getByRole('button', { name: '发送', exact: true })).toBeDisabled();
  await page.reload();
  await expect(page.locator('[data-message-id="1001"]')).toHaveText('普通问答');
  await expect(input).toHaveValue('');
  const sends = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends).toHaveLength(1); expect(sends[0].body).not.toHaveProperty('context');
  expect(state.calls.find(call => call.path.endsWith('/messages/receipt'))?.key).toBe(sends[0].key);
  expect(state.messages['301'].filter(item => item.role === 'user')).toHaveLength(1);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('closing the assistant ignores a delayed new conversation response and preserves the current draft', async ({ page }) => {
  const state = await assistantFixture(page);
  let releaseCreate = () => {};
  const heldCreate = new Promise<void>(resolve => { releaseCreate = resolve; });
  await page.route('**/api/v1/assistant/global/conversations', async route => {
    if (route.request().method() !== 'POST') return route.fallback();
    await heldCreate;
    return route.fallback();
  });
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息' });
  await expect(input).toBeVisible(); await expect(page).toHaveURL(/conversation=301/);
  await input.fill('保留在当前对话里的草稿');
  const newConversation = page.getByRole('button', { name: '新对话', exact: true, includeHidden: true });
  const createdRequest = page.waitForRequest(request => request.method() === 'POST' && new URL(request.url()).pathname === '/api/v1/assistant/global/conversations');
  await newConversation.click(); await createdRequest;
  await expect(newConversation).toHaveClass(/ant-btn-loading/);
  await page.getByRole('button', { name: '关闭助手', exact: true }).click();
  await expect(input).toBeHidden();
  const createdResponse = page.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/v1/assistant/global/conversations');
  releaseCreate(); await createdResponse;
  await expect(newConversation).not.toHaveClass(/ant-btn-loading/);
  await expect(input).toBeHidden();
  await expect(page.getByRole('button', { name: 'AI 创作助手', exact: true })).toHaveAttribute('aria-expanded', 'false');
  await expect(page).toHaveURL(/conversation=301/);
  expect(state.conversations).toHaveLength(2);
  await page.getByRole('button', { name: 'AI 创作助手', exact: true }).click();
  await expect(input).toHaveValue('保留在当前对话里的草稿');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('global history renames and permanently deletes conversations without archive entries', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${root}/source?assistant=open`); await expect(page.getByRole('textbox', { name: '给助手的消息' })).toBeVisible();
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '对话记录', exact: true });
  await expect(dialog.getByRole('textbox', { name: '搜索对话' })).toHaveAttribute('placeholder', '搜索对话标题');
  await dialog.getByRole('button', { name: '管理对话故事讨论' }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  const titleInput = dialog.getByRole('textbox', { name: '对话名称' });
  await expect(titleInput).toHaveAttribute('maxlength', '120');
  await titleInput.fill('');
  await titleInput.pressSequentially('a'.repeat(121));
  await expect(titleInput).toHaveValue('a'.repeat(120));
  await titleInput.fill('修改后的讨论'); await dialog.getByRole('button', { name: '保存', exact: true }).click();
  await expect(dialog.locator('.ai-assistant-history-entry strong')).toHaveText('修改后的讨论');
  await expect(dialog.getByText('包含归档对话')).toHaveCount(0);
  await dialog.getByRole('button', { name: '管理对话修改后的讨论' }).click(); await page.getByRole('menuitem', { name: '删除', exact: true }).click();
  const confirmation = page.getByRole('dialog', { name: '删除对话', exact: true }); await confirmation.getByRole('button', { name: '永久删除', exact: true }).click();
  await expect.poll(() => state.conversations[0].status).toBe('deleted');
  await dialog.getByRole('button', { name: '关闭', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '给助手的消息' })).toHaveCount(0);
  await page.getByRole('button', { name: '新对话', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '给助手的消息' })).toBeEditable(); await expect(page).toHaveURL(/conversation=302/);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('generated conversation title events update the open history entry', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations[0].title = '新对话';
  state.emit('conversation.title.updated', { title: '雨夜车站人物关系', row_version: '2' });
  await page.goto(`${root}/source?assistant=open`);
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await expect(history.getByRole('button', { name: '管理对话雨夜车站人物关系', exact: true })).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('an older title event does not overwrite a newer manual rename', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations[0].title = '新对话';
  await page.goto(`${root}/source?assistant=open`);
  await expect(page.getByRole('textbox', { name: '给助手的消息' })).toBeVisible();
  await expect.poll(() => state.cursors.length).toBeGreaterThan(0);
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await history.getByRole('button', { name: '管理对话新对话', exact: true }).click();
  await page.getByRole('menuitem', { name: '重命名', exact: true }).click();
  state.conversations[0].row_version = '2';
  await history.getByRole('textbox', { name: '对话名称' }).fill('用户指定标题');
  await history.getByRole('button', { name: '保存', exact: true }).click();
  await expect(history.getByRole('button', { name: '管理对话用户指定标题', exact: true })).toBeVisible();
  state.emit('conversation.title.updated', { title: '迟到的自动标题', row_version: '2' });
  await expect.poll(() => state.cursors.some((cursor) => cursor >= 1)).toBe(true);
  await expect(history.getByRole('button', { name: '管理对话用户指定标题', exact: true })).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('count confirmation sends an anchored choice without discarding a draft', async ({ page }) => {
  const state = await assistantFixture(page);
  state.messages['301'] = [{ id: '1010', role: 'assistant', seq: 1, content: '是否调整为 5 集？',
    references: [{ type: 'count_confirmation', request_id: '1009' }], artifacts: [], created_at: new Date().toISOString() }];
  await page.goto('/e2e/assistant/fixtures/assistant-presentation-fixture.html?layout=standard&conversation=301');
  const draft = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await draft.fill('尚未发送的新想法');
  await page.getByRole('button', { name: '保留现状', exact: true }).click();
  await expect.poll(() => state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages')).map(call => call.body.count_decision))
    .toEqual([{ request_id: '1009', choice: 'keep' }]);
  await expect(draft).toHaveValue('尚未发送的新想法');
  const decision = state.calls.find(call => call.body?.count_decision)!.body;
  expect(decision.subject_selection.subjects).toEqual([]);
  for (const field of ['attachment_ids', 'active_subject', 'skills', 'director_edit']) expect(decision).not.toHaveProperty(field);
  expect(state.errors).toEqual([]);
});

test('a burst of refreshes waits for the current snapshot and requests one newer snapshot', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${assistantSurface}?layout=standard`);
  await expect(page.getByRole('textbox', { name: '给助手的消息' })).toBeEnabled();
  const delayed = state.delaySnapshot();
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await delayed.requested;
  const count = () => state.calls.filter(call => call.path.endsWith('/state')).length;
  const before = count();
  try {
    const aborted = await page.evaluate(() => {
      const abort = AbortController.prototype.abort;
      let aborted = 0;
      AbortController.prototype.abort = function (reason) { aborted++; abort.call(this, reason); };
      try { for (let i = 0; i < 5; i++) window.dispatchEvent(new Event('agent-run-updated')); }
      finally { AbortController.prototype.abort = abort; }
      return aborted;
    });
    expect(aborted).toBe(0);
  } finally { delayed.release(); }
  await expect.poll(count).toBe(before + 1);
});

test('conversation title created before the runtime snapshot is visible in the heading', async ({ page }) => {
  const state = await assistantFixture(page);
  state.conversations[0].title = '新对话';
  let emitted = false;
  await page.route('**/api/v1/assistant/global/conversations/301/state?**', (route) => {
    if (!emitted) {
      emitted = true;
      Object.assign(state.conversations[0], { title: '快照前生成的标题', row_version: '2' });
      state.emit('conversation.title.updated', { title: '快照前生成的标题', row_version: '2' });
    }
    return route.fulfill({ json: {
      conversation_id: '301', title: state.conversations[0].title, conversation_version: state.conversations[0].row_version, snapshot_cursor: 1, resume_cursor: 1,
      messages: { items: [], total: 0, offset: 0, limit: 50 },
      tasks: [], runs: [], operations: [], inputs: [], trace_blocks: [], pending_questions: [],
      has_more_trace: false, trace_before_seq: null, has_more_tasks: false, has_more_operations: false,
    } });
  });
  await page.goto('/e2e/assistant/fixtures/assistant-presentation-fixture.html');
  await expect(page.locator('.ai-assistant-heading span')).toHaveText('快照前生成的标题');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('conversation history keeps a newer server title from another session', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.goto(`${root}/source?assistant=open`);
  await expect(page.getByRole('textbox', { name: '给助手的消息' })).toBeVisible();
  Object.assign(state.conversations[0], { title: '另一窗口的标题', row_version: '3' });
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await expect(history.getByRole('button', { name: '管理对话另一窗口的标题', exact: true })).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('current references remain above the composer and new messages preserve the history reading position', async ({ page }) => {
  const state = await assistantFixture(page);
  state.messages['301'].push(...Array.from({ length: 65 }, (_, index) => ({ id: String(2000 + index), seq: index + 1,
    role: index % 2 ? 'assistant' : 'user', content: `第 ${index + 1} 条故事讨论。${'补充人物动机与故事冲突。'.repeat(12)}`, references: [], artifacts: [], created_at: time })));
  await page.goto(`${root}/source?assistant=open`);
  const log = page.getByLabel('助手消息', { exact: true });
  const context = page.getByRole('button', { name: '添加附件', exact: true });
  await expect(log).toBeVisible(); await expect(context).toBeVisible();
  await expect.poll(() => log.evaluate(node => node.scrollHeight - node.clientHeight)).toBeGreaterThan(500);
  const contextAtBottom = (await context.boundingBox())!;
  await log.evaluate(node => { node.scrollTop = 120; node.dispatchEvent(new Event('scroll')); });
  const contextWhileReading = (await context.boundingBox())!;
  expect(Math.abs(contextWhileReading.y - contextAtBottom.y)).toBeLessThanOrEqual(1);
  const bounds = (await log.boundingBox())!;
  expect(contextWhileReading.y).toBeGreaterThanOrEqual(bounds.y + bounds.height - 1);
  await log.evaluate(node => { node.scrollTop = 0; node.dispatchEvent(new Event('scroll')); });
  const anchor = page.locator('[data-message-id="2015"]');
  const anchorBefore = (await anchor.boundingBox())!;
  await page.getByRole('button', { name: '载入更早', exact: true }).click();
  await expect(page.locator('[data-message-id="2000"]')).toHaveCount(1);
  expect(Math.abs((await anchor.boundingBox())!.y - anchorBefore.y)).toBeLessThanOrEqual(1);
  const scrollBefore = await log.evaluate(node => node.scrollTop);
  state.messages['301'].push({ id: 'newest-reply', seq: 66, role: 'assistant', content: '新的回复已经完成，原有阅读位置应保留。', references: [], artifacts: [], created_at: time });
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect(page.getByRole('button', { name: '查看最新消息', exact: true })).toBeVisible();
  expect(Math.abs(await log.evaluate(node => node.scrollTop) - scrollBefore)).toBeLessThanOrEqual(1);
  await page.getByRole('button', { name: '查看最新消息', exact: true }).click();
  await expect(page.locator('[data-message-id="newest-reply"]')).toBeInViewport();
  await expect(context).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('streaming and completed replies retain the same bubble width and content inset', async ({ page }) => {
  const state = await assistantFixture(page);
  const text = '这是一段正在形成的创作建议，先保留人物目标，再加强阻碍。';
  state.messages['301'].push({ id: 'question-901', seq: 1, role: 'user', content: '请分析人物目标', references: [], artifacts: [], created_at: time });
  state.beginReply(text);
  await page.goto(`${root}/source?assistant=open`);
  const streaming = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(streaming).toHaveText(text);
  const before = (await streaming.boundingBox())!;
  state.finishReply(text);
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  const completed = page.locator('[data-message-id="reply-901"] .ai-assistant-reply');
  await expect(completed).toHaveText(text); await expect(streaming).toHaveCount(0);
  const after = (await completed.boundingBox())!;
  expect(Math.abs(after.x - before.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(after.width - before.width)).toBeLessThanOrEqual(1);
  await expect(page.locator('[data-message-id="reply-901"]').getByRole('button', { name: '复制回复', exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`explicit resync replays active text and keeps one trace without new writes at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.messages['301'].push({ id: 'question-901', task_id: '501', seq: 1, role: 'user', content: '讨论人物目标', references: [], artifacts: [], created_at: time });
  state.beginReply('保留片段'); state.startOperation();
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
  const streaming = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(streaming).toHaveText('保留片段');
  await expect(page.getByRole('region', { name: '执行详情', exact: true })).toHaveCount(1);
  state.emit('assistant.delta', { turn_id: 'reply-901', offset: 4, delta: '，补齐后续。' });
  state.nextStream('event: resync\ndata: {"code":"agent_event_resync_required"}\n\n');
  await expect.poll(() => state.cursors.filter(value => value === 0).length).toBeGreaterThanOrEqual(2);
  await expect(streaming).toHaveText('保留片段，补齐后续。');
  await expect(page.getByRole('region', { name: '执行详情', exact: true })).toHaveCount(1);
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('failed native delivery retires unverified text and keeps the verified failure notice', async ({ page }) => {
  const state = await assistantFixture(page);
  const claim = '分镜已经全部交付。';
  const run = state.beginReply(claim);
  await page.goto(`${root}/source?assistant=open`);
  const log = page.getByLabel('助手消息', { exact: true });
  await expect(log.getByText(claim)).toBeVisible();
  const error = { code: 'standard_delivery_incomplete', message: '第 9 镜未关联素材。' };
  Object.assign(run, { status: 'failed', row_version: '2', finished_at: time, error });
  state.emit('run.finished', { status: 'failed', error });
  state.emit('message.created', { id: 'delivery-notice', seq: 2, role: 'assistant', kind: 'notice', content: error.message });
  await expect(log.getByText(error.message)).toBeVisible();
  await expect(log.getByText(claim)).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a missing SSE sequence reloads the snapshot before replaying the complete active reply', async ({ page }) => {
  const state = await assistantFixture(page);
  state.beginReply('开头');
  await page.goto(`${root}/source?assistant=open`);
  const streaming = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(streaming).toHaveText('开头');
  state.emit('assistant.delta', { turn_id: 'reply-901', offset: 2, delta: '中间' });
  state.emit('assistant.delta', { turn_id: 'reply-901', offset: 4, delta: '结尾' });
  state.nextStream(`data: ${JSON.stringify({ seq: 3, event_type: 'assistant.delta', run_id: '901', payload: { turn_id: 'reply-901', offset: 4, delta: '结尾' }, created_at: time })}\n\n`);
  await expect.poll(() => state.cursors.filter(value => value === 0).length).toBeGreaterThanOrEqual(2);
  await expect(streaming).toHaveText('开头中间结尾');
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('an expired stream cursor returns to snapshot resume while a temporary retry keeps private text', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('持续保留');
  await page.goto(`${root}/source?assistant=open`);
  const streaming = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(streaming).toHaveText('持续保留');
  state.nextStream('event: retry\ndata: {"code":"agent_stream_unavailable"}\n\n');
  await expect.poll(() => state.cursors.length).toBeGreaterThanOrEqual(2);
  await expect(streaming).toHaveText('持续保留');
  state.nextStream(JSON.stringify({ error: { code: 'agent_event_resync_required' } }), 409);
  state.emit('assistant.delta', { turn_id: 'reply-901', offset: 4, delta: '，恢复完整。' });
  await expect.poll(() => state.cursors.filter(value => value === 0).length).toBeGreaterThanOrEqual(2);
  await expect(streaming).toHaveText('持续保留，恢复完整。');
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a delayed snapshot cannot rewind a settled trace or a stopped task', async ({ page }) => {
  const state = await assistantFixture(page);
  state.messages['301'].push({ id: 'question-901', task_id: '501', seq: 1, role: 'user', content: '讨论人物目标', references: [], artifacts: [], created_at: time });
  state.beginReply('保留讨论'); state.startOperation();
  await page.goto(`${root}/source?assistant=open`); await expandAssistantProcesses(page);
  const trace = page.getByRole('region', { name: '执行详情', exact: true });
  await expect(trace).toBeVisible();
  const delayed = state.delaySnapshot();
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await delayed.requested;
  try {
    state.finishOperation();
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(page.getByText('已停止回复。', { exact: true })).toBeVisible();
  } finally { delayed.release(); }
  await expect(page.getByText('已停止回复。', { exact: true })).toBeVisible();
  await expect(trace.locator('.assistant-process-summary')).toHaveAttribute('aria-expanded', 'false');
  await expandAssistantProcesses(page);
  await expect(trace.locator('.assistant-trace-status')).toHaveText('已完成');
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('access-ended rejects delayed private snapshots and stops reconnecting', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('不能复活的私人片段');
  await page.goto(`${root}/source?assistant=open`);
  const streaming = page.locator('.ai-assistant-streaming .ai-assistant-reply');
  await expect(streaming).toHaveText('不能复活的私人片段');
  const delayed = state.delaySnapshot();
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await delayed.requested;
  try {
    state.nextStream('event: access-ended\ndata: {"code":"agent_access_ended"}\n\n');
    await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true }).getByText('对话访问已结束，请核对登录与项目权限。', { exact: true })).toBeVisible();
  } finally { delayed.release(); }
  await expect(streaming).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: '给助手的消息', exact: true })).toBeDisabled();
  const connections = state.cursors.length;
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  expect(state.cursors.length).toBe(connections);
  expect(state.calls.filter(call => call.method !== 'GET')).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('mention keyboard selection and Chinese composition do not submit before explicit Enter', async ({ page }) => {
  const state = await assistantFixture(page);
  await page.route('**/api/v1/projects/10/assets**', route => new URL(route.request().url()).searchParams.get('q') === '没有匹配的素材'
    ? route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 20 } })
    : route.fallback());
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('@没有匹配的素材');
  const closeReferences = page.getByRole('button', { name: '关闭引用列表', exact: true });
  await expect(page.getByText('没有匹配的项目素材', { exact: true })).toBeVisible();
  await closeReferences.focus();
  await page.keyboard.press('Escape');
  await expect(closeReferences).toBeHidden();
  await expect(input).toBeFocused();
  await input.fill('@林');
  await expect(page.getByRole('menuitemcheckbox', { name: '林晚 素材', exact: true })).toBeVisible();
  await input.press('ArrowDown'); await input.press('ArrowUp'); await input.press('Enter');
  await expect(page.locator('.ai-assistant-composer').getByRole('article', { name: '林晚', exact: true })).toBeVisible();
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  await input.fill('一起分析人物');
  await input.dispatchEvent('compositionstart');
  await input.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true });
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  await input.dispatchEvent('compositionend');
  await input.press('Shift+Enter'); await expect(input).toHaveValue('一起分析人物\n');
  await input.press('Enter'); await expect(input).toHaveValue('');
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(1);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const layout of ['standard', 'canvas']) for (const width of [1280, 1600]) {
  test(`reply indicator and live execution disclosure in ${layout} at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    const state = await assistantFixture(page);
    const run = state.beginReply();
    state.messages['301'].push(
      { id: 'prior-answer', seq: 1, event_seq: 0, role: 'assistant', content: '上一次讨论：保留雨夜站台。', references: [], artifacts: [], created_at: time },
      { id: 'waiting-question', seq: 2, event_seq: 1, task_id: '501', role: 'user', content: '帮我完善人物动机。', references: [], artifacts: [], created_at: time },
    );
    await page.goto(layout === 'standard' ? `${assistantSurface}?layout=standard` : assistantSurface);
    const panel = page.getByRole('region', { name: 'AI 创作助手', exact: true });
    const log = panel.getByLabel('助手消息', { exact: true });
    const waiting = log.getByRole('status').filter({ hasText: '等待回复' });
    const mark = waiting.locator('.assistantReplyMark');
    await expect(mark).toBeVisible();
    await expect(log.locator('.ai-assistant-bubble-reply').last().locator('.assistantReplyMark')).toBeVisible();
    await expect(mark).toHaveCSS('width', '24px');
    await expect(mark).toHaveCSS('height', '3px');
    await expect.poll(() => mark.evaluate(element => element.getAnimations().length)).toBe(1);
    const markX = (await mark.boundingBox())!.x;
    const question = (await log.locator('.ai-assistant-bubble-user').boundingBox())!;
    const prior = (await log.locator('.ai-assistant-bubble-reply').first().boundingBox())!;
    const gap = (await waiting.boundingBox())!.y - (question.y + question.height);
    expect(gap).toBeGreaterThanOrEqual(6);
    expect(gap).toBeLessThanOrEqual(10);
    expect(question.y - (prior.y + prior.height)).toBeGreaterThan(gap);
    await panel.screenshot({ path: info.outputPath('waiting.png') });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await expect.poll(() => mark.evaluate(element => element.getAnimations().length)).toBe(0);
    await expect(mark).toBeVisible();

    const preview = '先判断她为什么在发现钥匙后没有立刻离开。';
    const thinking = runtimeTraceBlock('250', { kind: 'reasoning', started_seq: 2, title: '思考',
      channels: { reasoning: { preview, offset: 0, total_bytes: Buffer.byteLength(preview), truncated: false } } });
    state.traceBlocks.push(thinking);
    state.emit('trace.block', thinking);
    const process = log.getByRole('button', { name: '执行详情', exact: true });
    const thought = log.getByText(preview, { exact: true });
    const summary = log.locator('.assistant-reasoning-block summary').first();
    await expect(process).toHaveAttribute('aria-expanded', 'true');
    await expect(thought).toBeVisible();
    const nextPreview = '接着核对她离开前看到了什么。';
    const nextThinking = runtimeTraceBlock('251', { kind: 'reasoning', started_seq: 3, title: '思考',
      channels: { reasoning: { preview: nextPreview, offset: 0, total_bytes: Buffer.byteLength(nextPreview), truncated: false } } });
    state.traceBlocks.push(nextThinking);
    state.emit('trace.block', nextThinking);
    await expect(log.getByText(nextPreview, { exact: true })).toBeVisible();
    await expect(thought).toBeHidden();
    await summary.press('Enter');
    await expect(thought).toBeVisible();
    const content = '她留下来，是因为那把钥匙能证明哥哥来过站台。\n她先把钥匙收好。';
    const eventSeq = state.emit('assistant.delta', { turn_id: 'reply-901', offset: 0, delta: content });
    const reply = log.locator('.ai-assistant-streaming .ai-assistant-reply');
    await expect(reply).toHaveText(content);
    await expect(reply.locator('p')).toHaveCSS('white-space', 'pre-line');
    await expect(waiting).toHaveCount(0);
    expect((await reply.boundingBox())!.x).toBe(markX);
    await expect(thought).toBeVisible();
    await panel.screenshot({ path: info.outputPath('streaming.png') });

    const saved = { id: 'reply-901', role: 'assistant', kind: 'reply', seq: 3, content, references: [], artifacts: [],
      text_parts: [{ turn_id: 'reply-901', event_seq: eventSeq, content }] };
    const savedSeq = state.emit('message.created', saved);
    state.messages['301'].push({ ...saved, run_id: '901', event_seq: savedSeq, created_at: time });
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(log.locator('[data-message-id="reply-901"]')).toHaveText(content);
    await expect(waiting).toHaveCount(0);
    await expect(thought).toBeVisible();
    await summary.focus();
    run.status = 'succeeded';
    state.tasks[0].status = 'succeeded';
    state.emit('run.finished', { status: 'succeeded' });
    await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
    await expect(process).toHaveAttribute('aria-expanded', 'false');
    await expect(process).toBeFocused();
    await expect(thought).toHaveCount(0);
    await expect(log.getByText(content, { exact: true })).toHaveCount(1);
    await panel.screenshot({ path: info.outputPath('finished.png') });
    await process.press('Enter');
    await expect(thought).toBeHidden();
    await summary.press('Enter');
    await expect(thought).toBeVisible();
    expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
  });
}

test('a run start from the event stream enables Stop before the refreshed snapshot', async ({ page }) => {
  const state = await assistantFixture(page);
  const run = state.beginReply();
  run.status = 'queued';
  await page.goto(`${assistantSurface}?layout=standard`);
  await expect(page.locator('.assistantReplyMark')).toBeVisible();
  await expect.poll(() => state.cursors.length).toBeGreaterThan(0);
  const delayed = state.delaySnapshot();
  run.status = 'running';
  state.emit('run.started', { run_id: '901' });
  try {
    await delayed.requested;
    await expect(page.getByRole('button', { name: '停止当前回复', exact: true })).toBeEnabled();
  } finally {
    delayed.release();
  }
});

test('the Sender stops a streaming reply without clearing the draft', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const state = await assistantFixture(page); state.beginReply();
  state.messages['301'].push({ id: 'waiting-question', task_id: '501', seq: 1, role: 'user', content: '帮我完善人物动机', references: [], artifacts: [], created_at: time });
  await page.goto(`${assistantSurface}?layout=standard`);
  const sender = page.locator('.ai-assistant-sender');
  await expect(page.locator('.assistantReplyWaiting')).toHaveCount(1);
  await expect(page.locator('.ai-assistant-streaming')).toHaveCount(0);
  await expect(sender.getByRole('button', { name: '停止当前回复', exact: true })).toBeEnabled();
  await expect(page.locator('.ai-assistant-user').getByRole('button')).toHaveCount(0);
  await expect(page.locator('.ai-assistant-composer')).not.toContainText('正在回复');
  await expect(page.locator('.ai-assistant-composer')).not.toContainText('补充当前任务');
  state.emit('assistant.delta', { turn_id: 'reply-901', offset: 0, delta: '首字之后的真实正文' });
  await expect(page.locator('.ai-assistant-streaming .ai-assistant-reply')).toHaveText('首字之后的真实正文');
  await expect(page.locator('.assistantReplyWaiting')).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('下一条可以补充，也可以改方向');
  await sender.getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(input).toHaveValue('下一条可以补充，也可以改方向');
  await expect(sender.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a message after stopping reconciles a lost response before replying once', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('原来的方向');
  await page.goto(`${assistantSurface}?layout=standard`);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible();
  state.abortNextSend();
  await page.getByRole('textbox', { name: '给助手的消息', exact: true }).fill('改成悬疑方向，保留已保存的角色');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.locator('[data-message-id="1001"]')).toBeVisible();
  await expect.poll(() => state.tasks[0].status).toBe('queued');
  const sends = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'));
  expect(sends).toHaveLength(1); expect(sends[0].body.task_id).toBe('501');
  expect(state.calls.find(call => call.path.endsWith('/messages/receipt'))?.key).toBe(sends[0].key);
  expect(state.messages['301']).toHaveLength(1); expect(state.tasks).toHaveLength(1);
  expect(state.calls.filter(call => call.path.endsWith('/control')).map(call => call.body.kind)).toEqual(['stop']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a message waits while a newer stop from another tab is settling', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('原来的方向');
  await page.goto(`${assistantSurface}?layout=standard`);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeVisible();
  await page.route('**/api/v1/assistant/global/conversations/301/messages', route => {
    if (route.request().method() === 'POST') Object.assign(state.tasks[0], { control_seq: '2', control_state: 'stop_pending', status: 'running' });
    return route.fallback();
  });
  await page.getByRole('textbox', { name: '给助手的消息', exact: true }).fill('补充人物动机');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByRole('region', { name: 'AI 创作助手', exact: true }).getByText('正在停止当前操作，请等待结算后发送补充要求', { exact: true })).toBeVisible();
  expect(state.tasks[0].control_state).toBe('stop_pending'); expect(state.tasks[0].control_seq).toBe('2');
  expect(state.messages['301']).toHaveLength(0);
  await expect.poll(() => page.evaluate(() => localStorage.getItem('short-drama:user:9007199254740993:assistant-pending-control:v1:301'))).toBeNull();
  expect(state.calls.filter(call => call.path.endsWith('/control')).map(call => call.body.kind)).toEqual(['stop']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('sending after stopping keeps task context and starts fresh after completion without a task selector', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('正在分析当前故事。');
  await page.goto(root + '/source?assistant=open');
  await expect(page.getByRole('combobox', { name: '消息所属任务' })).toHaveCount(0);
  await expect(page.getByText('独立新任务', { exact: true })).toHaveCount(0);
  await expect(page.getByText('补充当前任务', { exact: true })).toHaveCount(0);
  await expect(page.locator('.ai-assistant-task-controls')).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('补充：人物知道真相，但暂时不说。');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toHaveCount(0);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  await expect.poll(() => state.tasks[0].status).toBe('queued');
  expect(state.calls.filter(call => call.path.endsWith('/control')).map(call => call.body.kind)).toEqual(['stop']);
  const supplement = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))[0];
  expect(supplement.body.task_id).toBe('501'); expect(supplement.body).not.toHaveProperty('new_task');
  expect(state.tasks).toHaveLength(1);
  state.finishReply('当前故事已经分析完毕。');
  await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect(page.getByText('当前故事已经分析完毕。', { exact: true })).toBeVisible();
  await input.fill('另开一个故事');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const independent = state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))[1];
  expect(independent.body.new_task).toBe(true); expect(independent.body).not.toHaveProperty('task_id');
  expect(independent.body).not.toHaveProperty('context'); expect(independent.body).not.toHaveProperty('skills');
  expect(independent.body.execution_target).toEqual({ mode: 'standard', project_id: '10', workspace_id: '20' }); expect(independent.body).not.toHaveProperty('memory_project_ids');
  expect(state.tasks).toHaveLength(2);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('stopping a claimed operation retains its receipt and the next direction resumes through one normal send', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('正在核对目标。'); state.startOperation();
  state.messages['301'].push({ id: 'task-question', task_id: '501', seq: 1, role: 'user', content: '讨论故事', references: [], artifacts: [], created_at: time });
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await expect(trace).toContainText('核对写入目标'); await expect(trace).toContainText('执行中');
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(page.getByRole('button', { name: '停止当前回复' })).toBeDisabled();
  await expect(trace).toContainText('执行中'); expect(state.operations[0].outcome).toBe('running');
  state.finishOperation(); await page.evaluate(() => window.dispatchEvent(new Event('agent-run-updated')));
  await expect(trace.locator('.assistant-process-summary')).toHaveAttribute('aria-expanded', 'false');
  await expandAssistantProcesses(page);
  await expect(trace.getByRole('region', { name: '执行详情', exact: true })).toContainText('已完成');
  await expect(page.getByRole('button', { name: '明确继续', exact: true })).toHaveCount(0);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('改成悬疑方向，保留已保存内容'); await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  await expect.poll(() => state.tasks[0].status).toBe('queued');
  const supplement = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(supplement.body.task_id).toBe('501'); expect(supplement.key).toBeTruthy();
  expect(state.calls.filter(call => call.path.endsWith('/control')).map(call => call.body.kind)).toEqual(['stop']);
  expect(state.operations).toHaveLength(1); expect(state.operations[0].outcome).toBe('succeeded');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`skill steps keep frozen execution details private and restore their summary at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.beginReply('按指定方法检查对白。'); state.startOperation(); state.finishOperation();
  state.messages['301'].push({ id: 'skill-question', task_id: '501', seq: 1, role: 'user', content: '用这两项方法检查对白', references: [], artifacts: [], created_at: time });
  const manual = { activation_id: '9007199254740993', skill_id: 'script.v1', name: '对白动机方法', content_version: '2', package_checksum: 'a'.repeat(64), source: 'manual', purpose: '用户手动指定', active: true, plan_revision: '1', created_at: time };
  const automatic = { ...manual, activation_id: '9007199254740995', skill_id: '9007199254740997', name: '雨夜连续性方法', content_version: '7', source: 'auto', purpose: '检查道具与动作的衔接' };
  Object.assign(state.tasks[0], { skill_activations: [manual, { ...manual, activation_id: '9007199254740999', name: '已移除的旧方法', active: false }, { ...manual, activation_id: '9007199254741001', name: '暂缺能力的方法', issue: '当前任务尚无方法所需工具：apply_standard_patch' }, automatic] });
  Object.assign(state.operations[0], { tool_name: 'search_skills', result_refs: [] });
  state.operations.push(
    { ...state.operations[0], id: '802', call_id: '602', tool_name: 'load_skill', result_refs: [{ kind: 'skill', ...automatic }] },
    { ...state.operations[0], id: '803', call_id: '603', tool_name: 'read_skill_resource', skill_activations: [manual, automatic], result_refs: [{ kind: 'skill_resource', ...automatic, path: 'references/continuity.md', offset: 4000, next_offset: 8000 }] },
  );
  await page.route('**/api/v1/assistant/operations/803', route => route.fulfill({ json: { ...state.operations[2], result: { activation_id: automatic.activation_id, path: 'references/continuity.md', offset: 4000, next_offset: 8000, content: '冻结版本七的连续性资料片段。' } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);

  const steps = page.getByRole('region', { name: '执行详情', exact: true });
  await expect(steps.locator('.assistant-process-details').getByRole('button')).toHaveCount(0);
  await expect(steps.locator('.assistant-trace-status')).toHaveText(['已完成', '已完成']);
  await expect(steps.getByRole('listitem')).toHaveCount(2);
  await expect(steps).not.toContainText('×2');
  await expect(page.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await expect(page.getByText('冻结版本七的连续性资料片段。', { exact: true })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('skill-steps.png') });
  await page.reload(); await expandAssistantProcesses(page);
  await expect(steps.locator('.assistant-trace-status')).toHaveText(['已完成', '已完成']);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`standard result cards recover real references, deletion and receipts at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.asset.id = '9007199254740993';
  state.asset.name = '雨夜车站里的林晚';
  state.shots[0].id = '9007199254740995';
  const refs = [
    { kind: 'asset', id: state.asset.id, project_id: '10', name: state.asset.name, row_version: '1', status: 'created' },
    { kind: 'shot', id: state.shots[0].id, project_id: '10', name: '开场分镜', row_version: '2', status: 'updated' },
    { kind: 'asset', id: '9007199254740997', project_id: '10', name: '已移除的旧道具', row_version: '3', status: 'deleted' },
  ];
  state.beginReply('已保存。'); state.startOperation();
  state.messages['301'].push({ id: 'standard-question', task_id: '501', seq: 1, role: 'user', content: '创建素材与分镜', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { id: '9007199254740999', tool_name: 'workbench__apply_standard_patch', result_refs: refs });
  state.finishOperation();
  await page.route('**/api/v1/assistant/operations/9007199254740999', route => route.fulfill({ json: { ...state.operations[0], result: { project_id: '10', result_refs: refs, already_applied: false } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('保存到正文', { exact: true }).click();
  await expect(trace.locator('.ai-assistant-result-card')).toHaveCount(3);
  await expect(trace.getByRole('article', { name: `素材成果：${state.asset.name}`, exact: true })).toContainText('已创建');
  await expect(trace.getByRole('article', { name: '分镜成果：开场分镜', exact: true })).toContainText('已修改');
  await expect(trace.getByRole('article', { name: '素材成果：已移除的旧道具', exact: true }).getByRole('link')).toHaveCount(0);
  const assetLink = trace.getByRole('link', { name: state.asset.name, exact: true });
  await expect(assetLink).toHaveAttribute('href', '/projects/10/assets?asset=9007199254740993');
  await expect(trace.getByRole('link', { name: '开场分镜', exact: true })).toHaveAttribute('href', '/projects/10/storyboard?shot=9007199254740995');
  await assetLink.focus(); await expect(assetLink).toBeFocused();
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  await page.screenshot({ path: info.outputPath(`standard-results-${width}.png`) });
  const bounds = await trace.boundingBox(); expect(bounds).not.toBeNull(); expect(bounds!.x).toBeGreaterThanOrEqual(0); expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page);
  await trace.getByText('保存到正文', { exact: true }).click();
  await expect(trace.locator('.ai-assistant-result-card')).toHaveCount(3);
  await assetLink.click();
  await expect(page).toHaveURL(/\/projects\/10\/assets\?asset=9007199254740993/);
  await expect(page.getByRole('region', { name: `素材 ${state.asset.name}`, exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '素材名称', exact: true })).toHaveValue(state.asset.name);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`media batches retain a pending stop until saved outputs settle at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.beginReply('正在生成图片。'); state.startOperation();
  state.messages['301'].push({ id: 'media-question', task_id: '501', seq: 1, role: 'user', content: '为已选素材生成两张图片', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', outcome: 'waiting_media', phase: 'waiting_media', state_version: '2' });
  Object.assign(state.tasks[0], { status: 'waiting_media', phase: 'waiting_media' });
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await expect(trace.getByText('生成媒体', { exact: true })).toBeVisible();
  await expect(trace.getByText('等待生成', { exact: true })).toBeVisible();
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await expect(page.getByRole('button', { name: '停止当前回复' })).toBeDisabled();
  expect(state.operations[0].outcome).toBe('waiting_media');
  const ref = { kind: 'asset', id: '9007199254740993', project_id: '10', name: '图片组 9007199254740995', status: 'adopted', row_version: '2', image_group_id: '9007199254740995', primary_version: '2', generated_count: 2, requested_count: 2 };
  state.operations[0].result_refs = [ref]; state.finishOperation();
  await page.reload(); await expandAssistantProcesses(page);
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: `素材成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已设为主图');
  await expect(card).toContainText('已生成 2 / 2 张');
  await expect(card.getByRole('link')).toHaveAttribute('href', '/projects/10/assets?asset=9007199254740993&source_image_group=9007199254740995');
  await card.getByRole('link').focus(); await expect(card.getByRole('link')).toBeFocused();
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  expect(await trace.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: info.outputPath(`assistant-media-batch-${width}.png`) });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`character voice results preview the actual generated sample at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.beginReply('角色音色已生成并采用。'); state.startOperation();
  state.messages['301'].push({ id: 'voice-question', task_id: '501', seq: 1, role: 'user', content: '为已选角色生成一个音色', references: [], artifacts: [], created_at: time });
  const ref = { kind: 'asset', id: state.asset.id, project_id: '10', name: '林晚 · 角色音色', status: 'adopted', row_version: '2', voice_version: '9007199254740993', media_kind: 'audio', media_role: 'character_voice', media_id: '9007199254740997', generation_id: '9007199254740995', generated_count: 1, requested_count: 1 };
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', result_refs: [ref] }); state.finishOperation();
  let fail = true, sampleUrl: string | null = null;
  await page.route(`**/api/v1/projects/10/characters/${state.asset.id}/voice`, route => {
    if (fail) { fail = false; return route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: '样音读取暂时失败' } } }); }
    return route.fulfill({ json: { row_version: 6, record_id: 'newer-record', current_voice: { media_id: 'newer-media', url: 'data:audio/wav;base64,UklGRg==', duration_ms: 4000, row_version: 6 }, candidates: [{ record_id: 'original-record', task_id: ref.generation_id, status: 'succeeded', can_resume: false, media_id: ref.media_id, duration_ms: 3200, url: sampleUrl, description: '本次生成的沉稳男声', preview_text: '本次明确的试音文本', adoptable: true }] } });
  });
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: `素材成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已自动采用'); await expect(card).toContainText('音色版本 9007199254740993');
  await expect(card).toContainText('已生成 1 / 1 个音色');
  await expect(card.getByRole('link')).toHaveAttribute('href', `/projects/10/assets?asset=${state.asset.id}`);
  const preview = card.getByRole('button', { name: '试听生成音色', exact: true });
  await preview.focus(); await expect(preview).toBeFocused();
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  await page.screenshot({ path: info.outputPath(`assistant-voice-result-${width}.png`) });
  await preview.click();
  const dialog = page.getByRole('dialog', { name: '试听生成音色', exact: true });
  await expect(dialog.getByRole('alert')).toContainText('服务暂时不可用，请稍后重试。');
  await dialog.getByRole('button', { name: '重新读取样音', exact: true }).click();
  await expect(dialog.getByText('样音地址暂不可用。', { exact: true })).toBeVisible();
  sampleUrl = 'data:audio/wav;base64,UklGRg==';
  await dialog.getByRole('button', { name: '刷新样音地址', exact: true }).click();
  await expect(dialog.getByText('本次生成的沉稳男声', { exact: true })).toBeVisible();
  await expect(dialog.getByLabel('试听本次生成音色')).toHaveAttribute('src', sampleUrl);
  await expect(dialog.getByText('样音 3.20 秒', { exact: true })).toBeVisible();
  expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  const bounds = (await dialog.boundingBox())!; expect(bounds.x).toBeGreaterThanOrEqual(0); expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
  await page.screenshot({ path: info.outputPath(`assistant-voice-preview-${width}.png`) });
  await dialog.getByRole('button', { name: '关闭', exact: true }).click();
  await expect(preview).toBeFocused();
  ref.status = 'source_unavailable'; await page.reload(); await expandAssistantProcesses(page);
  await trace.getByText('生成媒体', { exact: true }).click();
  await expect(card.getByRole('link')).toHaveCount(0); await expect(card.getByRole('button')).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`standard video result opens the saved shot video at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.shots[0].id = '9007199254740993';
  state.beginReply('视频已生成并采用。'); state.startOperation();
  state.messages['301'].push({ id: 'video-question', task_id: '501', seq: 1, role: 'user', content: '为已选分镜生成视频', references: [], artifacts: [], created_at: time });
  const ref = { kind: 'shot', id: state.shots[0].id, project_id: '10', name: '雨夜站台视频', status: 'adopted', row_version: '6', media_kind: 'video', generation_id: '9007199254740995', generated_count: 1, requested_count: 1 };
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', result_refs: [ref] }); state.finishOperation();
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: `分镜成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已自动采用');
  await expect(card).toContainText('已生成 1 / 1 段，其他结果保留在私人任务和素材');
  const link = card.getByRole('link');
  await expect(link).toHaveAttribute('href', '/projects/10/storyboard?shot=9007199254740993&source_media=video');
  await link.focus(); await expect(link).toBeFocused();
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  expect(await trace.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: info.outputPath(`assistant-standard-video-${width}.png`) });
  await link.click();
  await expect(page).toHaveURL(/source_media=video/);
  await expect(page.getByRole('tab', { name: '分镜视频', exact: true })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByLabel('分镜视频预览', { exact: true })).toBeVisible();
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) for (const mediaKind of ['image', 'video', 'audio'] as const) test(`canvas ${mediaKind} media cards keep native results, quantities and source availability at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.beginReply('媒体已生成并回填。'); state.startOperation();
  state.messages['301'].push({ id: 'canvas-media-question', task_id: '501', seq: 1, role: 'user', content: '为已选节点生成媒体', references: [], artifacts: [], created_at: time });
  const ref = { kind: 'canvas_node', id: 'node-9007199254740993', project_id: '10', canvas_id: 'canvas-key', name: '雨夜画面与声音', status: 'bound', row_version: '6', private_revision: '8', media_kind: mediaKind, generation_id: '9007199254740995', generated_count: 1, requested_count: 1 };
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', result_refs: [ref] }); state.finishOperation();
  await page.route('**/api/v1/assistant/operations/801', route => route.fulfill({ json: { ...state.operations[0], result: { operation_id: '801', settled: true, items: [{ media_kind: mediaKind, generation_id: ref.generation_id, status: 'succeeded', result: { bound: true } }] } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: `节点成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已回填节点'); await expect(card).toContainText('参数版本 8');
  await expect(card).toContainText(`已生成 1 / 1 ${mediaKind === 'image' ? '张' : '段'}，其他结果保留在私人任务和素材`);
  const link = card.getByRole('link');
  await expect(link).toHaveAttribute('href', '/canvas-app/canvas/canvas-key?node=node-9007199254740993');
  await link.focus(); await expect(link).toBeFocused();
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  expect(await trace.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: info.outputPath(`assistant-canvas-${mediaKind}-${width}.png`) });
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  state.operations[0].result_refs = [{ ...ref, status: 'source_unavailable' }];
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText('生成媒体', { exact: true }).click();
  await expect(card).toContainText('来源不可用'); await expect(card.getByRole('link')).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('media reconciliation and adoption conflicts keep the original receipt and saved group visible', async ({ page }) => {
  const state = await assistantFixture(page);
  state.beginReply('核对原请求'); state.startOperation();
  state.messages['301'].push({ id: 'media-unknown-question', task_id: '501', seq: 1, role: 'user', content: '为已选素材生成两张图片', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', outcome: 'reconciling', phase: 'reconciling', state_version: '3' });
  Object.assign(state.tasks[0], { status: 'waiting_media', phase: 'reconciling' });
  await page.goto(root + '/source?assistant=open');
  const trace = page.getByLabel('助手消息', { exact: true });
  await expect(trace.getByText('核实中', { exact: true })).toBeVisible();
  const ref = { kind: 'asset', id: '501', project_id: '10', name: '图片组 701', status: 'adoption_conflict', image_group_id: '701', generated_count: 1, requested_count: 2 };
  Object.assign(state.operations[0], { outcome: 'conflict', phase: 'terminal', state_version: '4', result_refs: [ref], error: { code: 'assistant_media_batch_failed', message: '成功产物已保存，请核对' } });
  Object.assign(state.tasks[0], { status: 'paused_error', phase: 'terminal', active_operation: null, row_version: '4' });
  await page.route('**/api/v1/assistant/operations/801', route => route.fulfill({ json: { ...state.operations[0], result: { operation_id: '801', settled: true, items: [{ generation_id: '9011', status: 'conflict', result: { image_group_id: '701', adopted: false } }] } } }));
  await page.reload();
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: '素材成果：图片组 701', exact: true });
  await expect(card).toContainText('回填有冲突'); await expect(card).toContainText('已生成 1 / 2 张');
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`on demand image reads show a simple status row without raw receipts at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  state.beginReply('按已选图位读取图片。'); state.startOperation();
  state.messages['301'].push({ id: 'read-image-question', task_id: '501', seq: 1, role: 'user', content: '查看这张图片的构图', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { tool_name: 'read_image_content' }); state.finishOperation();
  const result = { group_id: '9007199254740993', item_id: '9007199254740995', media_id: '9007199254740997', source_changed: false, delivery: 'next_model_input' };
  await page.route('**/api/v1/assistant/operations/801', route => route.fulfill({ json: { ...state.operations[0], result } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);

  const steps = page.getByRole('region', { name: '执行详情', exact: true });
  await expect(steps.locator('.assistant-process-details').getByRole('button')).toHaveCount(0);
  await expect(steps).toContainText('读取图片');
  await expect(page.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await expect(page.locator('.ai-assistant-receipt')).toHaveCount(0);
  await page.screenshot({ path: info.outputPath('image-read-step.png') });
  await page.reload(); await expandAssistantProcesses(page);
  await expect(steps.locator('.assistant-trace-status')).toHaveText('已完成');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`image primary cards show adoption, versions and exact group locations at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  const ref = { kind: 'asset', id: '9007199254740993', project_id: '10', name: '图片组 9007199254740995 · 图位 2',
    row_version: '6', status: 'adopted', image_group_id: '9007199254740995', image_slot_id: '9007199254740997', primary_version: '3', item_version: '2' };
  state.beginReply('已将第二张设为主图。'); state.startOperation();
  state.messages['301'].push({ id: 'primary-question', task_id: '501', seq: 1, role: 'user', content: '把第二张设为主图', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { id: '9007199254740999', tool_name: 'workbench__set_image_group_primary', result_refs: [ref] });
  state.finishOperation();
  await page.route('**/api/v1/assistant/operations/9007199254740999', route => route.fulfill({ json: { ...state.operations[0], result: { adopted: true, result_refs: [ref], already_applied: false } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('设置主图', { exact: true }).click();
  const card = trace.getByRole('article', { name: `素材成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已设为主图');
  await expect(card).toContainText('保存版本 6');
  await expect(card).toContainText('主图版本 3');
  await expect(card).toContainText('图位版本 2');
  const link = card.getByRole('link', { name: ref.name, exact: true });
  await expect(link).toHaveAttribute('href', '/projects/10/assets?asset=9007199254740993&source_image_group=9007199254740995&source_image_slot=9007199254740997');
  await link.focus(); await expect(link).toBeFocused();
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page);
  await trace.getByText('设置主图', { exact: true }).click();
  await expect(card).toContainText('已设为主图');
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  expect(await trace.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath(`image-primary-${width}.png`) });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`canvas result cards preserve node locations, private versions and deletion at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  const refs = [
    { kind: 'canvas_node', id: 'assistant-9007199254740999-story', project_id: '10', canvas_id: 'canvas-key', name: '雨夜故事文本', row_version: '1', private_revision: '1', status: 'created' },
    { kind: 'canvas_node', id: 'old-image', project_id: '10', canvas_id: 'canvas-key', name: '已移除的画面', row_version: '3', private_revision: '0', status: 'deleted' },
  ];
  state.beginReply('节点已保存。'); state.startOperation();
  state.messages['301'].push({ id: 'canvas-question', task_id: '501', seq: 1, role: 'user', content: '创建文本节点', references: [], artifacts: [], created_at: time });
  Object.assign(state.operations[0], { id: '9007199254740999', tool_name: 'workbench__apply_canvas_patch', result_refs: refs });
  state.finishOperation();
  await page.route('**/api/v1/assistant/operations/9007199254740999', route => route.fulfill({ json: { ...state.operations[0], result: { project_id: '10', canvas_id: 'canvas-key', canvas_revision: '4', result_refs: refs, already_applied: false } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('更新画布', { exact: true }).click();
  const card = trace.getByRole('article', { name: '节点成果：雨夜故事文本', exact: true });
  await expect(card).toContainText('已创建');
  await expect(card).toContainText('保存版本 1');
  await expect(card).toContainText('参数版本 1');
  await expect(trace.getByRole('article', { name: '节点成果：已移除的画面', exact: true })).toContainText('已删除');
  await expect(trace.getByRole('article', { name: '节点成果：已移除的画面', exact: true }).getByRole('link')).toHaveCount(0);
  const link = card.getByRole('link', { name: '雨夜故事文本', exact: true });
  await expect(link).toHaveAttribute('href', '/canvas-app/canvas/canvas-key?node=assistant-9007199254740999-story');
  await link.focus(); await expect(link).toBeFocused();
  await expect(trace.getByRole('button', { name: '预览批次撤销', exact: true })).toBeVisible();
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page);
  await trace.getByText('更新画布', { exact: true }).click();
  await expect(trace.locator('.ai-assistant-result-card')).toHaveCount(2);
  const bounds = await trace.boundingBox(); expect(bounds).not.toBeNull(); expect(bounds!.x).toBeGreaterThanOrEqual(0); expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  await expect.poll(() => trace.evaluate(element => element.getAnimations({ subtree: true }).every(animation => animation.playState !== 'running'))).toBe(true);
  await page.screenshot({ path: info.outputPath(`canvas-results-${width}.png`) });
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('assistant library picker keeps long image names horizontal and references only after confirmation', async ({ page }, info) => {
  const state = await assistantFixture(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  const name = '图片-383638354857562112-1';
  const asset = { asset_id: '7001', media_id: '9901', name, media_type: 'image', row_version: '1',
    url: 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240"><rect width="320" height="240" fill="#324560"/><circle cx="160" cy="120" r="60" fill="#9dbbd9"/></svg>') };
  await page.route('**/api/v1/media-library/items?**', route => {
    const query = new URL(route.request().url()).searchParams;
    const items = query.get('media_type') === 'image' && name.includes(query.get('name') ?? '') ? [asset] : [];
    return route.fulfill({ json: { items, total: items.length, offset: 0, limit: 20 } });
  });
  await page.route(`**/api/v1/media-library/items/${asset.asset_id}`, route => route.fulfill({ json: asset }));
  await page.goto(`${root}/source?assistant=open&conversation=301`);
  await page.getByRole('button', { name: '添加附件', exact: true }).click();
  await page.getByRole('menuitem', { name: '从资产库选择', exact: true }).click();
  const dialog = page.getByRole('dialog');
  const title = dialog.getByText(name, { exact: true });
  await expect(title).toBeVisible();
  expect((await title.boundingBox())!.height).toBeLessThan(32);
  const assetButton = dialog.getByRole('button', { name, exact: true });
  const confirm = dialog.getByRole('button', { name: '引用素材', exact: true });
  await expect(confirm).toBeDisabled();
  const preview = dialog.getByRole('button', { name: `预览${name}`, exact: true });
  await preview.click();
  await expect(page.locator('.ant-image-preview-img')).toHaveAttribute('alt', name);
  await page.keyboard.press('Escape');
  await expect(page.locator('.ant-image-preview-img')).toHaveCount(0);
  await expect(preview).toBeFocused();
  await dialog.getByRole('textbox', { name: '搜索素材', exact: true }).fill('没有匹配');
  await expect(dialog.getByText('没有匹配的素材', { exact: true })).toBeVisible();
  await dialog.getByRole('textbox', { name: '搜索素材', exact: true }).fill('383638');
  await assetButton.click();
  await expect(assetButton).toHaveAttribute('aria-pressed', 'true');
  const references = () => state.calls.filter(call => call.path.endsWith('/attachments/references'));
  expect(references()).toHaveLength(0);
  await dialog.screenshot({ path: info.outputPath('assistant-asset-picker.png'), animations: 'disabled' });
  await confirm.click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('button', { name: '移除附件林晚', exact: true })).toBeVisible();
  expect(references().map(call => call.body)).toEqual([{ source_type: 'media', source_id: '9901' }]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const fresh of [false, true]) test(`an uncertain attachment keeps the draft and reuses the original reference request (fresh: ${fresh})`, async ({ page }) => {
  const state = await assistantFixture(page);
  if (fresh) state.conversations.splice(0);
  let rejectReference = true;
  const attempts: { body: any; key: string | undefined }[] = [];
  await page.route('**/api/v1/assistant/conversations/301/attachments/references', route => {
    attempts.push({ body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] });
    if (rejectReference) { rejectReference = false; return route.abort('failed'); }
    return route.fallback();
  });
  await page.goto(`${root}/source?assistant=open`);
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('保留附件草稿');
  await page.getByRole('button', { name: '添加附件', exact: true }).click();
  await page.getByRole('menuitem', { name: '从资产库选择', exact: true }).click();
  const picker = page.getByRole('dialog', { name: '资产库', exact: true });
  await picker.getByRole('button', { name: '雨夜站台', exact: true }).click();
  await picker.getByRole('button', { name: '引用素材', exact: true }).click();
  const details = await openAssistantFeedback(page);
  await expect(details).toContainText('无法连接服务');
  await expect(details.getByRole('button', { name: '使用原请求核对资产引用', exact: true })).toBeVisible();
  await expect(input).toHaveValue('保留附件草稿');
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeDisabled();
  await details.getByRole('button', { name: '使用原请求核对资产引用', exact: true }).click();
  await expect(page.getByLabel('本次消息素材').getByRole('article', { name: '林晚', exact: true })).toBeVisible();
  const referenceRequests = state.calls.filter(call => call.path.endsWith('/attachments/references'));
  expect(referenceRequests).toHaveLength(1);
  expect(attempts).toHaveLength(2); expect(attempts[0].key).toBeTruthy(); expect(attempts[1]).toEqual(attempts[0]);
  expect(state.calls.filter(call => call.method === 'POST' && call.path.endsWith('/messages'))).toHaveLength(0);
  await expect(input).toHaveValue('保留附件草稿');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('uncertain task controls survive refresh and reuse the frozen control request', async ({ page }) => {
  const state = await assistantFixture(page); state.beginReply('讨论当前故事'); state.abortNextControl();
  await page.goto(root + '/source?assistant=open');
  await expect(page).toHaveURL(/conversation=301/);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  const details = await openAssistantFeedback(page);
  await expect(details.getByRole('button', { name: '按原请求核对', exact: true })).toBeVisible();
  await page.reload();
  const reloadedDetails = await openAssistantFeedback(page);
  await reloadedDetails.getByRole('button', { name: '按原请求核对', exact: true }).click();
  await expect(page.locator('.studio-feedback-indicator')).toHaveCount(0);
  const calls = state.calls.filter(call => call.path === '/tasks/501/control');
  expect(calls).toHaveLength(2); expect(calls[1].body).toEqual(calls[0].body); expect(calls[1].key).toBe(calls[0].key);
  expect(state.tasks[0].control_seq).toBe('1'); expect(state.tasks[0].status).toBe('stopped');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('uncertain deletion survives refresh after the conversation is already hidden', async ({ page }) => {
  const state = await assistantFixture(page); state.abortNextDeletion();
  await page.goto(root + '/source?assistant=open');
  await expect(page).toHaveURL(/conversation=301/);
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await history.getByRole('button', { name: '管理对话故事讨论', exact: true }).click();
  await page.getByRole('menuitem', { name: '删除', exact: true }).click();
  const confirmation = page.getByRole('dialog', { name: '删除对话', exact: true });
  await confirmation.getByRole('button', { name: '永久删除', exact: true }).click();
  await expect(confirmation.getByRole('button', { name: '使用原请求核对删除', exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  await history.getByRole('button', { name: '使用原请求核对删除', exact: true }).click();
  await expect(history.getByRole('button', { name: '使用原请求核对删除', exact: true })).toHaveCount(0);
  const calls = state.calls.filter(call => call.method === 'DELETE' && call.path === '/global/conversations/301');
  expect(calls).toHaveLength(2); expect(calls[1].body).toEqual(calls[0].body); expect(calls[1].key).toBe(calls[0].key);
  expect(calls[1].body).toEqual({ row_version: '1' }); expect(state.conversations[0].status).toBe('deleted');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

test('a pending deletion in the history scope keeps its exact original version without showing memory controls', async ({ page }) => {
  const state = await assistantFixture(page);
  state.deletionMemories.push({ id: '901', content_version: '3' });
  await page.goto(`${root}/source?assistant=open`);
  const pending = { version: 1, kind: 'delete', targetId: '301', key: 'history-delete-request', body: { row_version: '1' } };
  const storageKey = 'short-drama:user:9007199254740993:assistant-pending-delete:v1:history';
  await page.evaluate(({ storageKey, pending }) => localStorage.setItem(storageKey, JSON.stringify(pending)), { storageKey, pending });
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await history.getByRole('button', { name: '使用原请求核对删除', exact: true }).click();
  await expect(history.getByRole('button', { name: '使用原请求核对删除', exact: true })).toHaveCount(0);
  const call = state.calls.find(call => call.method === 'DELETE')!;
  expect(call.key).toBe(pending.key); expect(call.body).toEqual(pending.body);
  expect(await page.evaluate(key => localStorage.getItem(key), storageKey)).toBeNull();
  expect(state.calls.filter(call => call.path.includes('memory'))).toHaveLength(0);
  await expect(history.getByRole('checkbox')).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`memory and task configuration stay invisible including conversation deletion at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  const state = await assistantFixture(page);
  await page.goto(`${root}/source?assistant=open`);
  for (const name of ['记忆管理', '任务设置', '管理任务引用', '附件与技能']) await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0);
  await expect(page.getByText('对话仅你可见', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: '对话记录', exact: true }).click();
  const history = page.getByRole('dialog', { name: '对话记录', exact: true });
  await expect(history.getByRole('checkbox')).toHaveCount(0);
  await history.getByRole('button', { name: '管理对话故事讨论', exact: true }).click();
  await page.getByRole('menuitem', { name: '删除', exact: true }).click();
  const confirmation = page.getByRole('dialog', { name: '删除对话', exact: true });
  await expect(confirmation).not.toContainText('记忆');
  await confirmation.getByRole('button', { name: '永久删除', exact: true }).click();
  await expect(confirmation).toHaveCount(0);
  expect(state.calls.find(call => call.method === 'DELETE')!.body).toEqual({ row_version: '1' });
  expect(state.calls.filter(call => call.path.includes('memory'))).toHaveLength(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`sound materials recover locally and removal survives refresh at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page); state.beginReply('核对台词配音。');
  const option = { project_id: '10', source_kind: 'project', source_id: '10', kind: 'sound_line', id: 'deadbeef', revision: '9007199254740993', name: '旁白 · deadbeef' };
  await page.goto(root + '/source?assistant=open');
  await page.evaluate(option => localStorage.setItem('short-drama:user:9007199254740993:assistant-draft:v1:301', JSON.stringify({
    version: 1, text: '核对这句台词', skills: [], taskId: '501', materials: [option],
  })), option);
  await page.reload();
  const material = page.locator('.ai-assistant-composer').getByRole('article', { name: option.name, exact: true });
  await expect(material).toBeVisible();
  expect(state.calls.filter(call => call.path === '/subjects/metadata').at(-1)?.body.subjects[0]).toMatchObject({ kind: 'sound_line', id: option.id, revision: option.revision });
  await material.getByRole('button', { name: `移除素材${option.name}`, exact: true }).click();
  const input = page.getByRole('textbox', { name: '给助手的消息', exact: true });
  await input.fill('不再引用此台词'); await page.reload();
  await expect(input).toHaveValue('不再引用此台词');
  await expect(material).toHaveCount(0);
  await page.locator('.ai-assistant-sender').getByRole('button', { name: '停止当前回复', exact: true }).click();
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(input).toHaveValue('');
  const sent = state.calls.find(call => call.method === 'POST' && call.path.endsWith('/messages'))!;
  expect(sent.body).not.toHaveProperty('subject_selection');
  expect(state.tasks[0].selected_subjects).toEqual([]);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`dialogue audio results restore native source and exact receipt at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page); state.beginReply('所选台词已配音并采用。'); state.startOperation();
  state.messages['301'].push({ id: 'dubbing-question', task_id: '501', seq: 1, role: 'user', content: '为已选台词生成配音', references: [], artifacts: [], created_at: time });
  const ref = { kind: 'sound_line', id: 'line_a-9', project_id: '10', name: '林晚 · line_a-9', status: 'adopted', row_version: '9007199254740993', media_kind: 'audio', media_role: 'dialogue_audio', media_id: '9007199254740997', generation_id: '9007199254740995', generated_count: 1, requested_count: 1 };
  Object.assign(state.operations[0], { tool_name: 'workbench__submit_generation_batch', result_refs: [ref] }); state.finishOperation();
  await page.route('**/api/v1/assistant/operations/801', route => route.fulfill({ json: { ...state.operations[0], result: { settled: true, items: [{ target_kind: 'sound_line', target_id: ref.id, generation_id: ref.generation_id }] } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('生成媒体', { exact: true }).click();
  const card = trace.getByRole('article', { name: `配音成果：${ref.name}`, exact: true });
  await expect(card).toContainText('已自动采用'); await expect(card).toContainText('保存版本 9007199254740993');
  await expect(card.getByRole('link')).toHaveAttribute('href', '/projects/10/assembly?source_line=line_a-9');
  await card.getByRole('link').focus(); await expect(card.getByRole('link')).toBeFocused();
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText('生成媒体', { exact: true }).click();
  await expect(card).toContainText('已自动采用');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});


for (const width of [1440, 1280]) test(`sound text results recover saved lines and receipts at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page); state.beginReply('台词已保存。'); state.startOperation();
  state.messages['301'].push({ id: 'sound-text-question', task_id: '501', seq: 1, role: 'user', content: '创建台词并修改本任务台词', references: [], artifacts: [], created_at: time });
  const lineId = '943de689-ec54-59a4-86a0-57dc5cfa3f52';
  const refs = [
    { kind: 'sound_line', id: lineId, project_id: '10', name: `林晚 · ${lineId}`, status: 'created', row_version: '9007199254740993', assembly_version: '9007199254740995' },
    { kind: 'sound_line', id: 'line_a-9', project_id: '10', name: '旁白 · line_a-9', status: 'updated', row_version: '9007199254740993', assembly_version: '9007199254740995' },
  ];
  Object.assign(state.operations[0], { tool_name: 'workbench__apply_standard_patch', result_refs: refs }); state.finishOperation();
  await page.route('**/api/v1/assistant/operations/801', route => route.fulfill({ json: { ...state.operations[0], result: { project_id: '10', result_refs: refs, sound_revision: { row_version: '9007199254740993', assembly_version: '9007199254740995', timeline_hash: 'a'.repeat(64) } } } }));
  await page.goto(root + '/source?assistant=open'); await expandAssistantProcesses(page);
  const trace = page.getByLabel('助手消息', { exact: true });
  await trace.getByText('保存到正文', { exact: true }).click();
  const card = trace.getByRole('article', { name: `台词成果：${refs[0].name}`, exact: true });
  await expect(card).toContainText('已创建'); await expect(card).toContainText('画面版本 9007199254740995');
  await expect(trace.getByRole('article', { name: `台词成果：${refs[1].name}`, exact: true })).toContainText('已修改');
  await expect(trace.getByRole('article').filter({ hasText: '已自动采用' })).toHaveCount(0);
  await expect(card.getByRole('link')).toHaveAttribute('href', `/projects/10/assembly?source_line=${lineId}`);
  await card.getByRole('link').focus(); await expect(card.getByRole('link')).toBeFocused();
  expect(await card.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  await page.screenshot({ path: info.outputPath(`sound-text-results-${width}.png`) });
  await expect(trace.getByRole('button', { name: '查看回执', exact: true })).toHaveCount(0);
  await page.reload(); await expandAssistantProcesses(page); await trace.getByText('保存到正文', { exact: true }).click();
  await expect(card).toContainText('已创建');
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});

for (const width of [1440, 1280]) test(`dialogue audio source opens only the real saved sound line at ${width}px`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1000 });
  const state = await assistantFixture(page);
  const line = { id: 'line_a-9', character: '林晚', text: '这封信终于送到了。', voice: 'alloy', config_id: '77', start_ms: 0, media_id: null, adopted_hash: null };
  const sound = { mode: 'legacy', row_version: '9007199254740993', timeline_hash: 'a'.repeat(64), duration_ms: 0, needs_review: false, stale_lines: [], document: { schema_version: 2, dialogue: [line, { ...line, id: 'line_other', text: '另一条保留台词' }], audio_clips: [], tracks: [], subtitles: [], native_ducking: [], music: null, original_volume: 1, dialogue_volume: 1, burn_subtitles: false, font_size: 24 }, media: {}, uploads: [], voice_defaults: { row_version: '0', voices: {} } };
  await page.route('**/api/v1/projects/10/assembly/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/editor')) return route.fulfill({ json: { editor_version: 2, assembly: { id: '111', row_version: '1', aspect: '16:9', resolution: '720p', current_media_id: null }, source_hash: 'a'.repeat(64), context_hash: 'a'.repeat(64), clips: [], sources: [], changes: [], jobs: [], sound, materials: [], voice_context_hash: 'b'.repeat(64) } });
    if (path.endsWith('/exports')) return route.fulfill({ json: { items: [], has_more: false } });
    if (path.endsWith('/materials') || path.endsWith('/media-jobs')) return route.fulfill({ json: { items: [] } });
    return route.fallback();
  });
  await page.route('**/api/v1/projects/10/sound**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/sound-mode')) return route.fulfill({ json: { mode: 'legacy', row_version: '1' } });
    if (path.endsWith('/capabilities')) return route.fulfill({ json: { enabled: true } });
    if (path.includes('/candidates/')) return route.fulfill({ json: [] });
    if (path.endsWith('/sound')) return route.fulfill({ json: sound });
    return route.fallback();
  });
  await page.goto(root + '/assembly?source_line=line_a-9');
  await expect(page.getByRole('textbox', { name: '台词', exact: true })).toHaveValue(line.text);
  await expect(page.getByRole('navigation', { name: '台词列表' }).getByRole('button', { name: /林晚.*这封信/ })).toHaveAttribute('aria-pressed', 'true');
  await page.screenshot({ path: info.outputPath(`dialogue-audio-source-${width}.png`) });
  await page.goto(root + '/assembly?source_line=missing_line');
  await expect(page.getByRole('textbox', { name: '台词', exact: true })).toHaveCount(0);
  expect(state.errors).toEqual([]); expect(state.unexpected).toEqual([]);
});
