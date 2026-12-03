# AI 创作助手 API

> 2026-10-30：正式 Worker 已切换 AgentRuntime.execute，由唯一 create_agent 图完整运行或恢复，普通工具不逐轮重投；正常最终答复直接保存，强制 reviewer／contract／continuation 已退役。下方相应旧流程只作历史背景；当前合同优先见单助手设置、正式图运行与停止恢复、问题与生成等待、代码与文件资源。

## 会话标题

新建会话默认标题为“新对话”。首条用户消息进入 Worker 后，助手与首轮任务并行使用该消息选定的文本模型生成标题，模型调用计入当前 Run 的实际预算；标题只保存一次，后续消息继续使用已保存标题。自动标题最多 12 个字符；生成失败时，以首条消息内容截短至最多 12 个字符作为兜底。已发送但受理不明的标题请求保留账本记录，不重复外发且不阻塞主任务恢复。标题更新通过 `conversation.title.updated` 会话事件推送；用户手动改名最多 120 个字符，改名递增会话版本，自动标题不会覆盖。

## 单助手设置

| 方法 | 路径 | 契约 |
| --- | --- | --- |
| GET | `/assistant/settings` | 读取本人四项偏好、默认指令和统一版本；从未保存时 `settings_version="0"`，读取不建行 |
| PATCH | `/assistant/settings` | 部分更新并 CAS；必传 `settings_version` 及至少一个修改字段；成功版本加一，过期 409 |

PATCH 可提交 `custom_instructions`（最多 16000 字符，空白或 `null` 使用默认指令）、`workbench_enabled`、`media_generation_enabled`、`long_term_memory_enabled`（后三项为严格布尔值）。`settings_version` 为非负十进制版本；响应另有只读 `default_instructions`。三项开关默认开启；工作台关闭时保留媒体偏好，实际媒体能力由两者共同决定。用户调用额度、输出 Token 额度、子任务并发和默认媒体数量已从接口与数据库移除，旧字段返回 422。

四项偏好共用 `agent_preferences.settings_version`，原独立媒体策略接口及 `policy_version` 已退役。前端仅提交修改字段，文字输入 600ms 后串行同步，开关立即同步；409 与结果未知均保留草稿并先读取服务端核对。新 Run 冻结有效指令、设置版本、完整系统提示词、提示词／工具目录版本及 Skill 目录；模型调用与输出 Token 持久计量，子任务并发由冻结运行策略提供。继续原 Task 的新 Run 读取最新设置，实时能力仍在工具与外发边界核验。Task 只保留真实 `media_usage` 统计，不限制用户媒体数量；未知结果重试继续使用原请求体及幂等键。

新图通过唯一 `build_agent` 创建真实 `create_agent`，Context、框架摘要、最多 16 项工具选择、当前范围 Skill 依赖及截断恢复使用公开 middleware API。主模型、selector、summary 共用受保护模型工厂与父 Run 的持久账本，不设累计 token 或调用次数硬限；SDK 重试关闭，未知发送不重发。凭据、连接、SDK、transport 与回调不进入图 checkpoint。活动 Skill 从真实 Operation 恢复完整调用组，每条结果保留自己的来源和 activation 身份；同组已撤回成员只保留无正文的真实终态回执。来源遗忘撤回正文与摘要保留资格。同 Task 新 Run 使用统一的 TaskInput 稳定消息身份合并历史，旧输入与触发输入各保留一次并维持原顺序。响应截断或工具参数无效仍先结算可靠供应商用量；没有可靠输出用量时保留预占，只有确认未受理才释放。

> 2026-10-28 兼容清理：Worker 只执行 Harness；`TaskRead` 不再返回 `interruptions_supported`。停止或暂停后使用普通消息继续，前端不再附带旧 resume 控制。决策次数和输出 token 预算必须为正整数，工具次数与活动时长仍可不限；下文相应的旧引擎、旧字段与旧预算描述为历史记录。

前端只保存和重放待确认的停止控制；旧 `resume` / `redirect` 本地记录会显示无法恢复并保留原记录，不会自动重发。停止请求的相同幂等键先查回执，即使停止开关随后关闭，也能核对已经受理的原请求。

## 正式图运行与停止恢复（2026-10-30）

连接与响应独立计时：DNS／TCP／TLS共同使用首次30秒的连接期限，只有未发送任何请求字节的连接超时才重试5次，期限依次为60／90／120／150／180秒。响应默认120秒无有效正文、思考或工具参数进展则以 `agent_response_timeout` 结束，不自动重发；HTTP头、心跳和空工具参数帧不续期。连接耗尽为 `agent_connection_timeout`，思考／强制工具选择冲突为 `agent_tool_choice_conflict`，与 `agent_tools_unsupported` 区分。非JSON的HTTP错误体不保存正文，但保留明确拒绝的HTTP分类。

`RunRead.connection_retries` 为数组，成员含 `model_call_id`、`retry_no`、`max_retries`、`timeout_seconds`；只投影运行中调用的重试状态。`model.connection` 事件通知读取快照，刷新通过 `/state` 恢复；发送前准入、完成或错误结算清除状态。界面只展示“连接超时，正在重试 1/5”，不展示本次连接等待秒数；最终失败只展示后端持久会话消息。

`TaskRead.can_change_model` 在 `paused_error`、`paused_budget` 或 `stopped` 且控制／操作已结算后为true。普通发送携带原 `task_id` 和可选 `model_config_id`，在同Task创建新Run并冻结所选模型当前配置，旧Run和已保存成果保留；执行中仍拒绝更换模型。若前次 `run.error.accepted_unknown=true`，需核对原调用并显式携带 `confirm_unknown:true` 才能继续，否则409 `assistant_acceptance_check_required`；此确认随原请求体和幂等键一起恢复，不构成自动重发旧Run。新Run不会回放旧模型图。


`MessageRead.interrupted` 与 `message.created.interrupted` 表示在完成前中断的正文，原 `text_parts` 继续提供轮次和事件身份。失败／取消结算持租约围栏合并已保存 delta，不截尾4000字、不重复已落库轮次；内部引用为 `{type:"interrupted_response",turn_id:"..."}`。该消息用于展示，普通历史投影不注入其正文，记忆整理仅取得固定不完整占位。

`RunRead.stopping` 在running且已持久停止／删除控制时为true，表示正在收尾。活动执行约1秒读取轻量控制状态；续租仍按原频率并受真实有效期约束，短暂查询异常不等于用户停止。停止不能保证供应商未受理、无费用或已提交原生媒体被撤销；取消信号到达后，底层同步IO仍可能收尾，stopping不承诺即时Run终态。

`run.error` 提供稳定 `code`、统一安全 `message`；受理不明时另带 `accepted_unknown:true`，false不额外输出。失败／取消的统一结算还核对非标题模型账本的在途或unknown调用，Worker失联与在途停止不会漏记确认要求；单独标题调用未知不阻止主任务继续。`agent_execution_error` 是不可自动恢复的执行错误；`agent_checkpoint_codec_unsupported`、`agent_checkpoint_corrupt`、`agent_checkpoint_version_mismatch` 分别表示未知格式、损坏与版本围栏不一致，保留原状态供核对，不强制重放。模型成功与轨迹归档可用性分开结算，资源 `available:false` 不代表模型调用失败。

HTTP 受理继续返回 Task／Run，正式 Worker 领取冻结执行快照后一次完成图循环。工具目录使用 Run 的 permitted_tool_names，Skill 激活／释放与正文只写当前 scope 的 graph state；Task.selected_skills 为用户手选冻结元数据。正常答复直接写为 kind=reply 的助手消息，不增加验收模型 Turn。

运行中补充在下一模型边界写 graph 后推进 Task.applied_input_revision，稳定 TaskInput 身份维持顺序且只消费一次。stop 持久化取消请求，心跳取消在途图并阻止后续写；持久等待可立即结束助手编排，已受理原生媒体任务继续独立运行。取消请求不能保证供应商未受理或无费用，模型账本保留实际状态。

当前控制请求只接受 `{kind:'stop'}`，必须携带幂等键；`resume`／`redirect` 或旧 `content`／`expected_control_seq`／`message_id` 字段在 DTO 入口返回 422。历史控制审计仍保留，但不再参与创建新 Run；停止后使用普通消息继续。

最终纯文本响应期间受理的补充由框架公开 after_model 路由继续消费；最终 checkpoint 已完成后的补充，在 finish 行锁内交给同 Run 下一投递。此交接不发布旧答复、不更换线程／scope／配置或重置额度，未进入 graph 的输入不提前推进应用水位。wait 与 finish 均持锁重查取消、停止控制和 may_decide，停止／失权优先取消，保留已受理原生业务结果。

完整 astream／checkpoint／pending writes 退出后才释放 Run 租约。恢复区分过期运行、等待和终态；未就绪 interrupt 不执行，已完成 checkpoint 不重复请求模型。已提交工具收据与 Command 可重放；模型 sent 或缺少可确认 graph 回执的崩溃窗口记 unknown，失败原因 agent_acceptance_unknown，不盲重发。正式Run无累计token／模型调用硬停止；模型原生输出上限、上下文容量、无进展、权限与停止各自处理。

停止／暂停后普通消息在同 Task 创建新 Run，读最新助手设置并保留 Task 已生成成果与用量；通过前一 Run 真实成功创建收据冻结明确主体身份续接成果，不向工具开放 sibling／所有 Task 操作。纯讨论重答禁用工具、排除未来消息并原位替换旧答复。图片只水合读取后的下一主模型请求，持久账本／typed checkpoint 只留引用；遗忘撤回包含旧正文的消息、摘要与后续推导。

新工具 schema 的唯一来源是 agent/tools/registry.py 及各 ToolSpec。业务结果等待、ask_user、代码／文件与原生 task 已真实接线；前端展示简洁工具／Skill 行、实际公开思考、子轨迹、输入框上方的问答面板和业务成果操作。执行实现与历史边界以 `backend/src/short_drama/agent` 为准。

## 统一执行轨迹

| 方法 | 路径 | 契约 |
| --- | --- | --- |
| GET | `/assistant/conversations/{conversation_id}/runs/{run_id}/trace` | Cookie 验权；`before_seq` 为正整数，可省略；`limit` 默认50、范围1–100；返回 `items/has_more/next_before_seq/snapshot_cursor` |
| GET | 上述路径 `/{block_id}/resources/{resource_id}` | 仅解析此块已保存引用；返回 `resource_id/name/content/offset/length/url`，正文与临时读取地址按引用类型二选一；无权限、已删除或伪造身份404 |

`TaskRuntimeState` 新增 `trace_blocks/has_more_trace/trace_before_seq`；块与 `snapshot_cursor` 在同一短事务读取。`MessageRead` 返回 `run_id/event_seq/text_parts`：消息事件水位来自同一 AgentEvent 序列；每个文本段含 `turn_id/event_seq/content`，只在已保存 delta 连续且合并正文与持久消息完全一致时返回。工具活动关联其真实 AgentTurn，并带首次 `started_seq`、最近 `updated_seq` 与终态 `result_seq`。前端装快照后从该水位续传；恢复正文使用既有 `resume_cursor`，旧事件不得倒退轨迹。分页按块开始 seq 倒序，每块取水位内最近快照；思考从块开始处重放全文，其余通道只合并快照后的增量。不建立第二张 trace 表。

快照的轨迹页覆盖全会话，`runs` 仅属于该次 Task 页。前端用快照边界初始化新发现的 Run，后续分别保存各 Run 返回的 `next_before_seq/has_more`，不能合并为共享游标。已知 Run 读完后，“载入更早”沿既有 `before_task_id` 分页发现旧 Run；Task 页与各 Run 历史全部读完才隐藏入口。普通刷新不重置已读进度；流缺口 resync 保留已读块，从新快照重建 Run 页和 Task 发现游标，以补回旧 Task 中的新 Run，重建前的迟到历史响应不得推进新游标。历史读取失权后清空会话状态并停止发送，并说明服务端历史仍保留。正文按AgentTurn去重，用户回答／补充消息切分助手段；resync重建期间保留已显示正文，再按原水位、turn及UTF-8 offset合并。Operation历史沿现有after_id分页保存每Task已读水位，普通快照仍合并返回操作和active_operation；连续SSE负责已缓存尾部状态／回执，resync重建重新核对缺口，不每次刷新盲扫全部Task。限页快照仅为实际返回的Operation、active_operation及trace块建立覆盖水位；历史页不推进全局消息水位。未被快照覆盖实体的迟到事件仍进入版本／终态合并，已被更新快照覆盖的旧事件不回退状态。助手仍按用户边界分段；前一用户补载可改变段key，展开选择由当前会话按持久活动／块身份恢复，并在切会话或访问结束时清理。

AgentEvent 的 `seq/event_type/run_id/created_at` 信封不变。`trace.block` 携 block_id、十进制 block_version、execution_scope_id、parent_call_id、tool_call_id／subtask_id／model_call_id／turn_id、kind、source、`trace_visibility`、状态、开始／更新／结果事件序号、时间、耗时、错误、channels、resources 和有界 result_refs。kind 为 reasoning／tool／skill／subtask／sandbox／wait；公开模型来源为 assistant／selector／summary，工具来源为 business／runtime。SDK 框架节点名、私有 state、签名和加密思考不输出。模型未提供公开 reasoning 就不生成思考块，普通正文继续使用 assistant.delta 和持久 Message。

