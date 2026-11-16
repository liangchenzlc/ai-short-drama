# Task Plan: Agent 运行时简化与任务步骤能力

## Goal

在不替换 LangGraph / `create_agent` / 检查点 / `interrupt` / 事件投影的前提下，先清理 Agent 运行时的死代码与重复路径，再让 Agent 通过 `runtime__update_plan` 持久记录任务步骤，并让前端在运行中、刷新后和重连后都能看到同一份步骤状态。

## Next Step

用户于 2026-11-16 确认纳入全部复检建议并开始实施。顺序为 Phase 0 → 1 → 2 → 4 → 5 → 3；Phase 2 后补用户指定智谱接入的实测缺陷修复（Task 7）。

## Current Phase

实施与本地整合完成。Phase 1/2/3/4/5及Task 7/8/9均完成，DeepSeek真实流程通过；全分支审查无阻断项，唯一测试补项已恢复并复检通过。main已整合0de53c82，原19项修改字节未变。类型检查、宿主／画布构建及静态检查通过；组合fast1374项通过、1项已确认基线断言失败，无新增失败。临时worktree已移除。证据与验收边界见artifacts/acceptance.md。

## 不可违背的边界

- 不整体替换 LangGraph、PydanticAI、OpenAI Agents SDK 或现有 `create_agent` 组合。
- 不重建检查点、`interrupt`、Run 恢复、事件投影或消息时间线。
- 不新建步骤表；计划是任务级持久状态，挂在 `AgentTask` 上。
- 不做每一步暂停确认。默认连续执行，生成/写入的确认继续交给现有工具与等待机制。
- 不为旧授权流程保留兼容分支。开发阶段只保留当前有效路径。
- 不为简单问答强制创建计划。计划只服务多步骤、可验收的复杂任务。
- 前端不新增测试文件（`*.spec.ts` / `*.test.ts`）；验收用 `npm run typecheck`、`npm run build` 与 `ego-browser`。
- 简化阶段以“行为不变”为验收；计划阶段才引入新行为。

## 阶段顺序总览

以下为 2026-11-16 已获用户确认的执行约束；与原阶段正文冲突时以本节为准。

1. 执行顺序为 Phase 0 → 1 → 2 → 4 → 5 → 3。Phase 2 后补智谱接入实测缺陷修复（Task 7）。Phase 3 共享设施独立交付，不作为计划能力前置。
2. Phase 1 同时清理 `service/generations/runtime/access.py` 对 `AgentToolCall.generation_task_id` 的旧读取分支，以及只服务该分支的 `agent_task_parents` 消费者；保留 `AgentMediaRequest` 的真实生成路径。迁移预检核对结构、统计旧关联并拒绝待结算旧记录，先保存可恢复备份，不删除历史 SQL。
3. Phase 2 的 `create_langchain_tool` 必须明确区分 runtime 与 business，普通 runtime handler 不进入 `BusinessInvocationService`；无项目范围的 `runtime__get_generation_policy` 必须继续可用。保留 prepare、Skill 状态合并、短事务、锁顺序、幂等回执及 `Command`；避免 registry 循环导入。
4. Phase 4 的 plan 列显式声明 `JSON_OBJECT('steps', JSON_ARRAY())` 默认值；任务创建入口初始化 `plan={"steps": []}`。ORM、增量迁移、完整 SQL 一致，不使用裸 `_json()`，不以 `.get` 掩盖结构不一致。
5. 计划属于程序上下文，使用 pinned HumanMessage；规范的 task-sources Human 必须位于 pinned 上下文末尾，保证工具选择器和压缩边界仍读取完整用户目标。计划不得被当作真实模型轮次；补已有计划时读图、压缩后仍交付最新图片且旧轮次图片不复活的后端回归验收。此项由 Task 9 的真实 DeepSeek 证据修订，取代最初的 AIMessage 设计。
6. `plan_revision` 是任务修订号，保留补充输入、历史重答的既有递增，计划变更也递增。不新增第二套版本字段；验收输入／重答与计划交错、重复写入、旧事件及旧快照。
7. 删除／新增源码和测试同步 `test-map.json`，执行 `node scripts/test.mjs --check`。完整 SQL 通过 `backend/scripts/export_schema.py` 导出并 `--check`，不手改生成文件。
8. Phase 1/4 追加相关 MySQL 迁移、默认值、事务／事件、数据保留验收。Phase 3 Rabbit／归档追加相关 infra 验收，覆盖真实路由、失败重发、恢复、租约及幂等。未运行项写明原因，不以 fast 代替。
9. SSE 心跳保留注释帧，重试事件使用共享编码器；保持事件名、ID、JSON 语义和重连行为，不要求无意义空格的字节一致性。
10. 计划卡覆盖新建任务、普通问答、历史重答和任务完成后的选择／重置；复用现有视觉 token。前端不修改或新增任何测试文件，使用 ego-browser 验证数据乱序、截图及完整流程。
11. 用户选定独立 worktree：`C:/Users/snow/.codex/worktrees/b7e9/ai-short-drama`；分支 `feat/agent-runtime-task-plan-20261116`；起点 `e8913e6f03b8e37a295bb256ea9051173bce2270`。原目录有 19 个既有前端修改及无关未跟踪文档，保持原样，不带入、覆盖或暂存。每阶段仅提交本任务路径。

