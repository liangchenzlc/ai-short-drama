export type BriefOrigin = 'original' | 'novel' | 'outline' | 'script';

export type BriefFormat = 'single' | 'series';

export type BriefEnding = 'HE' | 'BE' | 'OE';

export type BriefLanguage = 'zh' | 'en';

export type BriefAspect = '9:16' | '16:9';

export interface ProjectBrief {
  origin: BriefOrigin;
  format: BriefFormat;
  episodes: number;
  minutesPerEpisode: number;
  aspect: BriefAspect;
  genre: string;
  audienceGender: string;
  audienceAge: string;
  tone: string;
  ending: BriefEnding;
  language: BriefLanguage;
  style: string;
  direction: string;
  sourceText: string;
}

export interface BriefRecord {
  brief: ProjectBrief;
  appliedAt: string;
}

/** 节拍类型。爽点是节拍里的一类，不再单独存一份。 */
export type BeatKind = 'setup' | 'conflict' | 'turn' | 'payoff' | 'suspense';

/** 节拍属于某一集，跟在正文旁边，不跨集存。 */
export interface BeatDraft {
  id: string;
  name: string;
  kind: BeatKind;
  /** 情绪强度 1–5；全剧曲线的每个点就是这一集的峰值。 */
  intensity: number;
}

/** 一幕只记两件事：到第几集为止，以及这一幕把主角推到哪。 */
export interface ActDraft {
  to: number;
  turn: string;
}

export interface EpisodeOutline {
  title: string;
  summary: string;
  /** 本集结尾停在哪一帧，短剧唯一不能缺的一行。 */
  hook: string;
  beats: BeatDraft[];
}

/** 故事设定是作品级，分集和剧本是集级。 */
export interface WritingDraft {
  logline: string;
  synopsis: string;
  world: string;
  leads: string;
  ending: string;
  acts: ActDraft[];
  episodes: EpisodeOutline[];
  updatedAt: string;
}

/** 生成剧本创作时用户勾选的产出模块。 */
export type BriefTarget = 'outline' | 'episodes' | 'characters' | 'script' | 'beats';

export type WritingModule = 'brief' | 'story' | 'episodeGrid' | 'script';
