import type { TextGenerationRequest } from '@host/types/generations/api';

export interface WritingAttempt {
  format: 1;
  key: string;
  body: TextGenerationRequest;
  generationId?: string;
}