| 阶段 | 主题 | 主要产出 | 完成标志 |
| --- | --- | --- | --- |
| Phase 0 | 基线与验收口径 | 现有检查结果、已知失败清单 | 基线可重复，后续对比有依据 |
| Phase 1 | 死代码与遗留分支清理 | 删除死文件、死结算链、旧授权字段 | 删除项引用归零，测试全绿 |
| Phase 2 | 工具契约与构造路径统一 | 一个 `ToolSpec` 构造面、策略标记进入 spec、`ToolExecution` | 41 个工具行为不变，策略表消失 |
| 接入修复 | 智谱流式结束标记 | 修正重复 finish_reason 的框架聚合 | 原有严格校验保留，glm-4-flash 工具续接通过 |
| Phase 4 | 计划能力（4 切片） | 数据契约与工具 → 上下文注入 → 前端数据层 → 计划卡 UI | 跨轮、刷新、重连后都能继续同一份计划 |
| Phase 5 | deepagents 使用面收敛 | deepagents import 收敛到框架适配层 | 只剩 4 个文件直接依赖 deepagents |
| Phase 3 | 上下文构建与共享设施收敛 | `ContextBuild`、SSE 编码器、发布循环、Rabbit、画布归档 | 相关 fast / infra 测试通过，重复实现消失 |

---

## Phase 0: 基线与验收口径

### 目标

确认当前代码可构建、可测试，记录简化前的真实状态。此阶段不改任何业务代码。

### 执行

- 记录原目录 19 个既有前端修改与无关未跟踪文档；在用户选定的独立 worktree 实施。
- 后端 fast 测试：
  - `node scripts/test.mjs --feature standard.agent --level fast`
  - `node scripts/test.mjs --feature standard.assistant --level fast`
- 前端：
  - `cd frontend && npm run typecheck`
  - `cd frontend && npm run build`
- 记录每条命令的退出码、失败项与耗时到 `progress.md`。
- 若有既有失败，只记录，不在本阶段修复；后续阶段必须保证失败集合不扩大。

### 最小验收

- 上述四条命令至少各执行一次，结果写入 `progress.md`。
- 明确写出“哪些通过、哪些未通过、哪些未运行”。
- 无业务代码 diff。

---

## Task 1: Phase 1 — 死代码与遗留分支清理

### 目标

删除没有生产调用方的文件、函数、字段与旧授权分支，为后续统一构造路径减少噪音。所有改动保持行为不变。

### 1.1 删除死文件

- `backend/src/short_drama/agent/context/prompt.py`：旧的 prompt 缓存摘要逻辑，无生产引用。
- `backend/src/short_drama/agent/tools/memory_ops.py`：`parse_memory_directive` 只被测试引用；同时删除 `contracts.py` 中仅供它使用的 `MEMORY_WRITE_TOOLS`。
- `backend/src/short_drama/agent/context/image_catalog.py`：仅 `_updated_catalog` 被 `business_scope.py` 使用。先把该函数原样移入 `business_scope.py`，再删除整文件。
- 同步删除仅覆盖这些死模块的测试：
  - `backend/tests/unit/standard/agent/test_agent_prompt_prefix.py`
  - `test_global_task_contracts.py` 中直接调用 `parse_memory_directive` 的两条用例
  - 其他 grep 到的死模块引用

### 1.2 删除原生结算死链

- 删除 `backend/src/short_drama/agent/native/tasks.py` 整个文件（只有 `collect_native_results`）。
- 删除 `backend/src/short_drama/tasks/runtime/runtime.py` 中对 `collect_native_results` 的导入与调用。
- 删除 `AgentToolCall.generation_task_id`：
  - ORM：`backend/src/short_drama/domain/assistant/execution/models.py`
  - 外键 `fk_agent_tool_calls_generation`
  - 唯一键 `uk_agent_tool_calls_generation`
  - 只构造该字段的测试数据与集成用例
