# 创作工作台离线迁移

目标结构为当前 ORM 导出的 122 表。此迁移已在随机隔离 MySQL 验证；实际应用库尚未升级，等待 Task21 完整验收后的 Task22 同版切换。新空库直接使用[完整 SQL](../../schema/schema.mysql8.sql)，不执行本增量。

唯一入口为 [workbench_migration.py](../../../../backend/scripts/workbench_migration.py)。[001-workbench-domain.sql](001-workbench-domain.sql) 只能由该入口在精确清理后执行，不能直接导入，也不再叠加已退役的正文、修订、声音、原生声线或时间轴独立迁移脚本。

## 数据范围

只清理已获准的普通创作测试图，包括旧正文、素材／镜头、图片组、声音／隐藏成片、私人制作输入及关联记录。先释放循环引用，再按依赖删除精确主键集合；仅对已证明为空的创作表按目标结构重建。保留表通过实际 ALTER 更新，不通过删除保留行解决结构差异。

保留 Project 身份、账号与模型配置、个人资源、画布、原始任务／AI 调用／批次、助手历史与共享 MediaFile；不批量删除 MinIO 对象。每个保留的普通 Project 建一个空当前 Workspace、默认设置和空故事文档，不预建实际分集，不猜测旧文本归属。原始请求、来源名称与供应商结果保持原样，缺少稳定工作台／分集身份的旧来源不能重试或采用。

冻结旧结构来自 [legacy fixture](../../../../backend/tests/fixtures/workbench_legacy/schema.mysql8.sql)。未知表、外键、未审阅 JSON 引用、范围外创作行或结构差异均产生 blockers；不能扩大清理集合、关闭外键或临时放宽 NULL 约束来通过迁移。

## 预览、备份与执行

先停止 API、调度器、Worker 及其他写入进程，核对当前连接指向明确授权的目标库。以下命令均从 `backend/` 执行；占位库名和文件路径须替换为本次审阅值，连接凭据沿用受保护配置，不写入命令或报告。

```powershell
uv run python scripts/workbench_migration.py --preview --output ../.runtime/workbench-migration/preview.json
uv run python scripts/workbench_migration.py --verify --expected-database reviewed_database --manifest ../.runtime/workbench-migration/preview.json
```

不带模式参数也只预览。清单记录目标库、旧／目标结构摘要、迁移 SQL 摘要、精确删除主键、保留指纹与历史来源；必须审阅全部 blockers 和删除集合。verify 不要求备份，校验保留指纹和普通项目集合并报告工作台不变量；旧结构在迁移前可能尚不满足这些不变量，不能据此宣称目标就绪。预览后结构或数据变化会使 apply 拒绝，需重新预览审阅。

使用外部 `mysqldump` 生成包含全部原表结构和行的 SQL 备份，保留标准 dump 头、目标库名及完成标记。不要使用占位 SQL、部分表备份或第二套 JSON 备份链。例如凭据可由仅本人可读的客户端配置文件提供：

```powershell
mysqldump --defaults-extra-file=private-client.cnf --single-transaction --hex-blob --no-tablespaces --set-gtid-purged=OFF --skip-add-locks --result-file=../.runtime/workbench-migration/backup.sql reviewed_database
uv run python scripts/workbench_migration.py --apply --expected-database reviewed_database --manifest ../.runtime/workbench-migration/preview.json --backup-file ../.runtime/workbench-migration/backup.sql
uv run python scripts/workbench_migration.py --verify --expected-database reviewed_database --manifest ../.runtime/workbench-migration/preview.json
```

apply 必须同时匹配实际数据库名、当前完整预览和完整 SQL 备份。阶段文件写入 `.runtime/workbench-migration/<database>-<uuid>.json`，记录预览与 SQL 摘要、备份绝对路径及 SHA-256，依次记录 validated、creation_data_committed、ddl／语句序号、ddl_complete、complete；失败记录 failed 和 failed_phase。

迁移后核对 preserved_fingerprints 与 standard_project_ids 未变，active_workspace_invariant_violations 和 legacy_retryable_sources 均为 0。再对比升级库与新建库的列类型、NULL、默认值、索引、外键和 CHECK 表达式／启用状态，表数相同不足以证明等价。前端、API 与 Worker 必须同版部署后再恢复写入。

## 失败恢复与验证边界

MySQL DDL 隐式提交；删除数据阶段可能已经提交，随后失败不能通过一个事务整体回滚。保留原预览、备份与阶段文件，停止入口，依据 failed_phase／语句序号核对现场。脚本不自动重跑、清空重建或从中途猜测恢复；先将真实 SQL 备份恢复到明确选定的隔离库，核对原表结构与行指纹，再按已审阅恢复流程处理目标库。

[集成测试](../../../../backend/tests/integration/standard/projects/test_workbench_migration.py)覆盖精确删除、未知外键／JSON 拒绝、保留指纹、真实 mysqldump 的随机库恢复、提交后 DDL 失败及恢复、占位备份拒绝，以及升级／新建结构语义等价。Task17 的该门为 16 项通过，实际应用库未执行；完整业务、真实存储与浏览器验收仍归 Task21，实际升级归 Task22。
