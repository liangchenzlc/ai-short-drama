# Findings & Decisions

## 2026-11-16 实施验收补充

Task1–9实施、审查和本地整合完成。DeepSeek真实任务380645631833673728通过暂停提问、用户选择、续接、最终生成及计划revision6三步完成。普通问答、新任务隐藏旧计划、生产历史重答与刷新恢复同一任务均通过；截图、版本回放和边界见[artifacts/acceptance.md](artifacts/acceptance.md)。全分支审查无阻断项，活提示词契约测试已恢复并复检通过；main已整合0de53c82，合并组合fast1374项通过、1项已确认基线失败。临时worktree已移除，服务已切回原目录，19项既有修改字节不变。

合成计划必须使用HumanMessage，且规范task-sources Human保持最后。原AIMessage设计已用真实思考模式HTTP400和单变量HTTP200回放证伪，Task9修正及独立审查已完成；不伪造推理或添加提供方分支。智谱glm-4-flash选择器不稳定仍为实测模型限制，已按用户要求改用既有DeepSeek配置完成程序验收。

全分支审查已确认共享plan_revision消费者没有仅随输入递增的假设；活提示词契约已恢复到既有test_business_prompts.py，模块12项通过。旧执行摘要计数差异来自基线AgentTimeline的失败reasoning统计口径，并非本次回归。强制API重启后的自动重连未证实；手动重连、刷新和后续实时完成通过。answered/can_answer=false记录不是待解决问题。完整审查存档于原目录.runtime/agent-runtime-evidence-20261116/reviews-snapshot/。

## Requirements

- 2026-11-16 用户已确认纳入全部复检建议并实施；执行约束以 task_plan.md 修订节为准。
- 方案同时覆盖两件事：
  - Agent 运行时简化：删死代码、收敛重复构造路径、收敛共享设施。
  - 任务步骤能力：Agent 用工具记住步骤，前端显示步骤，跨轮/压缩/刷新/重连后仍按同一份计划继续。
- 不整体替换 LangGraph / `create_agent` / PydanticAI / OpenAI Agents SDK。
- 不重建检查点、`interrupt`、Run 恢复、事件投影、消息时间线。
- 简化阶段以“行为不变”为验收；计划阶段才引入新行为。
- 开发阶段不保留兼容分支，不出现两套逻辑。
- 不过度开发；前端以视觉层级、间距和清晰主操作表达，不堆说明文字。
- 前端不新增 `*.spec.ts` / `*.test.ts`；E2E 使用 `ego-browser`。

## Research Findings

### 1. 审计基线

- `backend/src/short_drama/agent/` 约 200 个 Python 文件、约 73 万字节。
- 早前口径：16,243 行 / 209 文件 / 563 函数；65 个函数参数 ≥ 6，16 个 ≥ 8。
- `TOOL_SPECS` 当前 41 个；新增计划工具后为 42。
- 工具声明存在 4 种写法：
  - `create_runtime_tool(...)` + 外层 `ToolSpec(...)`：19 个 runtime 工具声明；此前 20 文件计数含工厂 runtime.py 本身。
  - `native_spec(...)`：7 个沙箱原生工具。
  - `resource_spec(...)`：3 个资源工具。
  - 直接 `ToolSpec(...)`：业务工具、`task`、`ask_user`、`wait_generation` 等。
- 3 处手写 SSE 编码。
- Agent 相关 publisher tick 有 3 份：`tasks/runtime/publisher.py`、`agent/coordinator/publisher.py`、`agent/memory/runtime.py`。
- Rabbit sender 有 2 份：`tasks/runtime/publisher.py` 的 `RabbitSender`、`agent/coordinator/publisher.py` 的 `AgentRabbitSender`。
- 画布归档有 2 份平行实现：`service/canvas/timeline/rendering/render_archive.py`、`service/canvas/tools/depth/depth_archive.py`。
- `agent/context/graph.py` 中上下文构建函数普遍以 5–8 个参数传递同一组对象。

