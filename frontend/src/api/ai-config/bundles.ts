import { http } from '@host/api/http';
import type { BundleChoice, BundleImportResult, BundleMode, BundlePreview } from '@host/types/ai-config/bundles';

const path = '/ai-model-configs/bundles';

function contents(file: File, passphrase: string) {
  const form = new FormData();
  form.append('file', file);
  if (passphrase) form.append('passphrase', passphrase);
  return form;
}

export const modelBundles = {
  async export(modelIds: string[], mode: BundleMode, passphrase: string) {
    return (await http.post<object>(`${path}/export`, { modelIds, mode, ...(mode === 'encrypted' ? { passphrase } : {}) })).data;
  },
  async preview(file: File, passphrase: string) {
    return (await http.post<BundlePreview>(`${path}/preview`, contents(file, passphrase))).data;
  },
  async import(file: File, passphrase: string, selection: { preview: string; choices: BundleChoice[] }, key: string) {
    const form = contents(file, passphrase);
    form.append('selection', JSON.stringify(selection));
    return (await http.post<BundleImportResult>(`${path}/import`, form, { headers: { 'Idempotency-Key': key } })).data;
  },
};
