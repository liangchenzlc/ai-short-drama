# Skill API

2026-10-30：Run 创建时只冻结 L1 元数据和不可变版本身份；模型目录摘要每项最多 180 字符，search 提供最多 800 字符及命中片段并标记 `truncated`。load 才读取完整正文、exclusions 与资源目录。活动、释放、资源读取均使用可信 scope 的显式图状态；释放后重载仍用本 Run 冻结版。已冻结 Run 不随目录更新或停用漂移，新增 Run 重新冻结目录，手选版本保持其明确身份。资源 manifest 的 activation、path、版本与 checksum 授权读取已提供；runtime__materialize_skill_resource 可将当前 scope 的活动 Skill 冻结资源物化到沙箱，重投复用原身份，具体契约见助手 API 的代码与文件资源。

当前路由位于 `api/v1/skills/catalog/router.py`，Service 位于 `service/skills/catalog/`，前端请求与类型分别在 `api/skills/` 和 `types/skills/`。HTTP 仍使用 `/api/v1/agent/skills`，源码业务命名与有效公开协议不强制相同。

## 内置与个人 Skill 管理

入口为「配置 → Skill 配置」（`/settings/skills`）。原 `/ai_config?section=skills` 跳转到此入口并替换历史记录。界面只提供导入、整包更新、只读文件浏览、个人启停及适用范围设置，不提供在线编辑或直接复制。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/agent/skills` | 摘要分页，不返回正文或 manifest；支持 `query/source/enabled/mode/compatible_only/order_by_usage`，搜索仅匹配名称和用途 |
| POST | `/agent/skills` | 保存已检查的完整导入包；必带 `Idempotency-Key`，返回 201；兼容直接请求同样执行写入校验 |
| GET | `/agent/skills/requests/{key}` | 按当前账号和原创建键只读核对受理结果；未找到 404，原记录已删除 409；不重放旧请求 |
| POST | `/agent/skills/imports/preview` | multipart `file`，解析 Markdown／ZIP；仅检查和预览，不创建 Skill |
| POST | `/agent/skills/imports/directories/preview` | multipart 重复 `files`，每个 filename 携带完整相对路径；仅检查和预览文件夹，不创建 Skill |
| POST | `/agent/skills/uploads` | 兼容单个 UTF-8 `.md` 导入，最多 64 KiB，要求完整 frontmatter；无网页补字段流程 |
| GET | `/agent/skills/{skill_id}` | 按需读取主指令及资源目录；不一次返回全部文件正文 |
| PATCH | `/agent/skills/{skill_id}` | 必带内容行 `row_version`；前端更新上传完整包，资源数组整体替换；适用范围可独立修改 |
| PATCH | `/agent/skills/{skill_id}/settings` | 本人的 `enabled` 设置，必带独立设置 `row_version` |
| POST | `/agent/skills/{skill_id}/copy` | 兼容固定 `content_version` 复制；必带 `Idempotency-Key`，同样校验脚本路径与类型；当前 UI 不提供入口 |
| GET | `/agent/skills/{skill_id}/export` | 带 `content_version` 导出 ZIP；来源已更新返回 409 |
| GET | `/agent/skills/{skill_id}/versions/{version}/resources` | 按 manifest 的 `path` 只读获取文件；文本 `offset/limit` 按 Unicode 字符分段，limit 最多 6000；图片完整返回 Base64 |
| DELETE | `/agent/skills/{skill_id}` | JSON body 必带 `row_version`；软删除并停用，返回 204 |

`order_by_usage=true` 与 `mode` 同传时，在分页前按本人该模式的受理消息中显式选用次数降序；同频沿用目录顺序，重放、继承和自动加载不计次。

内置稳定 ID、内容版本与发布流程由内置包目录及数据库发布记录决定。内置原件不可修改／删除（403），可更改本人启停并导出；在本地修改后重新导入为个人 Skill。目录读取数据库已发布的完整方法包，未发布时不再显示旧短提示；任务加载及冻结资源见 [助手 API](assistant.md#任务创作方法与资料)。

摘要包含身份、名称、`slug/description/tags/modes/exclusions/required_tools/source`、`content_version/row_version`、`enabled/settings_version`、`compatible/issues`、校验值、资源数量及更新时间。卡片仅显示名称、用途、适用范围和启停；标签和文件数量不展示。详情另含 `instructions/resources`，资源目录包含相对路径、类型、字节数与 SHA-256，不暴露存储地址。

不再接收、输出或使用 `invocation_mode`。`tags` 保留在版本及导入导出中，更新缺省保留原标签，显式 `[]` 清空；UI 不填写、筛选或搜索标签。适用范围映射：「通用」为 `["standard","infinite_canvas"]`，「短剧可用」为 `["standard"]`，「画布」为 `["infinite_canvas"]`；新导入默认通用，更新回显当前范围与启停。服务端验证所选范围所需的工具能力，修改适用范围会发布内容版本。

导入要求 SKILL.md 的 frontmatter 提供 `name` 和 `description`，正文非空、无 NUL；主文件连同 frontmatter 的 UTF-8 总量最多 64 KiB。单资源最多 256 KiB，单元含主文件最多 64 文件／1 MiB；集合最多 32 单元、512 文件，上传与解包均最多 8 MiB。ZIP 与文件夹共用文件树解析，扫描每个 SKILL.md，资源归最近的上级单元，相对根保留；无 SKILL.md 时返回 422。服务端跳过收到的未归属文件并返回路径清单，收到的文件数和总字节数仍计入集合限额；只在确认归属后检查单资源限额。根 SKILL.md 存在时，其后代归属于它或最近的嵌套单元。支持 md/txt/json/jsonl/csv/yaml/yml/html/css/ts/tsx/sh/py/js/mjs、无扩展名 LICENSE/LICENCE/NOTICE 和 PNG/JPEG/WebP；单元内不支持的类型明确报错。外部路径先统一斜杠和 Unicode NFC，再检查绝对路径、盘符、穿越、规范化及大小写重复、文件／目录重名；单元内资源路径最多六段，ZIP 拒绝链接及加密文件，元数据拒绝危险 YAML。`scripts/` 下 `.py/.js/.mjs` 默认标记 `script`；其他代码按文本资料保存、预览和导出。HTML/JS 不执行，依赖清单不安装。

预览统一返回 `filename/units[]/ignored_paths[]/byte_size`，单包也只有一项。`ignored_paths` 是未归属文件的完整规范化相对路径，无跳过文件时为空；`byte_size` 包含跳过文件。每项含 `relative_root/draft/files/byte_size/compatible/issues/tags_provided/mode_issues`；无效元数据使用 `draft=null`，问题定位到单元。`tags_provided` 区分缺省与显式空标签；`mode_issues` 包含 `general/standard/infinite_canvas`。Markdown 相对引用支持包内合法 `../`；缺失引用、未知平台工具阻止提交。脚本和代码文本不按 Markdown 链接扫描。前端选择后逐单元复用既有创建键和真实保存回执；未知受理沿用冻结请求体及原键核对／重放，不另建集合表或另一套创建协议。正式写入重新校验文件、体积、引用及工具对所选范围的兼容性。

界面通过原生“选择文件夹”导入单 Skill 文件夹或多 Skill 集合。浏览器先查找 SKILL.md，仅上传归属于这些单元的文件；未归属文件不计入上传限额，其路径只在本地预览中列出。每个上传文件使用 `FormData.append('files', file, file.webkitRelativePath)`，路径只来自 multipart filename，不另传路径数组或在浏览器创建 ZIP。取消选择不发请求；原 Markdown／ZIP 文件入口和文件拖拽保留，不提供文件夹拖拽。集合可多选，更新仅可选一个单元，继续使用完整包替换确认。预览不将文件树解压或复制到服务端目录；multipart `UploadFile` 可由框架临时 spool。

详情包含 `source_markdown`，原始 UTF-8 主文件与来源 SHA-256 存在现有版本 metadata；未知 frontmatter、许可、BOM、换行和正文空白保留，版本校验覆盖冻结来源。未编辑包导出逐文件内容一致；编辑已知字段时合并到来源 header，旧 raw 不覆盖新值。文本分页 `offset` 允许到 262144，`limit` 最多 6000，单位为 Unicode 字符。

来源 `allowed-tools` 与 `compatibility` 原样保留，加载回执分别以 `allowed_tools/compatibility` 提供给助手核对。平台 `required_tools` 使用 frontmatter 的 `metadata.short-drama-required-tools`，继续校验 registry、适用范围与当前 scope 权限；`Bash/Read` 等来源声明不授予 execute。可选脚本未使用时不因其环境声明阻止纯文本方法；实际执行入口的缺命令／包错误通过 execute 的退出码和具体输出返回，不自动安装、探查用户凭据或改走供应商。`$方法名` 沿任务冻结目录按 id、名称或 slug 检索并逐项加载，缺失或重名返回明确问题，活动数与正文预算保持不变。

短剧工作台的交付使用宿主原生工具，与 Skill 包格式分离：助手理解直接指令或文件产物后保存实际剧本、主体、素材、分镜及生成设置；源标签只作临时引用，秒数等字段按原生 schema 转换。一个主体可以有多个素材造型，复合提示词不伪造多份媒体。没有脚本的包仍可完成文本创作，媒体另受用户权限与实际受理／采用结果约束。详见[原生交付与实时同步](assistant.md#skill-到原生内容的交付)。

目录树和只读编辑区共用文件浏览器，默认打开完整 SKILL.md 原文；文本源码、行号和复制可用。HTML/JS 始终显示在只读代码区。前端按准确版本读取资源并核验 SHA-256；切换取消旧请求，失败在读取区重试。集合的选择、跳过清单、每单元原键／待核对请求及保存回执写入原生 IndexedDB；跳过清单默认折叠。旧导入记录缺少 `ignored_paths` 时在读取入口补为空列表，不升级数据库或丢弃待核对回执。旧 localStorage 只读迁移且原键保留，不把集合写入 localStorage。明确清除记录使用 IndexedDB 空标记，防止旧输入被自动再迁入。

内容版本覆盖元数据、主指令和资源；独立启停设置不发布内容版本。内置 `row_version/filename` 为 null，未保存个人设置版本为 `"0"`；个人 ID 与所有版本保持十进制字符串。PATCH 未提供字段兼容保持原值，更新包的 `resources` 必须为完整替换数组；前端包更新不发送 `enabled`。创建受理不明先读原键回执；新请求确认未受理后才可沿用原完整请求体与原键重放，旧含已退役字段的记录只核对或下载，不删字段后重发。更新受理不明读取当前文件和校验值核对；409 保留导入包，用户查看当前版本并明确确认后再提交。

个人 Skill 必须存在其声明的内容版本；缺失时返回 `agent_skill_version_missing`，读取、选择或更新不会在运行时合成版本。旧数据库可先执行既有 Skill 管理迁移，或重新导入完整方法包。

旧启停操作记录若含退役的触发方式字段，仅提供原记录下载与明确清除，不删除字段后重新发送设置请求。

资料先在 MinIO 暂存并读回核验，再以短 MySQL 事务发布 ready manifest；新上传须一小时内持有账号／内置目录锁发布，超时返回 `agent_skill_upload_expired`。这不是跨存储原子事务。历史版本不可修改，软删除不立即删除资料。目录设置只影响新加载；任务使用的冻结包、资源与实际来源审计保持原样。旧数据库升级见 [Skill 管理迁移](../database/migrations/2026-10-26-skill-management/README.md)。
