import { http } from '@host/api/http';
import type {
  AiModelCapabilitiesDto,
  ConfigureModelsDto,
  ProviderConnectionDto,
  AiModelConfigDto,
  AiModelConfigListDto,
  AiModelConfigUpdateDto,
  ModelDiscoveryDto,
  ModelDiscoveryRequestDto,
  ServiceTypeDto,
  ModelConfigurationOptionsDto,
} from '@host/types/ai-config/api';
const path = '/ai-model-configs';
export const aiModelConfigs = {
  async counts(signal?: AbortSignal) {
    return (await http.get<Partial<Record<ServiceTypeDto, number>>>(`${path}/counts`, { signal })).data;
  },
  async connections(signal?: AbortSignal) {
    return (await http.get<ProviderConnectionDto[]>(`${path}/connections`, { signal })).data;
  },
  async configure(body: ConfigureModelsDto, key: string) {
    return (await http.post<{ connection: ProviderConnectionDto; models: { id: string; row_version: string }[] }>(
      `${path}/configure`, body, { headers: { 'Idempotency-Key': key } },
    )).data;
  },
  async options(serviceType: ServiceTypeDto, signal?: AbortSignal) {
    return (await http.get<ModelConfigurationOptionsDto>(`${path}/options`, { params: { service_type: serviceType }, signal })).data;
  },
  async capabilities(id: string, signal?: AbortSignal) {
    return (await http.get<AiModelCapabilitiesDto>(`${path}/${encodeURIComponent(id)}/capabilities`, { signal })).data;
  },
  async discoverModels(body: ModelDiscoveryRequestDto, signal?: AbortSignal) {
    return (
      await http.post<ModelDiscoveryDto>(`${path}/discover-models`, body, {
        signal,
        timeout: 20_000,
      })
    ).data;
  },
  async list(serviceType: ServiceTypeDto, offset: number, limit: number, signal?: AbortSignal) {
    return (
      await http.get<AiModelConfigListDto>(path, {
        params: { service_type: serviceType, offset, limit },
        signal,
      })
    ).data;
  },
  async get(id: string) {
    return (await http.get<AiModelConfigDto>(`${path}/${id}`)).data;
  },
  async update(id: string, body: AiModelConfigUpdateDto) {
    return (await http.patch<AiModelConfigDto>(`${path}/${id}`, body)).data;
  },
  async remove(id: string, rowVersion: string) {
    await http.delete(`${path}/${id}`, { params: { row_version: rowVersion } });
  },
  async setDefault(id: string, rowVersion: string) {
    return (
      await http.put<AiModelConfigDto>(`${path}/${id}/default`, {
        row_version: rowVersion,
      })
    ).data;
  },
};