### 2. 已验证死代码与遗留分支

| 对象 | 证据 | 处置 |
| --- | --- | --- |
| `agent/context/prompt.py`（48 行） | 仅 `tests/unit/standard/agent/test_agent_prompt_prefix.py` 引用 | 删除文件与对应测试 |
| `agent/tools/memory_ops.py`（123 行） | `parse_memory_directive` 仅测试引用；`MEMORY_WRITE_TOOLS` 删除后无消费者 | 删除文件、`MEMORY_WRITE_TOOLS`、相关测试用例 |
| `agent/context/image_catalog.py`（约 397 行） | 仅 `_updated_catalog` 被 `agent/context/business_scope.py` 使用 | 先把 `_updated_catalog` 原样移入 `business_scope.py`，再删整文件 |
| `agent/native/tasks.py`（193 行） | 只有 `collect_native_results`；唯一生产调用在 `tasks/runtime/runtime.py:140` | 删除文件与调用；保留 `agent/native/adoption.py` |
| `run.checkpoint["authorization"]["steps"]` | 只在 `agent/native/tasks.py:85` 读取，随该文件删除消失 | 不迁移、不复用 |
| `authorization["approved_plan"]` | 只在 `agent/runtime/claims.py:49` 读取，当前无写入点 | 删除该分支；保留 `authorization.mode` |
| `agent_plan_not_completed` | 只在 `agent/core/state.py:213` 定义，无读取方 | 删除文案 |
| `checkpoint["task_plan_revision"]` | `agent/task/state.py:229` 与 `:343` 只写不读 | 删除两处写入 |
| `AgentToolCall.generation_task_id` | FK `fk_agent_tool_calls_generation`、唯一键 `uk_agent_tool_calls_generation`；原生结算链删除后无写入方 | 删列、FK、唯一键，补迁移 |
| `generation_task_id`（其它表） | `AgentMediaRequest.generation_task_id`、`AgentArtifact.generation_task_id` 是真实字段 | 不删 |

### 3. 重复逻辑与收敛点

| 重复 | 位置 | 收敛方式 |
| --- | --- | --- |
| 工具构造 4 种写法 | `agent/tools/runtime.py`、`agent/tools/sandbox/runtime.py`、各工具模块的 `ToolSpec(...)` | Phase 2 增加 `runtime_spec(...)`，让 runtime 工具也只声明一次 |
| 固定/子任务/隐藏策略按名字索引 | `FIXED_TOOLS`、`CHILD_EXCLUDED_TOOLS`、`_HIDDEN_TOOLS` | 移到 `ToolSpec.fixed / child_allowed / hidden` |
| SSE 手写编码 | `api/v1/assistant/conversations/events.py:52`、`api/canvas_task_events.py:15-22`、`api/canvas_events.py:43,46` | 新增 `api/sse.py` 的 `sse_event(...)` 与 `SSE_HEADERS` |
| publisher tick | `tasks/runtime/publisher.py:56`、`agent/coordinator/publisher.py:58`、`agent/memory/runtime.py:452` | 共享 `publish_tick(store, send)` |
| Rabbit sender | `RabbitSender`、`AgentRabbitSender` | 一个参数化发送器；保留 mandatory/retry/delivery_mode/超时与 return 检查 |
| 画布归档 | `render_archive.py`、`depth_archive.py` | 抽 `CanvasArchiveService` 基类，保留异常类型与文案 |
| 上下文构建参数 | `agent/context/graph.py` 的 `_eligible_sources`、`_restore_skill_bodies`、`_restore_working_notes`、`_restore_user_sources`、`_initial_messages`、`_user_source_projection` 等 | Phase 3 引入 `ContextBuild` 参数对象 |

有意保留、不强行并入 `ToolSpec` 的表：

