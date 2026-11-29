# 数据库设计

完整建库 SQL 为 **125 张表**；[模型配置增量](migrations/2026-11-29-provider-connections/README.md)已在隔离库演练，未应用到应用库。[导演计划增量](migrations/2026-11-26-director-plan/README.md)未应用到本机应用库。结构以 [SQLAlchemy Domain](../../backend/src/short_drama/domain) 和 [schema.mysql8.sql](schema/schema.mysql8.sql) 为准。2026-11-13 已使用唯一[工作台离线迁移](migrations/2026-11-11-workbench-domain/README.md)完成实际库升级及同版服务恢复，原 checkout 的 `main` 已到审查通过的业务提交 `3fac355593b9110575f2a7aefda3fecf2adfa8d1`。实际原账号手工链及备份恢复已验证，Task22 操作／文档独立审查已通过；详见[验收记录](../reviews/2026-11-11-创作工作台领域重构-验收.md)。下方日期记录保留对应阶段事实。后端保留 API → Service → DAO → ORM；ORM 按业务及具体功能组织。

迁移默认只预览精确删除清单与保留指纹；verify 要求目标库名及同一预览，apply 另需真实外部 mysqldump SQL 备份。只清理获准的普通创作测试图，为保留的普通 Project 建一个空当前 Workspace，不把旧文本猜分集。Project 身份、账号与配置、个人资源、画布、原始任务／调用／批次和共享文件保留，MinIO 对象不批量删除。未知依赖拒绝执行；失败恢复依赖备份和阶段记录，MySQL DDL 不支持整次迁移事务回滚。

制作输入统一存放 `user_creation_drafts`：`workspace_id` 非空，Workspace/Project 复合外键保证归属，唯一键为 `(user_id, workspace_id, object_id, purpose)`。资产移除 `prompt/model_id/reference_media_ids`，镜头移除 `reference_media_ids/image_settings/video_prompt/video_settings`；已有任务原始请求和不可变制作快照的历史输入保持原样。当前工作台可写、归档本人只读、丢弃不可读。

助手候选 `agent_artifacts` 使用可空 `workspace_id/episode_id`：普通创作候选必须带真实工作台归属，分集及资产／镜头引用由复合外键约束在同一工作台，镜头引用另由入口核对真实分集；画布历史保留两者为 null。旧 `script_id/parent_script_id` 外键已从现行模型移除。归档候选可读、不可写，丢弃候选不再提供业务访问；原始任务、调用、消息、回执和账号记忆不随工作台切换删除。

声音与隐藏成片以 Workspace 归属：`project_sound_modes`、`project_voice_defaults` 的主键为 `workspace_id`，通过 `(workspace_id,project_id)` 外键约束同一 Project；`project_assemblies.workspace_id` 唯一。`project_assembly_clips` 同时使用 `(assembly_id,workspace_id)` 与 `(shot_id,workspace_id)` 真实复合外键，独立上传片段允许 `shot_id=NULL`，共享媒体仍按 Project 校验。`project_sounds`、`sound_media_references`、`project_render_jobs` 沿 Assembly，`character_voices` 沿 Asset，`shot_dialogues` 沿 Shot 解析归属，不重复添加 Workspace 列。初始及后续工作台沿原声音功能开关建立模式，不复制旧配置；任务冻结原 Project／Workspace／Assembly。

## 历史结构记录

2026-11-11：[分镜按集隔离与统一时长](migrations/2026-11-11-storyboard-episodes/README.md)曾在开发库执行无损 DDL，9 条镜头保留并归第 1 集，时长 CHECK 扩为 1000–3600000 毫秒；该阶段使用的 episode_number 已由目标结构的稳定 Episode 外键替代。

2026-11-04：[配置、账号记忆与 MCP 迁移](migrations/2026-11-03-settings-module/README.md)曾在隔离 MySQL 预演并在开发库备份后执行，阶段结构为 121 表。