- 保留 `backend/src/short_drama/agent/native/adoption.py`；它仍服务真实成果采纳。
- 注意：`AgentMediaRequest.generation_task_id` 与 `AgentArtifact.generation_task_id` 是另外两个真实字段，不删。

### 1.3 删除旧授权字段与无读取方字段

- `backend/src/short_drama/agent/runtime/claims.py`：删除 `authorization.get("approved_plan")` 分支；保留 `authorization.mode`，它是当前 Run 的真实输入。
- `backend/src/short_drama/agent/core/state.py`：删除无使用点的 `agent_plan_not_completed` 文案。
- `backend/src/short_drama/agent/task/state.py`：删除只写不读的 `checkpoint["task_plan_revision"]`（`new_attempt_locked` 与 `apply_inputs_locked` 两处）。
- `backend/src/short_drama/agent/native/tasks.py` 中的 `run.checkpoint["authorization"]["steps"]` 随 1.2 一并消失。

### 1.4 数据库迁移

新增 `docs/database/migrations/2026-11-13-runtime-cleanup/`：

- `000_precheck.sql`：确认 `agent_tool_calls.generation_task_id` 存在、外键/唯一键名称正确。
- `001_drop_native_settlement.sql`：
  - `ALTER TABLE agent_tool_calls DROP FOREIGN KEY fk_agent_tool_calls_generation;`
  - `ALTER TABLE agent_tool_calls DROP INDEX uk_agent_tool_calls_generation;`
  - `ALTER TABLE agent_tool_calls DROP COLUMN generation_task_id;`
- `002_verify.sql`：确认列、外键、唯一键均不存在。
- `README.md`：说明为什么删除、影响范围、回滚只靠备份。

同步更新 `docs/database/schema/schema.mysql8.sql` 中 `agent_tool_calls` 的定义。

### 最小验收

- `grep -rn "agent.context.prompt\|agent.tools.memory_ops\|context.image_catalog" backend/src backend/tests` 无结果。
- `grep -rn "collect_native_results" backend` 无结果。
- `grep -n "generation_task_id" backend/src/short_drama/domain/assistant/execution/models.py` 无结果。
- `grep -rn "approved_plan\|agent_plan_not_completed\|task_plan_revision" backend/src` 无结果。
- 迁移在开发库执行成功，`002_verify.sql` 返回预期结果。
- `cd backend && uv run ruff check src tests scripts` 与 `uv run ruff format --check src tests scripts` 零输出。
- `node scripts/test.mjs --feature standard.agent --level fast` 与 `--feature standard.assistant --level fast` 通过；删除的测试之外没有新增失败。
- `node scripts/check-quality.mjs` 通过。

---

## Task 2: Phase 2 — 工具契约与构造路径统一

### 目标

让每个工具只声明一次 `ToolSpec`，由同一个构造入口转成框架工具；把“固定可用 / 子任务禁用 / trace 隐藏”从按名字索引的散表移到工具自身声明；用一个参数对象收敛工具执行链。

### 2.1 运行工具工厂返回 `ToolSpec`

当前 19 个 runtime 工具声明都是（此前 20 文件计数含工厂 runtime.py）：

```python
TOOL = create_runtime_tool(...)
SPEC = ToolSpec(name=TOOL.name, description=TOOL.description, args_schema=TOOL.input_model, handler=TOOL, ...)
```

改为与 `native_spec` / `resource_spec` 一致的声明方式：

```python
SPEC = runtime_spec(
    "runtime__...",
    DESCRIPTION,
    InputModel,
    invoke_locked,
    effect="context",
)
```

- 工厂内部保留现有的短事务、锁顺序、Skill 状态、`Command` 返回逻辑。
- `RuntimeTool` 不再作为 `ToolSpec.handler` 外泄；框架工具只在 `create_langchain_tool(spec)` 一处生成。
- 19 个工具模块只保留一行 `SPEC = runtime_spec(...)`。
- `registry.build_catalog` 保持语义；`create_langchain_tool` 明确区分 runtime 与 business 转换，保持各自外部行为。

### 2.2 策略标记进入 `ToolSpec`

在 `ToolSpec` 增加三个布尔字段，默认值保持现有行为：

- `fixed: bool = False`：替代 `agent/runtime/agent.py` 的 `FIXED_TOOLS`。
- `child_allowed: bool = True`：替代 `agent/runtime/context.py` 的 `CHILD_EXCLUDED_TOOLS`。
- `hidden: bool = False`：替代 `agent/tools/trace_visibility.py` 的 `_HIDDEN_TOOLS`。

具体做法：

