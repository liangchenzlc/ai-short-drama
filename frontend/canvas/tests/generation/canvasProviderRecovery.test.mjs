import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const canvasRoot = fileURLToPath(new URL("../..", import.meta.url));
const stubs = {
    "@/lib/generation-error": "export const generationErrorMessage = () => '';",
    "@/lib/user-scope-guard": "export const assertUserScope = () => {}; export const captureUserScope = () => ({}); export const isUserScopeAbandonedError = () => false; export const userScopeMatches = () => true;",
    "@/services/api/request": "export const http = { post: (...args) => globalThis.providerRecoveryPost(...args) }; export const apiBaseURL = ''; export class ApiError extends Error {}",
    "@/lib/localforage-storage": "export const localForageStorageForScope = () => ({});",
    "@/services/host-generation-admission": "export const createCanvasTaskAdmission = () => ({});",
    "@/services/canvas-generation-consumer": "export const persistCanvasGenerationSource = () => {};",
    "@/services/api/task-text-stream": "export const consumeTaskTextStream = () => {}; export const createTaskTextStreamParser = () => ({});",
    "@/services/diagnostics/client-diagnostics": "export const recordDiagnosticEvent = () => {};",
};

const bundled = await build({
    stdin: { contents: 'export { queryFailedVideoProviderTask } from "./src/services/api/task-center.ts";', resolveDir: canvasRoot },
    tsconfig: `${canvasRoot}/tsconfig.json`, bundle: true, write: false, format: "esm", platform: "node", target: "node22",
    plugins: [{ name: "recovery-boundaries", setup(builder) {
        builder.onResolve({ filter: /^@\// }, (args) => args.path in stubs ? { path: args.path, namespace: "recovery-stub" } : undefined);
        builder.onLoad({ filter: /.*/, namespace: "recovery-stub" }, (args) => ({ contents: stubs[args.path], loader: "js" }));
    } }],
});
const { queryFailedVideoProviderTask } = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString("base64")}`);

test("原视频取回不受普通短请求超时限制，并支持页面切换时停止等待", async () => {
    let sent;
    globalThis.providerRecoveryPost = (...args) => { sent = args; return Promise.resolve({ recovered: true }); };
    const controller = new AbortController();

    await queryFailedVideoProviderTask("task/one", { signal: controller.signal });

    assert.equal(sent[0], "/tasks/task%2Fone/query-provider");
    assert.equal(sent[1], undefined);
    assert.equal(sent[2]?.timeout, 0);
    assert.equal(sent[2]?.signal, controller.signal);
});