2026-10-30：[助手运行底座迁移](migrations/2026-10-29-assistant-runtime/README.md)按001→005达到122表，006离线切换后为121表；审计归档后删除退役要求表及监督字段，原消息与成果保留，`assistant-runtime.1` 不恢复旧 checkpoint。各阶段执行边界以原迁移记录为准，本轮不叠加这些旧脚本。

2026-10-28 已在当时配置库执行[退役写作清理](migrations/2026-10-28-source-restructure/README.md)：清空获准测试业务数据，删除 project_novels、project_story_outlines、novel_script_records 三张退役表；保留账号、模型配置、助手偏好、个人 Skill 与有效画布偏好，核对保留数据指纹。不删除 MinIO 对象。旧说明保存在[历史记录](../reviews/2026-10-28-重构前数据库与写作契约记录.md)，其中旧分集、成员与多层素材表不能作为当前结构依据。

同日已在当前库执行[剧本纯文本结构迁移](migrations/2026-10-28-plain-script/README.md)：移除当前剧本及历史快照中旧 Quill 格式列，正文和版本仍是权威数据。

2026-10-29 新增[执行图与范围迁移](migrations/2026-10-29-assistant-runtime/README.md)：稳定 Run 线程、typed checkpoint 与父子执行范围，移除任务级单操作唯一约束。仅在专用 MySQL 临时库完成增量预演，应用库尚未执行。

## 当前表目录

下表按 ORM 所在业务包分组；字段、索引、CHECK 与外键细节见完整 SQL，不能仅凭表数判定结构就绪。

| 业务 | 数量 | 表 |
| --- | --- | --- |
| ai_config | 4 | `ai_provider_connections`、`ai_model_configs`、`ai_model_config_receipts`、`user_model_preferences` |
| assistant | 27 | `business_tool_invocations`、`agent_artifacts`、`agent_attachments`、`agent_batch_undos`、`agent_conversation_summaries`、`agent_conversations`、`agent_discussion_revisions`、`agent_events`、`agent_execution_scopes`、`agent_graph_checkpoints`、`agent_graph_writes`、`agent_media_requests`、`agent_memory_forget_rules`、`agent_memory_items`、`agent_memory_jobs`、`agent_memory_revisions`、`agent_memory_sources`、`agent_messages`、`agent_operations`、`agent_preferences`、`agent_runs`、`agent_skills`、`agent_task_controls`、`agent_task_inputs`、`agent_tasks`、`agent_tool_calls`、`agent_turns` |
| canvas | 49 | `canvas_binary_references`、`canvas_binary_resources`、`canvas_channel_models`、`canvas_creation_attempts`、`canvas_creation_resources`、`canvas_director_scenes`、`canvas_drawing_media_references`、`canvas_drawing_versions`、`canvas_drawings`、`canvas_edges`、`canvas_generation_media_deletions`、`canvas_library_asset_references`、`canvas_library_assets`、`canvas_library_folder_items`、`canvas_library_folders`、`canvas_local_jobs`、`canvas_media_references`、`canvas_model_catalogs`、`canvas_node_user_states`、`canvas_nodes`、`canvas_project_folder_items`、`canvas_project_folders`、`canvas_render_jobs`、`canvas_render_media_references`、`canvas_resource_chunks`、`canvas_resource_copy_sources`、`canvas_resource_deletions`、`canvas_resource_uploads`、`canvas_results`、`canvas_revision_drawing_references`、`canvas_revision_media_references`、`canvas_revision_user_states`、`canvas_revisions`、`canvas_style_media_references`、`canvas_style_preferences`、`canvas_style_profiles`、`canvas_task_bindings`、`canvas_task_media_references`、`canvas_task_text_deltas`、`canvas_timelines`、`canvas_tool_runs`、`canvas_tool_submissions`、`canvas_user_binary_references`、`canvas_user_media_references`、`canvas_user_states`、`canvas_workspace_user_states`、`canvas_write_receipts`、`project_canvas_settings`、`project_canvases` |
| creation | 24 | `asset_version_media_references`、`asset_versions`、`assets`、`character_voices`、`episode_script_revisions`、`episodes`、`project_assemblies`、`project_assembly_clips`、`project_render_jobs`、`project_sound_modes`、`project_sounds`、`project_voice_defaults`、`project_workspaces`、`script_shot_records`、`shot_assets`、`shot_dialogues`、`shot_images`、`shot_scripts`、`shot_videos`、`sound_media_references`、`story_documents`、`subjects`、`user_creation_drafts`、`workspace_settings` |
| generations | 4 | `ai_generation_records`、`async_tasks`、`generation_batch_items`、`generation_batches` |
| identity | 7 | `audit_events`、`auth_rate_limits`、`email_challenges`、`email_outbox`、`mcp_access_tokens`、`user_sessions`、`users` |
| media | 6 | `image_group_items`、`image_groups`、`image_operations`、`media_assets`、`media_files`、`resource_imports` |
| projects | 1 | `projects` |
| skills | 2 | `agent_skill_settings`、`agent_skill_versions` |

