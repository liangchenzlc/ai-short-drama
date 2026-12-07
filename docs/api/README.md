# HTTP API 约定

创作助手同版契约补充：MessageRead.interrupted明确标识中断正文，RunRead.stopping表示停止／删除正在收尾；run.error返回稳定code与安全message，受理不明时保留accepted_unknown=true。详细规则见[助手接口](assistant.md#正式图运行与停止恢复2026-10-30)。

本人助手设置使用 `GET/PATCH /assistant/settings`，指令、工作台操作、媒体生成及长期记忆共用 `settings_version`。PATCH 只包含修改字段与版本；409 保留输入并核对服务端状态。用户运行额度和媒体数量、独立 `generation-policy` 接口已退役，技术预算仍由部署与运行时管理。详见[助手设置](assistant.md#单助手设置)。

结构化问题使用 `POST /assistant/operations/{operation_id}/answer`，要求 Cookie、同源 Origin、CSRF 与 Idempotency-Key。问题支持多题单选／多选，每题 2–4 项与推荐标记；“其他”以自定义字符串提交。答案定向恢复原 Run，保存自然语言用户消息；一致快照含 `pending_questions`，不可答时 request 为 null。完整字段、跳过及终态幂等见[问题与生成等待](assistant.md#问题与生成等待)。

执行轨迹通过 `GET /assistant/conversations/{conversation_id}/runs/{run_id}/trace` 分页读取，默认50、最大100；块内受控详情使用其下 `/{block_id}/resources/{resource_id}`，不能提交存储定位。快照含有界轨迹，SSE 保持会话级事件序号、Cookie 验权和409重新同步机制；助手将正文、活动和结果按事件序号组成连续回复，过程可折叠，工具显隐使用 `ToolTraceVisibility` 枚举且未知工具默认可见，见[统一执行轨迹](assistant.md#统一执行轨迹)。

当前接口统一使用 `/api/v1`。本文描述已实现契约；完整字段、类型和默认值以运行中的 `/openapi.json`、`/docs` 及 [Pydantic schemas](../../backend/src/short_drama/schemas) 为准。账号验证默认启用；两种模式的项目均仅所有者可访问；模型配置和私人资源仅本人可读。

下文 `E` 表示 `/projects/{project_id}`，`W` 表示 `E/workspaces/{workspace_id}`，`L` 表示工作台素材 `W/assets`。角色、场景、道具属于指定工作台，可选择绑定同工作台、同类型的主体。`asset_id` 在素材接口表示业务素材，在 `/media-library/items` 表示生成媒体资产；`media_id` 表示文件。

## 公共规则

- 数据库 ID、行版本、正文版本、分镜集合版本及 Agent 审核/成果来源版本输出为十进制字符串，前端不得转为 `Number`。版本输入兼容正整数与十进制字符串；声音未建稿的版本允许 `"0"`。布尔值、浮点数、负数和超出 unsigned BIGINT 的值均拒绝。事件 seq/cursor、scope_version、分页、媒体时长仍为普通数值。时间输出 UTC ISO 8601。
- JSON 输入拒绝未声明字段。省略、`null` 和空字符串按各模型定义处理，不能互换。
- 分页一般为 `{items,total,offset,limit}`，`offset>=0`，HTTP `limit` 为 1–100，默认 20；分镜列表默认 100，并额外返回集合版本。
- 错误格式为 `{error:{code,message,fields?,details?}}`。字段错误为 `{field,message}`；业务 details 仅包含允许的版本或引用信息，不回显任意请求、凭据或供应商异常。
- 404 表示不存在或嵌套归属错误；409 为版本/业务冲突；422 为参数/内容校验；413 为上传超限；503 为依赖不可用。
- `Idempotency-Key` 通常长度 1–128，生成、新任务重试、素材/分镜新建必填；助手消息及明确新建会话必填且长度 1–64。同键同请求返回原结果，同键异参 409。短剧项目创建可选该键；画布项目创建要求该键并原子创建主画布。
- 读取内容不创建空白稿，不自动生成或采用。未保存内容应先成功保存，再提交依赖它的操作。

## 账号与个人资源

写请求需要与 `PUBLIC_ORIGIN` 相同的 Origin。登录后附带 HttpOnly `sd_session` Cookie 和 `X-CSRF-Token`（对应 `sd_csrf` Cookie）。未登录返回 401，角色不允许返回 403，无资源权限返回 404。错误邮箱证明返回 422，限流返回 429。

退出接口允许过期会话清除浏览器 Cookie，仍校验 Origin；有效会话退出仍需 CSRF 验证。成员与邀请接口已删除。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/auth/capabilities` | 是否启用账号验证 |
| POST | `/auth/register` | username/display_name/email/password；201 返回 challenge_id，不返回验证码 |
| POST | `/auth/verification/request`、`/auth/verification/confirm` | 注册邮箱证明，发送请求不泄露邮箱是否存在 |
| POST | `/auth/login`、`/auth/logout` | 账号名/密码登录，退出撤销会话 |
| GET | `/auth/me` | 当前账号信息 |
| GET / POST | `/account/mcp-tokens` | 本人具名 MCP 令牌；创建响应仅一次返回完整密钥 |
| GET | `/account/mcp-tokens/options` | 当前可授权作品和唯一业务工具目录，无密钥 |
| DELETE | `/account/mcp-tokens/{id}` | 204，软删除并立即撤销后续访问 |
| POST | `/auth/password/request`、`/auth/password/reset` | 邮箱证明重置密码，并撤销既有会话 |
| GET / PUT | `/users/me/model-preferences` | 按 context_key 保存本人 config_id；null 清除偏好 |
| POST / GET | `/projects/{project_id}/imports[/{import_id}]` | 异步独立复制本人媒体；POST 需要 Idempotency-Key，202 返回可查询收据 |

项目 PATCH 仅接受 `{name,row_version}`。手动项目归档和分镜归档接口已删除。任务与媒体历史保留 `resource_scope=all|personal|project`，筛选按真实归属执行。项目内媒体复制仅支持当前用户有权使用的媒体，不支持素材跨库共享。API 不接受 owner、scope_user_id、initiated_by 或操作人字段。

`/mcp` 是 API 前缀外的 Streamable HTTP 入口，每次请求只使用 Bearer 认证。令牌项目和工具必须各至少一项，新增项目不会自动授权；完整令牌契约、9 项业务工具及错误语义见 [MCP API](mcp.md)。

## 项目 AI 创作助手与私有候选

短剧与画布共用 [助手 API](assistant.md)，现行会话路径保留 `/assistant/global/conversations` 前缀，按本人及当前项目过滤。唯一执行引擎为 `assistant-runtime.1`；控制只接受 stop，成功终态拒绝新的停止请求。普通消息继续未完成任务或在停止后建立新 Run；resume/redirect 等旧控制返回422。006离线切换终结旧引擎活动编排，保留历史消息和业务成果，旧图不恢复；scope 0–2 专属 HTTP 入口已删除。附件仅接收当前会话，模型能力仍在 `/agent/models`，方法包独立见 [Skill API](skills.md)。

发送／控制／重试的受理不明必须核对原请求与原幂等键，不能根据当前页面重建载荷。任务成果仍属于受理时冻结的项目及画布，切换页面不改变目标。候选只有明确采用后才写入作品。

本人候选以 [Agent artifact 路由](../../backend/src/short_drama/api/v1/assistant/operations/artifacts.py) 与 [artifact schema](../../backend/src/short_drama/schemas/assistant/operations/artifacts.py) 为准，同时校验作者及项目访问权，独立于私有会话 API。作者仍可读取本人未丢弃工作台的历史候选；短剧工作台中的助手新工具与旧候选采用本轮延期，不根据当前页面推断目标。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `E/agent-artifacts` | 按 kind/status 筛选、分页本人候选 |
| GET | `E/agent-artifacts/{artifact_id}` | 本人候选正文/patch/差异与来源快照 |
| POST | `E/agent-artifacts/{artifact_id}/adopt` | 短剧工作台的旧采用入口明确不可用，历史读取保留 |

候选返回稳定的 `workspace_id/episode_id`，画布候选两者为 null。归档工作台的历史候选可读、采用返回 409 `workspace_archived`；丢弃后列表和详情不可读，原始任务、调用、消息与账号记忆保留。当前工作台旧候选采用返回 409 `assistant_creation_tools_deferred`；素材提取与分镜候选分别沿用 `agent_artifact_retired/storyboard_source_unavailable`。普通生成结果和图片组采用继续使用各自现行接口。

候选详情的 `content` 来自冻结的原稿快照；后续编辑不会改变该快照。没有正文快照的候选返回 null，不以当前正文代替。短剧工作台已退役的步骤迟到成功只结算原始成功结果，不创建新候选、不改投当前工作台；原始供应商结果不因工作台归档、丢弃或项目删除改判失败。画布与私人媒体继续沿原范围结算。

素材提取、分镜、图像、视频、音频、批量生成、生成任务 API、媒体资产库及成片历史中的私人任务、候选和未发布资产，仍按发起人或作者校验列表总数、详情、下载、恢复/重试与采用。短剧工作台的素材图和分镜图的完整图片组及原图历史仅所有者可读，任务、提示词、模型配置与操作记录仅本人可读，见[图片组合同](image-groups.md)。已采用音色通过 `current_voice` 读取（含 `media_id/url/duration_ms/row_version`），已采用成片通过 `assembly.current_work` 及 `/assembly/current/download` 读取；已发布标记不能绕过所有者权限。

## 项目与模式

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `/projects` | 列表与创建；创建只接受 `name/workspace_mode` |
| POST | `/projects/from-prompt/uploads` | 逐文件暂存；multipart `file`，校验成功后返回 `{upload_id, kind, text_characters}`（非空白原文字数），仅本人可认领，24 小时过期 |
| POST | `/projects/from-prompt` | 首页启动；JSON 正文及 `Idempotency-Key`，成功 201 |
| GET | `/projects/from-prompt` | 依原 `Idempotency-Key` 查询本人受理回执，不触发任务 |
| GET / PATCH | `E` | 读取项目；带 `row_version` 修改名称 |
| POST | `E/open` | 记录本人最近打开时间 |
| DELETE | `E?row_version=版本` | 所有者将项目移入回收站；版本必填，成功 204，旧版本 409 `project_version_conflict` |
| GET | `/projects/recycle-bin` | 仅本人整项目归档记录，按归档时间倒序分页；每项为 `id/name/workspace_mode/row_version/archived_at` |
| POST | `/projects/recycle-bin/{project_id}/restore?row_version=版本` | 恢复本人原项目；使用回收站版本，成功 204，旧版本 409，不在回收站或越权 404 |

`name` 去除首尾空格后为 1–120 字符，允许重名。`workspace_mode` 仅为 `standard/infinite_canvas`，创建后不可修改。界面将 `standard` 显示为「短剧」，创建后进入含剧本、素材和分镜三个阶段的短剧工作台；将 `infinite_canvas` 显示为「画布」，创建后进入主画布。项目不接受或返回 `synopsis/aspect/style/episode_count`。短剧工作台只接受 `standard` 项目，画布入口只接受 `infinite_canvas` 项目。

普通项目创建同事务建立首个工作台、默认设置与空故事文档，响应 `active_workspace_id` 为十进制字符串，不预建实际分集。提供 `Idempotency-Key` 时按账号和规范化后的创建参数绑定：同键同参重放返回同一项目（201），异参返回 409；原项目已归档时不重建。画布项目该字段为 null，继续使用原画布创建与幂等语义。

首页启动接受 JSON：

- `workspace_mode` 与 `model_config_id` 必传。画布传 `canvas_kind=agent|image|video|audio`，不传 `settings`；短剧传 `settings:{origin,visual_style,aspect_ratio,format,planned_episode_count}`（单集 1，多集 2–100），不传 `canvas_kind`。首页未选择方式时显式传 `origin:null`，也可选 `idea|novel|script`，无风格传空字符串。模型必须是本人启用且可用于对应类型的模型，不改变账号默认值。
- `media_attachment_ids` 是独立素材标签，`upload_ids` 是就绪的普通上传。`media_references` 绑定正文中的 `@名称`：已添加的库素材传 `{media_id,token}`，已就绪的上传传 `{upload_id,token}`；同一原件在标签与正文中同时出现算两项，只认领或读取一份。普通附件、引用及原文文件合计最多 12 项。可选 `skill:{id,content_version}`。
- 想法、画布的 `prompt` 必须是非空正文。小说/剧本至少提供非空 `source_text` 或一份有效的 `source_upload_ids`（TXT / Markdown）；粘贴原文与文件正文按顺序写入工作台原文，可选 `prompt` 则进入首条助手消息，不写入原文。完整原文由助手按页读取。助手启动保留已有媒体的归属；媒体节点启动把参考复制或转入新画布的私有文档，仅创建可编辑节点，不排生成任务。
- 首页短剧初始项目名为「未命名项目」，会话走独立的首轮标题生成。助手首次写入故事梗概或全局大纲时可随正文提交 `suggested_project_name`；仅尚未改名的首页短剧采用，作品名可手动修改。
- 项目、短剧设置/分集或画布文档、上传认领和回执在同一事务保存；助手分支还同时排队首条任务，不等待模型响应。受理失败不认领暂存文件。

启动和查询需 `Idempotency-Key`（1–64 位 ASCII 字母、数字、`_:-`）。回执含 `project_id`、`workspace_mode` 和 `destination`：`canvas_agent` 另含 `canvas_source_key`、`conversation_id`、`message_id`；`canvas_node` 另含 `canvas_source_key`、`node_id`；`short_drama` 另含 `workspace_id`、`conversation_id`、`message_id`。按账号隔离，同键同参返回原回执，异参为 409 `idempotency_conflict`。查询暂未找到为 404 `prompt_receipt_missing`，不代表在途请求失败；已受理但目标已不可用为 410 `prompt_destination_unavailable`，不会重建。

整套归档、丢弃与恢复使用[工作台生命周期](workspaces.md)：`GET/POST E/workspaces` 与 `POST W/restore`。新建必须明确 archive_current 并核对项目／当前工作台／设置三个令牌，只继承已保存设置与原文；恢复保留整套原对象与版本。归档记录按创建序号分页，仅当前页批量计数；丢弃记录不可查看或恢复。

整项目归档使用现有 `archived_at`：项目及其内容从普通列表和访问入口移除，媒体和生成记录保留，已受理任务不会自动取消。恢复同一项目 ID，保留原工作台、画布与媒体。未单独删除的画布在整项目归档时推进版本，先前单独删除的画布保持原归档代次；整项目恢复后仍只出现在画布回收站。单独删除最后一张画布造成的归档仍走画布回收流程。归档期间不能新增付费提交；不提供项目永久删除或自动清理。版本冲突须刷新并重新确认。

## 工作台设置、故事与分集正文

现行读写、选区改写、历史快照及错误码见[剧本工作台契约](writing-workspace.md)。小说／大纲读写及 novel_script、story_outline、script_generate 场景已删除，没有运行时兼容入口。

设置、故事文档与实际分集分别在 `W/settings`、`W/story` 和 `W/episodes` 读写，使用各自的行版本。分集正文与大纲通过 `PATCH W/episodes/{episode_id}` 保存；破坏性正文变更的快照归属原分集。旧 `GET E/writing`、`PUT E/script`、项目级故事设定与剧本修订接口均已退役。助手旧建议只保留冻结历史读取，`POST /assistant/operations/{id}/apply-script` 已移除。

## 本人创作草稿

草稿按本人、工作台、稳定对象与用途保存下一次制作输入。资产图、分镜图、分镜视频互相隔离，模型可空。

这些资源只保存本人下一次生成的输入，不修改作品或当前采用媒体。非所有者不能访问项目及草稿；本人身份来自可信 Actor，不接受客户端指定归属或操作人。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `W/creation-drafts/{purpose}/{object_id}` | 有效对象的本人草稿，不存在时返回 null |
| PUT | 同上 | 首次省略 `row_version`，已有稿须带当前版本；200 返回草稿，冲突 409 `draft_version_conflict` |

`purpose` 为 `asset_image/storyboard_image/storyboard_video`。对象必须真实属于路径中的工作台；分镜所在实际分集也须有效。归档工作台的本人草稿只读，PUT 返回409 `workspace_archived`；丢弃工作台、已删除对象、嵌套归属错误或无权限均返回404。旧项目级草稿列表、POST/PATCH/DELETE 入口已移除。PUT 请求示例：

```json
{
  "model_config_id": "201",
  "input_text": "突出侧光",
  "image_settings": {"aspect": "9:16", "resolution": "2K", "count": 2, "layout": "single"},
  "reference_media_ids": []
}
```

`model_config_id` 可空；非空时必须是本人可用且用途匹配的模型。`input_text` 按用途限制：素材图和分镜图最多4000字符，分镜视频最多16000字符，合并后的保存内容也校验。图片用途才接受 `image_settings/reference_media_ids`，视频用途才接受 `video_settings/video_references`。图片画幅为 `16:9/9:16/1:1/4:3/3:4`，清晰度为 `1K/2K/4K`，张数仅 `1/2/4`，布局为 `single/four/five/nine`；视频清晰度为 `480p/720p/1080p`，可保存画幅及1000–3600000毫秒整秒时长。未指定设置时使用请求／生成默认值。资产、镜头读写合同不再包含重复的下一次 prompt、模型、参考图或图视频设置。

PUT 只更新提供的字段，`model_config_id:null` 清除模型。首次携带版本、已有稿省略版本或版本不匹配都返回409；不使用0版本或自动覆盖。每次成功保存均推进 `row_version`；只有保存内容或来源版本实际变化才推进 `draft_version`。返回含 `id/user_id/project_id/workspace_id/object_id/purpose`、保存内容、`source_version/row_version/draft_version` 和 UTC 时间；全部 ID、版本为十进制字符串。`reference_media_ids` 最多16项，只保存可用的 MinIO 永久媒体 ID，允许本人私人图片或当前项目可访问图片；去重后另返回 `reference_images:[{media_id,url,width,height}]`，URL 每次读取现签，不持久化。视频参考资产必须同工作台，`shot_image` 必须是目标镜头已有图片／图片组中的媒体；首次未传视频参考时默认选择关联且有图的资产，显式空数组始终保留为空。

原生 Asset/Shot 列表与单项返回本人图片设置摘要 `generation_settings:{prompt_summary,row_version,settings_version}`，尚未保存时为 null；`prompt_summary` 为输入前 240 字符，`settings_version` 对应 `draft_version`。列表一次批量读取摘要，不按卡片另发草稿请求；摘要不进入作品制作快照，也不改写素材／镜头正文版本。

`POST /generation-references/uploads` 继续上传本人参考图片并返回稳定媒体ID；它不修改资产、镜头、采用媒体或角色制作快照。旧 `GET/POST /generation-references/{kind}/{owner_id}` 与其 `DELETE /{media_id}` 已退役。上传后通过上述 PUT 绑定私人草稿。保存草稿本身不产生任务、候选、AI record 或制作快照。

`source_version` 由服务端在保存时读取，用于追溯当时来源，不是前端缓存的生成许可。生成仍须提交来源的最新 `row_version`，镜头图片／视频再带对应 `context_hash`。标准素材图和分镜图必须引用保存成功的 `source.draft_id/draft_version`；其他支持草稿的来源引用时二者必须成对；`shot_image` 还须使用 `context_mode=saved`。短剧工作台的生成来源必须带真实项目、工作台和分集归属。服务端校验本人、对象、用途及版本后冻结草稿；未选模型、模型不一致、来源或草稿版本冲突均阻止生成。

引用私人图片草稿时，本次补充提示词、模型和可见图像参数使用冻结稿；素材资料、镜头名称、景别、正文及机位／运镜由服务端读取，分镜 `layout` 必须匹配草稿布局。私人视频 `input_text` 用作当次补充提示词；设置 `video_settings.duration_ms` 时用于当次生成时长，未设置则沿用镜头 `duration_ms`，不覆盖镜头保存的预期时长。草稿中的输入和时长设置不参与共享事实摘要，后来保存草稿不会改写已冻结任务或让其来源失效。任务 `source_snapshot.creation_draft` 保存私人输入、草稿版本及 `source_version/current_source_version`，实际参数和媒体身份在任务中冻结。素材图与分镜图引用私人草稿时均只使用草稿的显式 `reference_media_ids`（包括空数组），不自动补入关联素材图片；参考按永久 ID 去重，并校验 16 张及模型上限。图片和视频的参考分别保存。

视频草稿的 `video_references` 接受 `[{"type":"asset","asset_id":"..."},{"type":"shot_image","media_id":"..."}]`，最多保存 100 个身份，提交时去重并按模型能力及最多 9 张限制校验。首次创建时省略该字段，会带入当前关联且有主图的角色、场景和道具；显式 `[]` 是主动清空，刷新后保持为空。素材身份在提交时解析为当时的主图，分镜图必须属于本镜图片组；所有引用均校验项目、可见性和媒体类型。素材图、分镜图和视频生成后直接成为作品当前图片或视频；晚到的旧任务不覆盖更新的结果。

旧分集版本需离线切换，不叠加历史增量迁移。

## 模型配置

`/settings/models?type=…` 在一页管理文本、图片、视频、音频模型。`/api/v1/ai-model-configs` 按本人连接与模型分别管理：`GET /connections` 读取连接，`GET /counts` 读各类型总数，`POST /configure` 用幂等键一次保存连接和多条模型。原单模型新建接口不再可用。每个模型仍可单独启停、设默认、删除或测试；画布偏好不能写模型目录。

`POST /discover-models` 可用当前输入的 Key 或引用本人同地址连接，不触发推理。`/bundles` 支持按模型导出、导入预览与确认；JSON 是声明数据，不执行代码，默认导出不含密钥。接口与迁移边界见[模型配置与运行契约](model-runtime.md)。

## 异步生成与任务

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/ai/generations/text` | 通用 messages 或服务端业务来源 |
| POST | `/ai/generations/image` | 通用 prompt/参考图、已保存素材或分镜来源 |
| POST | `/ai/generations/video` | 通用视频或已保存分镜视频来源 |
| GET | `/ai/generations` | 类型、状态、模型、来源、项目、时间筛选与分页 |
| GET | `/ai/generations/by-idempotency-key` | 用 `service_type/idempotency_key` 只读核对本人的受理回执，未找到返回 null |
| GET | `/ai/generations/{generation_id}` | 任务状态、错误、结果、`can_cancel/can_resume/can_retry` |
| GET | `/ai/generations/{generation_id}/records` | 调用记录，不返回密钥 |
| POST | `/ai/generations/{generation_id}/cancel` | 尽力取消 |
| POST | `/ai/generations/{generation_id}/resume` | 按证据恢复原任务 |
| POST | `/ai/generations/{generation_id}/retry` | 允许时创建新任务，可传 `{config_id}` |

生成/重试首次返回 202，幂等重放 200，响应含 `generation_id/status/service_type/source/config` 等，不等待模型完成。无私人草稿引用时，`config_id` 省略或 null 使用对应类型的启用默认配置；引用草稿时使用草稿中本人保存的模型，显式 `config_id` 必须相同。无可用配置则拒绝。

对外状态为 `queued/running/succeeded/failed/cancelled`。调用记录中的未知受理结果不是自动重发依据。取消不保证远端取消或免费；retry 可能再次计费，复用原输入快照；resume 不是再次付费生成的快捷方式。客户端依据 `can_*` 显示操作，不自行猜测。

短剧工作台的生成来源使用闭合模型：`script_shots/script_rewrite` 必填 `project_id/workspace_id/episode_id/row_version`；`asset_image` 必填 `project_id/workspace_id/asset_id/row_version/draft_id/draft_version`；`shot_image/shot_video` 再明确 `episode_id/shot_id`，其中 `shot_image` 也必填 `draft_id/draft_version`。HTTP `row_version` 是目标实体的并发令牌，冻结快照统一使用 `source_row_version`。不接受旧 `script_id/content_version/episode_number/script_text`，也不从当前工作台指针推导目标。通用私人生成和画布继续沿用各自来源，画布节点 `content_version` 不变。

`GET /ai/generations` 可按 `project_id/workspace_id/episode_id` 的真实冻结来源筛选，三个参数均为可选 Identifier；过滤后再分页并计算 total。`source_scene=script_shots|script_rewrite` 的 `source_id` 指稳定 Episode ID，资产／镜头来源仍指各自实体 ID。旧 `episode_number` 查询已退役。无筛选读取保留原始历史，缺少稳定范围的旧记录不猜测归属，不在前端拉取项目分页后再次筛集。

`script_rewrite` 只改写已保存分集正文的精确选区。成功保存原分集并建立正文修订，详情 `result.business` 返回 `kind/schema_version/workspace_id/episode_id/before_row_version/after_row_version/status`。迟到结果遇到正文或来源变化时保留原始输出，回执为 `status:skipped`，不覆盖新正文。这类请求不提供旧快照 retry；请求示例与错误码见[写作契约](writing-workspace.md)。

受理回执查询不提交任务、不更新模型或草稿，也不读取他人同键任务。查询的 null 只表示本次未找到可访问任务；未知请求继续保留原请求和原键，显式重试仍复用它们，不能自动换键付费提交。

任务摘要及详情提供 `display_context:{project,subject,scope}`，新任务冻结可读名称，旧任务保留原名称与原 ID。受理冻结已保存的私人草稿及真实正文、主体、资产和参考媒体；后来保存私人草稿不修改旧请求，也不单独使其失效。重试重新核对原来源和真实依赖，缺少稳定归属的旧任务返回 `409 source_mismatch`，不能改投新目标。

归档、丢弃、删除分集或删除目标后，已经返回的供应商成功输出仍保存到原始调用记录、本人媒体和既有产物；任务保持实际成功，不再登记该目标的图片／视频业务历史或自动采用。现有历史按权限保留可读，采用只面向原来源。

任务详情的 `parameters` 返回冻结的业务参数（例如 `aspect/resolution/count`），用于候选预览与采用；`resolved_parameters` 单独返回最新调用的模型接口参数（例如 OpenAI 的 `size/n`）。两者字段和单位可能不同，不能相互替代。历史任务同样从其已保存的原始请求读取业务参数。

通用输入：

| 类型 | input | parameters |
| --- | --- | --- |
| text | `messages:[{role,content}]`，1–100 条 | `temperature` 0–2、`max_output_tokens` |
| image | `prompt`、`reference_media_ids`（最多16） | `aspect/resolution/count`，count 1–4，默认1 |
| video | `prompt`、`first_frame_media_id/last_frame_media_id` | `aspect/resolution/duration_ms` |

媒体引用必须是可用的持久化图片。可选参数仍需满足所选协议与具体模型限制；不支持的字段被拒绝，不静默丢弃。视频时长接口单位为毫秒，某些适配器只接受整秒。

OpenAI Images 接入的 `gpt-image-*` 模型（包括网关别名）支持参考图请求：无参考图调用 `/images/generations`，有参考图调用 `/images/edits`，通过 multipart 的 `image[]` 上传全部图片。执行时解析媒体 ID、下载并校验 PNG/JPEG/WebP；最多 16 张，单张最多 50 MiB、合计最多 100 MiB。参考图下载不携带模型密钥，与生成请求共用任务调用预算；下载或编辑失败不回退为无参考图生成，也不自动重发 POST。

`gpt-image-2` 系列支持将应用的 `1K/2K` 预设转换为明确像素尺寸，例如 `2K + 16:9` 为 `2560x1440`、`2K + 9:16` 为 `1440x2560`。其他尺寸可通过通用接口传入明确像素值，由上游验证；`4K` 标签尚未映射。能力接口表示项目已实现的协议能力，不代表第三方网关、模型别名或账号已通过真实生成验证。

### 素材图片生成

在角色、场景、道具详情使用已保存素材生成图片。与通用图片请求复用接口和幂等 Header：

```json
{
  "config_id": "201",
  "input": {"prompt": "自然光，突出布料质感", "reference_media_ids": []},
  "parameters": {"count": 1},
  "source": {"scene": "asset_image", "project_id": "1", "workspace_id": "11", "asset_id": "101", "row_version": "7", "draft_id": "301", "draft_version": "2"}
}
```

ID/版本为示例值，调用时使用真实读取值。先保存本人生成设置，再提交该设置的 `draft_id/draft_version`；模型、输入、参数和参考图以冻结的已保存设置为准，不提供标准 inline 并行通道。服务端合并真实资产名称和主体内容，默认名称不作为内容。没有实际 prompt、主体内容或参考图时返回 `image_content_required`；目标版本变化返回 `asset_version_conflict`。不隐式继承入口项目风格。

任务和媒体库列表都支持 `source_scene=asset_image&source_id=<素材ID>`。本人按项目内素材身份读取历史，新素材 ID 不继承其他素材任务。任务详情提供 source_snapshot 与 effective_prompt；幂等重放先返回既有任务，不因素材后来编辑而重新生成。

素材和分镜图片任务在准入时建立固定图位，回执返回 `image_group_id`。归档直接写入作品主图，第一张成功即成为主图；第一张失败时使用序号最小的成功图。最新生成优先，晚到的旧任务不覆盖。详见[图片组与工具 API](image-groups.md)。

图片采用统一使用图片组 primary API 或嵌套 current-image，校验目标、图位和主图版本；未通过的并发写入不自动覆盖。旧素材 confirm 已退役，媒体库 apply 的图片请求返回 422 image_group_adoption_required。

图片组通过外键保留来源及媒体。目标仍有效但正文、主体或参考内容变化时，成功图保留在历史中，不自动选为主图；目标归档、丢弃或删除时仅保留原始／本人输出，不再回填原组。部分输出失败沿用 `partial_result`，成功图保留原序号；恢复保存修复原任务，不重新调用模型。retry 先核对原来源依赖，再复用冻结请求；使用最新内容需新建任务。旧生成来源缺少稳定身份时，历史可读，显式采用与重试明确拒绝。

短剧工作台使用 OpenAI Images 或 Ark Images 同步协议时，`count=2..4` 与画布一样拆为对应数量的并行单图请求，每次只请求一张，按请求序号回填固定图位，不依赖供应商一次返回多张。执行后的 `resolved_parameters` 记录单次请求参数及总请求数 `request_count`。某个请求失败不丢弃其他成功图片，也不自动重发失败请求；异步图片协议仍沿用供应商任务查询流程。

`partial_result` 的安全错误文案区分生成数量不足和已返回结果保存失败，并说明请求、返回及保存数量。失败的图位保留原序号。旧 Worker 已归档但尚未回填图片组的结果仍可通过 `can_resume` 恢复本地回填；恢复保存不调用模型，如果只剩未生成成功的图位，不再提供恢复保存。

### 分镜生成

`POST /ai/generations/text` 使用 `source:{scene:"script_shots",project_id,workspace_id,episode_id,row_version}`，读取已保存且非空的分集正文，无需旧 confirmed script。可传 `instructions` 和 `storyboard.average_shot_duration_ms`；正文、主体和工作台资产清单在受理时冻结。旧来源缺少稳定身份时拒绝重试／采用，原始记录和结果预览仍可读。

采用使用既有 `POST E/storyboard-results/{generation_id}/apply`，请求为 `{mode:"append"|"replace",row_version,shots_version,confirm_replace?}`。replace 必须明确 `confirm_replace:true`。目标从该生成的不可变来源解析，不接收可改投的工作台／分集 ID。检查原工作台可写、原分集归属、正文和真实依赖、分集行版本及镜头集合令牌后，整批原子写入镜头和来源记录。

响应为 `{generation_id,mode,workspace_id,episode_id,before_shots_version,after_shots_version,shot_ids,already_applied}`，ID／版本均为十进制字符串。同模式重放返回原回执；其他模式返回409。客户端刷新响应中的原始范围。创作助手的旧 storyboard_candidate 采用入口返回 `409 storyboard_source_unavailable`，新助手工具仍延期。

分镜模型结果每次1–100镜，包含 `title/shot_size/source_excerpt/story_beat/script/duration_ms/asset_ids`；AI 建议时长为 1000–10000 毫秒且必须整秒。`shot_size` 可缺省或 null，非空须是下文固定枚举。原文依据须能在输入剧本中按序定位，引用素材须在输入快照内；单镜正文≤32 KiB，最多50个不重复素材引用。不合法/截断输出保留原文并失败，不部分写入镜头。

任务详情 `result.business` 包含类型、schema_version 和候选；分镜结果含 shots 和 applied。历史分镜缺失的新字段有读取兼容，不降低新模型输出校验。

项目级 `GET/PUT /projects/{project_id}/story-settings` 已退役；作品设置与故事文档改为工作台归属。现有剧本接口见[工作台契约](writing-workspace.md)。

### 剧本素材提取

该能力已退役。文本生成不再接受 `source.scene=script_assets` 或 `extraction`；原候选读取、编辑、采用三个路由均已移除。既有 AI 调用记录及原始请求、输出继续按原权限读取，正常原始输出不再生成素材业务对象，也不改写历史。

## 流程素材与图片接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `L` | `kind/subject_id/q` 筛选与分页；新建需 Idempotency-Key，首次201/重放200 |
| GET / PATCH | `L/{asset_id}` | 本体详情；修改需 row_version |
| DELETE | `L/{asset_id}` | `If-Match: "<row_version>"`；逻辑删除，204 无响应体 |
| POST / GET | `L/{asset_id}/images` | 手工图片上传与图片组历史，见[图片组 API](image-groups.md) |
| PUT / DELETE | `L/{asset_id}/current-image` | 通过组／图位及三个版本采用；撤下带 row_version，历史保留 |

新建字段：`kind/name/subject_id?`。kind 为 character/scene/prop；名称必填且≤255；`subject_id` 可省略或为 null。创建资产不自动创建主体。`description/profile/scene_time/label/tags/state` 已从资产移除，下一次制作输入使用私人草稿接口。列表按本工作台 position 排序，新建在项目短事务锁内取含已删除行的 MAX+1；关键词只搜索资产名称。

读取包含 `project_id/workspace_id/subject_id`、行版本与审计、当前媒体和制作快照指针；列表与新建响应另含 position。嵌套 `subject` 为实时只读 Subject DTO，资料编辑走主体接口。绑定、更换和解绑只改变资产的 subject_id，保留制作名称、输入及媒体；主体必须同工作台、同 kind。已归档主体保留既有绑定，新增或更换绑定返回 409 `subject_archived`；错误工作台或嵌套归属返回 404，类型不符返回 422。

公开 PATCH 支持 `kind/name/subject_id`，携带 `row_version`；每次受理保存均推进行版本。无变化保存不追加角色制作历史。角色已有不可变作品历史、声音绑定或对白引用时，类型变更返回 422 `asset_kind_incompatible`，不删除这些依赖。内容写入仅允许当前工作台；归档工作台可读，写入返回 409。

角色制作快照仅在资产自身内容、生成参考或采用图片变化时追加，并冻结当时的主体资料。主体资料修改会立即反映到绑定资产的读取和新生成来源，不修改资产行版本、制作名称、私人输入、媒体或既有快照。生成来源 hash 使用实时主体事实，制作快照 hash 使用完整不可变快照，两者独立，原始生成请求不重算。删除资产会在同一事务解除同工作台在用镜头的关联，每个受影响镜头 row_version 递增一次；保留主体、镜头、当前图视频、文件和制作历史，各集 shots_version 不变。

图片上传、生成历史与采用统一使用图片组，详见[图片组合同](image-groups.md)。旧 `image-candidates` 读取、关联与上传路由、素材 confirm 和媒体回收站链已退役；撤下当前媒体仍保留图片组或视频历史，不删除共享文件。

## 分镜与图片生成

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `W/episodes/{episode_id}/shots` | 本集列表默认100；新建带 shots_version、Idempotency-Key，首次201/重放200 |
| GET / PATCH | `W/episodes/{episode_id}/shots/{shot_id}` | 返回单镜；修改带 row_version |
| DELETE | `W/episodes/{episode_id}/shots/{shot_id}` | query row_version、shots_version；204无body，之后重读集合令牌 |
| PUT | `W/episodes/{episode_id}/shots/order` | `{shots_version,shot_ids}`，完整本集在用ID排列 |
| PUT | `W/episodes/{episode_id}/shots/{shot_id}/assets` | `{row_version,asset_ids}`，整体替换同工作台资产集合 |

列表包含 `project_id/workspace_id/episode_id/shots_version/items/total/offset/limit`。新建返回 `{shot,shots_version}`，GET、PATCH和替换资产集合直接返回ShotRead。镜头包含稳定的 id、project_id、workspace_id、episode_id、position、title、shot_size、script、details、duration_ms、source_excerpt、row_version、asset_ids、image、video、has_image、has_video及现有媒体上下文字段；不提供 episode_number。显示集号读取对应分集的position。

手工镜头不要求分集正文、模型、图片或生成记录。title最多255字符；script最多1 MiB UTF-8；details完整替换，仅含camera_angle、camera_movement字符串，每项最多4000字符；duration_ms为1000–3600000毫秒整秒值，默认3000。shot_size可空，枚举为full_shot、medium_shot、close_up、extreme_close_up、wide_shot、two_shot。source_excerpt只保留真实生成来源，手工新建为空，普通编辑不能写入。资产关联使用独立PUT，可关联无图资产，跨工作台、已删除及嵌套错误返回404，重复ID或错误排列返回422。下一次制作输入仅由私人草稿保存。

资料、关联及媒体变化只推进目标row_version；无变化保存不推进。新建、删除、有效排序只推进所属分集shots_version；排序与删除补位不推进其余镜头row_version。每集在用镜头最多500个。删除镜头解除资产关联并紧缩本集位置；删除分集逻辑删除其在用镜头并解绑，工作台主体和资产保留。镜头媒体槽、文件及历史物理保留，普通读取、历史、采用、当前封面和预览排除已删镜头及分集。行版本冲突409 shot_version_conflict，集合冲突409 collection_version_conflict；重复删除404。归档可读、写入409 workspace_archived；丢弃及嵌套错误404。

普通 script_shots 已接通上述稳定来源及原分集采用。旧整体剧本结果写入入口与旧助手 storyboard_candidate 仍返回409 storyboard_source_unavailable。短剧工作台的旧结构批次整体返回409 assistant_creation_tools_deferred，不执行部分动作；旧项目级正文／分镜工具不推断工作台和分集。新结构化创作助手工具本轮延期，不把旧项目级storyboard_version作为任何分集令牌。

保留的图视频采用和撤销使用实际工作台、分集、目标身份及目标行版本；镜头媒体回执记录 assistant_shot_transition 的 before_row_version／after_row_version，分集集合版本不变。统一图片组采用和视频历史选择保留文件与历史；来源不可写时只保存成功原始媒体，不采用到其他工作台。具体规则见[媒体撤销](assistant.md#明确选择的批次撤销)。

已保存分镜生图使用 `/ai/generations/image`：

```json
{
  "source": {
    "scene": "shot_image", "project_id": "1", "workspace_id": "11", "episode_id": "21",
    "shot_id": "360000000000000003",
    "layout": "single", "context_mode": "saved", "row_version": "2",
    "draft_id": "302", "draft_version": "3",
    "context_hash": "0000000000000000000000000000000000000000000000000000000000000000"
  },
  "input": {"prompt": "突出人物眼神", "reference_media_ids": []},
  "parameters": {"aspect": "16:9", "resolution": "2K", "count": 1}
}
```

示例 hash 需替换为读取的真实 context_hash。必须引用本人已保存设置并冻结其输入和图像设置，layout 必须匹配草稿布局；任务的原始请求及冻结快照不随后来编辑草稿重算。不提供无保存设置的标准 inline 生成通道，不读取已经删除的资产／镜头重复输入。私人草稿使用本人选定的参考图并校验权限，最终参考图最多16张。绑定主体的非空 profile 加入最终提示词，无主体资产仍可使用。saved 模式 prompt 仅为补充要求，最长4000字符，允许空。视频来源追踪镜头事实、采用参考图、冻结资产参考的真实媒体及原生声音；后来改变私人草稿本身不使旧作品失效。

图片组与逐图工具独立使用[图片组 API](image-groups.md)。短剧与画布继续共用 `AIGenerationService`、生成执行、适配器和归档服务，两套 HTTP 入口各自保留。

## 媒体资产与采用

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/media-library/items` | 可访问的生成媒体和手工作品上传，可选媒体类型、工作台、名称、来源、项目与时间筛选 |
| GET / PATCH | `/media-library/items/{asset_id}` | 详情、重命名 `{name,row_version}` |
| GET | `/media-library/items/{asset_id}/download` | 核对访问权限后以 307 跳往带原件文件名的短时签名下载 |
| POST | `/media-library/items/{asset_id}/apply` | 现仅支持分镜视频；图片请求返回 422 image_group_adoption_required |

`media_type` 可省略或为 `image/video/audio/document`；`workspace_mode` 可省略或为 `standard/infinite_canvas`，其他值返回 422。省略项目类型时包含无项目来源的本人历史生成；指定时按媒体所属项目类型过滤。`name` 仅匹配资产名称。所有条件先过滤再计算 `total` 与 `offset/limit`，按资产 `created_at DESC, id DESC` 排序。项目文件入口用 `project_id` 和 `uploads_only=true` 获取本项目原件（包括 TXT／Markdown）；普通不分类型的媒体列表默认不含文档。手工上传的 `record_id/generation_id/source` 为 null；私人参考输入上传不收录。权限从 MediaFile 解析，不能因生成记录为空而漏掉结果。主页每页请求 24 项。

> 2026-10-28：主页资产库已改为纯预览，打开时重新 GET 详情获取签名地址；不再展示重命名、采用或任务跳转。PATCH 和视频 apply 保留。独立任务管理页面已退役，后台生成及批次接口保留。

视频采用字段：`target:{type:"shot_video",id}`、`expected_media_id`、`expected_row_version`、`expected_context_hash`。

- shot_video：明确采用视频候选须带 expected_row_version 和 expected_context_hash（来自分镜的 video_context_hash），并比较 expected_media_id。分镜视频候选必须属于该镜头及其稳定工作台/分集；来源内容或所选素材主图已变化时须明确传 `acknowledge_stale_source:true`，该确认不能绕过当前版本冲突。采用不再接收 parameters，请求参数只从生成记录读取。无 record 的手工视频沿相同历史/选择能力采用。

生成输出不会因未采用而自动删除；图片替换／撤下只保留图片组与图位历史，不双写回收站。HTTP 当前未提供物理媒体删除或自动清理接口。签名URL过期后应重新读取详情。

## 依赖检查

`GET /test` 返回服务可达；`GET /test/db` 检查数据库；`GET /test/minio` 检查配置的两个bucket。它们不执行生成。部署和测试命令用 `scripts/test.mjs` 与 `backend/scripts/start_generation.ps1`。


## 分镜结果预览

- `GET E/storyboard-results/{generation_id}/shots?offset=0&limit=20`：分页返回 `{generation_id,items,total,total_duration_ms,offset,limit,applied}`，只读取本人、本项目成功分镜任务。每项包含 `{position,title,shot_size,script,duration_ms,asset_ids,assets,source_excerpt,story_beat}`；`assets` 为 `{id,kind,name,available,snapshot_missing}`，名称和类别来自生成时冻结的素材快照，`available` 表示当前仍属于本项目，旧快照缺失时明确标记而不冒充当前名称。`total_duration_ms` 为整批计划时长，与分页无关。`applied` 为 `null` 或 `{mode,shot_ids,applied_at,workspace_id,episode_id,before_shots_version,after_shots_version}`；旧历史未记录的4个范围／令牌字段返回 null，不读取或转换旧项目令牌，原始记录不变。新采用命令响应的这4项始终必填。采用仍是整批操作，不限当前加载的页；预览不执行采用或自动生成。

## 分镜视频生成

手工上传、历史及当前槽见[镜头视频历史](shot-videos.md)。shot_videos 已改为历史行，旧请求参数列已删除；完整目标 SQL 仅供隔离验证，现行应用库留待工作台最终同版切换，不再执行旧单行视频迁移。GET 保留 `video_default_prompt`、`video_system_prompt`、`video_context_hash` 及当前 `video`（历史 id、播放 URL、真实时长、可空清晰度和 is_stale）。真实播放时长来自 MediaFile，镜头预期时长不因选用视频改变；生成参数和首帧来源只读请求快照。无生成来源的手工视频不标过期，生成视频按真实冻结来源判断。

`POST /ai/generations/video` 支持以下业务来源，保留通用 `input` 请求；业务来源与客户端 `input` 互斥：

```json
{
  "config_id": "123",
  "source": {
    "scene": "shot_video", "project_id": "1", "workspace_id": "11", "episode_id": "21",
    "shot_id": "456", "row_version": "3",
    "context_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    "reference_media_id": "789"
  }
}
```

ID、版本及 hash 必须替换为实际读取值。`reference_media_id` 可省略；无参考使用文生视频。引用 `source.draft_id/draft_version` 时，实际参考取已保存草稿：素材解析当前主图，分镜图使用明确选择的媒体。服务端校验镜头版本、上下文、权限及模型能力，并冻结媒体和输入；不能同时传通用 input。ModelHub 有参考时使用 `omni_reference`，不使用首尾帧字段。生成历史与媒体库支持 `source_scene=shot_video&source_id=<shot_id>`。

模型能力返回可选 `video_input:{first_frame,reference_images,duration_seconds,resolutions}`。有图片参考时需要模型支持参考图片；无参考使用文本路径。通用视频仍保留原首尾帧输入，另支持 reference_media_ids（最多 9 张），两种方式不可混用。数组为 NULL 表示尚无该模型的完整本地约束，不等于已验证全部参数；整数秒等协议规则仍由服务端校验。

镜头 `duration_ms` 是保存的预期时长；私人草稿保存 `video_settings.duration_ms` 时用于本次生成，缺省沿用镜头预期值。参数与提示词冻结同一生成时长，不回写镜头；请求中显式时长若不匹配已保存来源，返回409 generation_settings_changed。后改草稿不使已受理任务失效。采用后实际播放时长始终读取 MediaFile。实际生成仍校验模型能力，当前 ModelHub Mini 支持 4–15 秒。

## 批量生成

`POST /ai/generation-batches/preflight` 与创建批次使用 `scene/config_id/scope/source_ids?`；scope 必含 `project_id/workspace_id`，镜头图片／视频再必填 `episode_id`，单批最多100项。创建再提交预检返回的 `preflight_hash` 和明确接受的 `accepted_ids`，携带 Idempotency-Key。每项冻结稳定身份、已保存的本人草稿、真实依赖和模型版本。

调度前重新核对原工作台、目标及真实依赖；归档、丢弃、删除或主体变化使该项 blocked、批次 paused。后来编辑私人草稿不单独阻断已受理任务。`GET /ai/generation-batches/{batch_id}` 继续以冻结名称、任务和原 ID 返回历史；`POST /{batch_id}/retry-failed` 提交 `{item_ids}`，缺少稳定身份的旧来源返回409 source_mismatch，不能按当前工作台重建。

标准 `source.scene=shot_video` 任务成功归档后自动写入镜头视频槽，替换原视频并保留历史；晚到的旧任务不覆盖更新的结果。成片继续读取当前视频；已有成片草稿仍须显式同步来源。原生音轨必须通过技术检查才能写入。

# 成片功能补充

[成片合成与导出 API](episode-assembly.md)：草稿、同步、检测、导出、取消、重试、下载与当前成片。

声音与成片的已有隐藏接口统一使用 `W/sound`、`W/assembly`、`W/sound-mode`、`W/characters/{asset_id}/voice` 和 `W/shots/{shot_id}/dialogue`；Project 级旧路径不保留。声音生成必须显式提交原 Workspace 与目标行版本，角色声线、制作模式和原生对白的版本输出为十进制字符串。归档只读、丢弃不可读，迟到媒体结果保留在原任务且不改投新工作台，详见同一接口文档。

## 画布项目

创建项目时 `workspace_mode` 默认 `standard`，画布项目使用独立前端与画布资源合同。[画布接口](canvases.md)记录当前已接通的持久化、历史、账号保护和模型偏好能力。