- 给现有固定工具、子任务禁用工具、trace 隐藏工具在各自 `SPEC` 上补一行标记。
- `registry` 的 `replace` 只保留 `trace_kind` 投影；`trace_visibility` 由 `hidden` 投影。
- `agent.py` 从 registry 取 `fixed_tool_names()`。
- `RuntimeContext.permitted_tool_names` 用 `root_tool_lookup(name).child_allowed` 判断，不再导入名字集合。
- `executor.py` 的子任务工具过滤同样用 `get_spec(tool.name).child_allowed`。
- `read_operation` 与 `start_tool` 的 trace 可见性从 `get_spec(tool_name)` 读取。
- 删除 `trace_visibility.py`。

保留不动的表及理由：

- `presentation._LABELS`：UI 文案，不是执行策略；放进 45 个 spec 只会让文案分散。
- `task/sources.py` 的 `READ_TOOLS` / `WRITE_TOOLS`：`working_set` 在 registry 之前加载，反向依赖 registry 会形成循环。
- `mcp_token.py` 的 MCP 能力组：外部授权策略，与 Agent 工具执行策略不同层。

### 2.3 `ToolExecution` 参数对象

把 `invoke_runtime_tool(handler, values, context, tool_call_id, *, resource_prepared=None, state=None)` 收敛为：

```python
@dataclass(frozen=True)
class ToolExecution:
    context: RuntimeContext
    tool_call_id: str
    values: BaseModel
    state: dict | None = None
    resource_prepared: dict | None = None

def execute_tool(handler, execution: ToolExecution) -> dict: ...
```

- 保持调用顺序：`execution_locked` → 资源 fence 校验 → Skill 状态合并 → handler → 回执写入。
- 不把 `session`、`conversation`、`task`、`operation` 放进对象；它们由 `execution_locked` 在事务内产生。
- 只收敛这一条链，不搞全库参数对象化。

### 最小验收

- `grep -rn "FIXED_TOOLS\|CHILD_EXCLUDED_TOOLS\|_HIDDEN_TOOLS\|MEMORY_WRITE_TOOLS" backend/src` 无结果。
- `grep -rn "TOOL = create_runtime_tool" backend/src` 无结果；`RuntimeTool` 只存在于 `agent/tools/runtime.py`。
- `TOOL_SPECS` 仍为 41 个；`test_every_registered_tool_has_a_sibling_description_and_described_wire_schema` 通过。
- 代表性工具调用测试通过：`standard.agent`、`standard.assistant` fast。
- `read_operation` 的 trace 可见性、子任务工具过滤、selector 固定工具集合与改造前一致。
- `ruff` 与 `check-quality` 通过。

---

## Task 7: 智谱程序接入 — 重复流式结束标记

### 已复现的问题

用户指定最终使用 `glm-4-flash` 测试。现有 Agent 网关返回 `incomplete_agent_response`，原始智谱响应实际为 HTTP 200，包含完整工具调用、usage 和 `[DONE]`。两个 chunk 的 `finish_reason` 均为 `tool_calls`，LangChain 聚合为 `tool_callstool_calls`，导致现有合法结束原因校验拒绝。

### 最小改动

- 保留流式响应中最后一个非空的 `finish_reason`，使合并结果反映实际结束原因，避免字符串拼接。使用现有网关入口，不新增提供方分支、协议或模型。
- 保留 `[DONE]`／terminal、usage、截断、错误结束原因和工具参数的原有校验，不放宽响应完整性边界。
- 在现有后端网关测试中补重复结束帧回归，使用真实 SDK 解析路径和无凭据的捕获响应结构；不修改前端测试。
- 同步 test-map.json（仅确需调整时），不新增依赖，不改数据库。

### 最小验收

- 先证明有效的重复结束帧在原代码上失败，再验证修复后工具名、参数、单个结束标记、usage 与 terminal 正确。
- 相关网关回归通过，缺少终止帧／非法结束原因仍被拒绝，原有截断路径保持。
- Ruff、结构和 test-map 检查通过。
- 控制器通过现有 LangChainGateway 用固定 `glm-4-flash` 实测工具调用与工具结果续接；凭据不进入提交或报告。

执行位置：Task 2 审查后、Task 3 之前；此项是用户指定接入的实测缺陷修复，其余阶段顺序不变。

## Task 8: 工具选择失败的准确提示

- 已定位 glm-4-flash 多次未返回必需的选择函数调用，程序把官方解析 ValueError 误报为通用系统错误。
- 最终分类复用 `invalid_agent_tool_selection`，识别固定上游 ValueError 前缀；不扩大重试资格，不解析正文伪造工具调用，不改变选择协议。
- 安全文案：`模型未能返回有效的工具选择，本次任务已停止。你的输入和已保存成果仍然保留。`
- 最小验收：真实官方选择器回归覆盖畸形返回2次、非法名称3次、无关 ValueError／同前缀 TypeError 仍通用错误，原始模型／异常内容不外泄；独立审查通过。

