import { generations } from '@host/api/generations/tasks/requests';
import type {
  BeatDraft,
  BeatKind,
  ProjectBrief,
  WritingDraft,
} from '@host/types/creation/writing/brief/ProjectBrief';

export type AiMessage = { role: 'system' | 'user'; content: string };

const beatKinds: BeatKind[] = ['setup', 'conflict', 'turn', 'payoff', 'suspense'];

const systemPrompt =
  '你是竖屏短剧编剧。严格按要求的格式输出，不要解释，不要 Markdown 代码块。';

function briefFacts(brief: ProjectBrief): string {
  const scale = brief.format === 'single' ? '单集' : `${brief.episodes} 集`;
  return [
    `形式：${scale}`,
    `单集时长：${brief.minutesPerEpisode} 秒`,
    `画幅：${brief.aspect}`,
    `题材：${brief.genre || '不限'}`,
    `受众：${brief.audienceGender}，${brief.audienceAge}`,
    `调性：${brief.tone || '不限'}`,
    `结局：${brief.ending}`,
    `风格：${brief.style}`,
    brief.direction.trim() ? `创作方向：${brief.direction.trim()}` : '',
  ]
    .filter(Boolean)
    .join('\n');
}

function storyFacts(draft: WritingDraft): string {
  return [
    draft.logline.trim() && `一句话：${draft.logline.trim()}`,
    draft.synopsis.trim() && `梗概：${draft.synopsis.trim()}`,
    draft.world.trim() && `世界观：${draft.world.trim()}`,
    draft.leads.trim() && `主角与对手：${draft.leads.trim()}`,
    draft.ending.trim() && `结局：${draft.ending.trim()}`,
  ]
    .filter(Boolean)
    .join('\n');
}

