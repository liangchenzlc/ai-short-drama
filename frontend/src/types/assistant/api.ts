import type { WorkbenchChangeWire } from '@host/types/creation/workspaces/changes';
import type { CreationPurpose } from '@host/types/creation/drafts/requests';
import type {
  AgentConversation,
  AgentMessagePage,
  AgentRun,
  AgentSendInput,
  AgentSendResult,
} from '@host/types/assistant/engine';
import type { AssistantExecutionDisplay, AssistantTraceBlock, ToolTraceVisibility } from '@host/types/assistant/trace';

export interface AssistantConversation extends AgentConversation {
  scope_version: 2;
}

export interface AssistantConversationPage {
  items: AssistantConversation[];
  total: number;
  offset: number;
  limit: number;
}

export interface AssistantMessageContext {
  kind: 'project' | 'canvas';
  id: string;
  revision: string;
  workspace_id?: string;
  episode_id?: string;
  include_document?: boolean;
  stage?: 'source' | 'assets' | 'storyboard' | 'assembly';
  storyboard_revision?: string;
  script_reference?: AssistantScriptReference;
  selected?: {
    kind: AssistantSubjectKind;
    id: string;
    revision?: string;
    workspace_id?: string | null;
    episode_id?: string | null;
    purpose?: CreationPurpose | null;
    field?: AssistantWritingField | null;
    selection?: AssistantScriptSelection | null;
  }[];
}

export type AssistantReference = NonNullable<AssistantMessageContext['selected']>[number];
export interface AssistantMentionReference extends AssistantReference {
  name: string;
}
export type AssistantWritingField = 'source_text' | 'logline' | 'synopsis' | 'global_outline' | 'outline' | 'script' | 'description';
export interface AssistantScriptSelection { start: number; end: number; text: string }
export interface AssistantSuggestion {
  label: string;
  prompt: string;
  reference?: AssistantMentionReference;
}
export interface AssistantCreativeContext {
  active?: AssistantMentionReference;
  suggestions: readonly AssistantSuggestion[];
}

export type AssistantSendInput = Pick<AgentSendInput, 'content' | 'model_config_id' | 'attachment_ids' | 'skills' | 'video_audio'>;

export interface ProjectAssistantConversation extends Omit<AgentConversation, 'project_id' | 'scope_version'> {
  project_id: string | null;
  scope_version: 3;
  status: 'active' | 'deleting' | 'deleted';
}
export type TaskExecutionTarget =
  | { mode: 'standard'; project_id: string; workspace_id: string; episode_id?: string | null; canvas_id?: null }
  | { mode: 'infinite_canvas'; project_id: string; canvas_id: string; workspace_id?: null; episode_id?: null };