- `agent/tools/presentation.py` 的 `_LABELS`：UI 文案，不是执行策略。
- `agent/task/sources.py` 的 `READ_TOOLS` / `WRITE_TOOLS`：`working_set` 在 registry 之前加载，反向依赖会循环。
- `service/identity/accounts/mcp_token.py` 的 MCP 能力组：外部授权策略，与 Agent 执行策略不同层。

## 计划能力契约

### 4.1 数据模型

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
- 不把步骤做成 `AgentOperation`：`AgentOperation.tool_call_id` 唯一非空，预建 operation 没有真实工具调用。

迁移目录：`docs/database/migrations/2026-11-13-task-plan/`

```sql
-- 001_add_task_plan.sql
ALTER TABLE agent_tasks
  ADD COLUMN plan JSON NOT NULL
  DEFAULT (JSON_OBJECT('steps', JSON_ARRAY()))
  AFTER plan_revision;

ALTER TABLE agent_tasks
  DROP CHECK ck_agent_tasks_objects;

ALTER TABLE agent_tasks
  ADD CONSTRAINT ck_agent_tasks_objects CHECK (
    JSON_TYPE(selected_skills) = 'ARRAY'
    AND JSON_TYPE(effective_state) = 'OBJECT'
    AND JSON_TYPE(media_usage) = 'OBJECT'
    AND JSON_TYPE(plan) = 'OBJECT'
  );
```

`000_precheck.sql` 确认 plan 列不存在，现有 `ck_agent_tasks_objects` 仍为不含 plan 的原约束；迁移扩展该约束。`002_verify.sql` 确认列存在、默认值为 `{"steps": []}`、约束包含 `plan`。同步 `docs/database/schema/schema.mysql8.sql`。

### 4.2 读取契约

`backend/src/short_drama/schemas/assistant/tasks/task.py`：

```python
class TaskPlanStep(ReadModel):
    title: str
    status: Literal["pending", "in_progress", "done", "failed", "skipped"]


class TaskPlan(ReadModel):
    revision: Identifier
    steps: list[TaskPlanStep]


class TaskRead(ReadModel):
    ...
    plan: TaskPlan
```

`read_task` 输出：

```python
plan=TaskPlan(
    revision=str(task.plan_revision),
    steps=task.plan["steps"],
)
```

DB 只存 steps，revision 从 `task.plan_revision` 派生，不重复存储。

### 4.3 工具契约

新增：

- `backend/src/short_drama/agent/tools/context/update_plan.py`
- `backend/src/short_drama/agent/tools/context/update_plan_description.py`

```python
class PlanStep(InputModel):
    title: str = Field(min_length=1, max_length=160)
    status: Literal["pending", "in_progress", "done", "failed", "skipped"]


class UpdatePlanInput(InputModel):
    steps: list[PlanStep] = Field(min_length=1, max_length=20)
```

`SPEC`：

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

规则：

- 整份替换，不暴露 step id，不做 patch 协议。
- 最多一个 `in_progress`；标题去空白后非空，最长 160 字；1–20 步。
- handler 在 `execution_locked` 已持有的会话/Run 锁事务内执行。
- 与当前 `task.plan["steps"]` 比较：
  - 无变化：返回 `{"updated": False, "plan_revision": str(task.plan_revision), "steps": ...}`，不增加 revision、不发事件。
  - 有变化：写 `task.plan`、`task.plan_revision += 1`、`task.row_version += 1`、`task.updated_at`；同事务发 `plan.updated`。
- 事件 payload：

```json
{
  "task_id": "123",
  "state_version": "456",
  "plan_revision": "7",
  "steps": [
    {"title": "读取当前剧本", "status": "done"},
    {"title": "生成镜头候选", "status": "in_progress"}
  ]
}
```

