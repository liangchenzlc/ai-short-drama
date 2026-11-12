import { http } from '@host/api/http';
import type { ReferenceImage } from '@host/types/generations/references/requests';
export async function uploadTaskReference(file: File): Promise<ReferenceImage> {
  const body = new FormData();
  body.append('file', file);
  return (
    await http.post<ReferenceImage>('/generation-references/uploads', body, {
      timeout: 120_000,
    })
  ).data;
}
