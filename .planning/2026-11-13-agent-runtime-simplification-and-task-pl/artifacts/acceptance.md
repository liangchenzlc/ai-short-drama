# 实施验收记录

当前：实施、分项／全分支审查、浏览器验收及本地整合完成，唯一活契约测试补项已恢复并复检通过。main保留原19项修改，临时worktree已清理；服务切回原目录。组合检查结果与验收边界见下文。

## 合并组合验证

| 检查 | 结果 |
| --- | --- |
| `npm.cmd run typecheck`、`npm.cmd run build` | 退出0，宿主／画布均通过；保留既有构建警告 |
| Ruff check／format、规范SQL export --check | 通过；1735格式文件、122表一致 |
| check-quality、test-map --check | 通过；1872源文件0已知结构问题，582测试／182辅助／42功能 |
| 5功能fast：standard.agent、standard.assistant、shared.generation、canvas.timeline、canvas.depth | API128＋unit1071＋canvas Node61＋frontend Node114通过；1项已确认基线Node断言失败，完整命令退出1，无新增失败 |
| 原目录服务／页面 | MySQL结构0缺口、RabbitAgent消费者1、MinIO正常；页面刷新恢复正确历史Run／Task，无旧卡片 |

组合fast报告：原目录`.runtime/test-results/2026-11-16T10-33-28.752Z-a0023e58/summary.json`。全分支审查与唯一测试补修／复检：`.runtime/agent-runtime-evidence-20261116/reviews-snapshot/`。数据库、审计、原工作区修改与运行证据均保存在忽略目录，未提交凭据。

## 浏览器与模型

使用 Ego 浏览器和真实本地 API／Agent worker／Rabbit publisher。独立验收项目 `380600056568352768`，未改既有项目内容；模型为应用已有非默认加密配置 `deepseek-flash`。用户已授权替换原固定的 glm-4-flash 验收要求。没有新增前端测试文件。

主要截图均为1280×900，实际 CSS 宽度1280；原生110%缩放由校准后的 CDP 截图裁切处理。滚动补验另用1280×540实际窗口，并在结束后恢复900高。

| 验收项 | 结果／证据 |
| --- | --- |
| 修订2→1、重复事件、旧快照、BigInt | 生产投影模块在真实浏览器回放通过，未回退 |
| 展开／收起、同任务手动状态 | 控制 props 的生产组件通过 Enter／Space、跨 Run 状态保留 |
| 20步／长标题／键盘滚动 | 内部视口240px，PageDown滚动195px，焦点保留OL，标题折行 |
| reduced-motion／语义 | 禁用动画／过渡；section、button、OL／LI、当前步骤及可访问名称有效 |
| 跳过状态对比度 | 修正后文本不透明度1、图标.65，文本实际对比约8:1；完整截图已检查 |
| 真实计划写入与显示 | DeepSeek 任务380645631833673728真实持久化3步，revision2，显示执行中／待执行状态 |
| 真实失败保留 | DeepSeek服务拒绝后卡片收起保留0/3，未擅改已保存步骤 |
| 刷新／断网恢复 | 上述真实终态任务的ID、步骤、状态及revision2不变 |
| 贴底／旧消息滚动 | 实际模型推理展开后，计划伸缩令对话视口210→110px；底部间距前后约.45px，旧消息scrollTop保持0 |
| 真实等待选择／续接／完成 | 同任务新Run380656172849434624真实暂停提问，选择温暖后成功输出，revision6三步done；终态自动收起，展开可读 |
| 运行中刷新／重连 | 等待输入时刷新恢复revision4／问题；实际点击重新连接后计划从2恢复4、同任务手动收起保留；自动重连边界另列 |
| 普通问答／显式新任务 | 生产newTask控制器调用后旧卡立即消失；任务380659542242889728回答1+1=2，空计划且无卡；后续独立两步任务真实完成 |
| 历史重答选择 | 生产对话框提交真实重答Run380660709647716352，沿用任务380660577652969472，空计划revision2；刷新仍选择同Run／Task且无卡 |

## 图片

