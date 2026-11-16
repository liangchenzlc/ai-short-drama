# 任务计划增量迁移

为 `agent_tasks` 增加非空 JSON `plan`，默认 `{"steps": []}`，扩展现有 `ck_agent_tasks_objects`，只允许对象。步骤由后端入口校验；沿用 `plan_revision`，不新增表或版本列。既有任务版本及所有其他字段保持原值。

执行前保存完整、可恢复的外部数据库备份，停 API、调度器和 Worker。在同一个 MySQL 8.0.21+ 连接按顺序执行 `000_precheck.sql`、`001_add_task_plan.sql`、`002_verify.sql`，保存预检库名、任务数和最终 `ready` 输出。预检要求 `plan` 不存在，原对象约束已启用且恰为 selected_skills/effective_state/media_usage 三项检查。

迁移使用一个原子 ALTER，并以连接内临时表逐字段核对原任务、空计划及默认值和约束。MySQL DDL 隐式提交，不支持整次事务回滚。脚本不支持重复升级；已升级环境应检查目标结构，勿删除计划列重新执行。失败保留现场与备份，根据已执行状态向前修复；恢复备份会丢失备份后的写入。

此迁移仅在隔离 MySQL 测试库验收，应用库执行由控制者在审阅后负责。完整新库使用 `docs/database/schema/schema.mysql8.sql`，无需执行增量。部署含本字段的后端前完成迁移，并协调同版前端/API/Worker。
