# Progress

## 2026-11-16 当前状态

- 用户已确认纳入全部复检建议并实施，选择独立 worktree，完成后整合。
- Worktree: `C:/Users/snow/.codex/worktrees/b7e9/ai-short-drama`；branch: `feat/agent-runtime-task-plan-20261116`。
- Base: `e8913e6f03b8e37a295bb256ea9051173bce2270`。原目录 19 个既有前端修改及无关未跟踪文档保持原样，不带入或覆盖。
- 已修订 task_plan.md 与 findings.md；顺序为 Phase 0 → 1 → 2 → 4 → 5 → 3。
- SDD 审查记录：本 worktree `.superpowers/sdd/task_plan/`。
- 后端依赖 `uv sync --frozen --offline` 成功；前端复用原 node_modules，只在 worktree 构建。

### Phase 0 实测基线

以下命令本次复检实际运行，退出码均为 0。后端源码与 worktree 起点相同；原前端基线包含既有修改，worktree 另做构建核对。

| 命令 | 结果 | 耗时／证据 |
| --- | --- | --- |
| `node scripts/test.mjs --feature standard.agent --level fast` | Python 586 + Node 23 通过 | runner 合计 194665ms；原目录 `.runtime/test-results/2026-11-16T02-23-46.900Z-d7a18e52/summary.json` |
| `node scripts/test.mjs --feature standard.assistant --level fast` | Python 353 + Node 86 通过 | runner 合计 424727ms；原目录 `.runtime/test-results/2026-11-16T02-23-46.879Z-7b098df7/summary.json` |
| `npm.cmd run typecheck` | 通过 | 未单独计时 |
| `npm.cmd run build` | 宿主／画布通过 | Vite 约 22s / 117s；有包体积和混合导入警告 |
| Ruff check / format --check | 通过 | All checks passed / 1726 files already formatted |
| `node scripts/check-quality.mjs` | 通过 | 1869 源文件，0 已知结构问题 |
| `node scripts/test.mjs --check` | 通过 | tests 574、auxiliary 182、features 42 |

独立 worktree 复核：`npm.cmd run typecheck`、`npm.cmd run build` 均退出 0；构建日志 `.runtime/worktree-baseline-build.log`。

基础设施只读检查：`uv run python scripts/check_generation_infra.py`、`uv run python scripts/check_minio.py` 均退出 0。MySQL Agent 结构 ready，16 个 Run 均结束、无 waiting_generation 调用、无过期活跃租约；RabbitMQ 认证和被动队列检查通过，当前队列无消息／消费者；MinIO image/video 均 ok。历史 unknown Turn 不做重置或重交。

基线阶段未通过：无。当时未运行隔离 MySQL、infra 行为、真实模型／浏览器 E2E，也未执行迁移；后续实施结果以本文件各 Task 验收记录为准。

### 迁移备份

- 完整开发库备份：`.runtime/database-backups/before-runtime-task-plan-20261116T025507Z.sql`，51,242,583 bytes，122 表；SHA-256 `513912fe3a4099daea7eccb3a7503e5911079639047a69183e191a549ac99405`。
- 已将该备份完整恢复到随机隔离 `_test` 库，核验 122 表、68 tool calls、11 tasks；隔离库已移除。备份含二进制字段，恢复按原始 bytes 传输，不做 UTF-8 文本转码。
- 应用账号没有创建测试库权限，隔离测试通过本机 MySQL 容器的管理账号执行，不扩大应用账号权限；凭据不写磁盘或输出。

### 执行清单

| Task | 阶段 | 状态 |
| --- | --- | --- |
| 1 | Phase 1 清理死代码、旧关联与迁移 | 已完成 |
| 2 | Phase 2 spec／策略／执行参数统一 | 已完成 |
| 7 | 智谱流式结束标记实测缺陷 | 已完成 |
| 3 | Phase 4 A/B 数据、工具、上下文 | 已完成 |
| 4 | Phase 4 C/D 前端数据、计划卡、E2E | 代码审查通过，浏览器待登录 |
| 5 | Phase 5 deepagents 依赖归位 | 已完成 |
| 6 | Phase 3 上下文、SSE、发布、归档收敛 | 实施中 |

