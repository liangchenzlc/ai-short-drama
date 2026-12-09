import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import ts from 'typescript';

async function load(path) {
  const source = readFileSync(new URL(`../../src/${path}`, import.meta.url), 'utf8');
  const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
}
const { taskPrompts, taskOrigin } = await load('features/generations/presentation/task-content.ts');
test('task input presentation includes prompts and never serializes unrelated parameters', () => {
  assert.deepEqual(taskPrompts({ input: { prompt: 'saved prompt', reference_media_ids: ['1'] }, parameters: { secret: 'omit' } }), [{ label: '生成提示词', content: 'saved prompt' }]);
  assert.deepEqual(taskPrompts({ input: { messages: [{ role: 'system', content: 'rules' }, { role: 'user', content: 'story' }, null] } }), [{ label: '系统提示词', content: 'rules' }, { label: '用户提示词', content: 'story' }]);
  assert.equal(taskOrigin({ display_context: { project: '雨夜', episode: '第 2 集', subject: '分镜 03 生图', scope: '通用任务' } }), '雨夜 / 分镜 03 生图');
});

test('preloaded components retain required prop types and allow components without props', () => {
  const file = fileURLToPath(new URL('../../src/shared/ui/__preloadable_typecheck__.tsx', import.meta.url));
  const source = `import { preloadable } from '@host/shared/async/preloadable';
    const Required = ({ name }: { name: string }) => <span>{name}</span>;
    const Deferred = preloadable(() => Promise.resolve({ default: Required }));
    const Empty = preloadable(() => Promise.resolve({ default: () => <span/> }));
    const good = <Deferred name="name"/>;
    const empty = <Empty/>;
    const missing = <Deferred/>;
    const wrong = <Deferred name={1}/>;`;
  const options = { strict: true, noEmit: true, skipLibCheck: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX, types: [], baseUrl: fileURLToPath(new URL('../../', import.meta.url)), paths: { '@host/*': ['src/*'] } };
  const host = ts.createCompilerHost(options);
  const readFile = host.readFile.bind(host), fileExists = host.fileExists.bind(host);
  const virtual = path => path.replaceAll('\\', '/') === file.replaceAll('\\', '/');
  host.readFile = path => virtual(path) ? source : readFile(path);
  host.fileExists = path => virtual(path) || fileExists(path);
  const diagnostics = ts.getPreEmitDiagnostics(ts.createProgram([file], options, host));
  assert.deepEqual(diagnostics.map(item => item.code).sort(), [2322, 2741], diagnostics.map(item => ts.flattenDiagnosticMessageText(item.messageText, '\n')).join('\n'));
});

const {toggleAsset, runAssetBatch} = await load('features/media/library/assetBatch.ts');
const {searchCommands} = await load('shared/ui/commandSearch.ts');
test('资产 Shift 反向区间选择保留已选项，单击可取消', () => {
  const ids = ['a','b','c','d','e'];
  const selected = toggleAsset(ids, new Set(['a','e']), 'b', 'e', true);
  assert.deepEqual([...selected].sort(), ids);
  assert.equal(toggleAsset(ids, selected, 'b', 'e', false).has('b'), false);
});
test('资产下载最多四个并发，只保留失败项，进度包括失败项', async () => {
  let active=0, peak=0; const progress=[];
  const {succeeded,failed} = await runAssetBatch(['a','b','c','d','e'], async id => {
    active++; peak=Math.max(active,peak); await new Promise(r => setImmediate(r)); active--; if (id==='b') throw Error();
  }, done => progress.push(done));
  assert.equal(peak,4); assert.equal(succeeded,4); assert.deepEqual([...failed],['b']); assert.deepEqual(progress,[1,2,3,4,5]);
});
test('命令模糊匹配保序、按相关性排序、独立折叠和展开分组', () => {
  const items=['abc','a long b c','abcdef','abc3','abc4','abc5','abc6'].map(label => ({group:'资产',id:label,label}));
  items.push({group:'导航',label:'首页',id:'/'});
  const [group]=searchCommands(items,'ABC',new Set()); assert.equal(group.visible[0].id,'abc'); assert.equal(group.more,2);
  assert.equal(searchCommands(items,'abc',new Set(['资产']))[0].visible.at(-1).id,'a long b c');
  assert.equal(searchCommands(items,'首页',new Set())[0].group,'导航'); assert.equal(searchCommands(items,'cba',new Set()).length,0);
});