`trace.delta` 携同一块身份和版本、channel、offset、delta、created_at；offset 是该通道的 UTF-8 字节位置。reasoning 每批按 2048 字符拆分的 delta 共用即将持久化的 block_version，批末快照只更新状态与字节数，不重复发送全文。前端从增量累积思考正文，历史响应的 reasoning.preview 返回脱敏全文，无预览上限；工具日志等其余通道预览仍最多 16 KiB。前端按提供的位置排序去重，以 BigInt 比较版本，快照补齐缺口时立即重放可连续的已保存增量，终态不能退回 running。stdout／stderr 各自捕获预览、总量和归档，不共用模型合并输出的剩余额度。超限正文和日志沿原受管 MinIO 归档，每通道单次归档最多4 MiB；资源返回 byte_size、total_bytes、truncated、available，超过归档上限会明确标记截断。工具输入、输出正文只放有界通道及受控引用，原 OperationDetail 继续读取脱敏业务结果。

会话SSE每页满100项时立即续读，不足页且有输出时等待200ms；后续空页按400ms、800ms、1秒退避，初始空页等待1秒。每次短Session读取仍重新鉴权，cursor、Last-Event-ID、resync和断连检查语义不变。该节奏仅描述服务端读取，不承诺供应商首字时间或网络端到端时延。

OperationRead、轨迹块、快照和详情共用 `action/target/title`；target 包含 kind／id／display_name／version／path，资源读取另保存本次 offset／length。整份公开展示及资源名称采用相同脱敏规则，私有冻结绑定保留真实路径用于验权读取。各工具 SPEC.presentation 从冻结事实生成展示字段；前端仅使用 action、target.display_name 和状态，例如“加载 Skill《雨夜方法》 已完成”，不显示 title 内版本、参数、结果 JSON、路径、耗时或详情展开入口。command 目标仅显示操作，不暴露命令参数。子轨迹使用同样简洁行；真实公开 reasoning 仍可展开，独立业务成果保留查看和撤销。失败仍保留已确定目标。模型调用块绑定真实 ledger 身份；Worker 恢复将旧未完成思考块标为 interrupted，新模型请求另建块，子范围父调用从持久 scope 关联。

受控资源接口继续保留冻结 Skill 版本和实际分段，后续编辑不会替换旧正文；聊天界面不提供读取入口。文本资源按工具的字符分段语义保存有效 offset／length，省略 offset 为0、limit 为4000，详情始终应用 offset。当前 Skill 已删除或无权访问时拒绝。归档详情校验会话、Run、scope、owner 及受管块引用，读取／签名不持数据库事务，I/O 后再次验权；不接受 bucket／key／locator。删除会话立即拒访，purge 清空正文前收集归档定位，回收无独立引用的私有对象。既有 SSE 重新验权、重复帧去重、游标缺口409及删除后的 access-ended 继续生效。

## 同步子任务

内部 `task` 沿上游 TaskToolSchema 接受 `description/subagent_type`，只允许 `workbench-task`。仅一层，冻结并发值为1–3；父子共用 Run、租约及内部模型预算，媒体用量按真实受理收据统计，不新增子会话、后台子任务接口或 MCP 暴露。工具调用和活动块都带真实 `turn_id`，子范围仍由 `parent_call_id/scope_id` 确定归属；`step.started/step.updated/step.finished` 带 `scope_id`，父委派等待由实际叶子等待派生，wait_state 仍只有 generation／user_input。

description 末尾可附唯一的 `workbench-inputs` JSON 围栏块：只允许 `subjects`（subject_key 或 kind:id 列表）、`resources`（完整 ResourceRef 列表）、`generation_ids`（生成ID字符串列表）及 `script`（布尔）；每列表最多16项，块最多32768字符，description最多40000字符。声明与父当前真实授权求交并冻结到父委派 Operation.result，恢复使用同一交接，不从 description 推导 scope 身份。生成结果读取须同时交接生成身份及所属主体。未交接的父对象、剧本、文件、收据和兄弟成果不能读取；短剧工作台的分集、主体和素材由主助手新增，子任务对既有对象只取得明确交接的权限，新增分镜须明确交接所属分集，单个镜头引用不授予分集容器权限，其他目标的新建仍受原授权范围约束。子图不提供 task、会话历史或全局记忆工具，Skill 依赖不能重新加入这些能力。

成功 task 返回摘要、`scope_id`、实际成果 `result_refs` 及 `business_receipts=[{operation_id,tool_name}]`。后两者只由该子 scope 的真实成功业务收据生成；父收到后可按原 operation_id 读回对应成果／收据，继续修改或再次明确交接主体，查询／等待已交付生成身份。摘要自报 ID 不授予权限，其他子 Operation 和兄弟成果仍不可读。文件仍通过完整 ResourceRef 导入归档成果。剧本提案与正文读取均要求显式 `script=true`，遵守交接时冻结的身份、版本和选区，跨 Worker 恢复不改取父当前引用。子问题通过主会话 pending_questions 展示并按 interrupt 身份恢复，已完成兄弟不重跑。停止取消全部子分支、未答问题与可取消代码命令；删除会话沿现有 purge 清除委派说明、交接正文、摘要与等待正文。

## 代码与文件资源

媒体成果引用还须批量核对 MediaFile 存在、本人私有范围和真实 locator；删除媒体后旧引用与原导出重投均拒绝读取。会话 purge 仅回收无独立引用、未采用的私有输出，其他会话附件、业务引用及已采用媒体保留。

代码／文件能力仅供内部Agent使用，不增加HTTP沙箱执行接口，也不外放MCP。7项上游原生工具保持 `execute/ls/read_file/write_file/edit_file/glob/grep` 真实名称；当前可信scope注入backend。首次调用创建OpenSandbox，持久等待销毁容器保留 `/workspace` 文件和已安装包，恢复重建；停止取消真实远端命令。

| 工具 | 输入与结果边界 |
| --- | --- |
| `runtime__import_resources` | `resources=[{resource: ResourceRef, path: 相对路径}]`；引用必须与当前会话授权记录完整匹配，返回实际导入路径 |
| `runtime__export_artifacts` | `paths=[相对路径]`；仅当前工作区清单，拒绝越界symlink及超过4MiB的单文件，返回 `resources/result_refs`；PNG/JPEG/WebP、MP4/WebM、MP3/WAV/M4A 经既有内容检查／上传，引用 metadata 含真实 `media_id`，同 Operation／路径／checksum 重投复用身份 |
| `runtime__materialize_skill_resource` | `activation_id/path`；仅当前scope活动Skill冻结资源，按scope／activation／package_checksum共用相对目录，每文件校验自身SHA；物化的是冻结来源的工作副本，重投复用，修改后409冲突，release后拒读 |

普通成果ResourceRef使用 `text/script/file`，包含checksum、MIME、大小、operation_id及scope_id；未知二进制file不直接水合模型。资源归档关联Operation与AgentEvent，读回继续校验会话／Run／块引用，不接受任意MinIO locator。媒体成果通过原媒体服务，代码导出不创建MediaFile或AgentArtifact。删除会话先保存私有产物／日志对象定位，再由既有purge作业回收。

`sandbox.started/log/finished/artifact/log.archived` 事件包含scope／operation／tool_call身份；日志上限默认64KiB，大日志归档上限4MiB。事件和资源引用持久保留，SDK对象、凭据、文件字节与签名URL不进入checkpoint；前端仅显示代码执行操作与状态，不展示命令或日志详情。

<details>
<summary>旧 Harness 合同（2026-10-26，已退役流程仅作历史）</summary>

> 以下强制验收、能力组、Task 当前 Skill 和逐轮恢复不适用于正式 AgentRuntime。

## 新任务 Harness 契约（2026-10-26）

当前新 Run 固定 `assistant-runtime.1`。`TaskRead.interruptions` 返回 `stop/redirect/resume` 能力，其中 `redirect/resume` 恒为 false；控制 DTO 只接受 `kind='stop'`，其他 kind 或旧字段返回 422。停止后直接发送普通消息，以同 Task 的新 Run 继续。运行中补充按原输入版本在下一边界生效。旧引擎须经 [006 离线切换](../database/migrations/2026-10-29-assistant-runtime/README.md)终结旧编排，界面显示“执行引擎已更新，请重新发送继续”；已有消息、成果和已受理生成保留，旧 checkpoint 不恢复。下文句式授权和旧 redirect／resume 记录仅为历史说明。

Harness 处于 `stopped/paused_error/paused_budget` 时，向原任务发送普通消息（包括“继续”）即在同一 Task 下创建新 Run 并调度；刷新后仍保留暂停任务作为发送目标。消息和成果、已结算工具历史及活动 Skill 继承，撤销来源和遗忘规则继续生效。冻结模型配置被修改时返回 `assistant_model_changed`，活跃操作未结算返回冲突；相同幂等键复用已受理结果。此续执行不经过旧中断 control。正式Harness不再使用累计token／调用次数终止Run，旧额度设置已删除；已失败或停止的任务仍通过普通消息创建新Run继续，受理不明必须先确认。

当前新冻结请求使用工具 schema v4；已有 v3 及更早请求按原冻结协议重放。写工具不含 `request_message_id/request_hash` 等句式授权字段，主体、目标、版本与服务端可信 Actor 校验保留。`load_skill` 参数为 `name/content_version/purpose`；`read_resource` 参数为目录 `ref_id/purpose` 及可选 `detail/crop/offset/limit`；`read_skill_resource` 使用 `activation_id/path/offset/limit/purpose` 及可选图片 detail／crop。方法包仅支持文本和图片资源。schema 的唯一来源为 `agent/tools/registry.py`，客户端不可构造任意工具历史。

基础工具常驻，`tool_catalog` 列可用能力组、用途及启用状态。模型通过 `enable_tool_group(group)` 启用 `standard_write/canvas_write/media/memory_write/image_adoption`，下一决策追加该组 schema；仍按任务模式、媒体开关及可信范围裁剪，不额外授予权限。`confirm_requirements` 确认服务端按用户原话生成的 draft（`keys`），可附有原文引用的 `additions`，不能自行删除或降低数量；引用更新用户消息并包含明确数量修订时，旧定义转为 superseded，新定义成为有效要求；`record_task_observation` 保存引用成功读取操作的观察或推断；`release_skill` 只释放自动方法，不移除手选方法。

需要验收的候选最终答复进入内部 Turn，由独立 Turn 的 `submit_completion_review` 结构化检查用户来源、实际操作、成果数量和答复引用；该检查不是业务工具调用。没有已确认要求且没有成功写操作时，普通讨论直接发布。验收 Turn 不继承执行器工具轨迹，而是接收服务端根据需求表重建的证据包与确定性检查结果，验收模型优先使用本人另一个文本模型。发布前另有确定性守卫：有成功写操作却没有任何已确认 `write` 要求时拒绝发布（`agent_requirements_unconfirmed`），未覆盖的成果类别自动补 `server_derived` 要求。监督请求暂存流式文本，工具旁白在结算时发布，需要验收的最终回复通过检查后发布；缺项返回原 Agent 继续。停滞按当前已应用输入版本的完整滑动窗口判定：不足窗口不累计空转，完整窗口内无新证据连续两个窗口以 `agent_progress_stalled` 暂停；同组完成缺项连续 6 次未解决以 `agent_completion_stalled` 暂停。未结算生成等待和编排类工具不触发空转暂停。暂停后普通消息可继续。

完成检查 v2 的已有要求只提交 `checks[].key/satisfied/evidence_operation_ids/answer_quote/reason`，服务端复用已登记定义；新增遗漏要求放入 `additional_requirements` 并提供真实用户来源。要求类型中的 `observation/contract` 分别核对有来源观察笔记和已登记要求，与 `write` 的业务成果分开计数。旧 v1 冻结检查仍可按原协议恢复。

内部任务 frame 的 `requirement_sources` 提供有配额的用户原文、消息 ID、seq 和截断状态，供 L4 压缩后的来源引用；不把摘要文本当作原文。来源遗忘后不再注入，缺失原文仍使用现有历史读取工具。

选入主体的 `read_image_content` 需要 `subject_key/group_id/item_id/media_id/purpose`，从 `read_image_group` 图位的 `read_content_args` 复制身份。新工具结果增加 `receipt_operation_id` 标记当前操作，不能当作原保存批次。`read_task_results(operation_id)` 必须引用 `result_sources` 中的成功保存 ID，正文为 `results[].content`；读取不创建成果引用。当前仍选入、由本任务更新的素材／分镜也能回读其保存快照。`describe_creation_target` 增加可选 `result_before_id/result_limit`（默认 10，最多 20），返回分页 `result_sources.items/next_result_before_id`，不读取正文。

工具正文只保存在 Operation，运行检查点、ToolCall、pending results 和冻结请求以操作引用访问；媒体只在本次模型请求水合，持久化历史无像素编码。压缩独立保留活动 Skill 的调用／结果对。纯讨论重答仍只读、原位替换，不带入未来历史。


</details>

短剧和画布共用 `/api/v1/assistant`。当前入口使用本人项目会话（`scope_version=3`、绑定 `project_id`）、逻辑任务与可恢复的执行尝试；同项目切阶段不更换会话，跨项目分别读取。`/global` 保留为兼容路径前缀，历史未绑定项目的 V3 不自动回填或并入项目。V3 已开放目标说明、主动主体读取、操作回执、本任务成果读取、四个只读记忆工具、四个显式记忆写工具、三个 Skill 工具、有界标准／画布结构批次、标准图片组冻结目录与主图设置，以及标准素材／分镜图片、普通／原生有声分镜视频、角色音色、旧声音文档台词配音和画布图片／视频／音频批次生成与完整结算。多批次反序撤销、Skill 广义语义消歧及真实模型验收仍在实施。工具的自动测试不代表真实模型或媒体供应商验收。进度与证据见[实施记录](../plans/2026-10/2026-10-21-AI创作助手实施与验证记录.md)。

