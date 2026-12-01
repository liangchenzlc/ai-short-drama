import type {
  BeatKind,
  BriefAspect,
  BriefEnding,
  BriefFormat,
  BriefLanguage,
  BriefOrigin,
  BriefTarget,
  ProjectBrief,
} from '@host/types/creation/writing/brief/ProjectBrief';

export const briefOrigins: { id: BriefOrigin; label: string }[] = [
  { id: 'original', label: '原创' },
  { id: 'novel', label: '改编小说' },
  { id: 'outline', label: '已有大纲' },
  { id: 'script', label: '已有剧本' },
];

export const briefFormats: { id: BriefFormat; label: string }[] = [
  { id: 'single', label: '单集' },
  { id: 'series', label: '剧集' },
];

export const briefAspects: { id: BriefAspect; label: string }[] = [
  { id: '9:16', label: '9:16 竖屏' },
  { id: '16:9', label: '16:9 横屏' },
];

export const briefGenres = [
  '霸道总裁',
  '甜宠',
  '复仇',
  '穿越',
  '重生',
  '悬疑',
  '宫斗',
  '都市',
  '玄幻',
  '末日',
  '校园',
  '职场',
  '古装言情',
  '科幻',
  '喜剧',
];

export const briefTones = ['甜', '虐', '甜虐', '爽', '燃', '搞笑', '暗黑', '温情'];

export const briefEndings: { id: BriefEnding; label: string }[] = [
  { id: 'HE', label: 'HE 好结局' },
  { id: 'BE', label: 'BE 坏结局' },
  { id: 'OE', label: 'OE 开放结局' },
];

export const briefLanguages: { id: BriefLanguage; label: string }[] = [
  { id: 'zh', label: '中文' },
  { id: 'en', label: 'English' },
];

export const writingOriginLabels = { idea: '从想法开始', novel: '从小说改编', outline: '从大纲扩写', script: '已有剧本' };

export const briefStyles = ['写实电影', '日系赛璐璐', '国风水墨', '3D 动画', '美式卡通', 'Q 版'];

export const audienceGenders = ['不限', '女性', '男性'];

export const audienceAges = ['全龄', '青年', '中年', '中老年'];

export const episodePresets = [1, 24, 60, 80, 100];

export const episodeMinutes = [60, 90, 120, 180];

/** 按创作顺序排列：故事 → 角色 → 节拍 → 分集 → 正文。 */
export const briefTargets: { id: BriefTarget; label: string }[] = [
  { id: 'outline', label: '故事设定' },
  { id: 'characters', label: '角色' },
  { id: 'beats', label: '本集情节' },
  { id: 'episodes', label: '分集大纲' },
  { id: 'script', label: '剧本正文' },
];

export const beatKinds: { id: BeatKind; label: string }[] = [
  { id: 'setup', label: '铺垫' },
  { id: 'conflict', label: '冲突' },
  { id: 'turn', label: '反转' },
  { id: 'payoff', label: '爽点' },
  { id: 'suspense', label: '悬念' },
];

export function defaultBrief(): ProjectBrief {
  return {
    origin: 'original',
    format: 'single',
    episodes: 1,
    minutesPerEpisode: 90,
    aspect: '9:16',
    genre: '',
    audienceGender: '不限',
    audienceAge: '青年',
    tone: '',
    ending: 'HE',
    language: 'zh',
    style: '写实电影',
    direction: '',
    sourceText: '',
  };
}

/** 立项单上一屏能读完的摘要，用于左栏顶部。 */
export function briefSummary(brief: ProjectBrief): string {
  const scale = brief.format === 'single' ? '单集' : `${brief.episodes} 集`;
  return [scale, brief.genre, brief.tone].filter(Boolean).join(' · ');
}

/** 起点决定哪些产出可以勾选；已有内容不重复生成。 */
export function availableTargets(brief: ProjectBrief): BriefTarget[] {
  const targets: BriefTarget[] = ['outline', 'characters'];
  if (brief.format === 'series') targets.push('episodes');
  targets.push('script', 'beats');
  if (brief.origin === 'outline') return targets.filter((target) => target !== 'outline');
  if (brief.origin === 'script') return targets.filter((target) => target !== 'script');
  return targets;
}

/** 默认只勾结构化内容，剧本正文默认留空，避免白跑一次长文生成。 */
export function defaultTargets(brief: ProjectBrief): BriefTarget[] {
  return availableTargets(brief).filter(
    (target) => target === 'outline' || target === 'characters' || target === 'episodes',
  );
}
