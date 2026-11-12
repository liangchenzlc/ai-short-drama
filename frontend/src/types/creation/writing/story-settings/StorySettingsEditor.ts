export interface StorySettingsFieldsValue {
  logline: string;
  synopsis: string;
  genre: string;
  character_bios: string;
}
export type Field = keyof StorySettingsFieldsValue;
