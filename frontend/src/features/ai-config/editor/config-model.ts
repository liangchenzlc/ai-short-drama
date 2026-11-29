import type { AiConfig, ServiceType } from '@host/types/ai-config/editor/config-model';
export const VOLC_VOICE_DESIGN_INTERFACE = 'volcengine-voice-design';

export const serviceLabels: Record<ServiceType, string> = {
  audio: '音频模型',
  text: '文本模型',
  image: '图片模型',
  video: '视频模型',
};

export const modelKinds = ['text', 'image', 'video', 'audio'] as const;

export function modelCardState(model: AiConfig) {
  const testUnavailable = model.interfaceType === VOLC_VOICE_DESIGN_INTERFACE;
  const connection = model.connection;
  const missing = !connection.has_api_key || (connection.needs_secret_key && !connection.has_secret_key) || connection.headers.some(header => !header.has_value);
  return { testUnavailable, status: model.isDefault ? '默认' : model.enabled ? '' : missing ? '待补凭据' : '已停用' };
}
