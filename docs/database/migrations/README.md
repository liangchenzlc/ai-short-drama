> **当前增量：** [长期记忆精确来源标识](2026-12-07-memory-source-identity/README.md)为 `agent_memory_sources` 新增 `source_message_id`，并将 `agent_memory_forget_rules.source_fingerprints` 替换为精确消息 ID 数组 `source_message_ids`；表数不变，完整结构为 **126 表**。已在本地开发库执行。

> **2026-12-01：** [首页输入区二期](2026-12-01-home-composer/README.md)新增项目受理回执和待认领上传；完整结构为 **126 表**。未执行应用库。

> **2026-11-29：** [供应商连接与模型配置包](2026-11-29-provider-connections/README.md)新增两张表并拆分模型鉴权；完整结构为 **125 表**。已在隔离 MySQL 演练迁移和恢复，未执行应用库。

> **上一增量：** [导演工作流拍摄计划](2026-11-26-director-plan/README.md)只新增一张表，完整结构为 **123 表**。本机应用库尚未执行。

> **历史工作台迁移：** 该阶段完整 SQL 与本机应用库均为 **122 表**。2026-11-13 已使用唯一[工作台离线迁移](2026-11-11-workbench-domain/README.md)完成实际备份恢复验证、apply／verify、同版服务恢复及原账号手工验收；业务 HEAD 为 `3fac355593b9110575f2a7aefda3fecf2adfa8d1`，Task22 操作／文档独立审查已通过。新库使用最新完整 SQL，其他旧库须独立核对该唯一迁移的适用结构；本机不重复 apply，也不继续叠加下面的历史脚本。

> **历史 2026-11-11：** [分镜按集隔离与统一时长](2026-11-11-storyboard-episodes/README.md)曾为 shot_scripts 增加 episode_number、按作品和集号约束活动顺序，并允许本机正文快照来源的 script_shot_records.script_id 为空；002 将时长 CHECK 扩为 1000–3600000 毫秒。当时开发库已执行；目标结构现使用稳定 Episode 外键。

> **历史 2026-11-07 素材资料：** [单剧工作台素材资料增量](2026-11-07-workbench-profile/README.md)的原执行状态见该迁移记录，不能用于本轮目标结构。

> **历史 2026-11-04：** [配置、账号记忆与 MCP 迁移](2026-11-03-settings-module/README.md)已在随机隔离 MySQL 预演，并在当时开发库备份后执行。统一助手偏好版本、账号级记忆、令牌幂等和图片工作流退役，不增加表，阶段结构为121表。

> **历史 2026-10-30：** [执行图与范围迁移](2026-10-29-assistant-runtime/README.md)按001→002→003→004→005达到122表，再经006离线切换为121表。006归档人工审核及媒体观察审计、终结旧编排、删除退役要求表与监督字段；消息、成果与已受理生成保留。Agent须关闭且入口/Worker停止，有效租约、消费者及未知结构拒绝apply。专用随机测试库已从冻结119表基线顺序预演001→006并核对保留事实，应用库执行状态以对应日期记录为准。

> **历史 2026-10-28：** [目录重构与退役写作清理](2026-10-28-source-restructure/README.md)已在当时配置库执行；阶段结构为 119 表，已核对表与列存在。下文各阶段表数及“已执行／待执行”是对应日期的历史台账，不代表本轮后的当前状态。

# 旧数据库升级入口

2026-11-18 的 [Skill 集合容量增量](2026-11-18-skill-collections/README.md)只扩展现有版本表 CHECK 到 63 个资源，不增加表或回填。已在当前应用库及原 UI 隔离库执行并重入核验；使用现有脚本的 `--skill-package-only` 窄入口，不重跑工作台或全部历史迁移。

2026-11-11 工作台离线迁移入口为 `backend/scripts/workbench_migration.py` 的 preview／verify／apply，详见[执行及恢复说明](2026-11-11-workbench-domain/README.md)。apply 强制核对目标库、完整预览与外部 mysqldump 备份，仅清理已获准普通创作测试图，保留 Project、账号、配置、个人资源、画布、原始任务／调用／批次与共享文件，建立空当前工作台。未知依赖拒绝执行；MySQL DDL 隐式提交，恢复依赖真实备份与阶段记录。

