import { skillsApi } from '@host/api/skills/catalog';
import type { SkillResourceItem } from '@host/types/skills/library/skill-model';

export async function readSkillResourceText(
  id: string,
  resource: SkillResourceItem,
  signal?: AbortSignal,
): Promise<string> {
  if (resource.content !== null) return resource.content;
  if (!resource.origin_version) throw new Error('资料版本缺失，请重新读取 Skill');

  let offset = 0;
  let result = '';
  while (true) {
    const part = await skillsApi.skillResource(id, resource.origin_version, resource.path, offset, signal);
    if (resource.kind === 'image') return part.content;
    result += part.content;
    if (part.next_offset === null || part.next_offset <= offset) return result;
    offset = part.next_offset;
  }
}