export interface AssistantPreferences {
  custom_instructions: string | null;
  workbench_enabled: boolean;
  media_generation_enabled: boolean;
  long_term_memory_enabled: boolean;
}
export type AssistantSettingsPatch = Partial<AssistantPreferences> & { settings_version: string };
export interface AssistantSettings extends AssistantPreferences {
  settings_version: string;
  default_instructions: string;
}
export type AssistantSubjectKind = 'workspace' | 'story' | 'episode' | 'subject' | 'generation_settings' | 'asset' | 'shot' | 'node' | 'image_group' | 'image_slot' | 'sound_line';
export interface AssistantSubjectReference {
  project_id: string;
  workspace_id?: string | null;
  episode_id?: string | null;
  purpose?: CreationPurpose | null;
  source_kind: 'project' | 'canvas';
  source_id: string;
  kind: AssistantSubjectKind;
  id: string;
  revision: string;
  content_revision?: string | null;
  checksum?: string | null;
  field?: AssistantWritingField | null;
  selection?: AssistantScriptSelection | null;
}
export interface AssistantSubjectOption extends AssistantSubjectReference {
  name: string;
  project_name: string;
  source_name: string;
}
export interface AssistantSelectedSubject extends AssistantSubjectReference {
  subject_key: string;
  snapshot_id: string;
  checksum: string;
  name: string;
  project_name: string;
  allowed_fields: string[];
  source_location?: AssistantSubjectLocation | null;
}
export interface AssistantSubjectLocation {
  project_id: string;
  workspace_id?: string | null;
  episode_id?: string | null;
  purpose?: CreationPurpose | null;
  kind: AssistantSubjectKind;
  id: string;
  canvas_id?: string | null;
  image_group_id?: string | null;
  image_slot_id?: string | null;
}
export interface AssistantSubjectStatus extends AssistantSelectedSubject {
  availability: 'current' | 'changed' | 'unavailable';
  current_revision?: string | null;
  current_content_revision?: string | null;
  current_checksum?: string | null;
}
export interface AssistantSubjectMetadata {
  task_id: string;
  input_revision: string;
  applied_input_revision: string;
  pending: boolean;
  items: AssistantSubjectStatus[];
}
export interface AssistantSubjectSelection {
  expected_input_revision: string;
  retain_keys: string[];
  subjects: AssistantSubjectReference[];
}
export interface AssistantSubjectDraft {
  taskId: string | null;
  expectedInputRevision: string;
  retainKeys: string[];
  added: AssistantSubjectOption[];
}
export interface AssistantTaskAttachment {
  id: string;
  kind: 'text' | 'image' | 'video' | 'audio';
  name: string;
  checksum_sha256: string;
  available: boolean;
}
export interface AssistantAttachmentMetadata {
  task_id: string;
  input_revision: string;
  applied_input_revision: string;
  pending: boolean;
  items: AssistantTaskAttachment[];
}
export interface AssistantAttachmentSelection {
  expected_input_revision: string;
  retain_ids: string[];
}
export type AssistantTaskStatus =
  | 'queued'
  | 'running'
  | 'waiting_media'
  | 'waiting_input'
  | 'succeeded'
  | 'stopped'
  | 'paused_error'
  | 'paused_budget';
export type AssistantTaskPhase =
  | 'deciding'
  | 'tool_running'
  | 'waiting_media'
  | 'waiting_input'
  | 'settling_result'
  | 'reconciling'
  | 'at_boundary'
  | 'terminal';