## Task 3: Phase 4 — 计划能力（4 个切片）

### 目标

Agent 用 `runtime__update_plan` 记录步骤；后端把计划持久化到任务并注入每轮上下文；前端实时显示、刷新后恢复、重连后继续；任务成功后计划卡收起保留。

### 4.1 切片 A：数据契约与工具

#### 数据库

`AgentTask` 新增：

```python
plan: Mapped[dict] = mapped_column(
    JSON(none_as_null=False),
    nullable=False,
    server_default=text("(JSON_OBJECT('steps', JSON_ARRAY()))"),
)
```

- 只存 `{"steps": [{"title": "...", "status": "pending"}]}`。
- 复用已有 `plan_revision` 作为计划版本；不新增步骤表，不改 `AssistantState`。
- `read_task` 输出 `TaskRead.plan = {revision: str(task.plan_revision), steps: [...]}`。
- 迁移：`docs/database/migrations/2026-11-13-task-plan/`
  - `000_precheck.sql`
  - `001_add_task_plan.sql`：`ALTER TABLE agent_tasks ADD COLUMN plan JSON NOT NULL DEFAULT (JSON_OBJECT('steps', JSON_ARRAY())) AFTER plan_revision;`
  - 扩展 `ck_agent_tasks_objects`，要求 `JSON_TYPE(plan) = 'OBJECT'`。
  - `002_verify.sql`
  - `README.md`
- 同步 `docs/database/schema/schema.mysql8.sql`。

#### 工具

新增 `agent/tools/context/update_plan.py` 与 `update_plan_description.py`：

```python
SPEC = runtime_spec(
    "runtime__update_plan",
    DESCRIPTION,
    UpdatePlanInput,
    invoke_locked,
    effect="context",
    fixed=True,
    child_allowed=False,
    hidden=True,
)
```

- 入参 `steps: list[{title, status}]`，1–20 步，标题非空且最长 160 字，最多一个 `in_progress`。
- 状态只允许 `pending / in_progress / done / failed / skipped`。
- 整个列表替换；不暴露 step id，不做 patch 协议。
- handler 在 `execution_locked` 已持有的锁内：
  - 与当前 `task.plan["steps"]` 比较；无变化返回 `updated: false`，不增加 revision、不发事件。
  - 有变化写 `task.plan`、`task.plan_revision += 1`、`task.row_version += 1`、`task.updated_at`。
  - 同事务发 `plan.updated`，payload 为 `{task_id, state_version, plan_revision, steps}` 全量快照。
- 工具加入 `registry.TOOL_SPECS`，`TOOL_VERSION` 从 5 升到 6。
- `TOOL_SPECS` 数量从 41 变为 42；更新对应断言。
- 提示词：
  - `ai/prompts/assistant/system.md`：复杂任务先记录简短步骤，执行中更新状态；普通讨论不建计划。
  - `ai/prompts/assistant/tool_use.md`：开始某步标 `in_progress`，完成立即标 `done`，失败标 `failed`，主动跳过标 `skipped`；不要保留多个 `in_progress`。
  - `PROMPT_VERSIONS["assistant"]` 从 `assistant-runtime-v19` 升到 `assistant-runtime-v20`。

#### 最小验收

- 迁移执行成功；`TaskRead.plan` 在任务快照中返回 `revision` 与 `steps`。
- 工具测试：
  - 写入 3 步后 revision +1，事件恰好 1 条。
  - 相同 steps 再写不增加 revision、不发事件。
  - 0 步、21 步、空标题、两个 `in_progress` 被拒绝。
  - 子任务工具列表中不出现 `runtime__update_plan`。
  - trace/operation 页面不出现该工具。
- `TOOL_SPECS == 42`，工具描述七段齐全，wire schema 每个字段有 description。
- `standard.agent`、`standard.assistant` fast 通过。

### 4.2 切片 B：上下文注入

在 `scope_context` 的根范围注入固定消息：

```python
HumanMessage(
    content=json.dumps({"task_plan": {"revision": str(task.plan_revision), "steps": steps}}),
    id=f"task-plan:{task.id}",
    additional_kwargs={"task_context_pinned": True, "task_context_kind": "plan"},
)
```

- 只在根 scope 注入；子任务不接收父计划。
- 每次 `abefore_model` 重新发出，同 id 替换，不累积。
- 计划为空时不注入。
- pinned 上下文始终以规范 task-sources Human 收尾；选择器与摘要边界保持原用户目标，不把计划当作新用户请求。
- 依赖现有 `SkillSummarizationMiddleware` 的 pinned 保留规则；压缩后计划仍在。
- 新 Run / 新一轮输入继续从 `task.plan` 注入，不依赖上一个 Run 的 checkpoint。

