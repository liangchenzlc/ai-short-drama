import type { AssistantCreativeContext, AssistantMentionReference } from '@host/types/assistant/api';
import type { EpisodeSummary } from '@host/types/creation/writing/episodes';
import type { WritingWorkspace } from './useWritingWorkspace';

export function writingAssistantContext(
  workspace: WritingWorkspace, page: string, episode?: EpisodeSummary,
  outline?: 'global' | 'episodes' | string, selectedText?: AssistantMentionReference, subjectId?: string | null,
): AssistantCreativeContext {
  const story = workspace.story.getSnapshot().value;
  if (!workspace.loaded || !story || !workspace.settings) return { suggestions: [] };
  const scope = { workspace_id: workspace.workspaceId };
  const idea = { ...scope, kind: 'workspace', id: workspace.workspaceId, field: 'source_text',
    name: '故事想法', revision: workspace.settings.row_version } as const;
  const synopsis = { ...scope, kind: 'story', id: workspace.workspaceId, field: 'synopsis',
    name: '故事梗概', revision: story.row_version } as const;
  const globalOutline = { ...synopsis, field: 'global_outline', name: '全局大纲' } as const;
  const hasOutline = workspace.episodes.some(item => item.has_outline);
  const hasScript = workspace.episodes.some(item => item.has_script);
  function suggestion(active: AssistantMentionReference | undefined, label: string, prompt = label,
    reference = active): AssistantCreativeContext {
    return { active, suggestions: [{ label, prompt, reference }] };
  }
  function episodeField(item: EpisodeSummary, field: 'outline' | 'script') {
    return { ...scope, kind: 'episode', id: item.id, episode_id: item.id, revision: item.row_version, field,
      name: `第 ${item.position} 集 · ${field === 'outline' ? '大纲' : '正文'}` } as const;
  }
  if (page === 'subjects') {
    const subject = workspace.subjects.find(item => item.id === subjectId && !item.archived);
    if (subject) {
      const reference = { ...scope, kind: 'subject', id: subject.id, revision: subject.row_version,
        field: 'description', name: `${{ character: '角色', scene: '场景', prop: '道具' }[subject.kind]} · ${subject.name}` } as const;
      return suggestion(reference, '补充主体描述', '补充这个主体的描述，保留已有设定。');
    }
    if (!hasScript) return { suggestions: [] };
    return workspace.subjects.some(item => !item.archived)
      ? suggestion(undefined, '检查主体设定', '对照剧本检查现有主体设定，只指出缺漏，不写入。')
      : suggestion(undefined, '从剧本提取角色、场景和道具');
  }
  if (page === 'outline') {
    if (!outline || outline === 'global' || !workspace.multipleEpisodes) {
      return story.global_outline.trim() ? suggestion(globalOutline, '检查全局大纲')
        : suggestion(globalOutline, '起草全局大纲', '根据作品已有的故事内容起草全局大纲。', story.synopsis.trim() ? synopsis : undefined);
    }
    const focused = workspace.episodes.find(item => item.id === outline);
    if (focused) {
      const label = focused.has_outline ? `调整第 ${focused.position} 集大纲` : `起草第 ${focused.position} 集大纲`;
      return suggestion(episodeField(focused, 'outline'), label,
        focused.has_outline ? `${label}，强化转折，保留原有剧情。` : label);
    }
    return story.synopsis.trim() && (!hasOutline || workspace.episodes.some(item => !item.has_outline))
      ? suggestion(synopsis, hasOutline ? '补齐分集大纲' : '按这个梗概拆分集') : { suggestions: [] };
  }
  if (page === 'script' || page === 'storyboard') {
    if (!episode) return { suggestions: [] };
    const script = episodeField(episode, 'script');
    if (selectedText?.id === episode.id) {
      return { active: selectedText, suggestions: [
        { label: '精简选中对白', prompt: '精简选中的文字，保留原意。', reference: selectedText },
        { label: '加强这段冲突', prompt: '只加强选中这段的冲突，保留原有情节。', reference: selectedText },
      ] };
    }
    if (!episode.has_script) {
      const label = `起草第 ${episode.position} 集正文`;
      return episode.has_outline
        ? suggestion(script, label, `按大纲${label}。`, episodeField(episode, 'outline'))
        : suggestion(script, label, `按已有故事设定${label}。`);
    }
    const analysis = { label: '检查本集节奏', prompt: '只点评本集的节奏，不修改正文。', reference: script };
    return { active: script, suggestions: episode.has_storyboard ? [analysis] : [
      { label: `把第 ${episode.position} 集拆成分镜`, prompt: '把这一集拆成分镜。', reference: script }, analysis,
    ] };
  }
  if (page !== 'synopsis') return { suggestions: [] };
  if (!story.synopsis.trim()) {
    return workspace.settings.source_text.trim() || story.logline.trim()
      ? suggestion(synopsis, '把这个想法写成故事梗概', '把这个想法写成故事梗概。',
        workspace.settings.source_text.trim() ? idea : { ...synopsis, field: 'logline', name: '一句话故事' })
      : { active: synopsis, suggestions: [] };
  }
  return workspace.multipleEpisodes && !hasOutline
    ? suggestion(synopsis, '按这个梗概拆分集') : suggestion(synopsis, '检查故事梗概');
}
