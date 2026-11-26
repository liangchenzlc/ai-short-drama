# 导演工作流拍摄计划

`001-director-plan.sql` 仅创建 `agent_director_plans`，关联现有 `agent_tasks`。没有回填或删除；现有分镜、生成任务、Skill 版本与媒体不变。

- 新库执行完整建库 SQL。已使用现行工作台结构的旧库，确认目标库和备份后，使用 MySQL 客户端先执行本目录的 `001-director-plan.sql`，不重跑历史迁移。
- 同版本 API、Agent Worker 和生成调度器需要这张表。核对主键、任务外键与 `idx_director_plans_queue` 后发布同版服务。
- 在 `backend/` 先运行 `uv run python scripts/publish_builtin_skills.py` 核对目录，再在**已获授权**的目标环境加 `--apply`，用现有发布器登记「对白反应」「悬念揭示」的不可变版本。不要用测试资源覆盖应用版本。
- 回退应用时保留该表及已生成作品。不要删表来撤销已批准的生成：已受理的原生任务与收据独立结算。

应用库与正式 Skill 目录尚未执行本次发布。
