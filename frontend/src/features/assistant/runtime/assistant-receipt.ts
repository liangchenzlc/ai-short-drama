/** 只有能证明原请求尚未受理的错误才释放恢复记录；普通冲突仍需按原身份核对。 */
export function isAssistantAdmissionRejection(error: { code?: string; status?: number }): boolean {
  return (
    (error.status === 422 &&
      new Set([
        'validation_error',
        'agent_model_required',
        'agent_model_unavailable',
        'unsupported_assistant_protocol',
        'invalid_selection',
        'selection_required',
        'unsupported_model_modality',
        'assistant_context_limit',
        'assistant_script_unbound',
        'assistant_script_scope',
        'assistant_attachment_scope',
        'assistant_target_incomplete',
        'agent_context_too_large',
        'director_episode_required',
        'director_target',
        'agent_skills_too_large',
        'scope_mismatch',
      ]).has(error.code ?? '')) ||
    (error.status === 409 &&
      new Set([
        'assistant_model_frozen',
        'assistant_acceptance_check_required',
        'assistant_model_changed',
        'assistant_task_finished',
        'assistant_task_stopping',
        'assistant_task_settling',
        'assistant_control_changed',
        'assistant_selection_changed',
        'assistant_context_changed',
        'director_review_pending',
        'director_run_active',
        'director_method_frozen',
        'assistant_script_changed',
        'assistant_discussion_readonly',
        'assistant_task_not_paused',
        'assistant_resume_unavailable',
        'assistant_redirect_unavailable',
        'assistant_stop_unavailable',
        'assistant_queue_changed',
      ]).has(error.code ?? ''))
  );
}
export async function assistantSendReceipt(conversationId: string, key: string) {
  async function hash(text: string) {
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }
  return hash(`assistant-send:${conversationId}:${await hash(key)}`);
}