**历史版本入口：[2026-10-21 创作模式切换](2026-10-21-creation-mode/README.md)。** 该阶段删除旧分集、素材库关联、成员和邀请；本轮已由工作台迁移替代，不运行其旧离线重建工具。

[完整建表脚本](../../database/schema/schema.mysql8.sql) 已包含目标全部125张表。新库只运行完整脚本；下文保留历史增量SQL、回填工具和阶段操作记录。应用启动不自动执行迁移；账号模式会在结构、归属或关键约束缺失时拒绝启动，MCP结构检查始终执行。

2026-10-27 新增[剧本创作工作台](2026-10-27-writing-workspace/README.md)：每项目唯一故事大纲表、已发布当前剧本状态规范及幂等回填。API、文本 Worker 与前端须协调更新，旧小说改编任务先排空；不删除历史候选和私人草稿记录。

完整 SQL 从当前 Domain 模型生成。在 `backend/` 运行 `uv run python scripts/export_schema.py` 更新文件，运行 `uv run python scripts/export_schema.py --check` 检查是否同步；这两个命令不执行数据库迁移。具体约定见[数据库说明](../../database/README.md#保持完整-sql-同步)。

2026-10-28 新增[故事设定](2026-10-28-story-settings/README.md)：仅创建独立版本的`project_story_settings`表，当前配置库已执行。旧业务数据无须回填；其他部署须先执行此加法DDL再发布同版API。

2026-10-28 新增[剧本纯文本结构迁移](2026-10-28-plain-script/README.md)：移除剧本和修订记录中的旧格式列，当前配置库已执行；其他部署须先核对旧格式数据并按迁移说明停写、更新结构及同步发布。

## 历史迁移记录

2026-10-27 的 [Agent 加固增量](2026-10-27-agent-contract/README.md)新增 `agent_task_requirements`，并为 `agent_operations` 增加 `result_digest`、`evidence_kind` 与 `(task_id, result_digest)` 索引；执行后为 119 表、Agent 二十八表。**该增量尚未在业务库执行**：旧库须停写后执行 `010-task-requirements.sql`，再 `agent_migration.py --apply` 与 `--precheck`；新库直接用完整 SQL。升级前任务没有 `agent_policy`，继续按旧契约、旧预算和旧验收解释。

2026-10-26 Harness 收尾另有[记忆抽取重试终态约束](2026-10-26-agent-memory-retry/README.md)，为 `agent_memory_jobs` 的 CHECK 补齐 `abandoned`。完整 SQL 与幂等迁移工具已同步；表数不变，其他部署仍须核对该单项约束，不能仅凭表数判定就绪。

项目助手在[任务、记忆、助手偏好、媒体请求与 Skill 包增量](2026-10-21-agent-system/README.md) 001–009 基础上，还需执行[2026-10-22 项目会话约束增量](2026-10-22-project-assistant/README.md)，只放开 V3 的 `project_id` CHECK，不新增表或回填旧会话。当前 `short_drama` 已执行上述增量及 [2026-10-26 Harness 图检查点增量](2026-10-26-agent-harness/README.md)；[2026-10-27 交付要求增量](2026-10-27-agent-contract/README.md)待执行。升级完成后完整结构为 119 表、Agent 二十八表；其他部署须独立核对。前组 001／002 增加十表及会话字段，003 增加助手偏好，004 增加媒体请求，005 增加 Skill 版本／设置，006 增加讨论修订，007 增加批次撤销，008 允许角色音色空绑定，009 扩展作业类型；缺少偏好默认开启，已保存关闭不重置。

助手时间线的[2026-10-23 增量](2026-10-23-agent-timeline/README.md)为 `agent_conversations` 增加 `next_item_seq`，为 `agent_messages` 增加 `item_seq`/`kind`，为 `agent_operations` 增加 `item_seq`，并按会话回填历史顺序，使旧对话与新任务的展示一致；表数不变，仍为 116 张。`short_drama` 已执行并核验无空值。

标准成片多轨编辑新增[2026-10-21 升级](2026-10-21-assembly-editor/README.md)：在已完成时间轴及声音升级的库中执行两条 ALTER，支持非分镜媒体、图片展示时长、构图及转写／声音分析任务；不新增表。`short_drama` 已实际执行，该阶段结构为 107 张表；当前总表数见上方助手增量。

下表记录历史阶段的升级顺序，本轮执行入口以上方工作台唯一迁移为准，不能按此表重放旧脚本。依赖表、字段定义或约束与预期不一致时，先解决差异，不能用“名称已存在”代替结构一致性核对。

| 顺序 | 迁移 | 适用旧结构及结果 |
| --- | --- | --- |
| 1 | [模型生成与资产库](2026-09-20-ai-generation/README.md) | 原业务表已有，缺任务/调用/生成媒体三表或配置能力缓存；`006` 单独处理仍有六种任务状态的旧版本 |
| 2 | [项目创建](2026-09-20-project-creation/README.md) | 删除旧 `projects.target_ms` 和对应 CHECK；删除值不可通过事务恢复 |
| 3 | [分集写作](2026-09-21-episode-writing/README.md) | 增加编辑剧本指针与 `content_version`，初始化未修改分集的编辑选择 |
| 4 | [生产工作流](2026-09-21-production-workflow/README.md) | 增加分镜集合/单镜头版本、归档与活动顺序、素材持久化及图片候选、采用上下文摘要；回填历史当前图片候选 |
| 5 | [分镜时长与原文依据](2026-09-22-storyboard-prompts/README.md) | 增加 `shot_scripts.duration_ms/source_excerpt` 及建议时长 CHECK |
| 6 | [生成参考图片](2026-09-24-generation-references/README.md) | 为 assets/shot_scripts 增加默认空数组 reference_media_ids，输入参考图独立于采用图片 |
| 7 | [分镜视频](2026-09-28-shot-video/README.md) | 增加视频提示词、设置、首帧来源及视频上下文摘要；保留历史视频 |
| 8 | [成片合成与导出](2026-09-28-episode-assembly/README.md) | 三张成片表、媒体真实元数据和导出任务 |
| 9 | [时间轴剪辑](2026-09-29-assembly-timeline/README.md) | 独立片段、版本回执和合成预览任务 |
| 10 | [批量生成](2026-09-30-generation-batches/README.md) | 两张批次表和受控并发任务调度 |
| 11 | [声音制作](2026-09-30-audio-production/README.md) | 三张声音表及音频媒体约束 |
| 12 | [原生视频与角色音色](2026-09-30-native-video-voice/README.md) | 三张原生音色表和制作模式 |
| 13 | 用户与权限 | 已退役：共同创作与跨库共享已删除；相关表（user_project_states 已删除）不再维护 |
| 14 | [Agent 创作模式](2026-10-02-agent-mode/README.md) | 新增 6 张私有对话执行表与 1 张候选表；显式预检和迁移，未升级环境显式关闭 Agent |
| 15 | [候选与生成历史隐私](2026-10-03-private-candidates/README.md) | 作品发布标记、本人素材图片候选唯一键、可信作者及已采用作品证据回填 |
| 16 | [Agent 附件与 Skill](20261003_agent_context.sql) | 新增私有附件和账号 Markdown 技能表；启用 Agent 前完成两表严格结构核验 |
| 17 | [Agent 会话对象范围](2026-10-04-agent-creation-scope/README.md) | 新增流程、对象、任务归类与范围版本；旧记录保留未分类，不按标题推断归属；支持逐项安全重入 |
| 18 | [无限画布基础存储](2026-10-05-infinite-canvas/README.md) | 项目模式、主画布、共享图、私有投影、写回执、历史、媒体引用、个人模型偏好、资源上传/副本、私人素材分类、资源删除回执、创建准备、绘图版本/历史绑定、本人项目文件夹、私人任务/产物、正文增量、加密渠道目录、本人 BeefAPI 授权、本地渲染/转写/深度捕捉及生成媒体回收；新增49张表；旧库按缺项补齐001–019增量 |

第一批旧脚本显式含有 `USE ai_short_drama`，执行前必须检查目标库名并在审阅副本中按实际库名调整；其他迁移依赖连接已选定的数据库。不要在错误的默认数据库上执行，也不要把第一批脚本原样用于任意命名的新库。

2026-10-06 的[统一模型运行配置](2026-10-06-host-model-runtime/README.md) 在无限画布目录升级后，为 `ai_model_configs` 增加两列，为 `canvas_channel_models` 增加迁移时间标记，并将旧协议/能力和扩展秘密回填到稳定模型 ID。此阶段不新增表，仍为 93 张表；不能只执行 DDL 而遗漏 Python 加密回填。

同日的[项目 AI 创作助手](2026-10-06-project-assistant/README.md) 复用现有九张 Agent 表，新增项目级 `scope_version=2`，将会话 `episode_id` 设为可空并扩展 CHECK、列表索引；仍为 93 张表。旧会话不改写，运行目的与当前作品快照保存在原 checkpoint JSON。新 API/Worker 上线前显式执行对应 ALTER 和严格结构核验。

2026-10-13 的[标准模式创作流程](2026-10-13-standard-creation-workflow/README.md)新增镜头名称、景别、剧本 Delta 和本人对象用途独立的私人草稿表。当前完整结构为 102 张表；生成引用须核对私人草稿版本及原来源上下文。

2026-10-15 的[移除 BeefAPI 官方连接](2026-10-15-remove-beefapi/README.md)删除 `canvas_beefapi_connections`（功能整体移除，含后台恢复轮询与官方目录同步）；删除后当前完整结构为 101 张表，`export_schema.py` 已重新导出规范 SQL 并核验一致。

2026-10-16 的[画布风格与兼容播放](2026-10-16-canvas-alignment/README.md)新增个人/来源
完整风格、媒体引用和系统预设偏好三表，扩展本地任务类型与输出 CHECK。此阶段完整 SQL 与
`short_drama` 实际均为 **104 张表**；增量已在该库执行并重入核验，无待执行语句。
旧库先完成基础画布与处置迁移，再执行此阶段显式脚本。

2026-10-16 的[标准图片组与图片工具](2026-10-16-image-groups/README.md)新增三表及两个普通索引。当前完整 SQL 与 `short_drama` 实际均为 **107 张表**；已在该库执行并重入核验。生成任务在准入时建立图片组，新 API 和相关 Worker 必须同版部署。

2026-10-26 的 [Skill 管理增量](2026-10-26-skill-management/README.md)删除个人设置的 `invocation_mode` 列，将对应 CHECK 收为 `row_version > 0`；不新增表，当前结构仍为 118 张表。保留个人启停、历史版本与任务引用，先备份并停旧进程，再协调前端、API 与 Worker 同版切换。

2026-10-26 的 [Skill 管理增量](2026-10-26-skill-management/README.md)删除个人设置的 `invocation_mode` 列，将对应 CHECK 收为 `row_version > 0`；不新增表，当前结构仍为 118 张表。保留个人启停、历史版本与任务引用，先备份并停旧进程，再协调前端、API 与 Worker 同版切换。

## 公共执行边界

1. 使用 MySQL 8.0.21+、utf8mb4、UTC 和严格 SQL 模式。确认目标数据库、可恢复备份和现有表定义，记录受影响数据行数。
2. 暂停 API、调度器、Worker 和其他相关写入进程，按该迁移 README 执行预检、结构更新、回填及核验。生产工作流和分镜时长迁移依赖连接内临时基线表，预检到核验必须保留同一个 SQL 连接。
3. MySQL DDL 隐式提交，跨文件迁移不是一个可整体回滚的事务。失败时保留现场，从已执行状态核对重入条件，不删除业务表重新开始。
4. 核验字段、默认值、索引、CHECK 的表达式与启用状态、外键、行数和业务引用。结构以[当前数据库说明](../../database/README.md)及完整 SQL 为准；早期字段注释语言或列的物理排列可能不同，但不应有类型、默认值或约束的语义差异。
5. 部署同版前端、API／Worker 后恢复写入。已产生新格式数据时优先向前修复；不要自动删除新增字段或恢复旧唯一索引。

本总索引不代表某个业务库已经完成全部升级。各迁移目录如记录本机执行结果，应明确目标库、脚本版本、前后数据及结构核验；其他环境仍须独立核对。发布人员应保存执行时间和验证结果。

## 测试

各阶段的表数是该阶段的历史基线；目标完整建库 SQL 为 **125 张表**。011–017 的历史执行状态以对应迁移记录为准。[012分镜运行来源](2026-10-05-infinite-canvas/012-canvas-storyboard-run.sql)只将已有来源外键列改为可空，[013本地渲染](2026-10-05-infinite-canvas/013-canvas-render-jobs.sql)新增两表及两个索引，[014本地任务](2026-10-05-infinite-canvas/014-canvas-local-jobs.sql)新增一表及两个索引；012–014于2026-10-09在当时`short_drama`执行。[015生成媒体回收](2026-10-05-infinite-canvas/015-canvas-generation-media-deletions.sql)于2026-10-10新增一表及一个索引并完成核验。[016本地处置引用释放](2026-10-05-infinite-canvas/016-canvas-local-disposal.sql)于2026-10-10在同库执行两项原子 ALTER。[017历史创建媒体删除出处](2026-10-05-infinite-canvas/017-canvas-creation-media-deletions.sql)于2026-10-10 09:53（UTC+8）在同库执行一项原子 ALTER，队列表行数0→0、原列内容摘要相同。016/017均独立回读 ready、表数99不变，没有业务数据/媒体清理或服务重启。完整SQL的新库无需重复执行这些增量。

[2026-09-30 原生视频与角色音色](2026-09-30-native-video-voice/README.md)：三张增量表，阶段基线为 32 张表。既有项目保持历史模式，迁移并部署同版 Worker 后才启用原生视频功能。

[2026-09-28 成片合成与导出](2026-09-28-episode-assembly/README.md)：三张成片表和 `media_files.video_metadata`，可使用 Python 升级程序安全重入；阶段基线为 24 张表。

[2026-09-29 时间轴剪辑](2026-09-29-assembly-timeline/README.md)：同一分镜的多个片段、稳定片段标识、删除保留记录、保存幂等回执及合成预览任务；阶段基线仍为 24 张表。

[2026-09-30 批量生成](2026-09-30-generation-batches/README.md) 和 [2026-09-30 声音制作](2026-09-30-audio-production/README.md)：两张批次表、三张声音表及音频类型约束扩展；阶段基线为 29 张表。升级后再启用对应功能开关。

[2026-10-02 用户与项目协作](../../plans/2026-10/2026-10-02-用户权限与共同创作设计.md)：独立 MySQL 测试覆盖权限、撤权和复制，迁移测试覆盖拆分、回滚和重入。历史作者保持未知，所有权必须显式指定；注册不会领取历史数据。

[2026-10-02 Agent 创作模式](2026-10-02-agent-mode/README.md)：独立 MySQL 测试覆盖旧库关闭功能时的启动兼容、显式迁移重入、严格结构核验、私有会话层级、本人候选隔离与采用作品共享。

迁移测试保留在 `backend/tests/integration`，通过 `backend/scripts/run_integration.py` 运行。测试 fixture 创建随机隔离数据库，从当前总 SQL 建库，再在隔离库内模拟旧结构和历史数据，验证迁移、重入和数据保留。迁移 SQL 和 Python 回填是运维交付的一部分，不能因为它们不被运行时 import 就当作无引用代码删除。


2026-10-11 当前 `short_drama` 已完成 018 的三条结构 DDL 及 019 的七条结构 DDL并独立回读；019 新增两张表，当前完整 SQL 为 101 张表。旧来源全 NULL，角色版本、版本媒体和当前指针均 0；角色回填及七角色同版部署未执行，不能称完整升级流程通过。准确 SQL、指纹和未执行边界见[019 实际执行记录](2026-10-05-infinite-canvas/README.md#2026-10-11-当前业务库-019-实际结构执行记录)。历史阶段表数与原验收失败保留。

2026-10-27 新增[剧本变更记录](2026-10-27-script-revisions/README.md)：`project_script_revisions` 保存AI替换、整篇导入、助手采用及恢复前后快照，当前完整结构121表。本机 `short_drama` 已实际执行并重入通过，不回填或改写历史正文。上述 Agent 加固迁移的“尚未执行”是原阶段记录；本次只读 `agent_migration.py --precheck` 实际返回 ready／gaps=[]，未重新执行其旧 SQL。