所有接口注入可信 Actor，禁止客户端指定 owner 或系统 Session。会话、消息、任务、操作、附件、模型和记忆仅本人可见；作品须另行校验所有权。数据库 ID、行版本、内容版本及控制水位使用十进制字符串；事件 seq/cursor、分页和消息位置使用数值。JSON 拒绝未声明字段，写请求沿用 Cookie、Origin 和 CSRF 校验。

## 问题与生成等待

`RunRead.wait_summary` 按真实未消费等待提供 `pending_questions`、`media_batches`、`generation_tasks`、`since`、`elapsed_seconds` 和安全 `message`，无等待时为 null；父级状态枚举不代替混合等待计数。排队项的 `waiting_reason` 说明前序任务目标，`blocking_run_id`／`blocking_task_id` 指向实际阻塞项，ID仍为十进制字符串。等待不强制过期；可回答问题、等待媒体或通过原任务停止入口结束等待。

`runtime__ask_user` 只在缺少必要信息或选择时创建结构化问题；`runtime__wait_generation {generation_ids}` 等待本次范围内已受理的原生媒体任务。提交立即返回身份，普通工具可继续执行；等待不再次提交。等待多个任务时全部进入 succeeded／failed／cancelled 才恢复，结果保留各项成功引用及失败码，由主模型判断后续动作。

全部可执行分支退出后，有未答问题则 Run／Task 为 `waiting_input`，只有生成等待时 Run 为 `waiting_generation`、Task 为 `waiting_media`；其他分支仍执行时保持 `running`。Operation 分别为 `waiting_input`／`waiting_media`，ToolCall 分别为 `waiting_input`／`waiting_generation`。两者复用 Operation.wait_state 和真实 MySQL 图持久 interrupt；最终结果从数据库读取，不信任通知 payload。每次恢复按 interrupt id 定向，沿原 Run、scope、图线程及预算继续。重复通知和迟到完成不复活终态 Run。

| 方法 | 路径（相对 `/api/v1`） | 契约 |
| --- | --- | --- |
| POST | `/assistant/operations/{operation_id}/answer` | Cookie、同源 Origin、X-CSRF-Token 和 Idempotency-Key 必填；返回 `{operation_id,answer_message_id,run_id,cursor}` |
| GET | `/assistant/global/conversations/{id}/state` | `pending_questions` 为当前快照任务内的问题列表，包括待答、已答、不回答和取消事实 |

答案正文为 `{question_version,outcome,values,additional_text?}`。question_version 使用十进制字符串，outcome 为 answered／skipped，values 为字段 key 到答案的对象，additional_text 最多8000字符且默认为空。JSON 拒绝额外字段，客户端不提交 scope、回答者、interrupt id 或 ready。服务端用已保存的问题校验未知字段、required、类型、长度及选项。

问题为 `{title,question,fields}`：标题1–100字符，问题1–4000字符，fields为1–12项；字段 key 匹配 `[A-Za-z][A-Za-z0-9_]{0,63}` 且互不重复，label为1–100字符，placeholder可空且最多200字符，required默认false。title、question、label和选项标签不可纯空白。

| 字段 type | 值与边界 |
| --- | --- |
| single_select | 一个选项 value 或“其他”的非空自定义字符串，最多8000字符 |
| multi_select | 不重复的选项 value 列表，可额外包含一个非空自定义字符串；每项最多8000字符 |

每题必须提供2–4项 `{value,label,recommended,description?}`，value、label均1–100字符且不可纯空白，value互不重复；description可空且最多200字符。recommended是布尔值，单选恰好一项推荐，多选至少一项推荐。Agent不生成“其他”候选，界面统一追加，选中后才展开输入框；自定义内容直接写入原values，不使用特殊哨兵。answered时required字段不能缺失、null、空白或空列表。关闭待答问题表示明确不回答：提交 skipped、空 values 和空 additional_text，保存用户决定并恢复原 Run，不填充必答字段，不表示同意。新界面不提供整组补充输入，additional_text提交空串。

验权后先重放已成功受理的相同答案，再判断待答、版本及 Run 状态；同答案换键也返回原回执，Run后来完成或停止不影响重放。不同答案、旧问题版本、已停止或已解决的未答问题返回409；越账号404，字段无效422。答案保存一条role=user、kind=tool_answer的真实消息，正文为“问题标签：选项标签／自定义回答”的自然语言，结构化values保存在等待状态与工具结果中；消息含回答人及答案来源，不创建TaskInput或第二Run。工具结果携带answer_message_id／source_message_ids，遗忘后历史审计保留，正文和摘要资格撤回。

pending_questions每项包含operation_id、run_id、scope_id、parent_tool_call_id、question_version、request、status、can_answer、answer_message_id、answered_at；status为pending／answered／skipped／cancelled，parent_tool_call_id标明子范围来源。仅can_answer=true时request包含题目，其余返回null。主／子问题共用输入框上方的Dock，位于聊天滚动区外；一组多题可前后切换，一次提交，多个并行问题组可切换且分别保稿。成功或核对到已处理后面板隐藏，刷新不重现；未知保留原体和幂等键，409保稿，不以快照缺项判定成功。question.requested、question.answered、wait.requested、wait.ready及message.created事件反映事实。停止把未完成等待Operation结算为failed／agent_cancelled，ToolCall为cancelled，拒绝迟到新答案。肯定答案不会自动采用剧本建议，仍须调用真实采用接口并核对作品版本。

## 时间线与可见性

`item_seq` 仍供持久消息与操作分页使用，但助手时间线以会话级 `AgentEvent.seq` 排序。消息文本段锚定其 AgentTurn 首个 delta 的事件序号；工具活动锚定 operation 开始事件，结果保存终态事件序号。历史回复只有在流式 delta 连续且与持久正文一致时恢复段位置，否则显示完整消息并使用可确认的事件位置，不从时间戳或小数偏移猜测交错顺序。

| 字段 | 位置 | 含义 |
| --- | --- | --- |
| `event_seq` | 消息与活动投影 | 会话级 `AgentEvent.seq`；正文段锚定首个连续 delta，活动锚定开始事件，结果保留终态事件。它是跨实体展示排序依据 |
| `item_seq` | 消息与操作 | 写入时的兼容展示序号；助手内容段不再用它与时间戳猜测交错顺序 |
| `kind` | 消息 | `reply` 正式回复、`narration` 工具前的过程叙述、`notice` 失败或迟到候选提示、`tool_answer` 定向问题的真实用户答案 |
| `trace_visibility` | ToolSpec、操作与轨迹块 | `ToolTraceVisibility.VISIBLE` 进入过程段；`HIDDEN` 只省略过程段，执行、后端状态、事件游标与成果仍保留 |
| `label` | 操作 | 面向用户的一行文案，前端不再维护工具名映射 |

可见性由后端 `ToolTraceVisibility` 枚举和工具注册配置单点决定。内部方法检索、记忆读写、读回执及读生成策略配置为 `HIDDEN`；其他工具显式或默认 `VISIBLE`，未配置与未知工具均可见。显隐仅作用于前端过程投影；工具仍执行，AgentOperation、AgentEvent、工具结果关联及 SSE 水位均照常保存。前端不再展示创作成果卡和定位链接；业务成果仍保存，供工作台同步和 Agent 使用。前端按 Run/AgentTurn 将消息文本段与活动段按 `event_seq` 排列，工具开始时固定位置，结果和状态原位更新。正在流式输出、执行活动或等待关联生成任务时过程组展开且不能收起；全部结束后默认折叠，历史回复默认折叠。普通工具行显示结构化动作、对象、必要业务摘要、状态及脱敏错误；不显示原始参数、JSON、版本、私有路径和耗时。只有本身带步骤的 sandbox 活动可展开执行输出。

## 上下文与用量

系统提示只保留稳定策略文本，本轮状态（授权、技能、历史、回执、待审计划）作为用户消息下发，续段仅在状态变化时重发，以保持可缓存前缀。`run.usage` 在供应商返回时包含 `cached_tokens`（chat 取 `prompt_tokens_details.cached_tokens`，responses 取 `input_tokens_details.cached_tokens`）；未上报时不出现该字段，不能当作命中数为 0。

模型声明的最大输出量是上限，不会吃掉固定输入、工具和安全预留。放不下固定输入时先按实际请求缩减输出；若为主回复保留 1024 token 后仍放不下，返回 `agent_context_budget_exhausted`，不发送该模型调用。16K 窗口不保证能装下完整工具目录和固定输入。

## 停止与补充要求

> 2026-10-30：本节旧引擎／逐轮 Harness 描述保留历史；当前停止、输入水位、scope Skill 与成果续接以上方“正式图运行与停止恢复”为准。

`POST /tasks/{id}/control` 的语义按引擎与任务冻结策略区分：

| 请求 | Harness（`agent_policy.stop=boundary.v1`） | 旧引擎冻结任务 |
| --- | --- | --- |
| `{kind:'stop'}` | 放行：无在途段时立即结束；模型段进行中只置取消标记，段结束后把已流出文本落成 `narration` 并补 `run.interrupted`，Run 以 `cancelled` + `agent_stopped` 结束；工具执行中仍等当前工具结束 | 同左（历史行为） |
| `{kind:'redirect', content}` | 拒绝，`assistant_redirect_unavailable`；改向改为发送普通补充消息，在下一工具边界应用 | 写入新输入版本，同一任务内下一段生效 |
| `{kind:'resume', expected_control_seq}` | 拒绝，`assistant_resume_unavailable`；暂停或停止后直接发送消息，在原 Task 下创建新 Run | 复制原 Run 的模型快照继续 |

`TaskRead.interruptions` 分别给出 `{stop,redirect,resume}` 能力，前端据此显示按钮；`interruptions_supported` 保留为 `stop` 的兼容投影。停止后已生成的候选与文本都保留；`run.interrupted` 只表示本次运行被中断，不代表失败，可以继续发送新要求。

## 全局会话、逻辑任务与恢复

> 2026-10-30：本节旧引擎／逐轮 Harness 描述保留历史；当前停止、输入水位、scope Skill 与成果续接以上方“正式图运行与停止恢复”为准。

下表路径相对于 `/assistant`。

| 方法 | 路径 | 请求或响应 |
| --- | --- | --- |
| GET | `/status` | `enabled/schema_ready`，不调用模型 |
| GET / POST | `/global/conversations` | GET 按本人分页，支持 `project_id/query` 并校验项目所有权；POST `{title?,project_id?}`，前端必传当前项目，必带 `Idempotency-Key`；省略项目保留旧账号会话兼容，不接受 archived |
| GET / PATCH | `/global/conversations/{id}` | 详情包含可空 `project_id`；PATCH `{row_version,title}`，不允许改绑项目 |
| GET | `/global/history` | 本人 V0/V1/V2 历史分页，支持 `project_id` 过滤，前端只读，不继承旧授权 |
| GET | `/global/conversations/{id}/deletion-memory` | 内部兼容的相关记忆预览，当前前端不调用，见下文 |
| DELETE | `/global/conversations/{id}` | 稳定幂等删除，见下文；返回实际 deleting/deleted 状态 |
| GET / POST | `/global/conversations/{id}/messages` | 分页历史；发送必带幂等键，返回 `message/task/run/cursor` |
| GET | `/global/conversations/{id}/messages/receipt` | 原 `Idempotency-Key` 必填；同一会话下返回已持久化的用户消息或 `null`；`Cache-Control: no-store` |
| GET | `/global/conversations/{id}/messages/{mid}/revision-eligibility` | 核对纯讨论是否可修订，返回 `allowed/code/reason/row_version/current_content` |
| POST | `/global/conversations/{id}/messages/{mid}/revisions` | `{kind:'edit',row_version,content}` 或 `{kind:'regenerate',row_version}`；必带原 `Idempotency-Key`，返回 `message/task/run/cursor` |
| GET | `/global/conversations/{id}/messages/{mid}/revisions` | `offset/limit` 分页读取不可变的修订前正文、版本及来源／运行身份 |
| GET | `/global/conversations/{id}/state` | 一致快照，含任务、运行、操作、输入应用水位与 `snapshot_cursor/resume_cursor`；支持 `before_task_id/limit` |
| GET | `/global/conversations/{id}/runtime` | 运行兼容投影 |
| GET | `/global/conversations/{id}/events` | SSE，支持 cursor/Last-Event-ID；断线恢复不等于重新发送 |
| POST | `/tasks/{id}/control` | `{kind:'stop',queued_run_id?}`，必带幂等键。无 `queued_run_id` 停止当前任务；有则只取消指定的排队 Run，若已不在队列，返回 `409 assistant_queue_changed`，不会改成停止运行中的任务。 |
| GET | `/tasks/{id}/operations` | `after_id/limit` 分页，返回 `has_more/next_after_id/snapshot_cursor` |
| GET | `/tasks/{id}/subjects` | 当前或待生效引用的版本、校验值及可用性；返回输入水位、pending 和目录，不返回正文 |
| GET | `/tasks/{id}/attachments` | 当前或待生效任务附件；返回 `task_id/input_revision/applied_input_revision/pending/items`，每项只有 `id/kind/name/checksum_sha256/available`，无正文或媒体 URL |
| GET | `/subjects` | 必带 project_id/kind；query/offset/limit 分页读取可选主体的身份、名称、归属与版本，不读正文 |
| POST | `/subjects/metadata` | `{subjects:[主体引用]}`，只核对元数据，返回当前版本和校验值；不授予读取／写入权限，不调用模型 |
| GET | `/operations/{id}` | 本人操作及真实结果详情，不返回供应商原始请求／回执 |
| POST | `/operations/{id}/answer` | 定向问题答案，Cookie／CSRF／幂等键及字段见“问题与生成等待” |

