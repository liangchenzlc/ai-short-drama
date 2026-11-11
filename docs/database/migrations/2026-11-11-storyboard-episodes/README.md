# 分镜按集隔离与统一时长

本迁移不新增剧集管理表。`shot_scripts.episode_number` 默认 1、范围 1–1000；活动顺序唯一键变为 `(project_id,episode_number,active_position)`。`script_shot_records.script_id` 可空，以便本机正文只在现有生成任务中冻结，不制造服务端剧本副本。作品集合版本仍共享。

已有库先备份 `shot_scripts`、`script_shot_records` 并暂停相关写入，确认当前没有 `episode_number`，按顺序执行 [001-storyboard-episodes.sql](001-storyboard-episodes.sql) 和 [002-shot-duration.sql](002-shot-duration.sql)。002 将镜头时长 CHECK 从 1000–10000 扩为 1000–3600000 毫秒；新写入接口要求整秒，数据库不追改历史时长。视频生成统一读取已有 `shot_scripts.duration_ms`，不增加时长字段。SQL 只适用于各自迁移前结构，不重复执行；已部分执行时按实际字段和索引补齐剩余 DDL。MySQL DDL 隐式提交。新库只执行完整 schema，不重放此迁移。

执行后核对两表原有列值和行数、镜头集号默认值、三列唯一键、列表索引、集号及新时长 CHECK，以及来源外键保留且列可空。先部署同版 API 和 Worker 再恢复生成。没有业务数据或媒体删除。

2026-11-11 两份 SQL 均已在本机当前配置 `short_drama` 执行。`shot_scripts` 9 条、`script_shot_records` 0 条；原数据快照和执行核验保存在本机 `.runtime/storyboard-rework-20261111/`，001 前备份为 `database-before.json`，002 前备份为 `database-before-duration.json`。所有旧镜头归第 1 集，002 前后 9 条镜头全部列值相同。隔离 MySQL 测试覆盖两集 CRUD、助手删除／排序／撤销及生成结果应用，并验证从旧结构升级后原列值不变。