/** 剧本正文是服务端的一份文档，AI 返回纯文本直接覆盖。 */
export async function runTextGeneration(input: {
  projectId: string;
  configId: string;
  messages: AiMessage[];
  signal?: AbortSignal;
}): Promise<string> {
  const receipt = await generations.generateText(
    {
      project_id: input.projectId,
      ...(input.configId ? { config_id: input.configId } : {}),
      input: { messages: input.messages },
      parameters: {},
    },
    crypto.randomUUID(),
  );
  for (;;) {
    if (input.signal?.aborted) throw new Error('生成已取消。');
    const detail = await generations.detail(receipt.generation_id, input.signal);
    if (detail.status === 'succeeded') {
      const text = detail.result.text?.content?.trim();
      if (!text) throw new Error('生成结果为空，请重试。');
      return text;
    }
    if (detail.status === 'failed') throw new Error(detail.error?.message ?? '生成失败，请重试。');
    if (detail.status === 'cancelled') throw new Error('生成已取消。');
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
}

export function storyMessages(brief: ProjectBrief): AiMessage[] {
  return [
    { role: 'system', content: systemPrompt },
    {
      role: 'user',
      content: [
        '根据下面的立项单写故事设定。',
        '只输出一个 JSON 对象，五个字段都是中文字符串：',
        '{"logline":"一句话，含谁、想要什么、被谁挡住、代价","synopsis":"300-600 字梗概","world":"时代、地点、不可违反的规则","leads":"主角要什么、被谁挡住、最后变成谁","ending":"最后一镜、最后一句话"}',
        '',
        briefFacts(brief),
      ].join('\n'),
    },
  ];
}

export function plotMessages(
  brief: ProjectBrief,
  draft: WritingDraft,
  episode: number,
): AiMessage[] {
  const outline = draft.episodes[episode - 1];
  return [
    { role: 'system', content: systemPrompt },
    {
      role: 'user',
      content: [
        `写第 ${episode} 集的情节：3 到 5 条，按发生顺序排列。`,
        '只输出一个 JSON 对象：',
        '{"beats":[{"name":"这一条发生什么，一句话","kind":"setup|conflict|turn|payoff|suspense","intensity":1}]}',
        'kind 只能是 setup 铺垫 / conflict 冲突 / turn 反转 / payoff 爽点 / suspense 悬念；intensity 是 1-5 的情绪强度。',
        '本集必须以一个卡点结尾，最后一条要有悬念或爽点。',
        '',
        `【立项单】\n${briefFacts(brief)}`,
        `【故事设定】\n${storyFacts(draft) || '（还没写）'}`,
        `【本集概要】\n${outline?.summary.trim() || '（还没写）'}`,
        outline?.hook.trim() ? `【本集钩子】\n${outline.hook.trim()}` : '',
      ]
        .filter(Boolean)
        .join('\n'),
    },
  ];
}

export function scriptMessages(
  brief: ProjectBrief,
  draft: WritingDraft,
  episode: number,
): AiMessage[] {
  const outline = draft.episodes[episode - 1];
  const plot = (outline?.beats ?? [])
    .map((beat, index) => `${index + 1}. ${beat.name}`)
    .join('\n');
  const scenes = Math.max(2, Math.min(4, Math.round(brief.minutesPerEpisode / 40)));
  return [
    { role: 'system', content: systemPrompt },
    {
      role: 'user',
      content: [
        `写第 ${episode} 集剧本正文，约 ${scenes} 场，读完约 ${brief.minutesPerEpisode} 秒。`,
        '格式，不要别的文字：',
        `第 ${episode} 集`,
        `${episode}-1 内 地点 夜`,
        '【人物】角色甲、角色乙',
        '△ 只写镜头能拍到的动作。',
        '角色甲：台词。',
        '只写看得见、听得见的内容，不写心理活动；每场用 △ 写动作，用「角色名：」写台词。',
        '',
        `【立项单】\n${briefFacts(brief)}`,
        `【故事设定】\n${storyFacts(draft) || '（还没写）'}`,
        `【本集概要】\n${outline?.summary.trim() || '（还没写）'}`,
        outline?.hook.trim() ? `【本集钩子】\n${outline.hook.trim()}` : '',
        `【本集情节】\n${plot || '（还没排）'}`,
      ]
        .filter(Boolean)
        .join('\n'),
    },
  ];
}

function parseJson<T>(text: string): T {
  const body = text.replace(/^```[a-z]*\s*/i, '').replace(/```$/, '').trim();
  const start = body.indexOf('{');
  const end = body.lastIndexOf('}');
  if (start < 0 || end <= start) throw new Error('AI 返回的内容不是 JSON，请重试。');
  try {
    return JSON.parse(body.slice(start, end + 1)) as T;
  } catch {
    throw new Error('AI 返回的内容无法解析，请重试。');
  }
}

export function parseStory(text: string) {
  const value = parseJson<Record<string, unknown>>(text);
  const pick = (key: string) => (typeof value[key] === 'string' ? (value[key] as string) : '');
  return {
    logline: pick('logline'),
    synopsis: pick('synopsis'),
    world: pick('world'),
    leads: pick('leads'),
    ending: pick('ending'),
  };
}

export function parseBeats(text: string, newId: () => string): BeatDraft[] {
  const value = parseJson<{ beats?: unknown }>(text);
  if (!Array.isArray(value.beats)) throw new Error('AI 返回的情节不是数组，请重试。');
  return value.beats
    .map((item) => {
      const beat = item as Record<string, unknown>;
      const kind = beatKinds.includes(beat.kind as BeatKind) ? (beat.kind as BeatKind) : 'conflict';
      const intensity = Number(beat.intensity);
      return {
        id: newId(),
        name: typeof beat.name === 'string' ? beat.name.trim() : '',
        kind,
        intensity: Number.isFinite(intensity) ? Math.min(5, Math.max(1, Math.round(intensity))) : 3,
      };
    })
    .filter((beat) => beat.name);
}