`state` 默认取最近 20 个任务、50 条消息及最多 200 个操作，使用分页补齐，不能将有界快照当成全部历史。轨迹由操作账本和类型化事件生成，不根据回复文本猜测执行。

发送响应丢失后，可用原幂等键只读核对：权限与会话历史一致，不锁行、不创建任务、不触发执行。命中时合并单条消息并刷新快照；`null` 仅表示本次读取还未看到入库，不是拒绝凭证，不能换键补发或自动重发。用户明确继续提交时沿用原请求体和原键。`MessageRead.send_receipt` 是按会话与原请求派生的公开匹配标识，用于让待确认消息与 POST 回执或快照合并；不是原始幂等键，也不是一致快照游标。

停止、失败或服务中断时保留已显示的正文，最后一段的 `interruption_reason` 区分 `stopped`、`failed`、`server_interrupted`；普通回复和已正常结束的旁白没有该标记。Run 快照与 SSE 终态中的 `error.message` 为面向用户的说明，不含供应商原始文案。

首次从快照的 `resume_cursor` 订阅，保留活动回复尚未持久成消息的 delta；轨迹按实际返回实体的快照覆盖水位和版本去重。正文流式片段以 `turn_id` 和 UTF-8 byte `offset` 合并，`message.created/message.updated` 携带精确文本段；相同正文片段完成持久化后替换在途片段，避免重复或跳位。普通断线从已消费游标继续，不发送新消息或重做工具。V3 游标超出当前水位、缺少连续事件或末尾缺失时返回 `agent_event_resync_required`（首次读取为 HTTP 409，已开始流为 `event: resync`）；客户端保留已显示正文及已结算轨迹，重新读取一致快照并从其恢复游标补流，按轮次及字节位置合并重放。前端发现序号缺口同样重新同步。

流中的暂时数据库等故障发送 `event: retry` 后关闭连接，客户端保留私人历史并按退避重连；只有认证／权限／会话访问终止或功能关闭才发送 `event: access-ended`，清空私人状态并停止自动重连。收到删除事件也立即结束访问。迟到快照不能覆盖更新水位、控制回执或访问终止状态；历史任务分页按实体版本合并，保留当前较高水位，不能因旧分页水位丢弃整页。

同会话串行执行；运行中普通新消息补充当前逻辑任务，显式 `new_task=true` 才创建独立排队任务。Harness 停止／暂停后普通消息直接续跑；旧引擎停止／暂停后补充仍保留，只有明确 resume 才恢复。resume 必须携带读取到的 `expected_control_seq`，可附 `message_id` 复用本任务已受理的用户输入，不追加“继续任务”消息；该字段只允许用于 resume，且不得与 content 同传，跨任务或非用户输入返回 404。省略字段保留旧调用行为及原幂等哈希。旧引擎前端在停止后发送新要求，先持久化消息，再携带该消息 ID 与发起时的停止水位继续；受理不明分别核对原消息和原控制请求，不越过后续新停止。新 attempt 继续原逻辑任务，不重做完成操作。stop/redirect/delete 先持久记录待生效请求，当前已开始工具完整结算后才生效，未开始的旧工具不得领取。媒体批次须等全部项生成及回填结果明确；受理不明保持核实及控制屏障，不把拿到任务 ID 当成完成。

## 明确选择的批次撤销

`GET /operations/{id}/undo-preview` 返回 `operation_id/preview_hash/items/receipts`。每项包含稳定 `key/kind/id/name/allowed/reason/requires`；读取预览不执行撤销。`POST /operations/{id}/undo` 必带原 `Idempotency-Key`，正文为 `{preview_hash,selected_keys}`，201 返回独立撤销回执。同键同体返回原回执，同键异体拒绝；受理不明保持原请求与选择，不能换键。

执行以会话、任务、操作与作品锁重新核对整份预览。预览过期返回 `assistant_undo_stale`，保护项返回 `assistant_undo_conflict`，未明确选择依赖项返回 `assistant_undo_dependencies`；这些情况均不部分执行。用户明确选中的安全子集在一个事务内逆向；行版本前进，不恢复旧版本号。原工具回执和生成费用保留，停止／改向不自动撤销。

当前接入原生 `apply_standard_patch` 的字段与集合修改、`apply_canvas_patch` 的节点和连线、`set_image_group_primary` 的主图，以及 `submit_generation_batch` 实际已采用的图片、视频、角色音色、台词配音和画布媒体绑定。标准批次按字段差异与依赖选择逆操作，核对当前行／集合版本，后续人工修改不被覆盖；旧结构化回执缺少原生差异证明时不可撤销。保留路径使用原操作的实际目标身份，检查当前对象、版本、媒体、活动 Run 与原生任务；旧回执缺少必要采用快照时拒绝，不扩大普通查询权限。

画布保守核对整份共享图版本，并校验选中节点的私人参数版本、连线顺序及依赖；后续图修改、引用、环或容量冲突均受保护。只合并选中差异，经原生保存服务写入，保留无关节点、视口和私人根数据；旧连线回执缺少恢复顺序时拒绝。声音文本及配音核对声音／成片双版本和时间线，保护后来媒体与多轨引用，只恢复选中行及其配音轨道。同一原操作可分次明确撤销安全子集，后续预览沿已保存的逆向版本链核对；不同操作之间的反序依赖撤销仍待专项验证。

媒体回退保留生成文件、候选和原回执，不退生成费用。图片恢复原绑定、当前图片组和主图；角色首次音色撤销保留空绑定版本行，后续采用必须使用递增的新版本。画布未实际绑定的项不能回退。已完整结算为 `failed/conflict` 的媒体批次也可预览其中有采用证明的安全项，原失败状态保持不变；受理不明或仍在执行的批次不能撤销。旧回执缺少采用／轨道快照时拒绝。

短剧工作台保留的图视频回执使用原 `workspace_id / episode_id / shot_id` 和镜头真实行版本；工作台资产使用 `workspace_id / asset_id` 和资产行版本。镜头采用记录 `assistant_shot_transition` 的 `before_row_version / after_row_version`，不生成项目级分镜差异，也不推进分集集合版本。归档、丢弃、删除分集或目标后，成功原始媒体仍保存，但拒绝采用和撤销，不改投当前页面或新工作台。

保留的声音历史、采用与撤销沿原 `sound_binding.assembly_id` 解析真实 Project／Workspace，并冻结 `workspace_id`；`line_id` 仅在该声音文档内唯一。A／B 即使台词 ID 相同，也不互相替代。旧回执缺少归属证明时不可采用或撤销；历史仍保留原始内容，不从当前工作台补猜目标。

图片只经原图片组／图位采用，视频只经原视频历史选择或撤下。保留的助手图片生成先建历史组，成功采用时才同步切换当前组和主图。后续图位保存仅在采用证明仍匹配时延续证明；人工改动保持冲突。撤销切回原选择或撤下当前槽，保留新组的主图选择、图位和文件，不用历史快照覆盖组内选择或无条件递增其版本。

操作快照、分页与详情增加独立 `undo_receipts`；`operation.undo.completed` 携带 `receipt` 和真实逆向结果引用。客户端按回执身份去重，并在旧分页／终态事件重放时保留较新的撤销状态。助手会话不再提供批次撤销入口。模型上下文与 `read_operation_receipt` 同样附真实撤销回执，不能把历史创建结果当成仍存在的成果。

## 纯讨论历史编辑与重新回答

仅 V3 用户讨论消息可修订；不创建分支。编辑推进原用户消息版本，重答保留用户原文；使用原逻辑任务的新 attempt，成功后原位替换原回复 ID／seq 并推进版本，失败保留旧回复。历史消息读取包含十进制字符串 `row_version`，旧分页不能覆盖较新正文。

服务端以会话锁串行核对版本、活动运行、待处理输入／控制及依赖。自己或后续已执行工具、已保存有效记忆的来源不可改写，应发送新消息纠正；读取工具也算已执行。无法证明后续工具没有通过摘要间接依赖早期讨论，因此采用保守保护。修订前快照包含正文、版本、引用及成果，不能由客户端任意更新。

重答只使用原消息、原讨论之前的有限历史、原任务仍有效附件和冻结手动方法，不装入后来消息、旧回复或后来模型历史；所有工具禁用。停止后明确继续保持只读重答边界，补充／改向不能将其扩成业务执行。修订使本会话旧摘要及在途摘要／抽取失效，来源哈希包含消息版本，迟到输出不得重新发布旧事实。

本机修订草稿按账号／会话隔离。受理不明跨刷新保留原正文、版本和幂等键，仅用原请求核对；409 保留草稿，先读取当前消息，再明确采用新版本才可发送。损坏记录须明确清除。修订记录随会话删除清除，作品成果保留。前端历史操作当前接入短剧工作台，共享画布保持原交互边界。

## 任务创作方法与资料

同scope同轮并行加载按合并活动集核对最多8个／8000正文估算tokens；手选优先，Agent不能自动释放manual。既有工具错误 `assistant_skill_budget.details` 提供 `active_count`、`max_active`、`body_tokens`、`max_body_tokens`、`requested_body_tokens` 和 `releasable:[{activation_id,source:'auto',body_tokens}]`，报告的是实际已提交用量。mode／policy变化时先失活不兼容方法并撤回正文及派生完整组，内部当前激活投影可携issue供模型纠正；不新增HTTP参数或终态协议。缺档／非法正文保持稳定错误码及安全身份日志。

> 2026-10-30：本节旧引擎／逐轮 Harness 描述保留历史；当前停止、输入水位、scope Skill 与成果续接以上方“正式图运行与停止恢复”为准。

V3 注册三个只读方法工具，与既有工具合计二十三项；它们不授予作品正文、写入、模型配置或媒体生成权限。

| 工具 | 参数与行为 |
| --- | --- |
| `search_skills` | `query` 最多 120 字符，`offset` 默认 0、最多 100000，`limit` 默认 12、最多 20；分页返回本人启用、允许自动、兼容当前目标且未被手动移除的方法摘要与 `total/next_offset`，无正文或资源目录 |
| `load_skill` | 使用搜索实际返回的 `skill_id/content_version`，可填最多 240 字符的 `purpose`；重新校验当前设置及版本、任务模式和必需工具，成功后返回 `activation_id`、冻结指令及资料 manifest |
| `read_skill_resource` | 使用本任务活动 `activation_id`、manifest 相对 `path`，`offset` 默认 0，`limit` 默认及最多 4000 字符；返回片段、checksum、范围及 `next_offset`，不接受 URL 或存储地址 |

手动选择在输入边界生效，覆盖完整逻辑任务；普通补充保留，显式选择空列表移除手动方法，自动加载不能加回已移除项。Harness 最多八个活动方法、正文估算 8000 tokens，手动方法优先挤出自动补充；只保留最近 16 条失活记录及活动记录，累计激活不设次数上限，原回执归档完整历史。`release_skill` 可释放自动方法，再加载复用仍有效的原正文回执；手选方法只能由用户移除。旧引擎仍沿用正文 128 KiB、每任务最多 32 条激活记录的旧配额。已读资料片段累计 32 KiB，同片段重复读取不重复计入。缺少任务必需能力时保留固定身份并显示原因，不装入方法正文。方法及资料不能触发脚本、表达式、链接或未获准工具。

输入请求省略 `skills` 表示保留原选择；显式 `skills:[]` 表示清空。前端草稿保存这一区别，刷新后仍能发送空选择。原任务仍选用的精确冻结版本可与新增方法一同发送，即使该旧版已更新、停用或从个人目录删除；新选择仍按当前目录、个人设置与版本校验，已明确移除的旧版不能借历史绕过停用。待应用选择同样参与判断，切换任务不继承未发送的方法变更。受理不明的重试使用原请求体及原幂等键。

轻量选择器由模型旁 Skill 图标打开锚定列表，搜索全部内置／个人方法，每次加载 50 项并支持加载更多，多选直接生效，最多 8 项，无选择弹框。展示不可用原因与当前手动冻结版本；旧版与目录新版分别呈现，点“改用 vN”才升级。输入 `/` 的建议项携带真实 ID／版本，为同名项展示来源和身份；Enter 只确认选择并在输入框内显示可移除的高亮块，“浏览全部 Skill”打开同一列表。`#` 是普通文字，纯文本名称不构成身份绑定。维护入口统一到 `/skills`，只接受导入与只读浏览，选择列表不承载管理表单。自由文本的广义语义消歧仍待实现与真实模型验收。

自动激活须先在本任务成功搜索过该版本。目录更新导致版本过期、停用或删除后首次激活会失败；Skill 不再保存自动／手动触发偏好；已激活的任务仍可读取原指令和原资料，模型不能通过重新搜索自动切换到新版本。用户明确重新选择的新版本在工具边界应用。停止／恢复、Worker 接管及历史压缩从持久激活重新装配，事务外资源读取完成后重新验证执行代次、租约、任务和 manifest，旧 Worker 的结果不得写回。

