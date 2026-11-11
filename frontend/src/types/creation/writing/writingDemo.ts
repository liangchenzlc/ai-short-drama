export type DemoOrigin = 'idea' | 'novel' | 'outline' | 'script';
export type DemoSubjectKind = 'character' | 'scene' | 'prop';
export type DemoStructure = 'three' | 'five' | 'four' | 'circle' | 'hero' | 'cat';
export type DemoPage = 'synopsis' | 'outline' | 'subjects' | 'script';
export type DemoGenerationTarget = 'synopsis' | 'outline' | 'subjects' | 'script';

export interface DemoSettings {
  origin: DemoOrigin | null;
  series: boolean;
  plannedEpisodes: number | null;
  minutes: number | null;
  aspect: '9:16' | '16:9' | null;
  genre: string;
  source: string;
  audience: string;
  age: string;
  ending: string;
  style: string;
  direction: string;
}

export interface DemoEpisode {
  id: string;
  title: string;
  summary: string;
  hook: string;
  script: string;
}

export interface DemoSubject {
  id: string;
  kind: DemoSubjectKind;
  name: string;
  fields: Record<string, string>;
  archived: boolean;
}

export interface WritingDemo {
  ready: boolean;
  settings: DemoSettings;
  logline: string;
  synopsis: string;
  world: string;
  structure: DemoStructure;
  sections: string[];
  other: string[];
  rangeEnds: number[];
  rangeEpisodeCount: number;
  episodes: DemoEpisode[];
  subjects: DemoSubject[];
}

export type DemoChange = (next: WritingDemo | ((previous: WritingDemo) => WritingDemo)) => void;
export type DemoRun = (steps: ((previous: WritingDemo) => WritingDemo)[]) => void;
