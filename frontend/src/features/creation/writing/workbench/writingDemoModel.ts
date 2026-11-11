import type { DemoEpisode, DemoGenerationTarget, DemoSettings, WritingDemo } from '@host/types/creation/writing/writingDemo';
import { createGeneratedSubjects } from './subjectModel';

export function newEpisode(id: string): DemoEpisode {
  return { id, title: '', summary: '', hook: '', script: '' };
}

export function createEpisodeOutline(number: number): string {
  return `林晚沿着第 ${number} 条线索来到旧车站，发现一段被刻意隐瞒的往事。\n她循着线索追查，却遭遇知情人的阻拦，开始怀疑身边人的真实目的。\n当她准备离开时，一封新的信突然出现，信上的邮戳竟来自明天。`;
}

export function createWritingDemo(settings: Partial<DemoSettings> = {}): WritingDemo {
  const defaults: DemoSettings = {
    origin: 'idea', series: false, plannedEpisodes: null, minutes: 2, aspect: '9:16',
    genre: '', source: '', audience: '不限', age: '青年', ending: '', style: '写实电影', direction: '',
    ...settings,
  };
  return {
    ready: false, settings: defaults, logline: '', synopsis: '', world: '',
    structure: 'three', sections: ['', '', ''], other: [], rangeEnds: [], rangeEpisodeCount: 0,
    episodes: defaults.series ? [] : [newEpisode('single')], subjects: [],
  };
}

export function createSetupGeneration(settings: DemoSettings, targets: DemoGenerationTarget[]): WritingDemo {
  const next = createWritingDemo(settings);
  next.ready = true;
  if (settings.origin === 'outline' && settings.source.trim()) next.other = [settings.source];
  if (targets.includes('synopsis')) {
    next.logline = '一封迟到多年的信，让她重新追寻一段被遗忘的真相。';
    next.synopsis = '林晚在旧车站收到一封没有寄件人的信。她沿着信中的线索寻找真相，却发现每一次追问都与自己的过去有关。随着谜底逐渐揭开，她必须在守住秘密和面对真实的自己之间作出选择。';
    next.world = '当代城市。一座即将关闭的旧车站，保存着一段无人提起的往事。';
  }
  if (targets.includes('outline')) {
    next.sections = ['林晚收到旧信，决定回到旧车站寻找寄信人。', '线索指向被隐瞒的过去，她的调查遇到新的阻碍。', '林晚揭开真相，作出自己的选择。'];
    if (settings.series) next.episodes = Array.from({ length: settings.plannedEpisodes ?? 24 }, (_, index) => ({
      ...newEpisode(crypto.randomUUID()), title: ['雨夜来信', '第二个名字', '站台的秘密'][index % 3],
      summary: createEpisodeOutline(index + 1),
    }));
  }
  if (targets.includes('subjects')) next.subjects = createGeneratedSubjects();
  if (targets.includes('script')) {
    if (!next.episodes.length) next.episodes = Array.from({ length: settings.plannedEpisodes ?? 24 }, () => newEpisode(crypto.randomUUID()));
    next.episodes = next.episodes.map((episode, index) => ({ ...episode,
      script: `${String(index + 1).padStart(2, '0')}-01 夜 内 旧车站\n\n林晚推开门，停在昏暗的灯下。\n\n林晚：这封信，是谁留下的？\n\n远处传来脚步声。她转过身，手里的信微微颤动。`,
    }));
  }
  if (settings.origin === 'script' && settings.source.trim()) {
    if (!next.episodes.length) next.episodes = [newEpisode('imported')];
    next.episodes[0].script = settings.source;
  }
  return next;
}

export function appendEpisode(demo: WritingDemo, id: string): WritingDemo {
  return { ...demo, episodes: [...demo.episodes, newEpisode(id)] };
}