任务和操作快照增加 `skill_activations`：每项有 `activation_id/skill_id/name/content_version/package_checksum/source/purpose/active/plan_revision/created_at/issue`。`source` 为 `manual/auto`；`issue` 非空表示当前缺少能力。任务包含激活历史；操作只记录领取时实际可用的方法版本，后来的改向不改写旧步骤。字段不含正文、资料内容或存储位置；正文仅在按权限读取的工具结果中返回。`step.started/step.finished` 携带同名方法摘要，ThoughtChain 展示来源、固定版本、用途、资料路径和参与步骤。

## 助手能力与媒体策略

配置 → AI 创作助手 → 通用设置使用「工作台操作」父开关，开启后显示一颗「允许生成图片、视频、音频」开关。关闭工作台操作后仍允许读取用户主动引用的资料并分析，但禁止修改工作台及生成媒体。媒体开关隐藏时保留偏好；MCP 使用令牌自身的独立授权，不读取内置助手开关。

内部只读 `get_generation_policy` 返回 `workbench_enabled/long_term_memory_enabled/media_generation_enabled/settings_version/configured_media/available_media`；其中媒体开启状态为工作台与媒体偏好的有效合取，`available_media` 还要求本人已配置启用的相应模型。该工具不是 HTTP 设置接口，也不能修改开关。短剧工作台与画布继续受各自模型能力、真实执行目标及用户授权范围限制。

每项工具通过 `ToolSpec.required_capability` 声明所需能力；目录投影、真实工具执行、业务受理与最终供应商外发共用能力判断，覆盖主助手、子任务和间接调用。设置版本在模型发送前变化时重装尚未发送的输入，不增加真实调用次数。关闭权限后阻止未外发请求；已经外发的请求仍沿原收据查询、归档与结算。自动采用单独复核 `workbench_write`：只关闭媒体生成不影响已发产物采用，关闭工作台则仅保存候选，画布私人产物照常交付。MCP 在受理、外发及自动采用时检查来源令牌有效性和对应工具权限，已外发后撤销不阻止归档，但不再自动修改工作台。已合法采用的事实与审计保留；用户手动采用不读取助手开关。

助手三页均静默自动保存，不显示保存、放弃修改或正常「已保存」。异常通过统一反馈入口核对与重试，ID 和版本始终保留字符串精度。

## 标准图片批次生成

短剧工作台助手支持素材图、分镜图和分镜视频。普通图片工具先用 `save_generation_settings` 保存本人目标的模型、prompt、参考图和图片设置，再将回执的 `settings_version` 传给 `submit_generation_batch`：

```json
{
  "project_id": "123",
  "requests": [{
    "target_kind": "asset",
    "target_id": "456",
    "expected_settings_version": "2"
  }]
}
```

分镜使用 `target_kind:"shot"`。请求不接受 inline prompt、model、count、refs 或目标 row_version；服务端按本人、真实目标和图片用途读取现有设置，校验 `expected_settings_version` 对应 `draft_version`，内部复用 `draft_id/draft_version` 与原生 `freeze_for_generation`，冻结设置和真实创作内容。保存版本 `row_version` 与内容版本 `settings_version` 不可混用。目标仍须位于本次工作台、分集及授权范围内。

前端点击生成先完成对象和本人设置的自动保存，再走相同原生受理核心；无须先改名或手动保存。默认“未命名资产／未命名分镜”不进入提示词回退；没有实际 prompt、主体内容或参考图时返回 `image_content_required`，不创建付费任务。缺模型要求选择可用模型；缺设置或设置变化分别返回 `generation_settings_required`、`generation_settings_conflict`。

提交立即返回 `items:[{generation_id,target_kind,target_id,count,status:"submitted"}]`。同一业务受理身份及参数重放返回原任务，不重复提交。`get_generation_status` 使用 `{project_id,generation_ids}`；`wait_generation` 使用 `{generation_ids}`，直接沿用提交回执中的 ID。等待状态也持久化 `generation_ids`，中断恢复继续查询原受理记录，不换键重发。`needs_review` 表示原请求待核实，`settled=false`，不能当成失败重提。 图片任务结束时，`result_refs` 提供图片组、已保存张数和是否已设为主图；部分输出或原请求待核实不会被显示为全部完成。

状态包含原生 `generation_status` 和交付 `status`：`submitted/running/candidate_available/adopted/adoption_conflict/partial/failed/cancelled/needs_review`。`result_refs` 携带真实项目、工作台、分集、目标、图片组、图位、媒体及输出序号。归档完成不等于采用；当前绑定仍与采用快照一致才返回 `adopted`。人工修改后保留候选并报告 `adoption_conflict`，不会占用新版本。`partial` 不表示全部生成成功；各结果引用分别标记是否已采用。

`get_generation_policy.available_media` 同时检查本人开关、启用模型和执行场景：短剧工作台只含 image，画布保留其已配置的 image/video/audio。图片批次面板同样要求本人已保存设置，显式批次模型、张数、比例和分辨率会同步进入有效冻结快照；视频批次沿用原生协议。

## 标准分镜视频

普通助手通过 `submit_generation_batch` 的 `shot_video` 受理，每镜一条。须核对当前工作台、分集、显式选择的分镜及参考、分镜和模型版本；标准端不通过此工具提交音色或台词任务。导演工作流使用下述用户确认入口，结果只进入候选历史，不自动选择。

## 标准工作台：创作词块与受限写回

标准写作侧栏用现有的 `POST /assistant/global/conversations/{id}/messages`，带 `creative:true`、最终 `content` 和原发送幂等键。`subject_selection` 是本条固定词块的完整集合；没有词块时传空 `subjects` 和 `retain_keys`。`active_subject` 是页面焦点，只在没有更明确的引用时消解“本集／这里”，不继承到下一条消息。词块以项目、工作台、对象和可选 `field`（`source_text`、`logline`、`synopsis`、`global_outline`、`outline`、`script`、`description`）识别；正文选区另带 `selection:{start,end,text}`，位置为按 Unicode 码点计的半开区间。工作台先保存，再解析最新版本；选区不匹配时不猜测替换位置。

分集数与已有规格冲突时，回复包含 `references:[{type:"count_confirmation",request_id}]`。确认按钮通过原消息接口提交新创作任务，携带 `count_decision:{request_id,choice:"apply"|"keep"}`；`content` 只作显示，不解析确认口令。仅当前会话最新的确认有效，调整前重新核对工作台版本。服务端已确定的回复直接落库，不调用主模型。主体提取必须提交候选回执；没有新主体时提交空列表，不写主体库。

对话 `/state` 快照同时返回 `title` 和 `conversation_version`，首屏及断线重建不必再请求会话详情。

Worker 根据最终委托决定讨论、写作、主体候选或导演交接；点建议无请求。决策保存在当前 Run 的 `creative_binding`，不改原始任务输入快照。写入仍走 `workbench__apply_standard_patch`，服务端逐项核对字段、对象、版本及选区；混入越界动作整批回滚，读取参考不增加写权限。 无显式选区时，点名修改正文片段也须先定位并绑定实际原文，定位不准则询问。收到写入回执才算保存。明确要求整体重写已有分集正文时，旧稿归档和新稿保存同事务完成，不另设“采用”。只点评、选区修改和首次起草不生成整集重写归档。

`GET /assistant/operations/{operation_id}` 对普通文字变更提供 `result.text_changes`（实际 `kind/id/field/before/after`）；整集重写用 `result_refs[].creative_change.archive_id`，再通过 `GET /projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/script-revisions/{revision_id}` 查看原稿。撤销沿用操作预览和选择接口；正文随后被手改时不得覆盖。分集摘要 `has_storyboard` 包括已保存但尚未建镜的拍摄计划，以及原生未删除的分镜。

主体提取只产生带原文出处的候选。`POST /assistant/operations/{operation_id}/adopt-subjects` 接收 `{selected:[候选索引]}`，只创建所选主体，返回 `selected` 与 `workbench_change`；同一选择重试返回原回执，不创建资产或媒体。首页短剧提交的 `source_text` 是独立想法原文，`prompt` 是正式委托；`format_explicit` / `count_explicit` 区分手选规格与默认值。遇到冲突先列出实际影响再等待用户选择，不主动删除或重排已有集。

## 导演工作流

标准助手的拆镜请求随创作消息进入同一个导演流程，不需要再点一次「导演执导」；普通提问不建或改计划。画布保留「导演执导」并显式发送 `director:true`、`new_task:true` 和当前 `execution_target`。省略 `skills` 使用内置默认拍法；显式指定时至多一项 `{id,content_version}`。标准目标没带分集时，受理事务内复用唯一分集或创建首集；多集须先指定。响应的 `task.execution_target` 是最终绑定。画布只绑定当前画布。剧本引用走既有 `subject_selection`，不启用旧 `script_reference`。

导演任务可用 `task_id` 续写；同时传 `director_edit:{shots:[{shot_id,revision}],prompts_only}` 才限制为显式选镜。普通任务不暴露导演提案工具；导演任务不向模型暴露工作台写入与媒体提交工具。

`GET /assistant/tasks/{task_id}/director` 返回拍摄计划、当前工作台的可用图片、模型能力、待审差异和逐镜结果；尚未提案时返回 `null`。未建镜的修改直接保存，`draft_undo` 记录最近一次可撤销修改；用 `POST /proposal` 发送 `{proposal_id:draft_undo.id,decision:"undo"}` 恢复。涉及已建镜时，`proposal.before` 是原值、`proposal.edits` 是拟议值，发送 `{proposal_id,decision:"apply"|"dismiss"}` 审阅；应用前核对工作台版本，任一冲突整批不写。`PATCH /shot` 保存一镜，`POST /build` 只建尚未绑定的分镜。`PATCH /scene` 接收 `{revision,reference_ids,direction}`。镜头可分别设置 `inherit_scene_references`、`first_frame_id`，普通参考不隐式作为首帧。

`POST /approve` 携带 `Idempotency-Key` 和 `{mode,scene_revision,steps}`。每步为 `{shot_id,revision,kind,model_id,model_revision}`；单镜重做可加 `redo_generation_id`。单批最多 16 镜，同镜同类至多一步。界面一次批准清单，使用 `mode:"automatic"`，并明确告知是否同时建立未绑定的分镜。默认只提交所选生成类型；只有明确添加关键帧图时，才让特定视频步骤的 `after_image_shot_id` 指向同批已批准的图片镜头。未批准的媒体类型不提交。有效普通参考、首帧、约束与模型版本均在受理边界复核；首帧与其他普通参考的组合不在导演入口放行。

`steps` 显示待提交、等首帧或被阻断；前置失败、待核实只影响依赖它的步骤。「停止未提交」调用 `POST /mode`（`{mode:"manual"}`），只撤仍未受理的步骤，已受理任务继续记录进度；批次提交完恢复手动。受理超时先用同一确认正文和原键核对，已受理则返回原确认，不用新键再提交。媒体结果按原生成 ID 查询，未知不是失败。

`adopted_video` 始终读取原生当前分镜视频或画布主版本，与本计划候选无关。连播只读取采用版与对应媒体时长，不修改剪辑稿；`POST /adopt` 才将所选 `generation_id` 设为该镜头当前版本，旧版留在历史。

## 画布媒体批次生成

同一 `submit_generation_batch` 工具接受“为已选图片节点生成两张图片”“为本任务视频节点生成视频”“为已选音频节点生成一段音频”等有界指令。节点引用来自当前仍选入的主体或本任务真实新建节点，不能借写入目标读取整图或邻居正文。每批最多 16 个明确目标；图片每目标 1–4 张，视频和音频每目标一段，缺省一个结果。

每项使用 `target_kind:"node"`、字符串 `target_id`、`media_kind`、`row_version`、`private_revision`、`model_config_id/model_version`、`count`、`prompt` 及可选 `reference_media_ids`。共享与私人版本分别核对，模型版本来自 `describe_creation_target.models`。沿用节点已保存的白名单设置；节点已有模型选择时不能暗中换模型。参考图必须明确选入或来自本任务完整结算的真实产物，音频不接受图片参考；不自动拼接邻居、原节点私人提示词或聊天正文。

生成参考不会使图片正文或原节点私人输入变为可读。受理时冻结真实来源身份，Worker 领取及最终供应商提交前再核对：来源节点／卡片删除、画布／作品归档或失权返回 `assistant_generation_reference_changed`，尚未外发才释放数量预占；已经外发继续保存原产物，不换身份重发。

准入、原生任务关联及助手账本同事务保存；原生归档、私人素材交付和稳定序号主输出回填全部完成后才结束工具。节点编辑、删除、任务替换或版本不足时保留成功产物并返回冲突，不重建节点、不覆盖新输入。`result_refs` 返回真实节点和画布键、共享／私人版本、媒体类型、数量及原任务 ID；来源失效显示 `source_unavailable`，不提供定位链接。原生任务不开放旁路重试，失败后的缺失项处理沿用原助手批次、明确继续和数量上限。

## 标准结构批次工具

`workbench__apply_standard_patch` 仅向标准作品助手及获准子任务开放，`effect=write`、`required_capability=workbench_write`，不向 MCP 暴露。入口为可信 `project_id/workspace_id` 和按顺序执行的 `actions`，限 1–50 项、合计 1 MiB；全部动作与回执同一事务提交，任一归属、权限或版本冲突整批回滚。