每项实现后独立审查；每阶段仅提交本任务路径。未运行项逐条说明，构建或替身测试不代表真实 E2E。

最终真实接入验收按用户补充使用智谱 `glm-4-flash`，base URL `https://open.bigmodel.cn/api/paas/v4`，只评估程序链路。凭据不进入代码、提交或报告。既有 Chat Completions 网关可直接接入，暂不增加提供方代码。

原目录 19 个既有修改已保存 binary patch 与 SHA-256 清单：`.runtime/original-workspace-backup/original-tracked-20261116T033626Z.{patch,json}`；整合前后再次核对，不覆盖期间新增的用户修改。

### Task 5 / Phase 5 验收

- 提交 `8d794b06`，仅 2 个源码文件，+3/-1：既有 delegation.task 显式导出上游 `TaskToolSchema`，业务 scope 改为从该模块导入。对象身份和委派行为不变，无新封装、依赖或测试。
- deepagents 直接导入仅 4 个框架文件，service 中为 0；完整 fast 881 通过，零跳过。证据 `.runtime/test-results/2026-11-16T05-22-50.142Z-6061f8b2/summary.json`。
- Ruff、格式、test-map、结构检查通过；独立 Spec／质量审查批准，无发现。此导入改动未重复 MySQL／infra／live／browser 验收。

### Task 4 / Phase 4 C/D 代码验收（完整验收未完成）

- 提交 `c43d9e8e`，8 个限定路径：事件／快照共用单调计划合并、当前 Run／新任务／历史重答选择、计划卡、底部锚点；新增源码遵循既有样式与命名。
- `npm.cmd run typecheck`、宿主与画布 build 通过；现有助手 Node 用例 86／86 通过；test-map、结构检查通过，未新增或修改前端测试文件。
- 直接对生产导出的内联断言通过：版本 2→1／重复事件、旧快照、共享版本保留／显式替换步骤、Unicode 160／161 字符边界、BigInt 精度、时间线不变；没有生成测试文件。
- 独立审查代码与离线契约通过，无 Critical/Important；现有包体积／混合导入构建警告留待最终复核。
- 尚未完成：1280px 截图、真实多步骤与普通问答、刷新／SSE 重连、历史重答／任务切换、终态与手动展开、失败／20 步滚动、可访问性与 reduced motion、底部位置实测。Ego TaskSpace 9 仍交给用户登录，未越过登录控制或用静态结果替代 E2E。
- Task 4 暂不标记完成；继续不依赖登录结果的 Task 5/6 后端工作，完整验收后再整合。

### Task 3 / Phase 4 A/B 验收

- 提交 `2fc16a12`：持久化 `AgentTask.plan`、根范围固定工具 `runtime__update_plan`、全量 `plan.updated`、根上下文 pinned 消息与图片轮次修正；复用已有 `plan_revision`，无第二套状态。
- 新增计划写入／无变化／回滚原子性／输入和重答交错版本／跨 Run 恢复／根子范围／图片与真实压缩回归。28 个聚焦单测、20 个相关隔离 MySQL 用例通过。
- 最终 fast 共 881 通过（111 contracts + 661 backend + 109 existing Node），零跳过；`.runtime/test-results/2026-11-16T04-48-48.073Z-09c7f934/summary.json`。首次 4 个失败为旧目录预期及超限合成元数据夹具，更新预期并仅缩减重复合成内容；生产 32k 窗口与 18,432-token 准入上限保留。
- Ruff、格式、schema 导出／核对、test-map、结构检查通过。独立审查 Spec／质量均批准，无阻断问题；现有上游 warning 记入最终审查。
- 2026-11-16 05:03 UTC：停止测试 API，确认活跃 Run／native waits 均为 0、RabbitMQ 队列无消息／消费者；单连接执行计划列 precheck → ALTER → verify，最终 `ready`，11 个既有任务全部原字段／版本保留。审计 `.runtime/database-backups/2026-11-13-task-plan-20261116T050302Z.audit.log`；完整可恢复备份见前文。
- 迁移后 Agent schema 为 ready（0 gaps），16 个 Run 仍为终态，列检查通过；类型、默认值与约束由迁移 verify 核验。API 已从新代码重启，Worker／publisher 尚未启动。
- Ego TaskSpace 9 在本地登录页交给用户；等待登录回复，后续浏览器验收由控制者执行。前端代码实施继续。