#### 最小验收

- 单测：同一任务连续两次 `scope_context`，消息列表中只有一个 `task-plan:{id}`，内容为最新 revision。
- 压缩后仍保留该消息；子 scope 不出现该消息。
- 计划更新后下一次模型调用看到新 steps；旧 revision 不再出现。
- `standard.agent` fast 通过。

## Task 9: DeepSeek 思考续接中的计划上下文

- 根因：合成计划 AIMessage 在同 ID 更新后位于规范 Human 之后；DeepSeek 把它视为缺失 reasoning_content 的真实 assistant 输出而拒绝。真实模型推理与工具回执未丢失。
- 计划改用 pinned HumanMessage，保留同一 JSON、ID、元数据、根范围和每轮刷新契约；规范 task-sources Human 始终最后，选择器及压缩继续读取原用户完整目标。
- 不伪造推理、不切模型模式、不加 provider 分支或重试，不改变真实 assistant/tool 顺序。working_notes 保持原样。
- 最小验收：后端 RED/GREEN 覆盖真实 checkpoint 顺序、规范目标选择、摘要保留、最新图片、真实推理和 SDK 计数一致；相关 fast 与静态门禁；审查后继续真实 DeepSeek 刷新／提问／续接验收。

## Task 4: Phase 4 C/D — 前端数据层、计划卡与 E2E

### 4.3 切片 C：前端数据层

`frontend/src/types/assistant/api.ts`：

```ts
export type AssistantPlanStepStatus = 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped';

export interface AssistantPlanStep {
  title: string;
  status: AssistantPlanStepStatus;
}

export interface AssistantTaskPlan {
  revision: string;
  steps: AssistantPlanStep[];
}

export interface AssistantTask {
  // ...
  plan: AssistantTaskPlan;
}
```

`assistant-task-state.ts`：

- 新增 `taskPlan(value)` 类型守卫，校验 `revision` 与 `steps`。
- `applyTaskEvent` 在 `step.*` 分支之前处理 `plan.updated`：
  - `p.task_id` 必须对应已存在任务。
  - 仅当 `version(p.plan_revision) > version(task.plan?.revision ?? '0')` 时应用。
  - 同时把 `row_version` 提升到 `p.state_version`（若更高），防止旧快照回退。
- `mergeTaskSnapshot` 替换任务时：
  - 若旧 `plan.revision` 更高，保留旧 plan。
  - 否则使用快照 plan。
- 事件的 `steps` 不进入消息时间线；不改 `item_seq`。

#### 最小验收

- `cd frontend && npm run typecheck` 通过。
- 用浏览器/控制台模拟：
  - 先收到 revision 2，再收到 revision 1，不倒退。
  - 先收到 plan 事件，再收到更旧 `row_version` 的任务快照，plan 不回退。
  - 刷新后任务快照包含最新 plan。
- 不改任何前端测试文件。

### 4.4 切片 D：计划卡 UI

新增：

- `frontend/src/features/assistant/plan/assistantPlanCard.tsx`
- `frontend/src/features/assistant/plan/assistantPlanCard.css`

挂载在 `AssistantConversationBody.tsx` 中 `AssistantTranscript` 与 `<footer className="ai-assistant-composer">` 之间：

```
┌ 对话消息流（可滚动）──────────────────────────┐
│ ...                                          │
└──────────────────────────────────────────────┘
┌ 任务计划                          2/5   ▴ ─┐
│ ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ │
│ ✓ 读取当前剧本与分镜                         │
│ ✓ 生成 4 个镜头候选                         │
│ ◐ 写入第 3 镜主图                           │
│ ○ 核对保存结果                              │
│ ○ 汇总交付                                  │
└──────────────────────────────────────────────┘
┌ 输入框 / 模型 / 发送 ────────────────────────┐
└──────────────────────────────────────────────┘
```

行为：

- 无 steps 时不渲染。
- 绑定当前 Run 的 `task_id`；没有 Run 时退回 `runtime.task`。
- 运行中默认展开；终态默认收起；用户手动切换后保持。
- 任务成功后卡片保留，收起为一行摘要；再次点击可展开查看未完成步骤。
- 20 步以内；步骤区最大高度约 240px，内部滚动。
- 状态视觉：
  - `pending`：空心圆，次要色。
  - `in_progress`：旋转指示，正文色。
  - `done`：对勾，`--success`。
  - `failed`：叉号，`--assistant-danger`。
  - `skipped`：短横，次要色、降低不透明度。
