export interface AgentAvailability {
  enabled: boolean;
  schema_ready: boolean;
}

export type AgentRunStatus =
  | 'queued'
  | 'running'
  | 'waiting_generation'
  | 'waiting_input'
  | 'succeeded'
  | 'failed'
  | 'cancelled';

export interface ConversationScope {
  stage: 'source' | 'assets' | 'storyboard';
  subject_type: 'project' | 'asset' | 'shot';
  subject_id: string;
  task_type: 'writing' | 'extraction' | 'planning' | 'batch' | 'creation' | 'image' | 'video';
}

export interface AgentConversation {
  id: string;
  project_id: string;

  title: string;
  row_version: string;
  archived: boolean;
  created_at: string;
  updated_at: string;
  last_run_status: AgentRunStatus | null;
  stage: ConversationScope['stage'] | null;
  subject_type: ConversationScope['subject_type'] | null;
  subject_id: string | null;
  task_type: ConversationScope['task_type'] | null;
  scope_version: number;
  last_message_preview?: string | null;
}

export interface AgentConversationPage {
  items: AgentConversation[];
  total: number;
  offset: number;
  limit: number;
}

export interface CreateAgentConversation extends ConversationScope {
  project_id: string;

  title?: string;
}

export interface UpdateAgentConversation {
  row_version: string;
  title?: string;
  archived?: boolean;
}

