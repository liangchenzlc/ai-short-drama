import type { AgentSkill, AgentSkillContent, AgentSkillDetail } from '@host/types/assistant/engine';
import type { SkillFileNode, SkillModeChoice, SkillPackageChanges } from '@host/types/skills/library/skill-model';

export const modeOptions = [
  { value: 'general', label: '通用' },
  { value: 'standard', label: '短剧可用' },
  { value: 'infinite_canvas', label: '画布' },
];

export function modeChoice(modes: AgentSkill['modes']): SkillModeChoice {
  return modes.length === 1 ? modes[0] : 'general';
}

export function modeValues(choice: SkillModeChoice): AgentSkill['modes'] {
  return choice === 'general' ? ['standard', 'infinite_canvas'] : [choice];
}

export function modeLabel(modes: AgentSkill['modes']): string {
  return modeOptions.find((item) => item.value === modeChoice(modes))!.label;
}

export function instructionBody(content: string): string {
  const header = content.match(/^\uFEFF?---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  return (
    header && /^(?:name|description|metadata):/m.test(header[1]) ? content.slice(header[0].length) : content
  ).trim();
}

export function hasExplicitModes(sourceMarkdown?: string | null): boolean {
  if (!sourceMarkdown) return false;
  const header = sourceMarkdown.match(/^\uFEFF?---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  return !!header && /^\s*short-drama-modes\s*:/m.test(header[1]);
}

export function skillFileTree(paths: string[]): SkillFileNode[] {
  const roots: SkillFileNode[] = [];
  for (const path of paths) {
    let siblings = roots;
    const parts = path.split('/');
    for (let index = 0; index < parts.length; index++) {
      const key = parts.slice(0, index + 1).join('/');
      let node = siblings.find((item) => item.key === key);
      if (!node) {
        node = { key, title: parts[index], isLeaf: index === parts.length - 1 };
        if (!node.isLeaf) node.children = [];
        siblings.push(node);
      }
      siblings = node.children ?? [];
    }
  }
  function sort(nodes: SkillFileNode[]): SkillFileNode[] {
    return nodes
      .sort((a, b) =>
        a.key === 'SKILL.md'
          ? -1
          : b.key === 'SKILL.md'
            ? 1
            : Number(a.isLeaf) - Number(b.isLeaf) || a.title.localeCompare(b.title, 'zh-CN'),
      )
      .map((node) => ({
        ...node,
        ...(node.children ? { children: sort(node.children) } : {}),
      }));
  }
  return sort(roots);
}

export function downloadBlob(name: string, content: Blob) {
  const url = URL.createObjectURL(content);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function resourceBytes(content: string, encoding?: string): Uint8Array {
  return encoding === 'base64'
    ? Uint8Array.from(atob(content), (character) => character.charCodeAt(0))
    : new TextEncoder().encode(content);
}

async function safeChecksum(data: Uint8Array): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null;
  try {
    const digest = await crypto.subtle.digest('SHA-256', data as BufferSource);
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  } catch {
    return null;
  }
}

export async function computePackageChanges(
  base: AgentSkillDetail,
  body: AgentSkillContent,
): Promise<SkillPackageChanges> {
  const changed: string[] = [];
  const added: string[] = [];
  const resources = body.resources ?? [];
  for (const item of resources) {
    const original = base.resources.find((resource) => resource.path === item.path);
    if (!original) {
      added.push(item.path);
      continue;
    }
    const data = resourceBytes(item.content, item.encoding);
    const checksum = await safeChecksum(data);
    const diff =
      original.kind !== item.kind ||
      (checksum !== null ? original.checksum_sha256 !== checksum : original.byte_size !== data.length);
    if (diff) changed.push(item.path);
  }
  const fields = [
    'name',
    'slug',
    'description',
    'instructions',
    'tags',
    'modes',
    'exclusions',
    'required_tools',
    'source',
  ] as const;
  const metaChanged = fields.some(
    (field) => body[field] !== undefined && JSON.stringify(base[field]) !== JSON.stringify(body[field]),
  );
  const rawChanged =
    body.source_markdown !== undefined &&
    base.source_markdown !== undefined &&
    body.source_markdown !== base.source_markdown;
  if (metaChanged || rawChanged) changed.unshift('SKILL.md');
  const removed = base.resources
    .filter((item) => !resources.some((resource) => resource.path === item.path))
    .map((item) => item.path);
  return {
    added,
    changed,
    removed,
    unchanged: !added.length && !changed.length && !removed.length,
  };
}