export interface AssistantSkillActivation {
  activation_id: string;
  skill_id: string;
  name: string;
  content_version: string;
  package_checksum: string;
  source: 'manual' | 'auto';
  purpose: string;
  active: boolean;
  plan_revision: string;
  created_at: string;
  issue?: string | null;
}
export interface AssistantOperation extends Partial<Omit<AssistantExecutionDisplay, 'target'>> {
  target?: AssistantExecutionDisplay['target'] | null;
  id: string;
  task_id: string;
  run_id: string;
  call_id: string;
  turn_id?: string | null;
  tool_name: string;
  item_seq?: number | null;
  trace_visibility?: ToolTraceVisibility;
  event_seq?: number | null;
  label?: string;
  tool_version: string;
  plan_revision: string;
  state_version: string;
  phase: AssistantTaskPhase;
  outcome: 'running' | 'waiting_media' | 'waiting_input' | 'reconciling' | 'succeeded' | 'failed' | 'conflict';
  error: { code: string; message?: string } | null;
  workbench_change?: WorkbenchChangeWire | null;
  result_refs?: Record<string, unknown>[];
  undo_receipts?: AssistantUndoReceipt[];
  skill_activations?: AssistantSkillActivation[];
  created_at: string;
  finished_at: string | null;
}
export type AssistantPlanStepStatus = 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped';
export interface AssistantPlanStep {
  title: string;
  status: AssistantPlanStepStatus;
}
export interface AssistantTaskPlan {
  revision: string;
  steps: AssistantPlanStep[];
}
export interface AssistantTask {
  director?: boolean;
  can_change_model?: boolean;
  id: string;
  conversation_id: string;
  goal: string;
  status: AssistantTaskStatus;
  phase: AssistantTaskPhase;
  row_version: string;
  plan_revision: string;
  plan: AssistantTaskPlan;
  input_revision: string;
  applied_input_revision: string;
  control_seq: string;
  applied_control_seq: string;
  control_state: 'none' | 'stop_pending' | 'redirect_pending' | 'delete_pending';
  interruptions?: { stop: boolean; redirect: boolean; resume: boolean };
  execution_target: TaskExecutionTarget | null;
  source_context: {
    kind: 'project' | 'canvas';
    id: string;
    project_id: string;
    revision: string;
  } | null;
  selected_subjects: AssistantSelectedSubject[];
  skills: {
    id: string;
    name: string;
    content_version: string;
    builtin: boolean;
  }[];
  skill_activations?: AssistantSkillActivation[];
  media_usage: Record<string, unknown>;
  active_operation: AssistantOperation | null;
  error: { code: string; message?: string } | null;
  created_at: string;
  updated_at: string;
}
export type EpisodeCountDecision = { request_id: string; choice: 'apply' | 'keep' };
export interface AssistantTaskSendInput extends AssistantSendInput {
  count_decision?: EpisodeCountDecision;
  creative?: boolean;
  active_subject?: AssistantSubjectReference;
  director?: boolean;
  director_edit?: import('./director').DirectorEditSelection;
  confirm_unknown?: boolean;
  task_id?: string;
  new_task?: boolean;
  script_reference?: AssistantScriptReference | null;
  subject_selection?: AssistantSubjectSelection;
  attachment_selection?: AssistantAttachmentSelection;
  execution_target?: TaskExecutionTarget | null;
}
export interface AssistantScriptReference {
  project_id: string;
  script_id: string | null;
  content_version: string;
  start?: number | null;
  end?: number | null;
}
export interface AssistantTaskAccepted extends AgentSendResult {
  task: AssistantTask;
}
export interface AssistantDeletionInput {
  row_version: string;
}
export interface AssistantControlInput {
  kind: 'stop';
  queued_run_id?: string;
}
export interface AssistantControlAccepted {
  control_id: string;
  task: AssistantTask;
  run: AgentRun;
  cursor: number;
}
export interface AssistantTaskInputState {
  task_id: string;
  message_id: string;
  input_revision: string;
  applied_plan_revision: string | null;
}
export interface AssistantTaskSnapshot {
  title: string;
  conversation_version: string;
  trace_blocks: AssistantTraceBlock[];
  has_more_trace: boolean;
  trace_before_seq: number | null;
  pending_questions: AssistantPendingQuestion[];
  conversation_id: string;
  snapshot_cursor: number;
  resume_cursor: number;
  messages: AgentMessagePage;
  runs: AgentRun[];
  tasks: AssistantTask[];
  operations: AssistantOperation[];
  inputs: AssistantTaskInputState[];
  has_more_tasks: boolean;
  has_more_operations: boolean;
}
export interface AssistantQuestionField {
  key: string;
  label: string;
  type: 'single_select' | 'multi_select';
  required: boolean;
  placeholder: string | null;
  options: { value: string; label: string; recommended: boolean; description?: string | null }[];
}
export interface AssistantQuestionRequest {
  title: string;
  question: string;
  fields: AssistantQuestionField[];
}
export interface AssistantPendingQuestion {
  operation_id: string;
  run_id: string;
  scope_id: string;
  parent_tool_call_id: string | null;
  question_version: string;
  request: AssistantQuestionRequest | null;
  status: 'pending' | 'answered' | 'skipped' | 'cancelled';
  can_answer: boolean;
  answer_message_id: string | null;
  answered_at: string | null;
}
export interface AssistantQuestionAnswer {
  question_version: string;
  outcome: 'answered' | 'skipped';
  values: Record<string, string | string[] | null>;
  additional_text?: string;
}
export interface AssistantQuestionAnswerReceipt {
  operation_id: string;
  answer_message_id: string;
  run_id: string;
  cursor: number;
}
export interface DiscussionRevisionInput {
  kind: 'edit' | 'regenerate';
  row_version: string;
  content?: string;
}
export interface DiscussionEligibility {
  allowed: boolean;
  code: string | null;
  reason: string | null;
  row_version: string;
  current_content: string;
}
export interface DiscussionRevision {
  id: string;
  kind: 'edit' | 'regenerate';
  row_version: string;
  content: string;
  source_message_id: string;
  source_version: string;
  run_id: string;
  created_at: string;
}
export interface AssistantUndoReceipt {
  workbench_change?: WorkbenchChangeWire | null;
  id: string;
  operation_id: string;
  selected_keys: string[];
  result_refs: Record<string, unknown>[];
  created_at: string;
}
