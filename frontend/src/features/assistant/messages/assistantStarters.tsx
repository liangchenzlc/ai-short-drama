import { GalleryHorizontalEnd, PenLine, UsersRound } from 'lucide-react';

const starters = [
  { label: '构思开场', icon: PenLine, prompt: '帮我构思一个短剧开场，让主角在第一幕就遇到一个两难选择。' },
  { label: '梳理角色', icon: UsersRound, prompt: '帮我梳理主角与对手的关系：他们各自想要什么，又为什么不能同时如愿？' },
  { label: '拆解分镜', icon: GalleryHorizontalEnd, prompt: '把这个场景拆成一组分镜，写出每个镜头的景别、动作和切换时机。' },
];

export function AssistantStarters({ onPick }: { onPick: (prompt: string) => void }) {
  return <div className="assistantStarters" role="group" aria-label="创作起点">
    {starters.map(({ label, icon: Icon, prompt }) => (
      <button key={label} type="button" onClick={() => onPick(prompt)}>
        <Icon size={15} aria-hidden="true" />{label}
      </button>
    ))}
  </div>;
}
