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

## 实际分集

| 方法 | 路径 | 请求／响应 |
| --- | --- | --- |
| GET | `W/episodes` | `{items,total,offset,limit,episodes_version}`；offset 默认 0，limit 默认 20、最大 100 |
| POST | `W/episodes` | Idempotency-Key + `{episodes_version,title?,outline?,script?}`；返回 `{episode,episodes_version}`，首次 201、同请求重放 200 |
| GET | `W/episodes/{episode_id}` | 分集详情 |
| PATCH | `W/episodes/{episode_id}` | `{row_version,title?,outline?,script?,change_source?}`；只更新出现的字段并返回详情 |
| DELETE | `W/episodes/{episode_id}?row_version=…&episodes_version=…` | 204，无响应 body；重读列表获取集合版本 |
| PUT | `W/episodes/order` | `{episodes_version,episode_ids}`；完整 ID 排列，返回全部摘要和新集合版本 |

新作品的实际分集为 0；只按 POST 内容逐条新增，不按计划集数补建。实际分集数量可以超过计划值，single／series 不改变已存在的分集。分集 ID 是大纲、正文和后续镜头的稳定身份，position 只表示从 1 开始的显示顺序，不用集号关联对象。

列表 items 只含 `id / position / title / outline_excerpt / has_outline / has_script / row_version / shots_version`。摘要最多 120 个字符，布尔值按文本是否为空串计算，均在数据库投影中生成；列表不载入大纲／正文全文。完整详情含 `id / workspace_id / position / title / outline / script / row_version / shots_version / created_at / updated_at / created_by / updated_by`。

title 最多 255 字符，title／outline／script 默认空字符串；outline、script 各最多 1 MiB UTF-8。文本保留所有空白和换行，允许只写大纲或空白正文；PATCH 省略表示保留，空字符串表示清空，null 和未知字段返回 422。HTTP 的 ID 和版本仍沿用文首 Identifier 规则，DTO 内部为 int。

标题、大纲、正文实际变化才推进本集 row_version（初始 "1"）；无变化保存保留版本与审计。PATCH 只核验本集 row_version，旧令牌返回 409 entity_version_conflict，不推进集合令牌。增删和实际重排推进工作台 episodes_version 一次，过期令牌返回 409 collection_version_conflict；DELETE 先核验集合版本，再核验本集行版本。增删和重排不要求其他分集的行版本，不改变其他分集的正文、大纲和 row_version。重排必须包含全部在用 ID 且每个只出现一次；原顺序重排保留集合版本。删除中间集在同一事务中逻辑删除并紧缩后续 position，普通详情和修订读取均返回 404。

同键同请求重放返回原创建分集的当前详情与当前集合版本，不重复推进集合令牌；同键异参或跨工作台复用键返回 409 idempotency_conflict。已删除创建身份的同请求重放返回 409 episode_creation_removed，不能复活分集。归档工作台可读，全部内容写入返回 409 workspace_archived；无权项目、已丢弃工作台、跨项目／工作台嵌套和已删除分集返回 404。

## 共享主体资料

| 方法 | 路径 | 请求／响应 |
| --- | --- | --- |
| GET | `W/subjects` | `{items,total,offset,limit}`；可选 kind；archived 默认 false，true 仅列出归档主体；offset 默认 0，limit 默认 20、最大 100 |
| POST | `W/subjects` | 必带 Idempotency-Key；`{kind,name,summary?,description?,profile?}`；首次 201，同请求重放 200 |
| GET | `W/subjects/{subject_id}` | 当前资料与独立 row_version |
| PATCH | `W/subjects/{subject_id}` | `{row_version,name?,summary?,description?,profile?,archived?,rename_mode?}`；只更新出现的字段 |
| GET | `W/subjects/{subject_id}/usage` | 仅 `{bound_asset_count,script_match_episode_count}` |

主体详情与列表项含 `id / workspace_id / kind / name / summary / description / profile / archived / row_version / created_at / updated_at / created_by / updated_by`。ID 与版本为十进制字符串，审计时间为 UTC；名称规范键与创建幂等数据不对外暴露。kind 为 character、scene、prop，创建后不可修改。新增主体不自动建立资产。