- 由 `task_event(...)` 生成，自动带 `task_id / state_version / plan_revision`；`steps` 由 handler 传入。
- 不写 `item_seq`，不进入消息时间线。
- 加入 `registry.TOOL_SPECS`；`TOOL_VERSION` 5 → 6；`TOOL_SPECS` 41 → 42。
- 必须 `fixed=True`，否则会被 `LLMToolSelectorMiddleware(max_tools=16)` 选掉。
- 必须 `child_allowed=False`，子任务不接收父计划。
- 必须 `hidden=True`，operation/trace 页面不展示计划维护调用。
- 提示词：
  - `ai/prompts/assistant/system.md`：复杂任务先记录简短步骤，执行中更新；普通讨论不建计划。
  - `ai/prompts/assistant/tool_use.md`：开始某步标 `in_progress`，完成立即标 `done`，失败标 `failed`，主动跳过标 `skipped`；不要保留多个 `in_progress`。
  - `PROMPT_VERSIONS["assistant"]`：`assistant-runtime-v19` → `assistant-runtime-v20`。

### 4.4 上下文注入

在 `agent/context/graph.py` 的 `scope_context` 中，仅根 scope 注入：

```python
HumanMessage(
    content=json.dumps(
        {"task_plan": {"revision": str(task.plan_revision), "steps": steps}},
        ensure_ascii=False,
    ),
    id=f"task-plan:{task.id}",
    additional_kwargs={"task_context_pinned": True, "task_context_kind": "plan"},
)
```

- 计划为空时不注入。
- 每次 `abefore_model` 重新发出；`add_messages` 按同 id 替换，不累积。
- `ContextMiddleware.awrap_model_call` 把 pinned 消息移到末尾，并保证规范 task-sources Human 最后；摘要保留相同顺序，工具选择器仍读取用户完整目标。
- `SkillSummarizationMiddleware` 已保留 `task_context_pinned` 消息，压缩后计划仍在。
- 新 Run / 新一轮输入从 `task.plan` 重新注入，不依赖上一个 Run 的 checkpoint。
- 子 scope 不注入父计划。

2026-11-16 实测修订：最初的 AIMessage 设计在真实 DeepSeek 思考续接中返回 HTTP400，尽管真实模型的 reasoning_content 已完整回传。合成计划位于最后 Human 之后。对同一失败请求仅把计划角色改为 user，返回 HTTP200/tool_calls/usage/DONE。计划因此改用 HumanMessage，另保证规范 task-sources Human 最后，避免工具选择器读取计划而偏离用户目标。证据：`deepseek-continuation-diagnosis.md`、`.runtime/browser-plan/deepseek-plan-role-probe.json`；官方契约 https://api-docs.deepseek.com/guides/thinking_mode/。完整程序验收仍须在修正审查后执行。

### 4.5 前端数据层

`frontend/src/types/assistant/api.ts`：

```ts
export type AssistantPlanStepStatus =
  | 'pending'
  | 'in_progress'
  | 'done'
  | 'failed'
  | 'skipped';

export interface AssistantPlanStep {
  title: string;
  status: AssistantPlanStepStatus;
}

export interface AssistantTaskPlan {
  revision: string;
  steps: AssistantPlanStep[];
}
```

`AssistantTask` 增加 `plan: AssistantTaskPlan`。

`assistant-task-state.ts`：

- 新增 `taskPlan(value)` 类型守卫，校验 `revision` 与 `steps`。
- `applyTaskEvent` 处理 `plan.updated`：
  - `task_id` 必须对应已存在任务。
  - 仅当 `version(p.plan_revision) > version(task.plan?.revision ?? '0')` 时应用。
  - 同时把 `row_version` 提升到 `p.state_version`（若更高），防止旧快照回退。
- `mergeTaskSnapshot` 替换任务时：
  - 若旧 `plan.revision` 更高，保留旧 plan。
  - 否则使用快照 plan。
- 事件的 `steps` 不进入消息时间线，不改 `item_seq`。

### 4.6 计划卡 UI

新增：

- `frontend/src/features/assistant/plan/assistantPlanCard.tsx`
- `frontend/src/features/assistant/plan/assistantPlanCard.css`

