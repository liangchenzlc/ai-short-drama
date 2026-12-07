import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

const source = readFileSync(new URL('../../src/features/skills/library/skill-model.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 },
}).outputText;
const { instructionBody, hasExplicitModes, skillFileTree, computePackageChanges, modeChoice, modeValues, modeLabel } =
  await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

function sampleDetail() {
  return {
    id: '9007199254740995',
    name: '分镜检查',
    filename: 'shot.md',
    builtin: false,
    content_version: '3',
    row_version: '9007199254740993',
    settings_version: '9007199254740997',
    enabled: false,
    slug: 'shot',
    description: '检查已选内容。',
    instructions: '# 检查',
    source_markdown: '---\nname: shot\ndescription: 检查已选内容。\n---\n# 检查',
    resources: [
      {
        path: 'references/notes.md',
        kind: 'reference',
        checksum_sha256: '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824',
        byte_size: 5,
      },
    ],
    tags: [],
    modes: ['standard', 'infinite_canvas'],
    exclusions: '',
    required_tools: [],
    source: '',
    compatible: true,
    issues: [],
    checksum_sha256: 'b'.repeat(64),
    package_checksum: 'c'.repeat(64),
    resource_count: 1,
    updated_at: null,
  };
}

test('instructionBody strips frontmatter and preserves Markdown horizontal rules', () => {
  assert.equal(instructionBody('---\nname: method\ndescription: 检查\n---\n# 正文'), '# 正文');
  const markdown = '---\n开场\n---\n后续剧情';
  assert.equal(instructionBody(markdown), markdown);
});

test('hasExplicitModes detects short-drama-modes only inside YAML frontmatter', () => {
  assert.equal(
    hasExplicitModes('---\nname: a\nmetadata:\n  short-drama-modes: standard\n---\n正文'),
    true,
  );
  assert.equal(hasExplicitModes('---\nname: a\n---\nshort-drama-modes: standard'), false);
  assert.equal(hasExplicitModes(null), false);
});

test('mode helpers map between choices, arrays, and labels', () => {
  assert.equal(modeChoice(['standard', 'infinite_canvas']), 'general');
  assert.equal(modeChoice(['standard']), 'standard');
  assert.deepEqual(modeValues('general'), ['standard', 'infinite_canvas']);
  assert.deepEqual(modeValues('infinite_canvas'), ['infinite_canvas']);
  assert.equal(modeLabel(['standard']), '短剧可用');
});

test('skillFileTree puts SKILL.md first and sorts folders before files', () => {
  const tree = skillFileTree(['references/guide.md', 'assets/shot.json', 'SKILL.md', 'README.md']);
  assert.equal(tree[0].key, 'SKILL.md');
  assert.equal(tree[1].isLeaf, false);
  assert.equal(tree[2].isLeaf, false);
  assert.equal(tree[3].key, 'README.md');
});

test('computePackageChanges identifies unchanged, added, changed, and removed files', async () => {
  const base = sampleDetail();
  const same = await computePackageChanges(base, {
    name: base.name,
    slug: base.slug,
    description: base.description,
    instructions: base.instructions,
    source_markdown: base.source_markdown,
    tags: [],
    modes: ['standard', 'infinite_canvas'],
    exclusions: '',
    required_tools: [],
    source: '',
    resources: [{ path: 'references/notes.md', kind: 'reference', content: 'hello', encoding: 'utf-8' }],
  });
  assert.equal(same.unchanged, true);

  const modified = await computePackageChanges(base, {
    name: '分镜检查 v2',
    slug: base.slug,
    description: base.description,
    instructions: '# 新检查',
    source_markdown: '---\nname: shot\ndescription: 检查已选内容。\n---\n# 新检查',
    tags: [],
    modes: ['standard'],
    exclusions: '',
    required_tools: [],
    source: '',
    resources: [{ path: 'assets/new.json', kind: 'template', content: '{}', encoding: 'utf-8' }],
  });
  assert.equal(modified.unchanged, false);
  assert.deepEqual(modified.added, ['assets/new.json']);
  assert.deepEqual(modified.removed, ['references/notes.md']);
  assert.deepEqual(modified.changed, ['SKILL.md']);
});