模型通过 `(owner_user_id, connection_id)` 引用本人连接；连接持有共享地址和加密鉴权，模型行保存请求 ID、公开运行参数与各自状态。配置和导入回执仅保存请求指纹及非秘密结果。切换见[供应商连接迁移](migrations/2026-11-29-provider-connections/README.md)。

## 归属、版本与事务

- projects由所有者独占，当前创作归属由active_workspace_id确定。shot_scripts持稳定workspace_id、episode_id，分别以复合外键约束Workspace/Project和Episode/Workspace；不持久化episode_number。shot_assets同时通过Shot/Workspace、Asset/Workspace两条复合外键防止跨工作台关联，并保留Shot/Project外键。
- workspaces.episodes_version保护实际分集集合，episodes.shots_version保护本集镜头增删和排序；资料、关联及媒体使用镜头自身row_version，排序与补位不推进其余镜头行版本。ID及版本对外均为十进制字符串。旧项目级正文指针、写作／镜头令牌及 episode_number 已从目标模型移除，不映射为分集令牌。
- 镜头活动顺序唯一键为(episode_id,active_position)，查询索引为(episode_id,deleted_at,position,id)。删除镜头／分集紧缩所属集合并解除镜头资产关联；删除资产一次查询同工作台受影响关联和镜头，经实体守卫统一flush，每个镜头行版本推进一次。媒体、文件及历史保留，普通查询和封面／预览排除已删镜头和分集。
- 普通项目创建时，同事务建立首个 project_workspaces、workspace_settings 与 story_documents，并回填 projects.active_workspace_id；画布项目不建立这些记录。当前指针的复合外键保证工作台属于本项目。设置与故事文档各有独立 row_version；旧 project_story_settings 及其项目级 API 已退役。
- Workspace 切换沿用 Project 锁并在一次事务核验项目、当前指针和设置令牌；按 archive_current 归档或丢弃原记录，新建身份仅复制保存的设置与原文（显式 NULL 保留），不建分集。sequence 包含丢弃记录，恢复不改序号或实体编辑版本；恢复始终归档被替换当前。只有 active_workspace_id 决定当前，非当前记录恰为归档或丢弃；状态 CHECK 拒绝两时间同时非空。creation_key/hash 保留幂等身份及 archive_current 摘要，重放不再次切换、不复活丢弃记录。列表按创建序号降序，仅当前页批量聚合在用分集、主体、资产、镜头计数。
- subjects 通过 workspace_id 继承项目访问权与当前工作台写入守卫，资料按主体独立 row_version 保存。name_key 使用 utf8mb4_0900_bin，并按 `(workspace_id,kind,name_key)` 唯一；主体归档仍占名，可编辑及恢复。summary 为 TEXT（入口最多 65,535 UTF-8 字节），description 为 MEDIUMTEXT（入口最多 1 MiB UTF-8），profile 只保存类型专属字段。
- 私有 Agent 候选同时校验作者及原项目／工作台访问权。旧普通创作建议只保留冻结历史读取，采用入口及新创作工具延期；画布与已接通媒体采用沿原真实身份执行。
- episode_script_revisions 保存分集破坏性正文变更的前后内容与版本，与稳定 Episode 同属 Workspace；普通按键编辑不逐次记录。ProjectScript 及其修订表已退役。
- async_tasks 的幂等请求、生成来源快照、原始输出和业务归档共同支撑恢复；恢复保存复用已收到输出，不重复请求供应商。DAO 不提交事务，组合 Service 共享 Session。
- 普通创作生成冻结 project_id/workspace_id/episode_id 和 source_row_version；HTTP source 的 row_version 仍表示目标实体并发令牌。私人草稿后改不重算旧请求。script_shot_records 删除旧 project_scripts FK，改为非空 workspace_id、episode_id、source_row_version，分别用 Episode/Workspace 与 Shot/Workspace 复合外键约束归属；批次/镜头唯一键及可空模型引用保留。来源记录只由普通生成采用的锁内入口写入，无通用 CRUD 创建入口。
- 媒体保存稳定 MinIO 定位与元数据，签名 URL 不作持久身份。声音与成片上传失败时，独立核对数据库是否已引用，再按准确对象版本补偿清理。
- 手工作品图片沿用 image_groups/image_group_items：upload 组为 completed、task_id 为空，MediaAsset.record_id 可空。MediaAsset 权限从 MediaFile 继承。shot_images 仅作当前图片投影，layout/resolution/prompt 可空且没有 state；撤下删除该投影、解除组 active_slot，保留图位与文件。
- shot_videos 保存上传与生成的视频历史，唯一键为 (shot_id,media_id) 与 (shot_id,active_slot)，active_slot 只允许 1 或 NULL；切换/撤下保留旧行。结果行删除 duration/resolution/prompt/model_id/first_frame_media_id/context_hash/state，生成参数从 MediaAsset 可空 record 的冻结 request_data 读取，播放时长只用 MediaFile.duration_ms。视频历史通过 Shot 的稳定 Workspace/Episode 核对归属，不为文件增加工作台身份；删除所有者保留历史与最后槽，普通入口拒绝已删目标。
- scope 0–2 的 HTTP 会话入口已退役；现行 V3 引擎、Harness 任务、私有候选和有效运行记录继续维护。已有范围列不因源码命名变更盲目删改。

