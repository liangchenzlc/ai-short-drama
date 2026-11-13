# 创作工作台离线迁移

当前 ORM 导出与本机应用库均为 122 表。2026-11-13 在 Task21 及整分支修复复审通过后，已完成实际备份恢复验证、唯一迁移 apply／verify、同版服务恢复与原账号手工链。原 checkout 的 `main` 已到审查通过的业务 HEAD `3fac355593b9110575f2a7aefda3fecf2adfa8d1`；Task22 操作／文档独立审查待完成。新空库直接使用[完整 SQL](../../schema/schema.mysql8.sql)，不执行本增量；本机已升级，不重复 apply。

唯一入口为 [workbench_migration.py](../../../../backend/scripts/workbench_migration.py)。[001-workbench-domain.sql](001-workbench-domain.sql) 只能由该入口在精确清理后执行，不能直接导入，也不再叠加已退役的正文、修订、声音、原生声线或时间轴独立迁移脚本。

## 2026-11-13 本机实际执行记录

目标经 Settings／compose 核对为 `short_drama`。证据与完整备份保留在原 checkout 的 [actual22](../../../../.runtime/workbench-migration/actual22-20261113-root-01/)，不依赖实施 worktree。其他阶段证据及控制报告已持久复制，见[SHA／回读清单](../../../../.runtime/workbench-delivery/20261113-root-01/manifest.json)。逐项结果及边界见[验收报告](../../../reviews/2026-11-11-创作工作台领域重构-验收.md)。

- `inventory-before.json`：原库121表，2个普通Project、账号／配置／Canvas／原始历史和文件已盘点；原5任务均 succeeded，无待取消活动任务。原 API／前端／Worker／scheduler 均未运行，无原 writer 需要停止；未新增原本没有的 Worker／scheduler。
- `backup-02/backup.sql`：完整二进制 mysqldump **66,619,870 B**，SHA256 `fdbda9b50cb9850c85fb58c090f2f6286ba3fdd91356ebdee93d5d474178df42`。`backup-02/backup-verification.json` 为 `restore_verified`，随机库全部行、DDL与语义结构均相等，验证库已移除。原4份 localStorage 恢复稿另存原始备份，原记录未变；已消失的原 tab sessionStorage 无法重建。
- 原源码经5274项清单和新增／碰撞／index核对，以150条精确路径集成捕获基线后快进到业务 HEAD，原用户审查文档与本地配置保留。首次备份辅助元数据序列化失败发生在 dump／建随机库前；首次 apply 因原 checkout SQL 的 CRLF 原始摘要不同而 `manifest_mismatch`，发生在 apply 阶段文件／写入前。两次拒绝均保留，未放宽守卫；随后使用原 checkout 生成的 `preview-02.json`（2项目／56精确删除键／0 blockers）。
- 唯一迁移 apply exit0、阶段 `complete`／最后语句59；CLI verify exit0。`verification-after.json`：122表、全部保留指纹相等、2个普通项目各有一个空首Workspace，旧来源可重试数0、原MediaFile可读且字节相同；schema_digest 为 `0d668cdf66df024a58acde19d3d077ea71602991c9bdd5663542ef289cb770c3`。
- 严格 raw 结构比较曾失败，唯一差异是 `business_tool_invocations.ck_business_invocations_source` 的实际 `_ascii'assistant'/_ascii'mcp'` 与新建库 `_utf8mb4'assistant'/_utf8mb4'mcp'`。列均为 `VARCHAR(16)/ascii/ascii_bin/NOT NULL`，CHECK启用状态及其余列／默认值／索引／外键／约束相同；独立审查确认相同ASCII值由列的coercibility2支配字面量coercibility4，语义等价。保留原始差异与严格失败，不称raw全等，不改DDL或做全局归一化。
- 同版 API8000／宿主8080／Canvas8082 已恢复。原账号新验收Project完成手工保存、实际PNG／MP4、公共生命周期API准备归档、真实弹窗查看／回溯及三份媒体HTTP字节比对，随后精确删除并读404。原两个普通Project仍row1／空首Workspace，Canvas不变；5任务／5调用记录／5模型配置与原文件保留。手工链后四张全表指纹变化仍记录；仅精确排除该样本Project1、MediaFile3、关联MediaAsset3、AuditEvent75后，`final-retained-subset-verification.json` 证明全部原保留指纹严格相等。

原5条历史可读、重试返回409，但它们原本均 succeeded、无adoptable资产，不能充当真实失败旧目标采用的动态证明；来源专属拒绝证据仍来自唯一CLI与隔离集成测试。首次镜头关联保存已提交却响应15s超时，重开相同选择保存200／548.7ms，无第二次实体／版本变更，原因未确立。已知测试失败、其他限制及延期继续保留在验收报告。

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

[集成测试](../../../../backend/tests/integration/standard/projects/test_workbench_migration.py)覆盖精确删除、未知外键／JSON 拒绝、保留指纹、真实 mysqldump 的随机库恢复、提交后 DDL 失败及恢复、占位备份拒绝，以及升级／新建结构语义等价。Task17 当时该门为16项通过、未操作应用库；Task21 后续完成隔离完整业务／真实存储／浏览器验收，Task22 已完成上方实际升级操作，最终操作／文档独立审查待完成。
