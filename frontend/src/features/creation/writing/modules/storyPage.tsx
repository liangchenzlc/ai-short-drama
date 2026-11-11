import { parseStory, storyMessages } from '@host/features/creation/writing/ai/writingAi';
import { useWritingAi } from '@host/features/creation/writing/ai/useWritingAi';
import type {
  ProjectBrief,
  WritingDraft,
} from '@host/types/creation/writing/brief/ProjectBrief';
import { Sparkles } from 'lucide-react';

type StoryField = 'logline' | 'synopsis' | 'world' | 'leads' | 'ending';

/** 故事圣经：一句话定方向，梗概铺事件，世界和人物管约束，结局定终点。 */
const storyFields: { id: StoryField; label: string; placeholder: string; size: string }[] = [
  { id: 'logline', label: '一句话故事', placeholder: '谁 · 想要什么 · 被谁挡住 · 代价', size: 'isLead' },
  { id: 'synopsis', label: '故事梗概', placeholder: '从头到尾发生了什么', size: 'isBody' },
  { id: 'world', label: '世界观', placeholder: '时代、地点、不可违反的规则', size: '' },
  { id: 'leads', label: '主角与对手', placeholder: '主角要什么 · 被谁挡住 · 最后变成谁', size: '' },
  { id: 'ending', label: '结局', placeholder: '最后一镜、最后一句话、留给观众的东西', size: '' },
];

export function StoryPage({
  projectId,
  brief,
  model,
  draft,
  readOnly,
  onChange,
}: {
  projectId: string;
  brief: ProjectBrief;
  model: string;
  draft: WritingDraft;
  readOnly: boolean;
  onChange: (draft: WritingDraft) => void;
}) {
  const ai = useWritingAi(projectId, model);

  async function generate() {
    const text = await ai.run(storyMessages(brief));
    if (text) onChange({ ...draft, ...parseStory(text) });
  }

  return (
    <div className="wbDoc">
      <header className="wbDocHead">
        <h1>故事设定</h1>
        <button
          type="button"
          className="wbAi"
          disabled={readOnly || ai.busy}
          onClick={() => void generate()}
        >
          <Sparkles size={14} aria-hidden="true" />
          {ai.busy ? '生成中' : draft.logline.trim() ? '重新生成' : '生成'}
        </button>
      </header>
      {ai.error && (
        <p className="wbAiError" role="status">
          {ai.error}
        </p>
      )}
      <div className="wbDocScroll">
        <div className="wbStory">
          {storyFields.map((field) => (
            <label key={field.id} className={`wbStoryField ${field.size}`}>
              <span className="wbStoryLabel">{field.label}</span>
              <textarea
                className="wbStoryText"
                aria-label={field.label}
                spellCheck={false}
                readOnly={readOnly}
                placeholder={field.placeholder}
                value={draft[field.id]}
                onChange={(event) => onChange({ ...draft, [field.id]: event.target.value })}
              />
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}
