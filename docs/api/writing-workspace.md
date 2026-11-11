# 剧本创作工作台接口

适用于 standard 项目，项目仅所有者访问。路径均在 /api/v1 下，E 表示 /projects/{project_id}，W 表示 E/workspaces/{workspace_id}。HTTP 响应中的 ID 与并发版本均无损输出为十进制字符串，前端请求须发送字符串，不得转为 Number。入口沿用现有 Identifier，接受正整数或十进制字符串，并按相同的正 uint64 规则解析；领域与 DTO 内部使用 int。时间为 UTC ISO 8601，写请求沿用 Cookie、同源 Origin 和 CSRF 校验。

> 2026-10-28：小说／大纲保存及 novel_script、story_outline、script_generate 场景已退役，不保留兼容 API。旧说明保存在[历史记录](../reviews/2026-10-28-重构前数据库与写作契约记录.md)。

## 工作台设置与故事

| 方法 | 路径 | 请求／响应 |
| --- | --- | --- |
| GET | `W/settings` | 当前完整设置及独立 row_version |
| PUT | `W/settings` | 完整业务字段 + row_version；返回保存后的完整设置 |
| GET | `W/story` | 故事文档及独立 row_version |
| PATCH | `W/story` | row_version + 实际修改字段；返回完整故事文档 |

两种响应均含 workspace_id、row_version、created_at、updated_at、created_by、updated_by。项目创建时初始化两份空文档；GET 不补建、不生成。归档工作台可读，写入返回 409 workspace_archived；错误项目归属、无权限或已丢弃工作台返回 404。

作品设置 PUT 的业务字段均需出现，允许保存未完成的设置：

| 字段 | 值域／默认值 |
| --- | --- |
| origin | idea / novel / outline / script 或 null；默认 null |
| source_text | 默认空字符串；最多 1 MiB UTF-8 |
| format | single / series；默认 single |
| planned_episode_count | 1–200 的整数或 null；默认 null |
| target_episode_duration_seconds | 1–3600 的整数秒或 null；默认 null，页面预设为 30 / 60 / 90 / 120 / 180 秒 |
| aspect_ratio | 9:16 / 16:9 或 null；默认 null |
| genre | 最多 120 字符的文本，支持自定义；默认空字符串 |
| visual_style | 最多 120 字符的普通文本；默认“写实电影”，空字符串表示取消，不限制为当前页面的六个选项 |
| audience_gender | all / female / male 或 null；默认 all，null 表示取消 |
| audience_age | all / young / middle / senior 或 null；默认 young，null 表示取消 |

source_text 保留所有空白、换行与空字符串。切换 origin 不清空来源原文；切换 format 或减少计划集数不新增、截断或删除实际分集，single 也可保留 planned_episode_count。保存无需模型或非空来源，不触发 AI、正文生成、媒体改写或工作台切换。

故事包含 logline（最多 2000 字符）、synopsis、world_background、global_outline（后面三项各最多 1 MiB UTF-8），默认均为空字符串。PATCH 只修改出现的字段；省略表示保留，空字符串表示清空，null 无效。保存全局大纲无需传回梗概等旧内容。

设置与故事分别使用自己的 row_version，初始为 "1"；内容实际变化才推进版本与更新审计，无变化保存或仅带版本的故事 PATCH 保留版本。两者的旧版本均返回 409 entity_version_conflict，即使提交内容相同也须核对版本。未知字段与不合法输入返回 422；422、409 均不部分写入。

## 当前文档

| 方法 | 路径 | 请求／响应 |
| --- | --- | --- |
| GET | `E/writing` | project_id、content_version、editing_script、confirmed_script_id、active_writing_tasks |
| PUT | `E/script` | content、content_version、script_id、change_source?；首次 script_id 为 null |

读取未创建的稿返回 null，不插入空稿。正文保留空白与换行，允许空串，最大 1 MiB UTF-8；每次受理保存推进 content_version，内容相同也推进，阻止迟到旧请求覆盖最后输入。409 writing_version_conflict 保留本机输入。非空当前剧本保存即生效；空稿取消可用状态，不回退旧稿。普通保存不能替代私有 Agent 候选采用回执。

剧本正文以纯文本保存，保留输入中的空白和换行；不再保存额外的富文本结构。

项目级 `GET/PUT E/story-settings` 已退役；作品设置与故事文档按工作台分别保存。

## 选区改写

POST /ai/generations/text 携带 Idempotency-Key，首次 202，同键同请求重放 200。source.scene 为 script_rewrite，必填 project_id、content_version、script_id、start、end、selected_text，instructions 必须非空。模型配置与参数沿用文本生成约定。

偏移是 Unicode 码点半开区间，浏览器必须将 UTF-16 偏移转换，禁止截断 surrogate pair。服务端验证所选区间逐字相等，只冻结选文与前后各最多 2000 码点；模型只返回替换文本，服务端拼接前后文。新请求不读取隐藏小说／大纲。

活动改写锁定整篇剧本，刷新 writing 可恢复任务投影，离页不取消任务。任务先持久化原始输出，再将正文、发布状态、并发版本、业务回执和任务成功同事务提交。空输出、截断、超限、取消、版本／目标变化均不覆盖正文。受理不明只核对或重放原体原键；恢复保存复用原输出，不重新调用模型。

| 错误码 | 处理 |
| --- | --- |
| writing_version_conflict／writing_target_changed | 409，保留输入并核对 |
| writing_target_busy | 409，目标已有活动任务 |
| writing_selection_changed | 409，选文已变 |
| writing_source_empty | 422，来源未保存非空内容 |
| writing_result_too_large | 422，结果超过正文上限 |
| writing_retry_requires_source | 409，需捕获当前来源后创建新请求 |

## 变更快照

GET E/script-revisions 提供无正文摘要分页，GET E/script-revisions/{id} 提供前后正文。普通按键编辑不逐次建快照。当前页面无历史恢复入口，助手待审写入链继续维护快照。

源码入口：api/v1/creation/writing/script、service/creation/writing/script、dao/creation/writing/script；前端 pages/creation/script、features/creation/writing、api/creation/writing、types/creation/writing。