18 个动作沿用原生字段与服务：`save_workspace_settings/update_story_document`；`create_episode/update_episode/delete_episode/reorder_episodes`；`create_subject/update_subject`；`create_asset/update_asset/delete_asset`；`create_shot/update_shot/delete_shot/reorder_shots/set_shot_assets`；`save_generation_settings/clear_current_image`。新建对象使用批内唯一 `key`，后续以 `$key` 引用，不接受向前引用或异类引用。更新、删除、素材关联及清除当前图均核对对象 `row_version`；分集新增、删除、排序核对外层 `episodes_version`，镜头对应动作核对外层 `shots_version`。所有镜头动作必填外层 `episode_id`，关联素材须属于同一工作台。

`create_shot.values` 接受 `title/script/shot_size/details/duration_ms/asset_ids`；省略标题真实保存“未命名分镜”，3 秒使用 `duration_ms=3000`。`save_generation_settings` 接受 `purpose=asset_image/storyboard_image`、父对象引用 `object` 及原生 `UserCreationDraftSave` 类型的 `values`；首次 `row_version=null`，已有记录必须匹配。内容版本 `settings_version` 对应内部 `draft_version`，不能代替保存版本；图片张数仅 1/2/4，模型及参考媒体必须真实可用。图片 prompt 保存在本人生成设置，不写入 `Shot.script`。`clear_current_image` 仅解除当前采用，保留图片组与历史来源。

返回 `temporary_ids/collection_versions/result_refs/workbench_change`；对外摘要使用 snake_case 且不含正文，完整 before/after 留在内部回执。集合新增、排序仅接受可信整工作台范围或实际获准的分集容器；选入单个镜头不能扩大为全集创建／排序权限，子任务必须显式交接分集。`workbench__read_current_script/workbench__read_storyboard/runtime__propose_script_patch` 及旧批次协议继续退役，历史撤销仍不恢复旧写入口；声音与成片不属于这 18 个动作。

### Skill 到原生内容的交付

重做时先用 `update_plan.delivery` 锁定本轮交付，能沿用 ID 则更新。必须归档旧素材或镜头时，可以分批先保存新内容；归档批次提交前使用同一套原生校验核对已保存版本及本批改动。漏填约定的正文、原文引用、关联或任一种提示词时，返回 `standard_replacement_incomplete`，当前归档批次整批回滚。普通删除不需要声明重做交付。

标准任务按冻结 `execution_target.mode=standard` 使用同一套原生读取／批次写入工具。Skill 可以直接指导创作，也可以先产出 Markdown、JSON、CSV 或沙箱文件；助手读取内容后按当前原生 schema 保存，不把源文件标签当数据库 ID，不按 Skill 名称、路径或文件格式选择业务写入器。工作台只保留自身需要的字段，文件和方法说明不成为第二份正式稿；下一阶段读取最新已保存内容及人工改稿。

单集流程沿现有 `update_plan` 分阶段提交剧本、主体／素材、素材图、分镜和分镜图。新建即取得真实 ID，名称可省略并使用“未命名资产／未命名分镜”，名称不代替图片提示词。图片走原生成设置、原生受理、等待、候选与采用；受理不等于完成，停止后不再新增受理，明确继续时回读成功结果。文本方法的导入、加载、读文件或保存不授予媒体生成权限。

### 工作台变更与订阅来源

`workbench_change` 在成功写入回执、操作事件和恢复投影中使用同一摘要：`account_id/project_id/workspace_id/episode_id?`、`source={kind:operation|request|generation,id,version?}`、`resources[]`、`collections[]` 和可选 `generations[]`。资源项为 `kind/id/action/row_version?/settings_version?/episode_id?/target?`；`action` 为 `created/updated/deleted/reordered`，生成设置的 `target` 指明真实素材或分镜及用途。集合项为 `kind/episode_id?/version?`；生成项为 `generation_id/target_kind/target_id`。摘要不携带正文，不作为授权或前端内容副本。

`GET /assistant/workbench-sources?project_id=...&workspace_id=...&offset=0&limit=20` 返回 `PageResponse`，每项为 `conversation_id/task_ids/cursor`，仅包含本人在指定冻结工作台中的活动任务；分页最大100，不读聊天正文。工作台与聊天复用同会话 SSE，并按 source 身份去重、按资源／集合定向回读。断线或游标失效后从真实回执及原生读取恢复。干净编辑器跟随更新，未保存输入保留并进入现有冲突处理；不同集的镜头更新不替换当前集，工作台级素材仍同步。

声音主体选择同样延期：现有 `TaskSubjectReference` 的 Project 来源没有 Assembly 身份，新 `sound_line` 选择不可用，目录为空，项目级 invocation 不授予含糊的台词集合。保留历史仅使用既有冻结 `sound_binding.assembly_id`；后续新工具须明确工作台及声音文档身份，不能复用项目级台词 ID 推断。

## 画布增量工具

`apply_canvas_patch` 同样使用 `request_message_id/request_hash/patch`，仅在本任务已应用的明确画布指令下开放。当前支持“创建一个文本节点和一个图片节点并连线：要求”“搭建文本节点、图片节点、视频节点和音频节点”“修改已选节点的提示词：要求”“移动已选节点：要求”“删除节点“名称””“连接已选节点”“断开本任务节点”等有界表达；不将引文、疑问、否定或无法确定数量的范围当成授权。`canvas_write_requests` 返回动作、字段、类型数量上限、累计 `create_remaining` 和 `allowed_nodes`，后者包含真实 ID、`row_version/private_revision`，不包含私人提示词或其他正文。

`patch` 必带 `expected_revision` 和 1–100 个动作，最多 50 个新节点、合计 1 MiB。动作仅为 `create_node/update_node/move_node/delete_node/connect_nodes/disconnect_nodes`；`$key` 只能指向本批更早创建的节点。创建只支持 text/image/video/audio，媒体节点为空的原生 generator，只保存结构及提示词，不生成媒体。修改只开放标题、文本正文、私人提示词、本人启用的对应类型模型和闭合设置；不接收整图、任意 metadata、结果 URL、原生端口或复合 relation。

`describe_creation_target` 返回实际 `canvas_revision`、版本 1 的四类原生节点尺寸，以及本人模型的 ID／名称、媒体参考上限和有界输入配置目录。模型目录支持 `model_offset/model_limit`（默认 10、最多 20），用 `next_model_offset` 继续；不包含端点或凭据。连线按目标节点实际选择的模型校验，不能取模型库最大容量；拒绝自连、生成依赖环、图片接入音视频、音频接入普通媒体或多个角色卡等不兼容输入。已有复合连线需要在原生画布中明确处理。

既有节点须同时处于原指令当时与当前的主动选择范围，或为本任务真实新建成果。写入独立核对共享版本与私人版本；猜中后来的私人版本也不能越过冻结授权。服务端只在快照内部记录私人版本，普通主体读取仍不读取私人提示词。私人编辑显示来源变化；升级前没有可信私人版本的旧引用需主动刷新。删除保护未获准端点、子节点、其他节点元数据中的引用、导演场景和时间线；`assistant_delete_impact` 的详情仅含必要 `node_ids/areas`，不会自动清理这些关联。

增量在锁内合并并复用原生保存、私人状态和历史；失败连同内部差异一起回滚。重复原参数返回原回执。新增节点按依赖确定性分层布局，保留所有原节点的位置／大小及当前视口。内部账本记录删除产生的机械排序变化，不能借此读取或修改其他节点。

`read_task_results` 也支持成功画布创建操作：`ids` 保留节点原字符串，只能读取本批实际新建节点在首次保存后的白名单快照，不读取旧节点、私人对话、任意 metadata 或后续人工正文。后续移动／修改回执不作为私人正文读取来源，仍需引用原创建批次；避免从必要的撤销快照读入后来私人编辑。结果另含 `private_revision/current_private_revision`；编辑只提示版本变化，删除、画布归档或失权拒绝读取。成果来源同样受历史和发送前可用性屏障保护。此链路不改变原生画布生成回填或提议确认边界。

## 图片组目录与主图工具

`read_image_group` 使用 `image_sources` 中的 `subject_key`，或 `image_results` 中的 `operation_id/group_id`；两种来源互斥，本任务成果读取必须指定真实图片组。支持 `view:current/detail/history`、可选 `group_id`、`offset/limit`（最多 10 组）及 `character_offset/character_limit`（最多 6000 字符）。返回冻结目录的 JSON `content`、`range/total`、`source_changed` 和可继续传入的 `next`。目录只含真实组／图位／历史媒体身份、版本、状态与主图，不返回私人提示词、供应商任务或签名地址，也不表示模型已经读取这些图片内容。

本任务生成目录在结算时以原生生成资产记录固定产物身份，不能把后来人工替换的图计作本次生成。读取保留原保存身份、提示后续变化，不刷新未选主体正文；其他任务无法引用该回执。作品、目标、组、媒体与发送前来源再次校验，删除／归档／失权阻止新增读取并作废旧准备输入；正常移除原参考主体不移除本任务已经生成的成果。

`read_image_content` 按需发送一张真实图片，仍是模型工具，没有新增 HTTP 写入口。选入主体使用 `subject_key/group_id/item_id/media_id`，其中媒体须为该图位冻结目录中的当前或历史身份；仅选一个图位不能读取同组其他图位。标准本任务结果可用 `operation_id/group_id/item_id/media_id`；画布本任务结果使用 `operation_id/media_id`，身份来自 `image_results` 和完整结算回执。两类来源互斥，不接受 URL 或模型自报的存储位置。画布产物复核原生任务、资产、输出序号和本人媒体，不能从节点后来的私人参数推导图片。

工具回执含 `image_read_id`、来源、媒体身份、`source_changed` 和 `delivery:next_model_input`，仅表示已安排下一段输入；实际图片在事务外从受管存储读取，校验 SHA-256，按现有附件规则转为最长边 1280 的 JPEG，再以内联内容连同工具结果发送。公开回执不含存储位置或图片字节。每次执行最多保留八项冻结读取来源，与附件合计最多 16 项，处理后媒体合计最多 4 MiB；已有媒体预算和模型输入校验继续适用。

装配下一段输入及最终外发前均复核读取身份。主体移除、重新选入／刷新为其他快照、删除、归档、失权或文件身份变化时，作废旧输入并清除包含旧像素的模型续接历史；不会自动改读新图。未选主体不会因为猜中媒体 ID 获得读取权，本任务独立生成的真实成果不依赖原参考主体是否仍被选入。两种 OpenAI 协议的工具后内联图片及离线重放已有本地协议测试，实际多模态供应商理解质量仍需独立验收。前端轨迹显示“读取指定图片”，可查看该次媒体身份回执。

选入素材／分镜时在任务快照内部冻结其图片组目录；选入一个组仅包含该组，单图位仅包含本图位，不扩大到相邻图位或其他历史组。内部目录不出现在主体元数据和自动模型指令中，仍计入 1 MiB 总快照上限。选入后新建的组和人工修改不自动替换目录，读取时只提示变化；主动刷新引用才能取得新目录。升级前没有目录的引用要求主动刷新，读取不隐式补建 legacy 组。移除、删除、归档及失权阻止新增读取。

`set_image_group_primary` 只按 `image_primary_requests` 中的真实原消息 ID、hash 和唯一 `choice` 执行，参数为 `request_message_id/request_hash/subject_key/group_id/item_id` 及 `expected_primary_version/expected_item_version/expected_target_version`。当前支持“把第二张设为主图”“把已选图片组的第二张设为主图”“将已选图位设为主图”“把已选素材的第一张设为主图”“把图片组 ID 123 的第二张设为主图”等有界直接表达；多个可能目标、未就绪图片、未选入主体、疑问、否定与引文先澄清。素材／分镜默认使用冻结目录中的当前组，明确指定已选历史组可以恢复该组；单图位不能授权其他图位。

执行端重新校验原指令、当前相同写入目标、原指令与当前选入范围交集、可信的三类版本、实际媒体身份和当前组状态；模型自报更新版本不能覆盖人工编辑。复用 `ImageGroupService.primary_locked` 的真实采用规则：素材确认并追加角色不可变版本，分镜保留替换前媒体；恢复历史组时停用旧当前组。全部业务效果、内部差异和回执同事务提交，晚期失败回滚。一次真实指令只产生一次主图效果，重复调用复用原回执，选择其他图片需要新的明确指令。已领取工具完整结算后再应用停止；轨迹卡显示“已设为主图”、保存／主图／图位版本和真实来源定位。这些工具不提交媒体生成，不代表自动生成采用链路已经完成。

## 发送、参考来源和执行范围

```json
{
  "content": "分析林晚的动机",
  "model_config_id": "123",
  "new_task": true,
  "subject_selection": {
    "expected_input_revision": "0",
    "retain_keys": [],
    "subjects": [{
      "project_id": "456",
      "workspace_id": "457",
      "source_kind": "project",
      "source_id": "456",
      "kind": "asset",
      "id": "789",
      "revision": "3"
    }]
  },
  "execution_target": {"mode": "standard", "project_id": "456", "workspace_id": "457"},
  "attachment_ids": [],
  "skills": [],
  "video_audio": "include"
}
```