挂载在 `AssistantConversationBody.tsx` 的 `AssistantTranscript` 与 `<footer className="ai-assistant-composer">` 之间：

```text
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

- 无 steps 不渲染。
- 绑定当前 Run 的 `task_id`；没有 Run 时退回 `runtime.task`。
- 运行中默认展开；终态默认收起；用户手动切换后保持。
- 任务成功后卡片保留，收起为一行摘要；再次点击可展开查看未完成步骤。
- 步骤区最大高度约 240px，内部滚动。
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

## Technical Decisions

| Decision | Rationale |
| --- | --- |
| 计划存 `AgentTask.plan`，复用 `plan_revision` | 每个新用户消息新建 Run 和新 checkpoint，计划必须跨 Run 持久；不新建步骤表更简单 |
| 单工具整份替换 `runtime__update_plan` | TodoWrite 风格，模型无需理解 step id；避免 patch 协议和并发合并复杂度 |
| 不做每步暂停确认 | 默认连续执行；生成/写入确认继续交给现有工具与等待机制 |
| 计划注入用固定消息 id + pinned | 每轮重发同 id 替换；压缩保留；不累积 |
| `plan.updated` 事件 + `TaskRead.plan` 快照双通道 | 实时性与刷新/重连恢复都需要；`plan_revision` 单调防回退 |
| 计划卡在运行中展开、终态收起 | 运行中需要看到进度；结束后不长期占用对话空间 |
| 简化阶段先删死代码、再统一构造、最后收敛共享设施 | 每阶段可独立验收；避免一次大改导致定位困难 |
| deepagents 保留包，只收敛 import | `langchain-sandbox-opensandbox` 依赖其 `BaseSandbox` / protocol；删除风险高、收益低 |
| 不复用旧授权 `steps` / `approved_plan` | 当前无写入点，属于旧授权流程遗留；复用会引入第二套逻辑 |

## Issues Encountered

| Issue | Resolution |
| --- | --- |
| `AgentToolCall.generation_task_id` 有 FK 与唯一键，不能只改 ORM | Phase 1 提供完整迁移：drop FK → drop index → drop column |
| `runtime__update_plan` 可能被工具选择器裁掉 | 标记 `fixed=True`，并加入 `FIXED_TOOLS` 对应的新机制 |
| 计划事件与任务快照可能乱序 | 前端按 `plan_revision` 单调合并；替换快照时保留更高 revision |
| 计划卡可能挤压对话区 | 步骤区限高 + 内部滚动；展开/收起做底部锚点验收 |
| 工具工厂改造可能改变锁顺序 | Phase 2 只移动声明位置，不改 `execution_locked`、事务边界与锁顺序 |

## Open Questions

- 无阻塞问题。以下为已确认的边界：
  - 不自动改步骤状态；模型完成前未更新计划时，UI 如实显示未完成步骤。
  - 普通问答不创建计划。
  - 不新增步骤表，不做步骤级 operation。
  - 不生成前端测试文件。

## Resources

- 主方案：`.planning/2026-11-13-agent-runtime-simplification-and-task-pl/task_plan.md`
- 进度：`.planning/2026-11-13-agent-runtime-simplification-and-task-pl/progress.md`
- 工具注册：`backend/src/short_drama/agent/tools/registry.py`
- 工具契约：`backend/src/short_drama/agent/tools/contracts.py`
- 上下文构建：`backend/src/short_drama/agent/context/graph.py`
- 任务状态：`backend/src/short_drama/agent/task/state.py`
- 任务表：`backend/src/short_drama/domain/assistant/tasks/task.py`
- 任务响应：`backend/src/short_drama/schemas/assistant/tasks/task.py`
- 工具执行：`backend/src/short_drama/service/assistant/execution/tools.py`
- 前端状态合并：`frontend/src/features/assistant/runtime/assistant-task-state.ts`
- 对话主体：`frontend/src/features/assistant/conversations/AssistantConversationBody.tsx`
- 数据库结构：`docs/database/schema/schema.mysql8.sql`

## 2026-11-16 复检证据与修正

- 用户指定 `glm-4-flash` 接入预检捕获实际 HTTP 200 SSE：完整 tool call、usage、`[DONE]`，两个结束帧都携带 `finish_reason=tool_calls`。离线通过真实 ChatOpenAI chunk 转换与合并重现：terminal=true、usage 完整，但聚合 finish_reason 变为 `tool_callstool_calls`，触发项目 `incomplete_agent_response`。证据 `.runtime/zhipu_transport_evidence.jsonl`、`.runtime/analyze_zhipu_stream.py`；均无凭据。增加 Task 7，在统一工具完成后修复元数据合并，保留完整性校验。

- service/generations/runtime/access.py:91,97 仍读取 AgentToolCall.generation_task_id；旧分支写 agent_task_parents，由 may_submit 消费。删列须清理整条旧分支并预检无待结算旧关联；保留 AgentMediaRequest。
- agent/resources/graph.py:_current_group 仅排除 working_notes。真实消息类断言已复现：追加 pinned plan AIMessage 后，最新图片工具组从一个成员变成空集。必须排除 plan，增加读图／压缩回归验收。
- domain/assistant/columns.py:_json 默认 JSON_OBJECT()，没有 steps；plan 列必须显式声明正确默认值，任务创建入口同样初始化。
- agent/tools/langchain.py 将普通 handler 送进业务入口，assistant_invocation_locked 要求 project_id。runtime 转换必须明确区分，否则无项目范围运行工具退化。
- apply_inputs_locked 与历史重答已递增 plan_revision。继续复用其任务修订语义，保留既有规则，补交错验收，不新增冗余版本字段。
- Phase 3 共享设施确有重复，但不属于步骤能力前置，后移独立实施；心跳仍是 SSE 注释帧，Rabbit／归档追加 infra。
- 当前目录实测 41 个工具；两个 fast、typecheck、完整 build、Ruff、结构门禁及测试清单均通过。工作区状态与结果详见 progress.md。
- 完整 SQL 从 ORM 导出并 --check；同步 test-map，Phase 1/4 追加 MySQL 验收；前端不改测试文件，使用 ego-browser 验收。

## 2026-11-16 真实 Agent 未回复的定位

- 两个专用验收任务均在官方工具选择器阶段失败，主 Agent 尚未回答，计划仍为空。自然语言任务对应 Run `380630635510763520`；其两次原始 SSE 均为正文 `runtime__get_generation_policy` 加 `{}`，HTTP 200、finish=stop、usage 与 DONE 完整，根本没有 tool_calls。
- 请求实际包含唯一 `ToolSelectionResponse` schema 和 `tool_choice=required`。脱敏回执通过真实网关／SDK／官方解析器离线重放，正文保留、parsed=None；不是 Task 7 的结束元数据问题，也无丢失调用字段的证据。
- 原始任务 5 次、单变量 3 次、交替比较 4 次，共 12 次：2 次合法选择，1 次函数调用含候选外固定工具，9 次只返回正文。补角色提示和显式命名函数均没有稳定收益，不据此修改提示、协议或放宽工具校验。
- 程序层已证实的缺口：官方 malformed-selector `ValueError` 没有被准确分类，落入 `agent_execution_error` 并显示泛化系统错误。Task 8 仅修正准确错误码与安全文案，保留原有重试和校验；不把正文当作成功调用。
- 证据：`.superpowers/sdd/task_plan/zhipu-selector-diagnosis.md`、`.runtime/browser-plan/selector-natural-receipts.json`、`selector-variants.jsonl`、`selector-choice-comparison.jsonl`。只读提取专用任务回执；在线对照用现有加密配置在内存取凭据，未写应用设置或明文密钥。
