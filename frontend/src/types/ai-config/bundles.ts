import type { ConfigHeaderWriteDto, ProviderConnectionDto, ServiceTypeDto } from '@host/types/ai-config/api';

export type BundleMode = 'template' | 'encrypted';
export interface BundleChoice {
  index: number;
  action: 'link' | 'new' | 'skip';
  connectionId?: string;
  name?: string;
  apiKey?: string;
  secretKey?: string;
  headers?: ConfigHeaderWriteDto[];
  excluded: number[];
  variants: Record<number, string>;
}
export interface BundleProviderPreview {
  index: number;
  preset: string;
  name: string;
  baseUrl: string;
  hasBundledKey: boolean;
  needsSecretKey: boolean;
  headerNames: string[];
  candidates: ProviderConnectionDto[];
  models: { index: number; type: ServiceTypeDto; displayName: string; requestModel: string; protocol: string;
    baseUrl: string; matches: Record<string, 'skip' | 'conflict'> }[];
}
export interface BundlePreview {
  preview: string;
  mode: BundleMode;
  providers: BundleProviderPreview[];
}
export interface BundleImportResult { model_ids: string[]; pending: number; skipped: number }
