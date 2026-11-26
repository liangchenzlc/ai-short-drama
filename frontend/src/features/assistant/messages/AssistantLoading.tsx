export function AssistantLoading({ label }: { label?: string }) {
  return (
    <p className="ai-assistant-meta assistantReplyWaiting" role="status">
      <span className="assistantReplyMark" aria-hidden="true" />
      {label ?? <span className="sr-only">等待回复</span>}
    </p>
  );
}