## 保持完整 SQL 同步

在 backend 目录执行：

```powershell
uv run python scripts/export_schema.py
uv run python scripts/export_schema.py --check
```

export_schema 仅生成／比较规范 SQL，不执行 DDL。`check_db_schema.py` 仅在明确配置的目标库升级后检查表和列存在，不替代完整类型、默认值、索引及约束核对。本次实际结构核对中，仅 `business_tool_invocations.ck_business_invocations_source` 的 ASCII／UTF8MB4 字面量 introducer 原文不同，raw 结构不全等；经独立核对，该列为 `VARCHAR(16) / ascii / ascii_bin / NOT NULL`，启用状态及其余结构一致，语义等价。原差异和严格比较失败均保留在[实际迁移记录](migrations/2026-11-11-workbench-domain/README.md)。迁移清单见[迁移索引](migrations/README.md)。

## 初始化与升级

新库使用 MySQL 8.0.21+、utf8mb4、UTC 及严格 SQL 模式，只在明确选定的空库执行完整 SQL。完整脚本不创建数据库、不选择业务库、不导入数据；循环引用的命名外键在相关表创建后补建。

已有数据库不可用完整脚本覆盖，应用不会自动迁移。本轮已只使用[工作台离线迁移](migrations/2026-11-11-workbench-domain/README.md)，核对冻结旧结构、精确清单、保留指纹和备份后完成实际升级；不叠加退休的正文、声音、原生声线或时间轴独立脚本。该删除范围只适用于已获准清理的普通创作测试数据，其他数据集必须先明确授权与结构。已升级的本机库不应重复 apply。

## 验证

快速测试校验 ORM、导出 SQL 与接口契约；MySQL 集成测试用随机命名且以 _test 结尾的独立库验证锁、并发、外键和约束，结束仅删除该临时库。测试连接需要 CREATE／DROP DATABASE 权限；应用日常连接不因此获得全局权限。RabbitMQ、MinIO 和供应商真实调用分别按测试级别显式启用。