已有任务的补充可使用 `task_id`；不能同时设置 `task_id` 和 `new_task=true`。项目 V3 新任务必须显式提供 `execution_target`：标准作品提供 `project_id/workspace_id`，单集页面同时提供 `episode_id`；画布提供真实 `canvas_id`。服务端核对实际归属与工作台可写状态。补充从任务及待应用输入恢复原目标，拒绝跨项目、跨模式或改绑原工作台、剧集及画布；页面切换不移动任务。旧标准目标缺少工作台时返回 `assistant_target_incomplete`（409），不回退到当前工作台。账号级纯讨论仍可不设目标。长期记忆始终归账号，不使用项目或会话范围参数。

`subject_selection` 是本条输入希望保留的完整引用集合：`retain_keys` 仅保留本任务已存在的冻结快照；`subjects` 新选入或主动刷新指定主体；二者合计最多 16 项。省略整个字段沿用当前选择，空集合明确移除全部。`expected_input_revision` 必须等于当前任务输入水位（新任务为 `"0"`），并核对待应用输入，防止另一标签页的选择被静默覆盖；同幂等键重放先返回原回执。刷新不能同时 retain 同一主体。引用与其他补充同事务保存，在完整工具边界应用；停止时只保留输入，继续后才应用。

主体引用使用 `project_id/source_kind/source_id/kind/id/revision`。标准作品还必须提供 `workspace_id`，source_id 等于项目 ID；支持 workspace/story/episode/subject/generation_settings/asset/shot/image_group/image_slot/sound_line。workspace/story 的 id 等于工作台 ID；episode 的 id 与 episode_id 一致；shot 必须提供 episode_id，镜头图片组／图位也保留其真实 episode_id。generation_settings 的 id 是父素材／镜头 ID，purpose 为 asset_image/storyboard_image，仅冻结本人已保存的设置，镜头设置同时提供 episode_id；其 revision 为设置 row_version，快照另含 settings_version/source_version。画布 source_id 是 source_key，仅支持 node，不带原生工作台定位。图位 ID 是真实 ImageGroupItem.id，不能用展示序号代替；同名节点在不同画布有不同 subject_key。可附当前 checksum；画布可附 content_revision，以正文版本校验而不因单纯移动位置拒绝。服务端记录实际版本、allowed_fields、checksum、snapshot_id 和完整允许字段，合计最多 1 MiB，超限明确拒绝，不静默截去正文。图片组不读取私人生成参数；组引用附主图，单图位引用只附该图位。画布图片结果按原生节点身份引用，不冒用标准图片组表。

任务目录返回 current/changed/unavailable。正文编辑或媒体变化只显示新版本，原快照保持；新增无关对象、节点布局变化不自动视为正文变化。前端在页面变化、重新聚焦或主动核对时只读这些元数据；用户主动刷新才提交新版本。删除／权限失效阻止新读取，发送模型前再次复核可用性，失效输入重新装配且不增加调用次数。助手历史回复保存当时的主体范围；移除后不借旧回复或摘要重新注入该主体正文。

目录的可空 `source_location` 提供已校验的真实归属：`project_id/kind/id`，kind 为 asset/shot/node/sound_line；节点附 `canvas_id`，标准图片组／图位附 `image_group_id/image_slot_id` 并定位其所属素材或分镜。前端“查看来源”按此身份打开真实对象；图片组／图位另行读取并核对归属，只读查看保存的图片，画布节点使用原生选择和居中，不修改业务内容。

`read_selected_subjects` 使用目录中的 subject_key（裸 ID 只兼容唯一匹配），支持 character_offset/character_limit，单次最多 6000 字符。content 是允许字段的 JSON 文本；range 给实际读取范围，next 给继续所需的 ids 与偏移，可无损回查长正文。未选择、同名歧义、已删除或无权限明确拒绝；不递归读取邻居或其他图位的提示词，不返回存储定位和凭据。

发送时使用 `subject_selection`，每个主体按自身版本校验；数据库 ID 不转数值，节点与画布键保留原字符串。服务端只读取已保存内容，不接受客户端正文或图文档；失效的新引用整条输入拒绝。普通文字与引用消息发送前均等待所属工作台编辑 session 保存成功，引用在 flush 后重新取得版本；保存失败、409、未确认恢复及等待期间的新编辑保留草稿并阻止发送。重试复用原始载荷和幂等键，不重新捕获页面。

执行目标为 `{mode:'standard',project_id,workspace_id,episode_id?}` 或 `{mode:'infinite_canvas',project_id,canvas_id}`。工作台任务、精确选入、真实读取快照和已提交成果构成授权；模型传入 ID 不能自行扩权，精确对象任务不会因当前页面而放大为整工作台。子任务保存原目标并仅接收显式授权交接的快照。主体目录 `/assistant/subjects` 查询标准作品时须带 workspace_id，可用 episode_id 过滤镜头；metadata 接口按完整定位核验真实归属。`memory_project_ids` 与 `media_limits` 已从消息和任务 DTO 移除，传入返回 422；没有媒体数量配置或默认数量继承。实际媒体受理数量保留在 `media_usage`，原生生成任务、系统预算与并发保护继续生效。

前端任务设置和上下文管理入口及弹窗已移除，新任务使用当前项目／画布目标，补充不发送新目标；受理不明仍逐字重放原请求及原幂等键。引用通过 `@`、当前主体和画布选择添加，已有引用标签支持移除、主动刷新和来源定位，来源版本与任务输入水位校验保留。添加图标只列图片、文本、当前画布和资产库，短剧项目禁用当前画布项；原视频／音频附件 API 为兼容保留。

文本最多 32000 字，附件最多 16 项、所选 Skill 最多 8 项。附件继续使用 `/conversations/{id}/attachments`（可筛选 pending）、`/uploads`、`/references` 和 `/{attachment_id}` DELETE；上传与引用必带幂等键。共享附件路径同时支持 V2/V3 会话，继续校验本人及项目归属；V0/V1 保持只读限制，旧聊天消息接口仍仅接受 V2。前端自动衔接当前任务，完成后开始新任务，不提供“独立新任务”下拉框。多模态大小、校验和及本人媒体访问沿用[Agent 上下文](agent.md)。本次未进行新增多模态真实供应商验收。

任务补充可传 `attachment_selection:{expected_input_revision:'4',retain_ids:['123']}`，仅保留此任务已有的数字附件 ID；省略沿用当前集合，显式空列表移除全部，新增附件仍使用 `attachment_ids`。水位须匹配并计入待应用选择，跨任务伪造保留拒绝。全部任务附件与主体媒体合计最多 16 项，文本附件合计最多 128 KiB，按保留后加新增的集合校验。变更在完整工具边界应用，停止后等待明确继续；移除只改变本任务引用，不删除原上传记录。发送模型前再次校验本人附件可用性，失效输入作废重装且不增加调用数。附件范围随历史回复保存，移除或失效后旧回复／摘要不能重新注入正文。受理不明保留原选择、水位、请求体及幂等键。

## 记忆管理与按需读取

配置 → AI 创作助手 → 长期记忆提供开关及管理入口。管理使用 560px 右侧抽屉，服务端搜索、分页并按更新时间倒序；只展示当前账号的记忆，不展示作品／会话筛选与来源，不提供新建。标题与内容停止输入 600ms 后自动提交，不显示保存按钮或正常成功提示。冲突保留草稿供选择，受理不明先 GET 核对原字段。后台抽取澄清、维护状态和摘要详情仍无前端入口。

| 方法 | 路径 | 契约 |
| --- | --- | --- |
| GET / POST | `/memory` | GET 账号分页，支持 query/offset/limit/include_forgotten，按 updated_at DESC、id DESC；POST 必带幂等键 |
| GET / PATCH | `/memory/{id}` | 当前条目；PATCH 必带 content_version，仅更新标题、正文、别名、标签和置顶 |
| DELETE | `/memory/{id}` | `{content_version}`，遗忘，立即停止自动使用 |
| POST | `/memory/{id}/restore` | `{content_version}`，用户明确重新记住 |
| GET | `/memory/{id}/revisions` | 最近 50 个不可变内容版本及变更来源 |
| GET | `/memory/conversations/{id}/context` | 当前有效摘要、覆盖位置、摘要代次与最近整理任务；不返回模型配置及原始供应商报文 |
| GET | `/memory/conversations/{id}/summaries/{summary_id}` | 查看当前会话的有效阶段摘要；包含 `base_summary_id` 及事实来源索引，已失效摘要返回 404 |
| GET | `/memory/conversations/{id}/reviews` | `offset/limit` 分页查看抽取冲突；当前事实、候选、来源、基准／当前版本与选择状态 |
| POST | `/memory/jobs/{id}/clarifications/{index}` | 必带幂等键，`{content_version,choice:'keep_current'|'use_candidate'}`，按当前版本和真实来源确认 |
| POST | `/memory/jobs/{id}/retry` | 必带幂等键，`{message_version}`；仅明确失败可创建独立后继作业，201 返回 `MemoryJobRead` |

创建字段为 `kind/memory_key/title/content`，可带 aliases/tags/pinned。记忆只归当前账号，不接受 scope_type/project_id/conversation_id/source_conversation_id/source_message_ids；返回值与修订快照也不带来源关系。kind 为 preference/correction/setting/decision/reference。别名和记忆键规范化；标题最多 200 字，正文最多 12000 字且非空。编辑、遗忘与恢复均按 content_version 校验，409 保留草稿，不能自动覆盖。DELETE 请求体为 `{content_version}`，返回状态 forgotten 的完整记忆条目。

管理列表与记忆模型工具均仅限当前账号。目录包含真实 ID 与版本，正文通过 read_memory 按需读取。现有工具为 `memory_catalog/search_memory/read_memory/read_conversation_history`，关键词查询使用精确键、别名、标签、MySQL FULLTEXT ngram 和有界短词兜底。单次正文及 Run 总读取量受限，返回分页或继续位置；调用失败回传明确工具结果，允许模型随后继续回答。read_conversation_history 继续遵循当前任务范围，属于运行上下文，不是账号记忆关联。

显式写工具为 `remember_memory/update_memory/forget_memory/restore_memory`。新条目统一归账号；工具须引用当前任务已应用、且属于当前记忆开关代次的真实用户输入。记忆来源校验发生在运行现场，长期记忆实体及版本只保留不可逆的内容指纹，不保存来源会话、消息身份或主体关联。

修改等操作校验真实内容版本；重复调用／执行尝试返回原操作效果，不追加重复版本。账号级 kind + memory_key 与来源指纹阻止旧输入或迟到抽取把遗忘内容换标题写回，恢复须新的明确用户意图。回执只给身份、状态与版本，正文仍按需读取。已成功显式处理的输入不会再被后台抽取成另一条记忆。

后台摘要／抽取使用同一 Agent 队列及独立持久作业。Run 终态同事务安排增量整理，来源 hash、连续处理水位、摘要代次及 CAS 保护迟到结果。网络调用在事务外；完整原始回执可离线重放，已发送无回执的受理不明任务不自动重发；明确限流最多三次。记忆修改、遗忘及开关变化失效后续请求中的缓存记忆及其派生注入，不删除真实当前对话、摘要或历史；删除对话也不删除账号记忆。

长期记忆默认开启。关闭后 Agent 不召回、不读写、不后台抽取，已有记忆仍可人工管理；必要对话历史与摘要继续工作。开关变化递增 memory_generation，新消息受理记录 memory_capture_generation，关闭期间为 null。抽取作业冻结代次，在排队、外发及落库处复核；旧代次及不合格输入推进处理水位，重新开启也不补抽。自动提炼只收录跨作品的偏好和长期事实，不提升角色、剧情或临时任务细节。作业仍保留自己的会话输入与审计，但记忆条目不关联这些作业。

同账号、类型和键的不同抽取内容保留为待澄清候选，不自动覆盖。选择候选会追加记忆版本和内容指纹；来源已被纠正或遗忘时不显示候选正文，也不允许借澄清恢复。选择请求同键同体重放，旧版本或不同选择返回冲突。明确失败的整理记录可手动重试，保留原记录及回执且最多创建一个后继；`retry_job_id` 指向后继。受理不明／发送中、来源或模型配置已变化时禁止重试；丢响应后先刷新读取后继，不换键重复提交。

原模型确已失效或当前来源已编辑／遗忘时，同会话有效新Run结束后的维护调度可从原连续位置安全重建，保留旧记录及来源审计。普通另选模型不替换仍有效的旧作业；`sending/unknown`不走自动重发。48KB作为多来源分组目标，单条完整来源超出该目标时仍经实际模型预算准入，不截断原文冒充覆盖。

整理作业 `status` 支持 `pending/running/succeeded/failed/stale/cancelled/abandoned`。凭据／配置及明确鉴权失败直接 `failed`；明确限流，以及抽取／摘要任务已持久化完整回执后的内容校验失败，最多三次发送。内容纠正保留来源覆盖约束、各次回执及实际发送次数，安全失败说明沿原 `error.message` 返回。只有可重试抽取耗尽后成为 `abandoned`，允许抽取水位越过；摘要耗尽仍为 `failed`，不扩大手动重试入口（仍仅接受 `failed`）。一般失败及受理不明不推进水位，后者不自动重发；此处次数不限制创作 Task 的累计执行。

正式Harness在最终发送前按有效窗口、当次实际输出、4096工具余量及2048安全余量检查输入，摘要按70%触发／25%保留，必要时再整理一次。主输出采用有效声明／官方配置／默认初值，selector2048、摘要8192、标题64单独限额。估算不代表供应商tokenizer；固定约束仍不适配时保留输入报错。历史单轮助手和后台记忆维护继续使用原有边界。

