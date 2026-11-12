export interface StoryDocumentValues {
  logline: string;
  synopsis: string;
  world_background: string;
  global_outline: string;
}

export interface StoryDocumentPatch extends Partial<StoryDocumentValues> { row_version: string }
export interface StoryDocumentRead extends StoryDocumentValues {
  workspace_id: string;
  row_version: string;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
}