### Task 7 / 智谱接入验收

- 提交 `22cff100`：共享网关保留最后一个实际非空的 finish_reason，避免 SDK 拼接重复结束标记；生产改动 6 行，无提供方分支。
- 真实 SDK 回归 RED 2 失败／4 通过，修复后相关 138 用例通过；覆盖空尾帧、截断恢复、非法结束值、缺失终止帧及 usage。Ruff、格式、结构、test-map 检查通过。
- 独立审查批准，Spec／质量均通过，无遗留问题。
- 固定 `glm-4-flash` 通过现有网关完成真实工具调用、工具结果续接与流式响应，共 2 次请求；证据 `.runtime/zhipu_gateway_result.json`、`.runtime/zhipu_gateway_probe_after_fix.log`。现有 SDK proxy/keepalive 环境警告未影响请求。
- 临时明文测试配置已删除；后续应用接入由既有加密模型配置管理。

### Task 2 / Phase 2 验收

- 提交 `3baf89ff`：19 个 runtime 声明统一为 ToolSpec，41 个目录工具保留；fixed 11／子任务排除 9／注册隐藏 11 与起点一致。旧隐藏表另含两个无注册／调用方的名字，未保留额外分支。
- 聚焦 80 + 27 个用例通过，覆盖无项目的 runtime 调用、资源 prepare/fence、Skill 合并、Command、策略投影与框架转换。独立起点比较确认执行事务正文及锁／回执顺序未变。
- 最终 `node scripts/test.mjs --feature standard.agent --feature standard.assistant --level fast` 通过：864（111 API/contracts + 644 backend + 109 existing Node），零失败／跳过；`.runtime/test-results/2026-11-16T03-51-23.280Z-505c8a9f/summary.json`。
- 相关 Skill／回执真实 MySQL 用例 21 通过，115.11s；`.runtime/task2-mysql.log`。其余四个已更新集成文件仅做收集检查，此阶段未执行。
- Ruff、格式、test-map、结构、diff 检查均通过；独立审查批准，无 Critical/Important。现有 Starlette/AnyIO warning 未改无关依赖。
- 智谱预检发现有效 SSE 重复 finish_reason 被框架拼接，增加 Task 7 修复；证据和边界见 findings。临时明文测试配置已删除，凭据仅保留于会话内存，后续测试再临时注入。

### Task 1 / Phase 1 验收

- 提交 `2e6d1b16`：死文件／旧授权／旧结算链删除，唯一活跃 helper 原样迁移，真实媒体与成果生成关联保留；生成访问路径保留缺失请求时的拒绝行为。
- 提交 `bbfb326f`：修复迁移 README 的编码，恢复可读执行说明；限定范围复审通过。审查未发现阻断运行时的逻辑问题。
- `standard.agent --level fast` 通过：577 Python + 23 Node；`standard.assistant --level fast` 通过：335 Python + 86 Node。证据：worktree `.runtime/test-results/2026-11-16T03-04-07.250Z-250d455a/summary.json` 与 `2026-11-16T03-04-07.208Z-02d4dd37/summary.json`。
- 生成访问／业务聚焦用例 23 通过；相关 MySQL 历史／成果用例 19 通过。迁移 8 种场景在完整运行及修正 fixture 后的聚焦复验中全部通过，包括 4 种未结算关联拒绝、3 种结构异常拒绝、非空已结算数据保留。
- Ruff check/format、SQL 导出 `--check`、`test.mjs --check`、结构检查均通过。历史 Starlette/AnyIO deprecation warning 保留记录，不修改无关依赖。
- 2026-11-16 03:24 UTC：确认 API 未监听、队列无消费者／消息、Run 全部终止；在同一 SQL 连接内执行开发库 precheck → drop → verify。旧关联 0，工具调用 68、生成任务 6 保留，核验 `ready`。操作审计 `.runtime/database-backups/2026-11-13-runtime-cleanup-20261116T032400Z.audit.log`，可恢复备份见上。
- 审查次要观察留待最终整体复核：被删除的旧 prefix 测试文件还含一个活跃 `assistant_prompt` 契约断言，考虑移到现有有效测试中；不恢复已删除的旧 prefix 逻辑。