- 头部：`任务计划` + `done/total` + 展开按钮；下方 2px 进度条。
- 可访问性：`section aria-label="任务计划"`；头部按钮 `aria-expanded`；步骤列表 `ol/li`；每个状态有 `sr-only` 文案；`in_progress` 行 `aria-current="step"`。
- 动效：卡片进入 160ms 淡入上移；展开/收起用 grid rows 过渡；`prefers-reduced-motion` 下关闭动画。
- 不添加 slogan、帮助段落或每步说明文字。

#### 最小验收

- 1280px 视口截图验收：展开态、收起态、失败态、20 步滚动。
- 运行中刷新页面，计划卡仍显示当前步骤；SSE 重连后状态不回退。
- 切换任务/新建任务时卡片重置；旧任务不串计划。
- 展开/收起不导致对话底部明显跳动。
- `npm run typecheck`、`npm run build` 通过。

### 4.5 端到端验收

用 `ego-browser`：

1. 发送一个明确的多步骤请求（例如“读取当前剧本，生成 3 个镜头候选，写入第 2 镜主图，最后核对保存结果”）。
2. 观察计划卡出现、步骤从 `pending → in_progress → done`。
3. 在运行中刷新页面，确认计划卡与步骤状态恢复。
4. 断开/重连 SSE，确认 `plan.updated` 不回退。
5. 任务成功后确认卡片收起；展开后仍能看到完整步骤。
6. 发送一条普通问答，确认不出现计划卡。

#### 最小验收

- 上述 6 步全部实际执行并记录结果；截图保存在 `.planning/.../artifacts/`。
- 若本机没有可用模型或后端，明确记录未执行项，不用单测结果冒充 E2E。

---

## Task 5: Phase 5 — deepagents 使用面收敛

### 目标

保留 deepagents 包与现有能力，但把直接 import 收敛到真正的框架适配文件，避免业务层依赖其内部 schema。

### 执行

- 当前直接依赖点：
  - `agent/runtime/agent.py`：`SubAgentMiddleware`
  - `agent/sandbox/native.py`：`FilesystemMiddleware`
  - `agent/sandbox/backend.py`：`ExecuteResponse` / `ReadResult`
  - `agent/tools/delegation/task.py`：`SubAgentMiddleware` / `TaskToolSchema`
  - `service/assistant/execution/scope.py`：函数内 import `TaskToolSchema`
- 把 `TaskToolSchema` 从 `agent/tools/delegation/task.py` 显式导出，`scope.py` 改为从该模块导入；删除函数内 import。
- 不删除 `deepagents`，不改版本 pin；`langchain-sandbox-opensandbox` 仍依赖其 `BaseSandbox` / protocol。
- 不新造框架适配层；只把已有的直接依赖归位。

### 最小验收

- `grep -rn "deepagents" backend/src` 只命中上述 4 个文件。
- `grep -rn "from deepagents" backend/src/short_drama/service` 无结果。
- `standard.agent`、`standard.assistant` fast 通过。
- `ruff` 与 `check-quality` 通过。

---

## Task 6: Phase 3 — 上下文构建与共享设施收敛

### 3.1 `ContextBuild` 参数对象

`agent/context/graph.py` 中同一组上下文反复以 5–8 个参数传递。引入一个只在本次模型调用内使用的对象：

```python
@dataclass
class ContextBuild:
    session: Session
    context: RuntimeContext
    conversation: AgentConversation
    task: AgentTask
    task_view: AgentTask
    run: AgentRun
    scope: AgentExecutionScope
    state: dict
    update: dict
    restricted: set[int]
    scope_keys: set[str]
```

收敛：

- `_eligible_sources(build)`
- `_restore_skill_bodies(build)`
- `_restore_working_notes(build)`
- `_restore_user_sources(build, revision)`
- `_initial_messages(build, inputs)`
- `_user_source_projection(build, revision)`
- `_current_skill_activations(build)`

不改变消息内容、顺序、id 与 pinned 规则；只是把参数收进对象。

### 3.2 SSE 编码器

新增 `backend/src/short_drama/api/sse.py`：

```python
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}

def sse_event(name: str, payload: dict, sequence: int = 0) -> str:
    prefix = f"id: {sequence}\n" if sequence else ""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"{prefix}event: {name}\ndata: {body}\n\n"
```

替换三处手写编码：

- `api/v1/assistant/conversations/events.py`
- `api/canvas_task_events.py`
- `api/canvas_events.py`

`agent` 事件仍用 Pydantic 序列化后的 dict 传入；保持事件名、ID、JSON 语义和重连行为。心跳保留注释帧，重试事件使用共享编码器；不承诺无意义空格的字节一致性。

