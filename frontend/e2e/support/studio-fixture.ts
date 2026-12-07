import type { Page } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import type { WritingDocument, WritingTask } from '../../src/types/creation/writing/documents';
import type { ShotVideoHistory } from '../../src/types/creation/storyboard/shots';
import type { SubjectRead } from '../../src/types/creation/subjects/subjects';
import type { ImageGroup } from '../../src/types/media/image-groups';

export function fixtureModelConnection(id = '31', display_name = '本地供应商') {
  return { id, display_name, preset_key: 'custom', base_url: 'https://fixture.invalid/v1', row_version: '1',
    has_api_key: true, has_secret_key: false, needs_secret_key: false, headers: [] };
}

export const root = '/projects/10';
export const workspaceRoot = `${root}/workspaces/20`;
export const shotsRoot = `${workspaceRoot}/episodes/40/shots`;
const time = '2026-09-24T00:00:00Z';
export const image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAyAAAAJYCAIAAAAVFBUnAAAI0ElEQVR42u3WMREAMAgAsVJheMAI/kdMcEyJhJ8+svoBALDnSwAAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgCAwQIAwGABABgsAACDBQCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAwWAAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAAMFgAAAYLAMBgAQBgsAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAAGCwDAYAEAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAGCwAAAwWAAABgsAwGABAGCwAAAMFgCAwQIAwGABABgsAACDBQBgsAAAMFgAAAYLAMBgAQBgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwDAYAEAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgCAwQIAwGABABgsAACDBQCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAwWAAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAAMFgAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAAGCwDAYAEAYLAAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAwWAAABgsAwGABAGCwAAAMFgCAwQIAwGABABgsAACDBQBgsAAAMFgAAAYLAMBgAQBgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwDAYAEAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAIDBAgAwWAAABgsAwGBJAABgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAACDBQCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAGCwAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAwWAAABgsAwGABAGCwAAAMFgCAwQIAMFgAABgsAACDBQBgsAAAMFgAAAYLAMBgAQBgsAAADBYAgMECAMBgAQAYLAAAgwUAYLAAADBYAAAGCwDAYAEAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAGCwAAAwWAAABgsAwGABAGCwAAAMFgCAwQIAwGABABgsAACDBQCAwQIAMFgAAAYLAMBgAQBgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAACDBQCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAwWAAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAAMFgAAAYLAMBgAQBgsAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAAGCwDAYAEAYLAAAAwWAIDBAgDAYAEAGCwAAIMFAGCwAAAwWAAABgsAwGABAGCwAAAMFgCAwQIAwGABABgsAACDBQCAwQIAMFgAAAYLAMBgAQBgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwDAYEkAAGCwAAAMFgCAwQIAwGABABgsAACDBQCAwQIAMFgAAAYLAACDBQBgsAAADBYAgMECAMBgAQAYLAAAgwUAgMECADBYAAAGCwAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAIMFAIDBAgAwWAAABgsAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAAAYLAACDBQBgsAAADBYAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAAAwWAAAGCwDAYAEAGCwAAAwWAIDBAgAwWAAAGCwAAIMFAGCwAAAMFgAABgsAwGABABgsAAAMFgCAwQIAMFgAABgsAACDBQBgsAAAMFgAAAYLAMBgAQAYLAAADBYAgMECADBYAAAYLAAAgwUAYLAAADBYAAB3BsGOBa1uBx4AAAAAAElFTkSuQmCC';