## 2026-11-13 历史记录（不是当前状态）

## Session

- Date: 2026-11-13
- Scope: Agent 运行时简化 + 任务步骤能力，仅方案与审计。
- Status: 等待用户确认阶段顺序；未修改任何业务代码。

## Completed

- 完成 Agent 运行时复杂度审计：
  - `agent/` 约 200 个 Python 文件、约 73 万字节。
  - 早前口径：16,243 行 / 209 文件 / 563 函数；65 个函数参数 ≥ 6，16 个 ≥ 8。
- 完成死代码/死文件扫描，并逐项确认生产引用：
  - `agent/context/prompt.py`
  - `agent/tools/memory_ops.py`
  - `agent/context/image_catalog.py`
  - `agent/native/tasks.py`
  - 旧授权字段 `authorization.steps`、`approved_plan`
  - 无读取方字段 `agent_plan_not_completed`、`checkpoint["task_plan_revision"]`
  - `AgentToolCall.generation_task_id`
- 完成重复逻辑扫描：
  - 3 份 publisher tick
  - 2 份 Rabbit sender
  - 2 份 canvas archive 骨架
  - 4 种工具构造写法
  - 6 张按工具名索引的元数据表
  - 3 处手写 SSE 编码
- 完成计划/步骤能力设计：
  - 数据：`AgentTask.plan` + `plan_revision`
  - 工具：`runtime__update_plan`
  - 事件：`plan.updated`
  - 上下文：pinned `task-plan:{task_id}`
  - 前端：双通道合并 + 计划卡
- 已写入：
  - `task_plan.md`：Phase 0–5 顺序、目标、改动点、最小验收。
  - `findings.md`：审计证据、重复逻辑位置、完整契约、风险。
- 已确认代码基线干净；仅有两个无关未跟踪文件：
  - `docs/reviews/2026-11-11-...审查.md`
  - `docs/reviews/2026-11-11-...补充审查.md`

## Baseline

以下基线命令尚未执行，列为 Phase 0 的第一批动作：

| 命令 | 状态 |
| --- | --- |
| `node scripts/test.mjs --feature standard.agent --level fast` | 未运行 |
| `node scripts/test.mjs --feature standard.assistant --level fast` | 未运行 |
| `cd frontend && npm run typecheck` | 未运行 |
| `cd frontend && npm run build` | 未运行 |

Phase 0 执行后，在此记录退出码、失败项与耗时。

## Current

- 方案文件已完成。
- 等待用户确认：
  1. 是否按 Phase 0 → 5 的顺序实施。
  2. 是否先只做 Phase 0/1，再决定后续。
  3. 是否有阶段需要调整或删减。

## Next Step

用户确认后，从 Phase 0 开始：

1. 运行基线命令并记录结果。
2. 确认无既有失败，或记录既有失败集合。
3. 进入 Phase 1，按 `task_plan.md` 逐项删除死代码与遗留分支。

## Notes

- 本次会话没有修改 `backend/`、`frontend/` 或数据库。
- 所有改动仅位于 `.planning/2026-11-13-agent-runtime-simplification-and-task-pl/`。
- 每个阶段独立提交；每个提交前执行该阶段的“最小验收”。
