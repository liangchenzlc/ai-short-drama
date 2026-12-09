import { Clapperboard } from 'lucide-react';

export function AssistantWelcome({ accessEnded, readOnly }: { accessEnded: boolean; readOnly: boolean }) {
  return (
    <div className="assistantWelcome">
      <Clapperboard className="assistantSlate" size={24} strokeWidth={1.5} aria-hidden="true" />
      <h3>{accessEnded ? '对话暂不可访问' : readOnly ? '还没有对话' : '你想创作什么？'}</h3>
      {accessEnded ? <p>恢复登录和项目访问后，可以重新读取历史消息。</p>
        : readOnly && <p>当前作品为只读，无法发起对话。</p>}
    </div>
  );
}