export interface AgentModel {
  id: string;
  connection_id: string;
  connection_name: string;
  name: string;
  model_key: string;
  row_version: string;
  protocol: string | null;
  tool_calling: boolean;
  tool_result_continuation: boolean;
  streaming: 'verified' | 'not_tested';
  verified: boolean;
  preferred: boolean;
  input_capabilities?: {
    text: true;
    image: boolean;
    audio: boolean;
    video: 'sampled_frames' | 'unsupported';
    evidence: 'declared' | 'model_family' | 'text_only' | 'runtime';
    context_window_tokens?: number;
    context_window_evidence?: 'declared' | 'probed' | 'catalog' | 'platform_default';
    max_output_tokens?: number;
    output_capacity_evidence?: 'declared' | 'probed' | 'catalog' | 'platform_default';
  };
}
export interface AgentModelPage {
  items: AgentModel[];
  preferred_id: string | null;
}
export type AgentMessageMode = 'auto' | 'discuss' | 'generate';
export interface AgentMessageTextPart {
  turn_id: string;
  event_seq: number;
  content: string;
}
export interface AgentMessage {
  send_receipt?: string | null;
  interruption_reason?: 'stopped' | 'failed' | 'server_interrupted' | null;
  task_id?: string | null;
  run_id?: string | null;
  id: string;
  seq: number;
  item_seq?: number | null;
  event_seq?: number | null;
  text_parts?: AgentMessageTextPart[];
  interrupted?: boolean;
  kind?: 'reply' | 'narration' | 'notice' | 'tool_answer';
  role: string;
  content: string;
  row_version?: string;
  references: Record<string, unknown>[];
  artifacts: Record<string, unknown>[];
  created_at: string;
}
export interface AgentMessagePage {
  items: AgentMessage[];
  total: number;
  offset: number;
  limit: number;
}
export interface AgentRunRecoveryState {
  scope_id: string;
  model_call_id: string;
  kind: 'output_continuation' | 'context_compaction';
}
export interface AgentRun {
  task_id?: string | null;
  id: string;
  conversation_id: string;
  status: AgentRunStatus;
  phase: string;
  row_version: string;
  mode: 'auto' | 'discuss' | 'single' | 'workflow';
  model_config_id: string;
  model_name: string;
  connection_retries?: { model_call_id: string; retry_no: number; max_retries: number; timeout_seconds: number }[];
  recovery_states: AgentRunRecoveryState[];
  error: { code: string; message?: string; accepted_unknown?: boolean } | null;
  usage: Record<string, unknown>;
  budget: Record<string, unknown>;
  awaiting_artifact_ids: string[];
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  queue_position: number;
  waiting_reason: string | null;
  stopping?: boolean;
  wait_summary?: {
    pending_questions: number;
    media_batches: number;
    generation_tasks: number;
    since: string;
    elapsed_seconds: number;
    message: string;
  } | null;
  blocking_run_id?: string | null;
  blocking_task_id?: string | null;
}
export interface ConversationRuntimeState {
  conversation_id: string;
  cursor: number;
  resume_cursor: number;
  active_run: AgentRun | null;
  queued_runs: AgentRun[];
}
export interface AgentRunPage {
  items: AgentRun[];
  total: number;
  offset: number;
  limit: number;
}
export interface AgentTaskSpec {
  kind: 'image' | 'video';
  target_id: string;
  instructions: string;
  model_config_id: string;
  count: number;
  parameters: Record<string, unknown>;
}
export interface AgentSendInput {
  content: string;
  mode?: AgentMessageMode;
  model_config_id?: string;
  task?: AgentTaskSpec;
  expected_scope?: ConversationScope;
  attachment_ids?: string[];
  skills?: { id: string; content_version: string }[];
  video_audio?: 'include' | 'visual_only';
}
export interface AgentAttachment {
  id: string;
  kind: 'text' | 'image' | 'video' | 'audio';
  name: string;
  mime_type: string;
  byte_size: number;
  media_id: string | null;
  url: string | null;
  text_preview: string | null;
  checksum_sha256: string;
  pending: boolean;
  metadata: {
    has_audio?: boolean;
    source_type?: string;
    source_id?: string;
    [key: string]: unknown;
  };
}
export interface AgentSkill {
  id: string;
  name: string;
  filename: string | null;
  builtin: boolean;
  content_version: string;
  row_version: string | null;
  enabled: boolean;
  checksum_sha256: string;
  package_checksum: string;
  slug: string;
  description: string;
  tags: string[];
  modes: ('standard' | 'infinite_canvas')[];
  exclusions: string;
  required_tools: string[];
  source: string;
  settings_version: string;
  compatible: boolean;
  issues: string[];
  resource_count: number;
  updated_at: string | null;
}
export interface AgentSkillResource {
  path: string;
  kind: 'reference' | 'template' | 'image' | 'script';
  byte_size: number;
  checksum_sha256: string;
}
export interface AgentSkillDetail extends AgentSkill {
  instructions: string;
  source_markdown?: string | null;
  resources: AgentSkillResource[];
}
export interface AgentSkillContent {
  name: string;
  slug: string;
  description: string;
  instructions: string;
  source_markdown?: string | null;
  tags?: string[];
  modes?: ('standard' | 'infinite_canvas')[];
  exclusions?: string;
  required_tools?: string[];
  source?: string;
  enabled?: boolean;
  resources?: {
    path: string;
    kind: AgentSkillResource['kind'];
    content: string;
    encoding?: 'utf-8' | 'base64';
  }[];
}
export interface AgentSkillImportUnit {
  relative_root: string;
  draft: AgentSkillContent | null;
  compatible: boolean;
  issues: string[];
  files: { path: string; byte_size: number; supported: boolean }[];
  byte_size: number;
  tags_provided: boolean;
  mode_issues: Record<string, string[]>;
}
export interface AgentSkillImportPreview {
  filename: string;
  units: AgentSkillImportUnit[];
  ignored_paths: string[];
  byte_size: number;
}
export interface AgentSkillResourceContent extends AgentSkillResource {
  skill_id: string;
  content_version: string;
  offset: number;
  content: string;
  next_offset: number | null;
  encoding?: 'utf-8' | 'base64';
  resource_ref?: Record<string, unknown> | null;
}
export interface AgentSkillFilters {
  query?: string;
  source?: 'builtin' | 'personal';
  enabled?: boolean;
  mode?: 'standard' | 'infinite_canvas';
  compatible_only?: boolean;
  order_by_usage?: boolean;
}
export interface AgentSendResult {
  message: AgentMessage;
  run: AgentRun;
  cursor: number;
}
export interface AgentEvent {
  seq: number;
  event_type: string;
  run_id: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}