export async function fixture(page: Page, ui = false, origin = 'http://127.0.0.1:4175', includeNewTabs = false) {
  const requests: { path: string; method: string; query: URLSearchParams; body: any }[] = [];
  const unexpected: string[] = [];
  const errors: string[] = [];
  const subjects: SubjectRead[] = [];
  const modelPreferences = new Map<string, string>();
  const workspaceSettings = { workspace_id: '20', row_version: '2', origin: 'script', format: 'series',
      source_text: '', planned_episode_count: 24, target_episode_duration_seconds: 60, aspect_ratio: '16:9', genre: '', visual_style: '',
      audience_gender: null, audience_age: null };
  let storySettings = { row_version: '0', logline: '', synopsis: '', genre: '', character_bios: '' };
  const project = { id: '10', name: '雨夜来信', workspace_mode: 'standard', active_workspace_id: '20', row_version: '1', canvas_count: 0, primary_canvas_id: null };
  const writing = { project_id: '10', content_version: '1', novel: { id: '30', content: '雨夜，林晚拿着一封旧信走入车站。', updated_at: time }, outline: null as WritingDocument | null, active_writing_tasks: [] as WritingTask[], editing_script: { id: '40', content: '林晚走进车站，抬头寻找站台。', state: 'confirmed', updated_at: time }, confirmed_script_id: '40' as string | null };
  const asset = { id: '501', project_id: '10', workspace_id: '20', subject_id: null, subject: null, current_version_id: null, kind: 'character', name: '林晚', label: '主角', description: '黑发，穿着深色风衣。', profile: {}, prompt: '人物肖像，深色风衣', tags: [], scene_time: '', state: 'unconfirmed', row_version: '1', media_id: null, image: null, reference_count: 1, link_id: '601', position: 1 };
  const assets: (Omit<typeof asset, 'subject' | 'subject_id' | 'media_id' | 'image'> & {
    subject: { name: string } | null; subject_id: string | null; media_id: string | null;
    image: { media_id: string; url: string } | null;
  })[] = [asset];
  const shots: any[] = Array.from({ length: 80 }, (_, index) => ({ id: String(101 + index), position: index + 1, project_id: '10', workspace_id: '20', episode_id: '40', has_image: false, has_video: false, native_speech: null, script: `林晚走过雨夜中的站台，镜头 ${index + 1}，列车的光线映在她的眼睛里。`, details: {}, duration_ms: 3000, source_excerpt: '', asset_ids: ['501'], row_version: '1', context_hash: 'a'.repeat(64), image_settings: { aspect: null, resolution: '2K', layout: 'single' }, image: null, deleted_at: null }));
  let storyboardVersion = '1';
  const referenceState: Record<string, any[]> = {};
  const creationDrafts = new Map<string, any>();
  const imageGroups = new Map<string, ImageGroup>();
  const currentGroup = (kind: string, id: string): ImageGroup | null => {
    const owner = kind === 'asset' ? assets.find(item => item.id === id) : shots.find(item => item.id === id);
    const existing = imageGroups.get(`${kind}:${id}`);
    if (existing) { existing.target_version = owner?.row_version ?? existing.target_version; return existing; }
    if (!owner?.image) return null;
    const group: ImageGroup = { id: `${kind === 'asset' ? '60' : '61'}${id}`, kind: 'legacy', status: 'completed',
      target_kind: kind as 'asset' | 'shot', target_id: id, target_version: owner.row_version, is_current: true,
      expected_count: 1, primary_index: 1, primary_version: '1', notice: null, task_id: null, created_at: time,
      items: [{ id: `${kind === 'asset' ? '62' : '63'}${id}`, media_id: owner.image.media_id, url: owner.image.url,
        output_index: 1, width: 1920, height: 1080, item_version: '1', status: 'ready', error: null, prompt: null, history: [] }] };
    imageGroups.set(`${kind}:${id}`, group); return group;
  };
  const mediaTasks = new Map<string, any>();
  const shotVideos = new Map<string, ShotVideoHistory[]>();
  let nextDraftId = 95000;
  let nextMediaTaskId = 98000;
  for (const shot of shots) Object.assign(shot, { title: `站台镜头 ${shot.position}`, shot_size: null, video_prompt: '', video_default_prompt: shot.script, video_settings: { resolution: '720p', duration_ms: 3000 }, video_context_hash: 'a'.repeat(64), video: null });
  const source = (scene: string) => ({ scene, project_id: '10', workspace_id: '20', episode_id: '40', script_id: '40', content_version: '1' });
  const task = (id: string, scene: string) => ({ generation_id: id, service_type: scene === 'shot_video' ? 'video' : scene.endsWith('image') ? 'image' : 'text', status: 'succeeded', source: scene === 'asset_image' ? { scene, asset_id: '501', row_version: '1', project_id: '10', workspace_id: '20' } : source(scene), config: { id: '77', name: '测试替身模型', model_key: 'fixture', provider: 'fixture' }, created_at: time, can_cancel: false, can_retry: false, can_resume: false, display_context: { project: project.name, subject: scene === 'asset_image' ? '角色：林晚' : '分镜脚本', scope: '通用任务' } });
  const textTasks = Array.from({ length: 35 }, (_, index) => task(String(8001 + index), 'script_shots'));
  const controls = { emptyProjects: false, errorProjects: false, delayProjects: 0, delayWriting: 0 };
  const poster = 'data:image/svg+xml;base64,' + Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="#242b3e"/><path d="M248 130h144v100H248z M278 130v100 M362 130v100" fill="none" stroke="#7e90c4" stroke-width="3"/><text x="320" y="270" fill="#b9c5e4" font-family="sans-serif" font-size="20" text-anchor="middle">测试参考画面</text></svg>').toString('base64');
  const projects = [project, { ...project, id: '11', name: '长街与少年', synopsis: '夏天结束之前，完成一场迟到的告别。', aspect: '9:16', style: '日系动画', episode_count: 3 }, { ...project, id: '12', name: '零点之后', synopsis: '午夜广播里藏着未被解开的谜题。', style: '悬疑写实', episode_count: 2 }, { ...project, id: '13', name: '漫长的星期天', synopsis: '', episode_count: 0 }].map(p => ({ ...p, last_opened_at: time, created_at: time }));
  const model = (kind: string) => ({ id: '77', connection: fixtureModelConnection(), name: '本地验收模型', model_key: `fixture-${kind}`, service_type: kind, provider: '测试替身', base_url: 'https://fixture.invalid/v1', enabled: 1, is_default: 1, is_deleted: 0, row_version: '1', has_api_key: true });
  const media = [0, 1, 2, 3].map((_, i) => ({ asset_id: String(7001 + i), generation_id: '8001', media_id: String(9901 + i), name: ['雨夜站台', '旅人侧影', '旧信细节', '远去的列车'][i], media_type: 'image', row_version: '1', url: poster, width: 1920, height: 1080, created_at: time, source: null }));
  const clips = [0, 1, 2].map((_, i) => ({ id: String(1001 + i), source_clip_id: String(1001 + i), shot_id: String(101 + i), media_id: String(9101 + i), position: i + 1, shot_position: i + 1, included: true, muted: false, trim_in_ms: 0, trim_out_ms: 3000, duration_ms: 3000, script: shots[i].script, url: null, poster, is_stale: false, archived: false, issue: null }));
  const assembly = { assembly: { id: '111', row_version: '1', aspect: '16:9', resolution: '1080p', current_media_id: null }, source_hash: 'a'.repeat(64), context_hash: 'a'.repeat(64), source_count: 3, clips, sources: clips, changes: [], jobs: [] };
  const sound = { mode: 'native', row_version: '1', timeline_hash: 'a'.repeat(64), duration_ms: 9000, needs_review: false, stale_lines: [], document: { dialogue: [], subtitles: [{ start_ms: 0, end_ms: 2800, text: '这封信，终于送到了。' }], native_ducking: [], music: null, original_volume: 1, dialogue_volume: 1, burn_subtitles: true, font_size: 24 }, media: {}, uploads: [], voice_defaults: { row_version: '1', voices: {} } };
  const batch = { id: '6001', scene: 'shot_image', config_id: '77', scope: { scene: 'shot_image', scope: { library: 'project', project_id: '10', workspace_id: '20' }, config_id: '77', mode: 'missing', count: 1 }, status: 'completed', counts: { succeeded: 3 }, total: 3, created_at: time };
  if (ui) {
    Object.assign(asset, { state: 'confirmed', media_id: '9901', image: { media_id: '9901', url: poster } });
    assets.push({ ...asset, id: '502', kind: 'scene', name: '雨夜车站', description: '旧车站的灯光洒在潮湿的站台上。' }, { ...asset, id: '503', kind: 'prop', name: '泛黄的旧信', description: '一封被反复打开的信，纸面已经褪色。' });
    for (const [i, shot] of shots.entries()) Object.assign(shot, { video_prompt: '镜头缓慢推进，旅人望向站台。', video_default_prompt: shot.script, video_settings: { resolution: '720p', duration_ms: 3000 }, video_context_hash: 'a'.repeat(64), video: null, image: i < 3 ? { media_id: String(9101 + i), media_asset_id: '7001', url: poster, width: 1920, height: 1080, layout: 'single', aspect: '16:9', resolution: '2K', is_stale: false } : null });
  }
  page.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => { unexpected.push(`native dialog: ${dialog.message()}`); void dialog.dismiss(); });
  if (includeNewTabs) page.context().on('page', tab => {
    tab.on('pageerror', error => errors.push(error.message));
    tab.on('dialog', dialog => { unexpected.push(`native dialog: ${dialog.message()}`); void dialog.dismiss(); });
  });
  const routeHost = includeNewTabs ? page.context() : page;
  await routeHost.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) { unexpected.push(request.url()); return route.abort(); }
    const clip = url.pathname.match(/^\/e2e\/media\/fixtures\/(asset-preview|portraitPreview)\.mp4$/);
    if (clip) return route.fulfill({ path: fileURLToPath(new URL(`../media/fixtures/${clip[1]}.mp4`, import.meta.url)), contentType: 'video/mp4' });
    if (!url.pathname.startsWith('/api/v1/')) return route.continue();
    const path = url.pathname.slice('/api/v1'.length);
    const query = url.searchParams;
    const method = request.method();
    const body = request.headers()['content-type']?.includes('application/json') ? request.postDataJSON() : null;
    requests.push({ path, method, query, body });
    const reply = (data: any, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
    const paged = (items: any[]) => { const offset = Number(query.get('offset') || 0); const limit = Number(query.get('limit') || 20); return { items: items.slice(offset, offset + limit), total: items.length, offset, limit }; };
    if (path === '/auth/capabilities') return reply({ enabled: ui });
    if (path === '/auth/me') return reply({ user: { id: '1', username: 'studio', display_name: '验收用户', role: 'admin' } });
    if (path === '/agent/models' && method === 'GET') return reply({ items: [], preferred_id: null });
    if (path === '/agent/skills' && method === 'GET') return reply(paged([]));
    if (path === '/assistant/workbench-sources') return reply(paged([]));
    if (path === `${workspaceRoot}/settings`) {
      if (method === 'PATCH') {
        if (body.row_version !== workspaceSettings.row_version) return reply({ error: { code: 'entity_version_conflict', message: '设置已被改动' } }, 409);
        Object.assign(workspaceSettings, body, { row_version: String(BigInt(workspaceSettings.row_version) + 1n) });
      }
      return reply(workspaceSettings);
    }
    if (path === `${workspaceRoot}/story`) return reply({ workspace_id: '20', row_version: '1', logline: '', synopsis: '', world_background: '', global_outline: '' });
    if (path === `${workspaceRoot}/subjects`) return reply(paged(subjects.filter(item => !query.get('kind') || item.kind === query.get('kind'))));
    const episode = { id: '40', workspace_id: '20', position: 1, title: '雨夜来信', outline: '', script: writing.editing_script.content,
      row_version: '1', shots_version: storyboardVersion, has_script: true, has_outline: false, has_storyboard: false, outline_excerpt: '' };
    if (path === `${workspaceRoot}/episodes`) {
      if (controls.delayWriting) await new Promise(resolve => setTimeout(resolve, controls.delayWriting));
      return reply({ ...paged([episode]), episodes_version: '1' });
    }
    if (path === `${workspaceRoot}/episodes/40`) return reply(episode);
    if (path === `${root}/story-settings`) {
      if (method === 'PUT') {
        if (body.row_version !== storySettings.row_version) return reply({ error: { code: 'story_settings_version_conflict', message: '故事设定已变化' } }, 409);
        storySettings = { ...body, row_version: String(BigInt(storySettings.row_version) + 1n) };
      }
      return reply(storySettings);
    }
    if (path === '/ai/generations/by-idempotency-key') return reply(null);
    if (path === '/generation-references/uploads') return reply({ media_id: '991', name: 'reference.png', url: image }, 201);
    if (path.startsWith(`${workspaceRoot}/creation-drafts/`)) {
      const parts = path.split('/');
      const objectId = parts.at(-1);
      const purpose = parts.at(-2);
      const key = `${objectId}:${purpose}`;
      if (method === 'GET') return reply(creationDrafts.get(key) ?? null);
      const old = creationDrafts.get(key);
      if (old && old.row_version !== body.row_version) return reply({ error: { code: 'creation_draft_version_conflict' } }, 409);
      const version = String(BigInt(old?.row_version ?? '0') + 1n);
      const draft = { model_config_id: null, input_text: '', image_settings: null, video_settings: null, reference_media_ids: [], ...old, ...body,
        id: old?.id ?? String(++nextDraftId), project_id: '10', workspace_id: '20', user_id: '1', object_id: objectId, purpose, row_version: version, draft_version: version, source_version: '1',
        reference_images: (body.reference_media_ids ?? old?.reference_media_ids ?? []).map((media_id: string) => {
          const source = assets.find((item) => item.media_id === media_id);
          const name = source?.subject && source.subject.name !== source.name ? `${source.subject.name}-${source.name}` : source?.name;
          return { media_id, name, url: source?.image?.url ?? image, width: 1, height: 1 };
        }) };
      creationDrafts.set(key, draft); return reply(draft);
    }
    if (path === '/users/me/model-preferences') {
      if (method === 'PUT') { if (body.config_id) modelPreferences.set(body.context_key, body.config_id); else modelPreferences.delete(body.context_key); }
      return reply({ items: [...modelPreferences].map(([context_key, config_id]) => ({ context_key, config_id })) });
    }
    if (path === '/agent/status') return reply({ enabled: false, schema_ready: false });
    if (path === `${root}/agent-artifacts`) return reply(paged([]));
    if (path === '/native-voice/capabilities' || path === '/ai/generation-batches/capabilities') return reply({ enabled: ui });
    if (path === '/projects') {
      if (controls.delayProjects) await new Promise(resolve => setTimeout(resolve, controls.delayProjects));
      if (controls.errorProjects) return reply({ error: { code: 'OFFLINE', message: '服务暂时不可用，请重新加载。' } }, 503);
      if (method === 'POST') return reply({ ...project, ...body }, 201);
      return reply(paged(controls.emptyProjects ? [] : projects.filter(p => !query.get('q') || p.name.includes(query.get('q')!))));
    }
    if (/^\/projects\/\d+$/.test(path) && method === 'DELETE') {
      const index = projects.findIndex(item => item.id === path.split('/').pop());
      if (index < 0) return reply({ error: { code: 'not_found', message: '项目不存在' } }, 404);
      if (query.get('row_version') !== projects[index].row_version) return reply({ error: { code: 'project_version_conflict', message: '项目已变化' } }, 409);
      projects.splice(index, 1);
      return route.fulfill({ status: 204 });
    }
    if (path === '/projects/10/sound-mode') return reply({ mode: 'native', row_version: 1 });
    if (/^\/projects\/10\/characters\/\d+\/voice$/.test(path)) return reply({ row_version: 1, record_id: null, candidates: [] });
    if (path.endsWith('/dialogue')) return reply({ row_version: 1, mode: 'native', document: { lines: [{ character_id: '501', text: '这封信，终于送到了。', delivery: '平静而克制', speech: 'onscreen' }], reviewed: true }, characters: [{ id: '501', name: '林晚' }], voices: [] });
    if (path === `${root}/assembly` || path === `${root}/assembly/editor`) {
      if (method === 'PATCH') { assembly.assembly.row_version = String(Number(assembly.assembly.row_version) + 1); Object.assign(assembly.assembly, { resolution: body.resolution }); }
      return reply(assembly);
    }
    if (path === `${root}/assembly/exports`) return reply({ items: [], has_more: false });
    if (path === `${root}/sound/capabilities`) return reply({ enabled: ui });
    if (path === `${root}/sound`) { if (method === 'PUT') Object.assign(sound, { document: body.document, row_version: sound.row_version + 1 }); return reply(sound); }
    if (path === '/ai/generation-batches') return reply(paged([batch]));
    if (path === '/ai/generation-batches/6001') return reply({ ...batch, ...paged([0, 1, 2].map((_, i) => ({ id: String(6101 + i), source_id: String(101 + i), name: `分镜 ${i + 1}`, task_id: '8001', status: 'succeeded', error: null, task: task('8001', 'shot_image') }))) });
    if (path === '/ai/generation-batches/preflight') return reply({ preflight_hash: 'test', task_count: 1, output_count: 1, concurrency: 1, items: [{ source_id: '501', name: '林晚', state: 'ready', reason: '', task_id: null }] });
    if (ui && path === '/ai-model-configs') return reply(paged([model(query.get('service_type') || 'text')]));
    if (ui && path === '/ai-model-configs/counts') return reply({ text: 1, image: 1, video: 1, audio: 1 });
    if (ui && path === '/ai-model-configs/77') return reply(model('text'));
    if (ui && path === '/media-library/items') return reply(paged(media.map(m => query.get('media_type') === 'video' ? { ...m, media_type: 'video', url: null, duration_ms: 3000 } : m)));
    if (ui && /^\/media-library\/items\/\d+$/.test(path)) return reply(media.find(m => m.asset_id === path.split('/').pop()) || media[0]);
    if (ui && path === '/ai/generations' && !query.get('source_scene')) return reply(paged(['succeeded', 'running', 'failed', 'cancelled'].filter(s => !query.get('status') || query.get('status') === s).map((status, i) => ({ ...task(String(8001 + i), 'generic'), service_type: query.get('service_type') || 'text', status, config: { id: '77', name: '本地验收模型', model_key: 'fixture', provider: '测试替身' }, display_context: { project: '雨夜来信', subject: ['剧本改编', '画面生成', '参考图参数需核对', '测试任务'][i], scope: '通用任务' }, error: status === 'failed' ? { code: 'FIXTURE', message: '输入参数需要核对，请核对输入参数。' } : null }))));
    if (path === '/projects/10' || path === '/projects/10/open') { if (method === 'PATCH') Object.assign(project, body, { row_version: String(BigInt(project.row_version) + 1n) }); return reply(project); }
    if (path === `${root}/writing`) return reply(writing);
    if (path === `${root}/novel`) { writing.novel.content = body.content; writing.content_version = String(BigInt(writing.content_version) + 1n); return reply({ content_version: writing.content_version, novel: writing.novel }); }
    if (path === `${root}/outline`) { writing.outline = { id: '31', content: body.content, updated_at: time }; writing.content_version = String(BigInt(writing.content_version) + 1n); return reply({ content_version: writing.content_version, outline: writing.outline }); }
    if (path === `${root}/script`) { Object.assign(writing.editing_script, { content: body.content }); writing.editing_script.state = body.content.trim() ? 'confirmed' : 'unconfirmed'; writing.confirmed_script_id = body.content.trim() ? writing.editing_script.id : null; writing.content_version = String(BigInt(writing.content_version) + 1n); return reply({ content_version: writing.content_version, script: writing.editing_script, confirmed_script_id: writing.confirmed_script_id }); }
    if (path === '/ai-model-configs') return reply(paged([{ id: '77', connection: fixtureModelConnection(), name: '测试替身模型', model_key: 'fixture', service_type: query.get('service_type'), provider: 'fixture', enabled: 1, is_default: 1, is_deleted: 0, row_version: '1', has_api_key: true }]));
    if (path.endsWith('/capabilities')) return reply({ known: true, reference_images: true, mask: true, vision: true, parameters: ['aspect', 'resolution', 'count'], video_input: { reference_images: true, audio_references: true, generate_audio: true, duration_seconds: [3, 5, 10], resolutions: ['480p', '720p', '1080p'] } });
    if (path.startsWith('/image-groups/current/')) { const [, , , kind, id] = path.split('/'); return reply(currentGroup(kind, id)); }
    if (path.startsWith('/image-groups/history/')) { const [, , , kind, id] = path.split('/'); const group = currentGroup(kind, id); return reply(paged(group ? [group] : [])); }
    if (/^\/image-groups\/media\/\d+\/content$/.test(path)) return route.fulfill({ contentType: 'image/png', body: Buffer.from(image.split(',')[1], 'base64') });
    if (/^\/image-groups\/\d+(?:\/primary)?$/.test(path)) {
      const id = path.split('/')[2]; const group = [...imageGroups.values()].find(item => item.id === id);
      if (!group) return reply({ error: { code: 'not_found' } }, 404);
      const owner = group.target_kind === 'asset' ? assets.find(item => item.id === group.target_id) : shots.find(item => item.id === group.target_id);
      group.target_version = owner?.row_version ?? group.target_version;
      if (method === 'PUT') {
        if (group.primary_version !== body.expected_primary_version || group.target_version !== body.expected_target_version) return reply({ error: { code: 'image_version_conflict', message: '主图或图片已变化，请刷新核对' } }, 409);
        const item = group.items.find(item => item.id === body.item_id)!;
        group.primary_index = item.output_index; group.primary_version = String(BigInt(group.primary_version) + 1n);
        if (owner) { Object.assign(owner, { media_id: item.media_id, image: { ...owner.image, media_id: item.media_id, url: item.url }, row_version: String(BigInt(owner.row_version) + 1n) }); group.target_version = owner.row_version; }
      }
      return reply(group);
    }
    if (path === `${workspaceRoot}/assets`) {
      if (method === 'POST') {
        const id = String(assets.reduce((max, item) => BigInt(item.id) > max ? BigInt(item.id) : max, 0n) + 1n);
        const subject = subjects.find(item => item.id === body.subject_id) ?? null;
        const next = { ...asset, ...body, id, image: null, media_id: null, subject_id: subject?.id ?? null, subject, row_version: '1' };
        assets.push(next); return reply(next, 201);
      }
      return reply(paged(assets.filter(item => !query.get('kind') || item.kind === query.get('kind'))));
    }
    if (path.startsWith(`${workspaceRoot}/assets/`) && /^\d+$/.test(path.split('/').at(-1)!)) {
      const index = assets.findIndex(item => item.id === path.split('/').at(-1));
      const current = assets[index];
      if (!current) return reply({ error: { code: 'not_found' } }, 404);
      if (method === 'PATCH') {
        if (current.row_version !== body.row_version) return reply({ error: { code: 'version_conflict', message: '资产版本已变化' } }, 409);
        Object.assign(current, body, { row_version: String(BigInt(current.row_version) + 1n) });
        if ('subject_id' in body) Object.assign(current, { subject: subjects.find(item => item.id === body.subject_id) ?? null });
      }
      if (method === 'DELETE') { assets.splice(index, 1); return route.fulfill({ status: 204 }); }
      return reply(current);
    }
    if (path.startsWith('/generation-references/')) {
      const [, , kind, id, mediaId] = path.split('/');
      const key = `${kind}/${id}`;
      const owner = kind === 'asset' ? asset : shots.find(shot => shot.id === id)!;
      referenceState[key] ??= [];
      if (method !== 'GET') {
        owner.row_version = String(Number(owner.row_version) + 1);
        if (kind === 'shot') { (owner as typeof shots[number]).context_hash = 'b'.repeat(64); storyboardVersion = String(Number(storyboardVersion) + 1); }
        if (method === 'POST') referenceState[key].push({ media_id: '991', name: 'reference.png', url: image });
        else referenceState[key] = referenceState[key].filter(item => item.media_id !== mediaId);
      }
      return reply({ row_version: owner.row_version, items: referenceState[key] });
    }
    if (path === shotsRoot) {
      if (method === 'POST') {
        const shot = { ...shots[0], id: String(Math.max(100, ...shots.map(item => Number(item.id))) + 1), title: '', script: '', shot_size: null,
          position: shots.length + 1, row_version: '1', image: null, video: null, has_image: false, has_video: false };
        shots.push(shot); storyboardVersion = String(BigInt(storyboardVersion) + 1n);
        return reply({ shot, shots_version: storyboardVersion }, 201);
      }
      return reply({ ...paged(shots), project_id: '10', workspace_id: '20', episode_id: '40', shots_version: storyboardVersion });
    }
    if (path === `${shotsRoot}/order` && method === 'PUT') {
      if (body.shots_version !== storyboardVersion || body.shot_ids.length !== shots.length) return reply({ error: { code: 'version_conflict' } }, 409);
      const byId = new Map(shots.map(shot => [shot.id, shot]));
      shots.splice(0, shots.length, ...body.shot_ids.map((id: string, index: number) => ({ ...byId.get(id), position: index + 1 })));
      storyboardVersion = String(BigInt(storyboardVersion) + 1n);
      return reply({ shots_version: storyboardVersion, ordered_ids: body.shot_ids });
    }
    if (path.startsWith(`${shotsRoot}/`)) {
      const [id, action] = path.slice(shotsRoot.length + 1).split('/');
      const index = shots.findIndex(item => item.id === id);
      const shot = shots[index];
      if (!shot) return reply({ error: { code: 'not_found' } }, 404);
      if (!action && method === 'PATCH') {
        if (shot.row_version !== body.row_version) return reply({ error: { code: 'version_conflict', message: '镜头版本已变化' } }, 409);
        Object.assign(shot, body, { row_version: String(BigInt(shot.row_version) + 1n) });
      }
      if (!action && method === 'DELETE') {
        shots.splice(index, 1); shots.forEach((item, index) => { item.position = index + 1; });
        storyboardVersion = String(BigInt(storyboardVersion) + 1n);
        return route.fulfill({ status: 204 });
      }
      if (!action) return reply(shot);
      if (action === 'videos' && method === 'GET') return reply(paged((shotVideos.get(id) ?? [])
        .map(video => ({ ...video, is_current: shot.video?.id === video.id }))));
      if (action === 'current-video') {
        if (shot.row_version !== (method === 'PUT' ? body.row_version : query.get('row_version'))) return reply({ error: { code: 'version_conflict' } }, 409);
        const video = method === 'PUT' ? shotVideos.get(id)?.find(item => item.id === body.video_id) : null;
        if (method === 'PUT' && !video) return reply({ error: { code: 'not_found' } }, 404);
        shot.video = video ? { id: video.id, media_id: video.media_id, url: video.url, duration_ms: video.media.duration_ms,
          first_frame_media_id: null, is_stale: false } : null;
        shot.has_video = !!video;
        shot.row_version = String(BigInt(shot.row_version) + 1n);
        return method === 'DELETE' ? route.fulfill({ status: 204 }) : reply(shot);
      }
    }
    if (path.includes('/storyboard-results/') && path.endsWith('/shots')) return reply({ ...paged(Array.from({ length: 55 }, (_, index) => ({ position: index + 1, title: `站台镜头 ${index + 1}`, script: `历史分镜 ${index + 1}：列车驶过雨夜。`, duration_ms: 3000, asset_ids: ['501'], assets: [{ id: '501', kind: 'character', name: '林晚', available: true, snapshot_missing: false }], source_excerpt: '林晚走进车站，抬头寻找站台。', story_beat: '寻找信件主人' }))), generation_id: '8001', total_duration_ms: 165000, applied: null });
    if (path.endsWith('/apply')) { storyboardVersion = String(Number(storyboardVersion) + 1); return reply({ generation_id: '8001', mode: body.mode, storyboard_version: storyboardVersion, shot_ids: [], already_applied: false }); }
    if (path === '/ai/generations') {
      const scene = query.get('source_scene');
      if (scene === 'asset_image' || scene === 'shot_image' || scene === 'shot_video') {
        const id = query.get('source_id');
        const status = query.get('status');
        const items = [...mediaTasks.values()].reverse();
        if (scene === 'asset_image') items.push(task('92001', scene));
        return reply(paged(items.filter(item => item.source.scene === scene &&
          (!id || id === (item.source.asset_id ?? item.source.shot_id)) && (!status || item.status === status))));
      }
      return reply(paged(scene === 'novel_script' ? [task('77001', 'novel_script')] : scene === 'script_assets' ? [task('88001', 'script_assets')] : query.get('service_type') === 'image' ? [task('92001', 'asset_image')] : textTasks));
    }
    if (path === '/ai/generations/image/prompt-presets') return reply([
      { id: 'character_sheet', kind: 'character', label: '角色设定图', token: '[角色设定图]' },
      { id: 'character_four_views', kind: 'character', label: '角色四视图', token: '[角色四视图]' },
      { id: 'scene_four_views', kind: 'scene', label: '场景四视图', token: '[场景四视图]' },
    ]);
    if ((path === '/ai/generations/image' || path === '/ai/generations/video') && body?.source) {
      const id = String(++nextMediaTaskId);
      const submission = task(id, body.source.scene);
      const prompt = body.source.scene === 'shot_video' ? shots.find(item => item.id === body.source.shot_id)?.script ?? '' :
        creationDrafts.get(`${body.source.shot_id ?? body.source.asset_id}:${body.source.scene === 'shot_image' ? 'storyboard_image' : 'asset_image'}`)?.input_text ?? '';
      mediaTasks.set(id, { ...submission, source: body.source, status: 'running', created_at: new Date().toISOString(),
        can_cancel: true, input: { prompt }, effective_prompt: prompt, parameters: body.parameters });
      return reply({ generation_id: id, service_type: submission.service_type, status: 'running' }, 202);
    }
    const taskAction = path.match(/^\/ai\/generations\/(\d+)\/(cancel|retry)$/);
    if (taskAction && mediaTasks.has(taskAction[1])) {
      const original = mediaTasks.get(taskAction[1]);
      if (taskAction[2] === 'cancel') {
        Object.assign(original, { status: 'cancelled', can_cancel: false, can_retry: true });
        return reply(original);
      }
      const id = String(++nextMediaTaskId);
      mediaTasks.set(id, { ...original, generation_id: id, status: 'running', can_cancel: true, can_retry: false, error: null, created_at: new Date().toISOString() });
      return reply({ generation_id: id, service_type: original.service_type, status: 'running' }, 202);
    }
    if (path === '/ai/generations/image' || path === '/ai/generations/text') return reply({ generation_id: '99001', service_type: path.endsWith('image') ? 'image' : 'text', status: 'queued' }, 202);
    if (path.endsWith('/records')) return reply(paged([]));
    if (/^\/ai\/generations\/\d+$/.test(path)) { const id = path.split('/').pop()!; return reply(mediaTasks.get(id) ?? { ...task(id, id === '88001' ? 'script_assets' : 'asset_image'), input: { prompt: '测试生成提示词', reference_media_ids: ['991'], secret_test_field: 'DO_NOT_RENDER' }, effective_prompt: '测试生成提示词', parameters: { count: 1, secret_parameter: 'DO_NOT_RENDER' }, result: { text: null, assets: [], partial: false } }); }
    if (path === `${root}/asset-extraction-results/88001`) return reply({ generation_id: '88001', result_version: '1', content_version: writing.content_version, stale: false, kinds: ['character'], items: [{ candidate_id: 'a'.repeat(32), original: { ...asset, aliases: [], importance: 'core', story_function: '寻找信件主人' }, draft: { ...asset, prompt: '隐藏的人物图片提示词' }, matches: [], duplicate_candidates: [], applied: null }] });
    if (path === '/media-library/items') return reply(paged([]));
    unexpected.push(`${method} ${path}`); return reply({ error: { code: 'UNEXPECTED_FIXTURE', message: path } }, 501);
  });
  return { requests, unexpected, errors, project, workspaceSettings, writing, shots, asset, assets, subjects, referenceState, creationDrafts, controls, imageGroups, mediaTasks, shotVideos };
}
