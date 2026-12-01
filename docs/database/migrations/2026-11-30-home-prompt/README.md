# 2026-11-30 · 首页一句话创作

在 125 表结构上放宽三个现有 CHECK：`media_files` 接受 TXT 和 Markdown 的 MIME，`media_assets` 接受 `document`，`agent_attachments` 的文本附件可同时保存正文与原件引用。不新增表、不回填、不移动存储对象。项目、工作台设置、会话首信与建项回执沿用原表。

- 新建数据库直接执行[完整结构](../../schema/schema.mysql8.sql)。已有数据库先核对[上一阶段基线](../2026-11-29-provider-connections/README.md)，备份并暂停写入，再对核准的目标库执行 [001-project-documents.sql](001-project-documents.sql)。三个 `ALTER` 分别提交；部分失败后可重跑同一脚本。
- 从 `backend/` 用 `scripts/check_db_schema.py` 核验，再启动同版 API 与 Worker。旧版不认识 `document`；已有新格式写入后，不要直接收紧约束或删掉原件作为回退。

已在隔离的 MySQL 旧结构上连续执行两次，三项约束均与 125 表全量结构一致。未执行应用库迁移。