name 去首尾空白后非空，最多 255 字符。名称规范键按 NFKC、去空白、转小写计算，规范键也最多 255 字符，超限 422，不截断。同工作台、同类型名称唯一，归档主体继续占名；冲突返回 409 subject_name_conflict，details 为 `{existing_subject_id,archived}`，身份仍为十进制字符串。

summary 默认空串，最多 **65,535 UTF-8 字节**，与 TEXT 物理容量一致；description 默认空串，最多 1 MiB UTF-8。profile 默认 `{}`，PATCH 的 profile 整体替换，所有字段可省略或保留空串，拒绝 null、未知字段及不属于当前 kind 的字段。简介与详情只保存在各自字段，不放入 profile；各自由文本字段最多 1 MiB UTF-8。

| kind | profile 字段与选项（枚举均允许空串） |
| --- | --- |
| character | gender：未知／女／男／其他；age、identity 为文本；role：主角／配角／反派／群像角色／其他 |
| scene | location：内景／外景／内外景；time：清晨／白天／黄昏／夜晚／不限；place 为文本；role：主要场景／次要场景／过渡场景／其他 |
| prop | role：关键道具／线索道具／随身物品／武器／服饰／其他；owner、material、size 为文本，owner 不建立角色引用 |

archived true／false 由服务端映射归档时间，客户端不能提交时间。归档无需先读取 usage，同一当前工作台中的归档主体仍可修改资料、改名和恢复；没有 DELETE 或永久删除接口。整个工作台归档后可读，内容写入返回 409 workspace_archived；嵌套主体不属于该工作台、无权项目或已丢弃工作台返回 404。

主体 row_version 从 "1" 开始，仅实际变化时递增并更新审计，无变化保存保持版本，旧令牌返回 409 entity_version_conflict。rename_mode 只能与 name 一起提交，支持 keep_text（默认）和 replace_script_mentions。默认改名保留正文；显式替换仅对当前工作台未删除分集的 script 按旧名称作大小写、重音敏感的字面替换，每个命中集推进 row_version 并保存 source=rename 的正文前后修订。大纲、故事、载入原文和其他工作台不变；同名无变化不产生修订。主体资料、所有命中正文与修订在一个项目锁事务中提交，重名、过期版本、任一替换后正文超过 1 MiB UTF-8（422 validation_error）或任一写入失败均整次回滚。同键同请求重放返回创建主体的当前资料，同键异参或跨工作台复用键返回 409 idempotency_conflict。

usage 按当前名称对同工作台未删除分集正文做大小写、重音敏感的字面子串匹配；`%`、`_`、反斜杠无通配含义，同集重复出现只计 1 集。名称规范化只用于唯一性，不影响匹配；列表不扫描分集正文，统计不把正文全文载入应用层。bound_asset_count 暂为 0，后续资产绑定接入后统计实际未删除绑定资产，不按旧资产名称猜测关联。

## 分集正文修订

`GET W/episodes/{episode_id}/script-revisions` 返回 `{items}`，支持 offset／limit（默认 0／20，limit 最大 100），按新到旧读取。摘要含 `id / episode_id / before_version / after_version / source / created_at`，不含正文；`GET W/episodes/{episode_id}/script-revisions/{revision_id}` 返回同一分集修订详情，增加 before_content、after_content。普通按键保存不逐次建修订；PATCH 的 change_source 默认 edit，显式 import 且正文变化时保存同事务前后快照。内部采用、改名调用同一分集写入接口保存破坏性编辑快照，不新增修订恢复端点。

旧 `GET E/script-revisions` 及其详情入口已退役，不提供兼容路径。

## 现存项目正文链（后续生成接入时退役）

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

分集源码入口：api/v1/creation/writing/episodes、service/creation/writing/episodes、dao/creation/writing/episodes。旧项目正文写入和生成内部链仍由现存 script 模块维护，后续消费者迁移完成后删除，不与 episodes 双写。
