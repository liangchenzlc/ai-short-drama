import { http } from '@host/api/http';
import type { CharacterVoice, NativeDialogue, SoundMode } from '@host/types/creation/sound/voices';
export const nativeVoiceApi = {
  enabled: async () => (await http.get<{ enabled: boolean }>('/native-voice/capabilities')).data.enabled,
  mode: async (project: string, workspace: string) => (await http.get<SoundMode>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/sound-mode`)).data,
  setMode: async (project: string, workspace: string, body: SoundMode) =>
    (await http.put<SoundMode>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/sound-mode`, body)).data,
  voices: async (project: string, workspace: string, character: string, signal?: AbortSignal) =>
    (await http.get<CharacterVoice>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/characters/${character}/voice`, { signal })).data,
  adopt: async (project: string, workspace: string, character: string, row_version: string, record_id: string) =>
    (
      await http.post<CharacterVoice>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/characters/${character}/voice/adopt`, {
        row_version,
        record_id,
      })
    ).data,
  design: async (
    project: string, workspace: string,
    character: string,
    row_version: string,
    config_id: string,
    voice_prompt: string,
    preview_text: string,
    key: string,
  ) =>
    (
      await http.post<{ generation_id: string }>(
        '/ai/generations/audio',
        {
          config_id,
          source: {
            scene: 'character_voice_design',
            project_id: project,
            workspace_id: workspace,
            row_version,
            asset_id: character,
            voice_prompt,
            preview_text,
          },
        },
        { headers: { 'Idempotency-Key': key } },
      )
    ).data,
  dialogue: async (project: string, workspace: string, shot: string, signal?: AbortSignal) =>
    (await http.get<NativeDialogue>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/shots/${shot}/dialogue`, { signal })).data,
  saveDialogue: async (
    project: string, workspace: string,
    shot: string,
    body: {
      row_version: string;
      document: NativeDialogue['document'];
      request_id: string;
    },
  ) => (await http.put<NativeDialogue>(`/projects/${encodeURIComponent(project)}/workspaces/${encodeURIComponent(workspace)}/shots/${shot}/dialogue`, body)).data,
};