### 3.3 发布循环与 Rabbit 发送

- 在 `tasks/runtime/publisher.py` 增加一个共享 `publish_tick(store, send)`：

```python
def publish_tick(store, send) -> bool:
    publication = store.claim_publish()
    if publication is None:
        return False
    try:
        send(publication)
    except Exception:
        store.publish_result(**publication, success=False)
    else:
        store.publish_result(**publication, success=True)
    return True
```

- `Publisher`、`AgentPublisher`、`AgentMemoryPublisher` 的 `tick` 改为一行调用。
- 发送器统一接收 `publication` dict，不再各自拆 `run_id/version` 或 `job_id/version`。
- Rabbit 发送抽成一个参数化实现：队列、routing key、task name、args 由调用方给出；保留 `mandatory=True`、`retry=False`、`delivery_mode=2`、超时与 return 检查。
- `tasks/rendering/render.py`、`canvas_render.py` 的 tick 语义不同，不动。

### 3.4 画布归档

`render_archive.py` 与 `depth_archive.py` 的 `_scope` / `_upload` / `_identity` / `recover` / `store` / `snapshot` 结构几乎相同。抽一个 `CanvasArchiveService` 基类：

- 统一 `archive_key` 哈希、分片恢复、过期续期、`start → put_chunk → complete`。
- 子类只提供：
  - `_lease()`：任务/租约/用户校验。
  - `_expected_scope()`：项目画布范围或无画布的个人范围。
  - `_validate_media(media)`：媒体归属与尺寸校验。
  - 文件名、归档 key 前缀、进度文案。
- 保持现有异常类型与错误消息，避免调用方行为变化。

### 最小验收

- `grep -rn "event: .*\\\\ndata" backend/src/short_drama/api` 只命中 `api/sse.py`。
- 对话 SSE 的 `agent` / `resync` / `access-ended` / `retry` 事件格式与改造前一致；画布事件仍能被前端解析。
- `grep -rn "claim_publish" backend/src` 只保留 store 与一个共享 tick。
- `grep -rn "class .*RabbitSender" backend/src` 只剩一个参数化发送器。
- `node scripts/test.mjs --feature shared.generation --level fast` 通过。
- `node scripts/test.mjs --feature canvas.timeline --level fast` 与 `--feature canvas.depth --level fast` 通过。
- `standard.agent` / `standard.assistant` fast 通过；`ruff` 与 `check-quality` 通过。

---

## 计划能力契约摘要

完整契约、字段与事件样例见 `findings.md`。实施时以那里为准。

- 存储：`AgentTask.plan` JSON + `plan_revision`，不建步骤表。
- 工具：`runtime__update_plan`，整份替换，1–20 步，最多一个 `in_progress`。
- 事件：`plan.updated` 全量快照，同事务写入。
- 注入：根 scope 固定消息 id `task-plan:{task_id}`，pinned，每轮重发。
- 前端：事件增量 + 任务快照双通道，`plan_revision` 单调防回退。
- 完成：任务成功后卡片收起保留；不自动改步骤状态，遗漏时如实显示。

## 风险与处理

| 风险 | 处理 |
| --- | --- |
| 删除死代码误伤测试夹具 | Phase 1 每项先 grep 生产引用，再删测试；`agent_runtime_legacy` 夹具不动 |
| 工具工厂改造改变调用顺序 | 只移动声明位置，不改 `execution_locked` / 事务 / 锁顺序；用现有工具测试兜底 |
| 策略标记漏标导致工具消失 | 在 `test_tool_catalog.py` 断言固定工具集合、子任务排除集合、隐藏集合与改造前一致 |
| 计划事件与快照乱序 | `plan_revision` 单调 + `row_version` 提升 + 快照合并保留更高 revision |
| 计划卡挤压对话区 | 步骤区限高、内部滚动；展开/收起做底部锚点验收 |
| 提示词升级导致模型行为漂移 | 只增加计划契约，不改现有工具/授权规则；用真实多步骤任务和普通问答各验一次 |
| 归档基类改变错误语义 | 保留现有异常类型与消息，先跑 `canvas.timeline` / `canvas.depth` fast |

## 提交建议

每个阶段至少一个独立提交，Phase 1/2/3 的每个子项可再拆：

1. `refactor(agent): remove dead runtime paths`
2. `refactor(agent): unify tool specs and execution arguments`
3. `refactor(agent): share context, SSE and publisher infrastructure`
4. `feat(agent): persist and display task plans`
5. `refactor(agent): confine deepagents imports`

每个提交前执行该阶段的“最小验收”，不把多个阶段混在一个提交里。
