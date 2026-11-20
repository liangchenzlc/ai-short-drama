# Skill 集合容量增量

仅将 `agent_skill_versions.ck_agent_skill_version_package` 的资源数量上限从 31 改为 63，仍校验 metadata 为对象、resources 为数组；无新表或数据回填。

DDL 由现有迁移脚本从 ORM 生成。在 `backend/` 运行：

```powershell
.venv/Scripts/python.exe -X utf8 -B -m scripts.agent_system_migration --write --skill-package-only
.venv/Scripts/python.exe -X utf8 -B scripts/export_schema.py
```

核对 Settings 指向目标库后，仅执行本项：

```powershell
.venv/Scripts/python.exe -X utf8 -B -m scripts.agent_system_migration --apply --skill-package-only
```

不要为本项运行全部历史迁移器或工作台离线重建。窄入口要求旧 CHECK 存在，按 ORM 比较表达式，可重复执行；变更后核验 CHECK 与版本行数。MySQL DDL 隐式提交。回退容量需先确认没有资源数超过 31 的版本，不能直接缩限。

2026-11-18 已对 `short_drama`（版本 20→20）及现有 UI 隔离库 `short_drama_ui_25d6c89004d0403fac59cf913f28484c_test`（版本 0→0）应用；再次执行均无待改项。服务进程由主代理统一重启。新库使用完整 schema。
