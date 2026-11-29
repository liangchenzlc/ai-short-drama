export type ServiceTypeDto = 'text' | 'image' | 'video' | 'audio';
export type ConfigJson = null | boolean | number | string | ConfigJson[] | { [key: string]: ConfigJson };
export type ConfigJsonObject = { [key: string]: ConfigJson };
export type RunningHubFieldDto = ConfigJsonObject & {
  nodeId: string;
  fieldName: string;
};
export interface RunningHubWorkflowDto {
  kind: 'workflow' | 'app';
  workflow_id: string;
  webapp_id: string;
  title: string;
  workflow_json: ConfigJsonObject;
  fields: RunningHubFieldDto[];
}
export interface AiRuntimeProfileDto {
  version: 1;
  api_format: 'auto' | 'openai' | 'gemini' | 'claude';
  protocol: string;
  reference_asset_origin?: string | null;
  capability_config?: ConfigJsonObject | null;
  default_options?: ConfigJsonObject | null;
  logical_capability_spec?: ConfigJsonObject | null;
  logical_capability_profiles?: ConfigJsonObject[] | null;
  video_capabilities_version?: string | null;
  concurrency_limit?: number | null;
  runninghub_workflow?: RunningHubWorkflowDto | null;
}
export interface ConfigHeaderReadDto {
  name: string;
  has_value: boolean;
}
export interface ConfigHeaderWriteDto {
  name: string;
  value: string;
}
export interface ProviderConnectionDto {
  id: string;
  preset_key: string;
  display_name: string;
  base_url: string;
  row_version: string;
  has_api_key: boolean;
  has_secret_key: boolean;
  needs_secret_key: boolean;
  headers: ConfigHeaderReadDto[];
}
export interface ConfigureModelsDto {
  connection: { id?: string; row_version?: string; preset_key?: string; display_name?: string; base_url?: string;
    apikey?: string | null; secret_key?: string | null; headers?: ConfigHeaderWriteDto[] };
  models: { id?: string; row_version?: string; service_type: ServiceTypeDto; name: string; model_key: string;
    interface_type: string; runtime_profile?: AiRuntimeProfileDto | null }[];
}
export interface AiModelConfigDto {
  connection: ProviderConnectionDto;
  id: string;
  service_type: ServiceTypeDto;
  name: string;
  provider: string;
  model_key: string;
  base_url: string;
  enabled: 0 | 1;
  is_deleted: 0 | 1;
  is_default: 0 | 1;
  row_version: string;
  has_api_key: boolean;
  has_secret_key: boolean;
  headers: ConfigHeaderReadDto[];
  credential_source: 'manual' | 'beefapi';
  runtime_profile: AiRuntimeProfileDto | null;
  interface_type: string;
  created_at: string;
  updated_at: string;
}
export type AiModelConfigUpdateDto = { enabled: 0 | 1; row_version: string };
export interface AiModelConfigListDto {
  items: AiModelConfigDto[];
  total: number;
  offset: number;
  limit: number;
}
export interface ModelDiscoveryRequestDto {
  base_url: string;
  apikey?: string | null;
  config_id?: string;
  connection_id?: string;
  service_type?: ServiceTypeDto;
  interface_type?: string;
}
export interface RuntimeModelDiscoveryRequestDto {
  baseUrl: string;
  apiFormat: AiRuntimeProfileDto['api_format'];
  channelId?: string;
  credentialRef?: string;
  apiKey?: string | null;
  headers?: ConfigHeaderWriteDto[];
}
export interface ModelDiscoveryDto {
  items: { id: string }[];
  truncated: boolean;
  source?: 'provider' | 'builtin';
  status?: 'available' | 'unavailable';
}
export interface ModelConfigurationOptionsDto {
  interfaces: { id: string; label: string; api_format: AiRuntimeProfileDto['api_format']; requires_secret_key: boolean }[];
  providers: { id: string; label: string; base_url: string; connection_base_url: string; interface_type: string }[];
  models: { id: string; interface_type: string }[];
}
export interface AiModelCapabilitiesDto {
  known: boolean;
  parameters: string[];
  reference_images: boolean;
  first_frame: boolean;
  last_frame: boolean;
  mask?: boolean;
  vision?: boolean;
  image_input?: { resolutions: string[]; max_references: number };
  video_input?: {
    first_frame: boolean;
    reference_images?: boolean;
    duration_seconds: number[] | null;
    resolutions: string[] | null;
    audio_references?: boolean;
    audio_requires_visual?: boolean;
    generate_audio?: boolean;
    audio_evidence?: string;
    voice_fidelity?: string;
  };
}
