import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

const source = readFileSync(new URL('../../src/features/ai-config/editor/config-form-model.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const { safeCanvasReturn } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

test('返回只允许完整画布深链并保留查询和hash', () => {
  const path = '/canvas-app/canvas/source_123?node=abc&asset=%2Ffoo#viewport';
  assert.equal(safeCanvasReturn(path), path);
  for (const value of [null, '', '//evil.example', 'https://evil.example/canvas-app/canvas/a', '/projects', '/canvas-app/settings', '/canvas-app/canvas/a/../../settings', '/canvas-app/canvas/%2e%2e', '/canvas-app/canvas/a\\evil']) assert.equal(safeCanvasReturn(value), null);
});