- `plan-controlled-expanded-1280.png`、`plan-controlled-collapsed-1280.png`、`plan-controlled-20-steps-1280.png`、`plan-controlled-failed-1280.png`：原有控制组件验收，最后一张包含修正前跳过文本，用于历史对照。
- `plan-controlled-failed-final-1280.png`：修正后完整失败／跳过状态控制组件截图，逐张检查，无裁切。
- `plan-deepseek-provider-rejected-1280.png`：真实DeepSeek错误及任务计划收起保留。
- `plan-deepseek-waiting-1280.png`：真实等待输入，运行中刷新后计划与问题恢复。
- `plan-deepseek-completed-collapsed-1280.png`、`plan-deepseek-completed-expanded-1280.png`：真实成功、自动收起及手动展开的3/3步骤。
- `plan-deepseek-qa-history-1280.png`：历史重答后刷新，空计划不显示旧卡片。所有最终图片均逐张检查完整边界。

## 发现并修正的问题

1. 智谱原始SSE的重复finish_reason被SDK相加。通用修正保留最后实际非空结束值，同时保留严格结束／usage／截断校验。真实工具调用、结果续接、流式验证2请求通过。
2. glm-4-flash仍不能稳定遵守官方工具选择函数协议。12次有界诊断：2次有效、1次选到候选外固定工具、9次只输出正文。没有为其添加正文解析、fallback或放宽工具校验。
3. 已知选择器解析失败原被误报系统错误。Task8复用invalid_agent_tool_selection，45项回归及独立审查通过；提示具体且不泄露原始内容，重试次数保持2／3次。
4. DeepSeek思考模式续接HTTP400。真实模型807字reasoning完整回传；合成计划AI角色不符合该协议。对原失败请求仅改计划role为user，HTTP200/tool_calls/usage/DONE；Task9另保证规范用户目标最后，防止选择器改读计划。独立审查通过，完整应用续接与最终成功已验证。
5. 跳过整行透明度使文字对比4.18:1；透明度只留图标，修正后文字约8:1。

## 基线限制

- 已有workflow-task-presentation.test.mjs要求ShotImageCandidates.tsx含一次taskLabel(task)，实际为0；源文件和测试均与起点相同，本次未修改。
- 既有依赖弃用／transport通知、构建包体积和静态／动态混合导入警告保留。
- 曾误用默认模型的一条只读验收任务已停止，明确排除出DeepSeek结果。
- 当前UI没有可见编辑／重新回答入口；通过现有React Transcript回调打开生产修订对话框，然后真实点击提交，未修改前端或直接伪造API响应。显式newTask通过已有纠正回调验证。较早问答被后续工具使用时，真实依赖保护正确拒绝重答；未绕过保护构造“较早空计划＋较新工具计划”的在线场景，乱序／选任务逻辑另有生产模块受控回放。
- 强制杀停／重启API之后，旧页面曾停在queued／revision2；手动“重新连接”恢复waiting_input／revision4。后续刷新、提问回答和实时完成正常；自动恢复这一强制重启场景未证明通过，根因交最终审查。
- 成功任务旧执行摘要显示“已处理3项·2项未完成”，权威等待操作已succeeded。最终审查确认AgentTimeline的可见数量排除reasoning，而失败计数包含失败reasoning，且源码与BASE相同，属于既有展示问题。待答数组保留answered/can_answer=false历史记录，不是未解决问题。

## 执行中的裁定与误判代价

1. 实际运行时声明模块19个，原计划20包含factory本身；保持原41工具。若错会遗漏构造点，零旧factory引用及全目录测试已覆盖。
2. plan迁移前列应不存在，但原ck_agent_tasks_objects应存在且结构符合基线。若错会拒绝意外结构，隔离和真实DDL均已验证。
3. 前端等待登录时继续独立后端Task5／6，不提前宣布Task4完成或整合。若错会增加后续跨任务重验成本。
4. 共享归档构造中包含已用起点复现的隐式事务修复。若错会改变初始化事务边界，逐片权限／租约不变，真实render／depth回归覆盖。
5. 计划改为Human上下文并保证规范task-sources Human最后。若错会影响工具选择目标、摘要边界或图片保留；Task9必须覆盖对应回归和真实续接。