长逻辑任务另使用 `kind=task_state` 的后台作业整理已应用的旧输入前缀，近期原文与新纠正继续直接注入。软阈值为 16000 UTF-8 字节；每轮新来源不超过 48000 字节／128 条，尾部约 8000 字节且至少保留最后一条。有效约束放在任务 `effective_state.input_compaction`；模型接收 `task_constraints` 和近期 `inputs`，原始消息、任务目标及完整来源保留，仍可用 `read_conversation_history` 回查。事实最多24条、估算5000 tokens，必须覆盖新增未受限用户来源及全部父事实；旧来源通过固定父作业及事实索引追溯，不无限展开消息 ID。

约束整理在领取、外发、结算及注入前核对整个原始前缀的版本、内容哈希、应用及遗忘状态，并用父作业身份和覆盖修订做 CAS；新增补充不使旧前缀失效，纠正或遗忘会停止使用旧事实。网络调用不持数据库事务，完成整理只更新约束状态及行版本，不改变停止状态、控制序号、目标、主体、Skill 或工具权限。写入目录仍从真实原始用户指令生成，整理内容不能扩权。硬预算不裁剪工具调用／回执；SDK 历史中只将已压缩的原始任务提示替换为约束引用，保留其他用户内容、媒体及完整工具配对。失败重试沿用原来源及模型，`sending/unknown` 仍禁止重发。结构与来源校验不等于真实模型约束保真质量验收。

阶段摘要最多 24 条事实、估算 5000 tokens。新消息用 `source_message_ids` 引用，旧事实通过 `prior_fact_indexes` 和服务端固定的 `source_summary_id` 指向上一摘要；旧摘要与区间来源保留，模型只接收上一阶段的有界事实正文和索引。必须覆盖旧事实及新增已应用用户来源，不能把助手提议升级成用户事实或无回执的完成结果；主体限制随引用合并。内部详情可逐阶段回查；修改对话历史会失效对应摘要，账号记忆的编辑与删除不改写对话摘要。来源链有界不等于摘要语义质量、真实长期成本及召回效果已验收。

正式图初始化使用触发消息之前的合格阶段摘要及覆盖水位后的历史，摘要事实携来源身份继续接受权限与撤回检查；历史重答不得读到未来摘要。剩余历史确实无法在有界装配中读取时返回稳定维护状态错误，不静默丢掉最早消息；实际容量仍由正式模型上下文预算判断。

遗忘与删除原始消息是不同操作。普通遗忘保留记忆版本及内容指纹供明确恢复，不声称物理擦除对话原文。

## 删除与记忆保护

当前前端永久删除仅确认一次，提交 `{row_version,clear_derived_memory:false}`，不请求 `deletion-memory`，也不显示记忆选项。作品成果保留。历史已持久化的待核对删除继续使用原体、原键，不能为适配新界面改变旧请求。内部兼容的 GET `deletion-memory` 返回 `conversation_id/row_version/items/total/offset/limit`；每项含真实 id、content_version、作用域、标题、有界正文预览及 protection_reasons（user_edited/independent_sources），相应显式选择契约仍保留。

DELETE 请求示例：

```json
{
  "row_version": "7",
  "clear_derived_memory": true,
  "memory_selections": [{"id": "901", "content_version": "3"}]
}
```

memory_selections 最多 200 项、不能重复，非空选择要求 clear_derived_memory=true。仅清理明确选择且仍与本会话关联、版本匹配的账号／作品条目；预览后变化或无关条目返回 409，整个删除不生效。只传清理开关而不勾选条目，不会扩大为清理全部账号事实。本会话摘要和会话级记忆始终退出使用，遗忘规则阻止旧来源复活。

删除开始阻止新输入、任务领取和后台整理。无租约的持久问答或生成等待先沿停止收尾终结助手等待，再应用删除控制；仍持租约的图须等待 Worker 完整退出。Task 已停止而模型段仍在返回时，保持 deleting，不能提前投递正文清理。已受理原生媒体任务继续独立归档。deleted 后停止在线读取与上下文使用，原删除请求仍可凭原键、原请求取得最小幂等回执。无回收站与产品恢复入口，作品成果保留。

收尾同事务投递 purge 作业，由 scheduler 在无需模型凭据／RabbitMQ 的本地路径清理消息正文、输入快照、模型报文、摘要、会话附件引用及整个 Operation.wait_state 中的问题与答案；即使 AGENT_ENABLED=false 仍可执行。清理保留必要实体身份，终态之前保留等待绑定。仅由本会话持有、无任何已登记外键引用的上传媒体才进入物理清理；其他会话、作品、历史和任务引用保护媒体。存储失败保留定位值并重试。后来明确恢复／编辑的共享记忆再次受版本保护。备份淘汰与 MinIO 版本保留遵守部署策略，删除按钮不表示所有备份版本即时擦除。

浏览器按账号保存未确认的发送、控制、删除和记忆创建请求；刷新核对必须使用原请求体及原幂等键。损坏记录不能被新请求静默覆盖。

历史 V3 的 resume 在回执查重后核对停止水位，过期返回 `409 assistant_control_changed`。此错误明确表示本次恢复未受理，客户端清理对应待核对控制并刷新状态，不自动跨越其他标签页的新停止；普通 `conflict` 仍保留原请求供核对。任务终态不显示持续恢复连接的加载动画，会话事件监听继续保留。

## 旧接口与部署边界

旧 `/assistant/conversations`、`/resolve`、项目消息／运行及 `/runs/{id}/stop` 仍保留 V2 纯聊天兼容服务，不能声称这些服务端写入口已全部退役。V2 的 tools 与工具预算为空，仍按项目归属；V3 不接受 V2 的自动整份正文和归档字段。当前前端将 V0/V1/V2 列为历史只读，旧 `/agent` 的既有运行／候选继续遵守原权限与版本规则，不转换为新任务授权。

模型列表、本人配置、现有 Skill 管理仍复用 `/agent/models`、`/agent/skills`。V3 使用当前已接入工具清单；账号 Skill 包、按需加载和轻量选择已接入，Skill 不得扩大权限，广义语义消歧与真实模型效果仍待验收。模型 Gateway 当前支持 OpenAI Chat Completions 与 Responses；真实远端能力和计费验收必须独立记录。

升级须先执行[全局任务与记忆迁移](../database/migrations/2026-10-21-agent-system/README.md)，再执行[项目会话约束增量](../database/migrations/2026-10-22-project-assistant/README.md)，部署同版 API、scheduler 与 Agent Worker。应用不自动建表／迁移。历史真实供应商证据见[原验收记录](../reviews/Agent模式实施与真实模型验收.md)，不能替代本次系统的真实运行验收。

## 当前剧本引用

普通消息不建立新的项目级剧本引用。历史 `script_reference` 不转换为当前 Episode 引用；提交该旧引用时先检查项目权限，再返回 409 `assistant_creation_tools_deferred`。仍保留原消息与已存档业务记录。

任务停止尚未生效返回 `assistant_task_stopping`；前一 Run 尚未结算返回 `assistant_task_settling`。这些明确未受理状态和已知 admission 422 可解除本机 pending 并保留输入；未知4xx、鉴权和普通冲突不能推定原消息未受理。请求已受理或仍不明确时继续使用冻结体与原键。需求 draft key 含真实消息身份，跨消息不会碰撞；明确缩减只接受更新、已应用的真实用户来源，模型不能自行缩水。

助手写入、主图、生成结算和撤销按操作回执刷新当前项目资产／分镜；干净表单更新，脏表单保留本机输入进入版本冲突。最小主体引用可随本机草稿恢复，恢复后先读取 metadata 核对身份、版本和 checksum；变化或失败时禁止静默发送，提供重试或明确移除。

## 当前附件与模型入口（2026-10-28）

仅接收当前 V3 会话；先校验账号与项目访问权，再校验会话。旧 scope 0–2 不转换为新任务许可。

| 方法 | 路径（均在 /api/v1 下） | 说明 |
| --- | --- | --- |
| GET | `/assistant/conversations/{id}/attachments` | 分页、pending 过滤 |
| POST | `/assistant/conversations/{id}/attachments/uploads` | multipart file，幂等上传 |
| POST | `/assistant/conversations/{id}/attachments/references` | 引用本人有权使用的媒体，幂等受理 |
| DELETE | `/assistant/conversations/{id}/attachments/{attachment_id}` | 204，已冻结输入不变 |
| GET | `/agent/models` | 本人可用文本模型及输入能力 |
| PATCH | `/agent/models/{id}/inputs` | 更新已声明输入能力与上下文容量 |
| POST | `/agent/models/{id}/verify` | 显式模型验证，可能计费；本轮重构未调用 |

## 模型选择与运行反馈

选择只检查本人配置、启用状态和类型，不要求 verified，也不自动调用供应商探测。工具和多模态能力未知时尝试用户的实际请求；系统不能编码的协议组合在运行中本地反馈。模型不匹配、认证失败、限流和受理不明分别处理，不静默丢弃附件或切换模型。文字回复不能代替真实候选执行证据。

`GET /agent/models` 的每项新增 `input_capabilities`：

```json
{
  "text": true,
  "image": true,
  "audio": false,
  "video": "sampled_frames",
  "evidence": "declared",
  "context_window_tokens": 131072,
  "context_window_evidence": "declared"
}
```

`video` 为 `sampled_frames` 或 `unsupported`；`evidence` 兼容 `declared/model_family/text_only`，增加 `runtime` 表示等待实际请求证据。未知 Chat 配置不再按模型名称判为仅文本。以下旧声明和 `/verify` 接口保留兼容，当前创作界面不提供手动验证或声明入口：

```json
{"row_version":"1","image":true,"audio":false,"context_window_tokens":131072}
```

模型行版本输出十进制字符串，输入兼容正整数与十进制字符串；前端始终保留字符串。声明绑定配置版本、地址、模型标识和凭据身份；更新声明会增加模型版本，并保留未变更的已验证工具协议证据。配置发生变化后，旧声明失效。声明本身不调用模型，也不代表真实供应商验证。

`PATCH /agent/models/{id}/inputs` 支持context_window_tokens（16384–1048576）及max_output_tokens（1–1048576），省略保留有效旧声明，null清除；声明绑定模型版本、地址、模型键与凭据身份。有效声明优先，精确官方api.deepseek.com的deepseek-flash／deepseek-v4-pro采用1000000窗口及393216输出；其它默认65536／8192，无262144截顶。DTO增加max_output_tokens、output_capacity_evidence，两个capacity evidence为declared／official_profile／platform_default。未新增配置界面，声明不是语义能力实测。

当前 SDK 适配中，Chat 协议允许图片和 MP3/WAV 音频内联；Responses 协议允许图片，不能编码音频输入；视频由图片采样与可选音轨组合输入。协议或供应商明确拒绝所选组合时，运行在对话内给出安全中文反馈。用户决定更换模型、减少附件或对视频明确选择仅画面，系统不自动降级。

### 接续状态与完整工具回执

RunRead.recovery_states默认为[]，元素为{scope_id,model_call_id,kind:output_continuation|context_compaction}。run.recovery事件payload为{recovery_states:[当前完整列表]}，关联event.run_id，终态返回空列表。前端对应“正在继续生成”／“正在整理上下文”；连接超时仍仅提示“连接超时，正在重试 1/5”。

工具runtime__read_operation_receipt增加include_result=false、character_offset=0、character_limit=4000（最大6000），通过result_page返回content、total_characters、checksum_sha256和next_offset；checksum针对整份原文。回读保持原scope／交接／来源资格；Skill正文须用原专用工具。

## 短剧工作台原生读取

`workbench__read_standard_workspace` 仅在标准作品任务中按需启用，可用于子任务，不向 MCP 暴露。入口必填 `project_id`、`workspace_id`、`query`，任务冻结身份、选入对象和显式子任务交接共同约束读取范围。切换当前工作台不会移动任务目标。`runtime__describe_creation_target` 返回可信 `target`、`available_queries`、`collection_versions`；当前任务未启用标准写入工具时 `write_authorized=false`。

| query.kind | 其他参数 | 内容 |
| --- | --- | --- |
| workspace_context | 无 | 工作台身份、获准的 settings/story、episodes_version |
| episodes | offset/limit | 分集摘要、episodes_version |
| episode | episode_id | outline/script、row_version/shots_version |
| subjects | subject_kind?/archived?/offset/limit | 主体摘要、row_version |
| subject | subject_id | 原生主体字段、row_version |
| assets | asset_kind?/subject_id?/q?/offset/limit | 素材摘要、主体绑定、当前图身份及版本 |
| asset | asset_id | 单个素材原生字段及版本 |
| shots | episode_id/offset/limit | 镜头摘要、关联素材、shots_version |
| shot | episode_id/shot_id | 镜头正文、原生字段及版本 |
| generation_settings | purpose(asset_image/storyboard_image/storyboard_video)、object_ids（1–20 个同用途对象） | 按对象 ID 索引的本人生成设置或可编辑默认值 |

目录沿用 `offset/limit`（默认20、最大100），响应有 `next_offset`。单项正文使用公共 `character_offset/character_limit`（默认4000、最大6000）；`text_pages` 按字段给出 `total_characters/next_offset`。每次读取只授予实际返回对象，内部授权快照不进入模型正文或模型回执分页。

生成设置返回 `row_version/settings_version/source_version`，其中 `settings_version` 对应内部 `draft_version`。尚未保存时三个版本均为 null，不创建草稿记录；首次保存沿已授权父素材或镜头范围进行。图片组目录和像素继续使用现有图片工具。
