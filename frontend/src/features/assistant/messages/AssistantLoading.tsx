export function AssistantLoading({ label }: { label?: string }) {
  const text = label ?? '正在回复';
  return (
    <p className="ai-assistant-meta assistantReplyWaiting" role="status" aria-live="polite">
      <span className="assistantReplyDots" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      <span className="assistantReplyShimmer">{text}</span>
    </p>
  );
}
