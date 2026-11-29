# 2026-11-29 · 供应商连接与模型配置

完整 SQL 为 125 表。增量新增 `ai_provider_connections` 和 `ai_model_config_receipts`；`ai_model_configs` 改由 `(owner_user_id, connection_id)` 引用共享地址和加密鉴权。原模型 ID、版本、默认、画布绑定、任务与历史快照不改写。测试专用的冻结连接不会进入用户设置目录。

## 切换顺序

1. 从 `backend/` 核对本次连接的目标库和该库原加密主密钥。确认到达含[导演拍摄计划](../2026-11-26-director-plan/README.md)的 123 表基线，且[旧版统一模型运行时](../2026-10-06-host-model-runtime/README.md)已回填完成。新库只执行[完整 SQL](../../schema/schema.mysql8.sql)，不跑本迁移。
2. 执行 `uv run python scripts/provider_connections_migration.py --precheck`。预检不写库、不打印密钥。核对未绑定的目录项、地址、旧 Key 不一致、合并后凭据身份被改变的模型及自定义名称候选；报告中的进行中助手任务、记忆作业、无加密快照的生成记录或不兼容地址必须先处理。来源域名不同或全套鉴权不同不合并。
3. 停止应用写入和 Worker；用 `mysqldump --single-transaction --set-gtid-purged=OFF --no-tablespaces` 备份，恢复到隔离库并核验结构、行数与引用后才切换。停写后对目标库再做一次预检，审阅结果后运行 `uv run python scripts/provider_connections_migration.py --apply --reviewed`。不要手工连续执行 [001-expand.sql](001-expand.sql) 和 [002-finalize.sql](002-finalize.sql)；脚本在两段 DDL 之间负责回填。
4. 重新运行 `--precheck`，应为 `stage=ready`。核对模型无空 `connection_id`、同账号复合外键、模型 ID／版本／默认和画布绑定，再启动同版 API、Worker 和前端。抽查多模型卡片、画布选模与已授权的供应商测试。

## 失败与恢复

MySQL DDL 有隐式提交。停在 `backfill` 时保留现场，核对原因后用同一主密钥重入；不要重建模型表。最终切换删旧列，不提供反向 DDL。需要回退且尚无新写入时，恢复已核验的备份并配对旧版本；有新写入时先备份现场，不能直接覆盖。

**验收状态：** 在专用隔离 MySQL 上通过 123→125 表、稳定模型 ID／版本及画布绑定核对；同一原始备份用 `mysqldump` 导出，恢复到另一空库后预检一致、可再次迁移。未操作应用库。
