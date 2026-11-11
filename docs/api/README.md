# HTTP API 约定

创作助手同版契约补充：MessageRead.interrupted明确标识中断正文，RunRead.stopping表示停止／删除正在收尾；run.error返回稳定code与安全message，受理不明时保留accepted_unknown=true。详细规则见[助手接口](assistant.md#正式图运行与停止恢复2026-10-30)。

本人助手设置使用 `GET/PATCH /assistant/settings`，指令、工作台操作、媒体生成及长期记忆共用 `settings_version`。PATCH 只包含修改字段与版本；409 保留输入并核对服务端状态。用户运行额度和媒体数量、独立 `generation-policy` 接口已退役，技术预算仍由部署与运行时管理。详见[助手设置](assistant.md#单助手设置)。

结构化问题使用 `POST /assistant/operations/{operation_id}/answer`，要求 Cookie、同源 Origin、CSRF 与 Idempotency-Key。问题支持多题单选／多选，每题 2–4 项与推荐标记；“其他”以自定义字符串提交。答案定向恢复原 Run，保存自然语言用户消息；一致快照含 `pending_questions`，不可答时 request 为 null。完整字段、跳过及终态幂等见[问题与生成等待](assistant.md#问题与生成等待)。

执行轨迹通过 `GET /assistant/conversations/{conversation_id}/runs/{run_id}/trace` 分页读取，默认50、最大100；块内受控详情使用其下 `/{block_id}/resources/{resource_id}`，不能提交存储定位。快照含有界轨迹，SSE 保持会话级事件序号、Cookie 验权和409重新同步机制；助手将正文、活动和结果按事件序号组成连续回复，过程可折叠，工具显隐使用 `ToolTraceVisibility` 枚举且未知工具默认可见，见[统一执行轨迹](assistant.md#统一执行轨迹)。

当前接口统一使用 `/api/v1`。本文描述已实现契约；完整字段、类型和默认值以运行中的 `/openapi.json`、`/docs` 及 [Pydantic schemas](../../backend/src/short_drama/schemas) 为准。账号验证默认启用；两种模式的项目均仅所有者可访问；模型配置和私人资源仅本人可读。

下文 `E` 表示 `/projects/{project_id}`；`L` 表示流程素材 `/projects/{project_id}/assets`。角色、场景、道具直接属于项目，不再存在分集、项目素材库或全局素材库。`asset_id` 在素材接口表示业务素材，在 `/media-library/items` 表示生成媒体资产；`media_id` 表示文件。

## 公共规则

- 数据库 ID、行版本、正文版本、分镜集合版本及 Agent 审核/成果来源版本输出为十进制字符串，前端不得转为 `Number`。版本输入兼容正整数与十进制字符串；声音未建稿的版本允许 `"0"`。布尔值、浮点数、负数和超出 unsigned BIGINT 的值均拒绝。事件 seq/cursor、scope_version、分页、媒体时长仍为普通数值。时间输出 UTC ISO 8601。
- JSON 输入拒绝未声明字段。省略、`null` 和空字符串按各模型定义处理，不能互换。
- 分页一般为 `{items,total,offset,limit}`，`offset>=0`，HTTP `limit` 为 1–100，默认 20；分镜列表默认 100，并额外返回集合版本。
- 错误格式为 `{error:{code,message,fields?,details?}}`。字段错误为 `{field,message}`；业务 details 仅包含允许的版本或引用信息，不回显任意请求、凭据或供应商异常。
- 404 表示不存在或嵌套归属错误；409 为版本/业务冲突；422 为参数/内容校验；413 为上传超限；503 为依赖不可用。
- `Idempotency-Key` 通常长度 1–128，生成、新任务重试、素材/分镜新建、素材提取采用必填；助手消息及明确新建会话必填且长度 1–64。同键同请求返回原结果，同键异参 409。创作模式项目创建不提供该保障；无限画布模式项目创建要求该键并原子创建主画布。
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

`/mcp` 是 API 前缀外的 Streamable HTTP 入口，每次请求只使用 Bearer 认证。令牌项目和工具必须各至少一项，新增项目不会自动授权；完整令牌契约、12 项业务工具及错误语义见 [MCP API](mcp.md)。

## 项目 AI 创作助手与私有候选

创作模式与画布共用 [助手 API](assistant.md)，现行会话路径保留 `/assistant/global/conversations` 前缀，按本人及当前项目过滤。唯一执行引擎为 `assistant-runtime.1`；控制只接受 stop，成功终态拒绝新的停止请求。普通消息继续未完成任务或在停止后建立新 Run；resume/redirect 等旧控制返回422。006离线切换终结旧引擎活动编排，保留历史消息和业务成果，旧图不恢复；scope 0–2 专属 HTTP 入口已删除。附件仅接收当前会话，模型能力仍在 `/agent/models`，方法包独立见 [Skill API](skills.md)。

发送／控制／重试的受理不明必须核对原请求与原幂等键，不能根据当前页面重建载荷。任务成果仍属于受理时冻结的项目及画布，切换页面不改变目标。候选只有明确采用后才写入作品。

本人候选以 [Agent artifact 路由](../../backend/src/short_drama/api/v1/assistant/operations/artifacts.py) 与 [artifact schema](../../backend/src/short_drama/schemas/assistant/operations/artifacts.py) 为准，同时校验作者及项目访问权，独立于私有会话 API。九表 schema 就绪时，即使执行开关关闭，作者仍可读取和采用本人已有候选；schema 不可用时返回 `agent_schema_unavailable`。候选与项目均仅对所有者开放，明确采用后才改变业务内容。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `E/agent-artifacts` | 按 kind/status 筛选、分页本人候选 |
| GET | `E/agent-artifacts/{artifact_id}` | 本人候选正文/patch/差异与来源快照 |
| POST | `E/agent-artifacts/{artifact_id}/adopt` | 按候选与当前作品版本明确采用，返回稳定采用回执 |

采用携带十进制字符串 `row_version/content_version` 以及适用的 `storyboard_version/target_row_version`，继续运行同样使用字符串 `artifact_row_version`。提取与分镜候选通过 `native_review` 提交原流程的完整逐项选项或追加/替换审核；媒体省略该对象，由后端从冻结成果推导并校验原生采用契约。来源过期或版本冲突不能被确认选项绕过。作品 DTO 不包含他人的候选、任务或生成记录关联；采用不会自动唤醒任何人的付费运行。

候选详情的 `content` 来自冻结的原稿快照；后续采用和编辑不会改变该快照。没有正文快照的候选返回 null，不以当前剧本代替。停止时已生成但尚未展示的候选在取消事务内补消息引用，已受理媒体的延迟结果归档后也在原会话追加候选消息；相同候选不重复展示。运行保持停止终态，不能自动继续或采用。

素材提取、分镜、图像、视频、音频、批量生成、生成任务 API、媒体资产库及成片历史中的私人任务、候选和未发布资产，仍按发起人或作者校验列表总数、详情、下载、恢复/重试与采用。创作模式素材图和分镜图的完整图片组及原图历史仅所有者可读，任务、提示词、模型配置与操作记录仅本人可读，见[图片组合同](image-groups.md)。已采用音色通过 `current_voice` 读取（含 `media_id/url/duration_ms/row_version`），已采用成片通过 `assembly.current_work` 及 `/assembly/current/download` 读取；已发布标记不能绕过所有者权限。

## 项目与模式

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `/projects` | 列表与创建；创建只接受 `name/workspace_mode` |
| GET / PATCH | `E` | 读取项目；带 `row_version` 修改名称 |
| POST | `E/open` | 记录本人最近打开时间 |
| DELETE | `E?row_version=版本` | 所有者删除项目；版本必填，成功 204，旧版本 409 `project_version_conflict` |

`name` 去除首尾空格后为 1–120 字符，允许重名。`workspace_mode` 仅为 `standard/infinite_canvas`，创建后不可修改。界面称 `standard` 为“创作模式”，创建成功直接进入项目的四阶段工作台。项目不接受或返回 `synopsis/aspect/style/episode_count`。普通创作阶段只接受 `standard` 项目，画布入口只接受 `infinite_canvas` 项目。

普通项目创建同事务建立首个工作台、默认设置与空故事文档，响应 `active_workspace_id` 为十进制字符串，不预建实际分集。画布项目该字段为 null，继续使用原画布创建与幂等语义。

项目删除使用现有 `archived_at` 作逻辑删除，项目及其内容从本人列表与普通访问入口移除；越权、重复删除及之后打开均返回 404。无限画布项目的所有画布同时推进归档版本，旧画布回收站收据不能恢复该项目。媒体、生成记录和已受理任务保留，任务不会自动取消，但删除后不能新增付费提交。删除冲突须重新读取项目，再由用户确认，不自动沿用新版本重试。

## 剧本、故事设定与候选

现行读写、选区改写、历史快照及错误码见[剧本工作台契约](writing-workspace.md)。小说／大纲读写及 novel_script、story_outline、script_generate 场景已删除，没有运行时兼容入口。

`E/writing` 返回项目并发版本、编辑剧本、确认指针及活动改写任务；`PUT E/script` 保存正文，非空稿立即生效。故事设定使用独立版本，变更快照可读取。普通保存不能绕过 Agent 私有候选的明确采用回执。

## 本人创作草稿

草稿仅支持当前素材／分镜的下一次生成参数，小说改编用途已删除。

这些资源只保存本人下一次生成的输入，不修改作品或当前采用媒体。非所有者不能访问项目及草稿；本人身份来自可信 Actor，不接受客户端指定归属或操作人。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `E/drafts` | 本人在本项目的草稿数组 |
| POST | `E/drafts` | 首次创建，201；相同对象与用途已有草稿时返回 409 `draft_version_conflict` |
| GET | `E/drafts/{object_id}/{purpose}` | 有效对象的本人草稿，不存在时返回 null |
| PATCH | 同上 | 必带 `row_version`；冲突 409，保留输入后核对当前版本 |
| DELETE | 同上 | 删除本人的该范围草稿，204；不删除生成历史或作品 |

`purpose` 为 `asset_image/storyboard_image/storyboard_video`。素材须已关联本项目，分镜须是本项目活动镜头。POST 请求为：

```json
{
  "object_id": "360000000000000003",
  "purpose": "storyboard_image",
  "model_config_id": "201",
  "input_text": "突出侧光",
  "image_settings": {"aspect": "9:16", "resolution": "2K", "count": 2},
  "reference_media_ids": []
}
```

`model_config_id` 可空，以便保存尚未完成的输入；非空时必须是本人可用且用途匹配的模型。`input_text` 按用途限制：素材图和分镜图最多 4000 字符，分镜视频最多 16000 字符，POST 与合并后的版本化 PATCH 均校验。图片用途才接受 `image_settings` 和参考媒体，视频用途才接受 `video_settings`。图片画幅为 `16:9/9:16/1:1/4:3/3:4`，清晰度为 `1K/2K/4K`，张数仅 `1/2/4`；视频草稿的有效设置仅为画幅和清晰度，清晰度为 `480p/720p/1080p`。画幅、清晰度可空，生成时使用相应模型默认或镜头设置；私人设置不包含隐藏的 `layout`。

PATCH 只更新提供的字段，`model_config_id:null` 清除模型。每次受理保存均推进 `row_version`；保存内容与来源版本未变化时保留 `draft_version`，避免无变化保存使生成参数失效。返回含 `id/user_id/project_id/object_id/purpose`、保存内容、`source_version/row_version/draft_version` 和 UTC 时间；全部 ID、版本为十进制字符串。`reference_media_ids` 最多 16 项，只保存可用的 MinIO 永久媒体 ID，允许本人私人图片或当前项目可访问图片；去重后另返回 `reference_images:[{media_id,url,width,height}]`，URL 每次读取现签，不作为持久化身份。

`source_version` 由服务端在保存时读取，用于追溯当时来源，不是前端缓存的生成许可。生成仍须提交来源的最新 `row_version/content_version/context_hash`。保存成功才能引用 `source.draft_id/draft_version`，二者必须成对；`shot_image` 还须使用 `context_mode=saved`，`asset_image` 须带当前项目 ID。服务端校验本人、对象、用途及版本后冻结草稿；未选模型、模型不一致、来源或草稿版本冲突均阻止生成。

私人图片输入替代本次补充提示词，模型与可见参数在该任务内使用已保存草稿；素材资料、镜头名称、景别、正文及机位／运镜由服务端读取，隐藏 `layout` 仍需匹配来源值。视频生成仅使用镜头 `script` 和 `duration_ms`；旧 `video_prompt`、私人视频 `input_text` 以及共享／私人 `video_settings.duration_ms` 不再参与新任务的提示词、有效时长或上下文摘要。视频草稿保存模型、画幅、清晰度与显式参考。任务 `source_snapshot.creation_draft` 保存私人输入、草稿版本及 `source_version/current_source_version`，实际参数和媒体身份在任务中冻结。图片参考按永久 ID 去重，并校验 16 张及模型上限；分镜图片带私人草稿时仅使用草稿的显式 reference_media_ids（包括空数组），不自动补入关联素材或镜头旧参考。素材图仍按原规则合并参考。图片和视频的参考分别保存。

视频草稿的 `video_references` 接受 `[{"type":"asset","asset_id":"..."},{"type":"shot_image","media_id":"..."}]`，最多保存 100 个身份，提交时去重并按模型能力及最多 9 张限制校验。首次创建时省略该字段，会带入当前关联且有主图的角色、场景和道具；显式 `[]` 是主动清空，刷新后保持为空。素材身份在提交时解析为当时的主图，分镜图必须属于本镜图片组；所有引用均校验项目、可见性和媒体类型。素材图、分镜图和视频生成后直接成为作品当前图片或视频；晚到的旧任务不覆盖更新的结果。

旧分集版本需离线切换，不叠加历史增量迁移。

## 模型配置

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `/ai-model-configs` | 类型 `text/image/video/audio` 分页；创建返回 201 |
| GET / PATCH / DELETE | `/ai-model-configs/{config_id}` | PATCH 需 body.row_version；DELETE 需 query.row_version，204 |
| PUT | `/ai-model-configs/{config_id}/default` | `{row_version}`，设置同类默认 |
| POST | `/ai-model-configs/discover-models` | 用地址/密钥读取模型目录，不保存、不生成 |
| GET | `/ai-model-configs/{config_id}/capabilities` | 本地协议适配能力；不保证真实供应商或账户可用 |

创建字段为 `service_type/name/provider/model_key/base_url/apikey/enabled`，每条配置一个模型。新建不自动成为默认；类型不可改，删除为软删除。`enabled/is_default/is_deleted` 使用 0/1。API Key 写入后加密，读取仅有 `has_api_key`；编辑时省略保留、null 清除、新值替换。

创作模式与画布统一使用此管理入口。可选 `runtime_profile` 保存协议、能力和默认参数，`secret_key/headers` 保存加密扩展鉴权；读取仅返回 `has_secret_key`、header 名称/存在标记与只读凭据来源。画布模型偏好不再写渠道目录。完整字段、旧选择兼容与任务冻结规则见[统一模型运行配置](model-runtime.md)。

模型探测请求 `{base_url,apikey?,config_id?}`。编辑时省略 apikey 可在地址一致时复用已存密钥；显式 null 表示无密钥，变更带密钥配置的地址需提供新密钥。返回 `{items:[{id}],truncated}`，仍允许手动输入模型名称；目录不推断文本/图片/视频能力。私网网关需配置精确主机白名单。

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

写作文本来源仅支持 `script_rewrite`（精确选区）。成功直接保存当前文档，详情 `result.business` 返回 `kind/schema_version/document_id/content_version`。这些场景不提供旧快照 retry，结果保存恢复仍复用原输出；请求示例、锁与错误码见[写作契约](writing-workspace.md)。

受理回执查询不提交任务、不更新模型或草稿，也不读取他人同键任务。查询的 null 只表示本次未找到可访问任务；未知请求继续保留原请求和原键，显式重试仍复用它们，不能自动换键付费提交。

任务摘要及详情提供 `display_context:{project,subject,scope}`，新任务冻结可读名称，旧任务按现存来源解析。素材来源须携带 project_id，后端核对素材直接归属。前端输入区只呈现提示词，协议仍保留采用所需参数。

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
  "source": {"scene": "asset_image", "project_id": "1", "asset_id": "101", "row_version": "7"}
}
```

ID/版本为示例值，调用时使用真实读取值。此来源 input.prompt 是用户本次提交的完整提示词（≤4000字符），服务端不额外拼接版式模板，reference_media_ids 可传额外输入参考图，并与素材已保存参考图合并去重（合计最多 16 张）。名称及描述/prompt 的已保存内容由服务端读取，版本冲突返回 `asset_version_conflict`，缺少必要内容返回 `asset_content_required`。参数省略时沿用模型默认；不隐式继承入口项目风格。

任务和媒体库列表都支持 `source_scene=asset_image&source_id=<素材ID>`。本人按项目内素材身份读取历史，新素材 ID 不继承其他素材任务。任务详情提供 source_snapshot 与 effective_prompt；幂等重放先返回既有任务，不因素材后来编辑而重新生成。

素材和分镜图片任务在准入时建立固定图位，回执返回 `image_group_id`。归档直接写入作品主图，第一张成功即成为主图；第一张失败时使用序号最小的成功图。最新生成优先，晚到的旧任务不覆盖。详见[图片组与工具 API](image-groups.md)。

流程素材 confirm 兼容入口仍校验 `row_version/expected_media_id` 及来源确认；媒体库 apply 的分镜入口校验当前目标版本、上下文和已采用媒体，不因生成记录较旧额外要求来源确认。创作模式的主图选择改用图片组 primary API，校验目标、图位和主图版本；未通过的并发写入不自动覆盖。

图片组通过外键保留来源及媒体。分镜被提取替换为历史记录后，已受理生成仍可保存结果，但不更新该镜头主图。部分输出失败沿用 `partial_result`，成功图保留原序号；恢复保存修复原任务，不重新调用模型。retry 使用旧快照，使用最新内容需新建任务。旧的非图片组任务仍保留其来源缺失警告兼容。

创作模式使用 OpenAI Images 或 Ark Images 同步协议时，`count=2..4` 与画布一样拆为对应数量的并行单图请求，每次只请求一张，按请求序号回填固定图位，不依赖供应商一次返回多张。执行后的 `resolved_parameters` 记录单次请求参数及总请求数 `request_count`。某个请求失败不丢弃其他成功图片，也不自动重发失败请求；异步图片协议仍沿用供应商任务查询流程。

`partial_result` 的安全错误文案区分生成数量不足和已返回结果保存失败，并说明请求、返回及保存数量。失败的图位保留原序号。旧 Worker 已归档但尚未回填图片组的结果仍可通过 `can_resume` 恢复本地回填；恢复保存不调用模型，如果只剩未生成成功的图位，不再提供恢复保存。

### 分镜生成

业务请求禁止同时提交 `input.messages`；后端读取保存内容构建提示词，instructions 最长4000字符。分镜生成使用 `source.scene=script_shots`，带 `project_id/content_version` 与 `episode_number`（默认 1，范围 1–1000）。可传 `script_text` 冻结本机当前集正文（非空、最多 1048576 字符）；此时无需 `script_id`，不创建服务端剧本记录，不要求服务端确认状态。省略 `script_text` 时须带 `script_id`，使用当前已保存的非空编辑剧本，内部旧 Agent 调用仍按其原确认合同校验。快照保存正文、hash、集号与来源策略。可传 `storyboard:{average_shot_duration_ms:3000}`，范围1000–10000毫秒。

分镜模型结果每次1–100镜，包含 `title/shot_size/source_excerpt/story_beat/script/duration_ms/asset_ids`；AI 建议时长为 1000–10000 毫秒且必须整秒。`shot_size` 可缺省或 null，非空须是下文固定枚举。原文依据须能在输入剧本中按序定位，引用素材须在输入快照内；单镜正文≤32 KiB，最多50个不重复素材引用。不合法/截断输出保留原文并失败，不部分写入镜头。

任务详情 `result.business` 包含类型、schema_version 和候选：分镜结果含 shots 和 applied；素材提取见下一节。历史分镜缺失的新字段有读取兼容，不降低新模型输出校验。

项目级 `GET/PUT /projects/{project_id}/story-settings` 已退役；作品设置与故事文档改为工作台归属。现有剧本接口见[工作台契约](writing-workspace.md)。

### 剧本素材提取

同一文本生成接口，source.scene=`script_assets`，带 project_id、script_id、content_version；可传 `extraction:{kinds:["character","scene","prop"]}` 和 instructions。标准工作台新任务使用当前已保存的非空剧本，不要求单独定稿。服务端冻结 `script_source_policy=current_saved_v1`；客户端不能设置或伪造该策略。生成分镜省略 script_text 时沿用同一来源规则。受理仍校验正文版本、当前编辑指针、项目权限和 Agent 候选采用来源；结果采用按剧本身份及正文哈希判定来源，纯格式变化不误判过期。未带新策略的历史任务和内部旧 Agent 调用保留原确认合同。默认输入≤30000字符、候选≤100、输出上限8192 Token；超限不静默截断。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `E/asset-extraction-results/{generation_id}` | 候选、result_version、content_version、stale、同名匹配与重复提示 |
| PATCH | 同上 | `{result_version,items:[{candidate_id,draft}]}`，保存人工修改 |
| POST | `E/asset-extraction-results/{generation_id}/apply` | 部分采用，需 Idempotency-Key |

候选 ID 为32位十六进制字符串，不是雪花 ID。候选 original 含类别、名称、别名、描述、提示词、`importance`（core/continuity）与叙事作用；draft 是可编辑素材字段。提取协议不再要求或返回 evidence，旧结果中的该字段在读取时忽略。叙事作用帮助判断是否需要这个素材，不把文本里每个名词都当成必须生成的对象。

采用请求：

```json
{
  "result_version": "2",
  "content_version": "4",
  "items": [
    {"candidate_id": "0123456789abcdef0123456789abcdef", "action": "create", "confirm_duplicate": false}
  ]
}
```

复用使用 `action=reuse` 并提供 `asset_id/expected_row_version`。重复新建需明确确认；版本冲突、来源过期和未解决的复用冲突应先重新核对。新建结果直接属于当前项目，不自动覆盖同名素材。

## 流程素材与图片接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `L` | `kind/q` 搜索与分页；新建需 Idempotency-Key，首次201/重放200 |
| GET / PATCH | `/assets/{asset_id}` | 本体详情；修改需 row_version |
| GET / POST | `/assets/{asset_id}/image-candidates` | 候选分页；关联已有图片 `{media_id}`，新建201/已有200 |
| POST | `/assets/{asset_id}/image-candidates/upload` | multipart 字段 file，真实上传，201/去重200 |
| POST | `/assets/{asset_id}/confirm` | 确认采用候选，返回素材详情 |

新建字段：`kind/name/label/description/profile/prompt/tags/scene_time`。kind 为 character/scene/prop；名称必填且≤255、label≤120；tags最多20项，每项≤40字符，去首尾空格并去重，空白标签拒绝；scene_time≤60且仅场景可填。`profile` 是完整替换的类型专属字符串对象：角色允许 `role/gender/age/identity/appearance/personality`，场景允许 `scene_type/location/lighting/environment/atmosphere`，道具允许 `prop_type/material/color/size/condition/appearance/purpose`。每项最多 4000 字符；切换类型须同时清空或替换不属于新类型的资料。角色资料写入新版本快照，不修改旧快照及摘要。

公开 PATCH 支持 `kind`，沿用 `row_version`。每次受理保存均推进 `row_version`；无变化保存保留确认状态、内容 hash 和角色作品历史，不因无变化保存要求额外确认。转为非场景时必须明确清除已有 `scene_time`；角色已有不可变作品历史、声音绑定或对白引用时返回 422 `asset_kind_incompatible`，不删除这些依赖。新角色创建即产生不可变版本，因此不能通过改类型丢弃历史。允许的转换保留通用分镜关联，推进版本并取消确认；受影响媒体继续按原内容上下文判断过期。无权限与行版本冲突仍分别返回 404 与 409。

素材直接属于当前项目。全局库、项目素材库、跨库引用及共享确认已取消；流程内生成与分镜关联继续可用。

上传支持实际 PNG/JPEG/WebP，最大20 MiB、4000万像素。服务端检查文件内容并计算 SHA-256；不只信任文件扩展名或声明 MIME。上传只创建候选，不自动采用。

确认请求为 `{row_version,media_id,expected_media_id,acknowledge_stale_source?}`，expected_media_id为读取时当前图片或null。所选图片必须是有效候选，素材需非空名称且至少有描述或提示词。这些候选接口保留流程内旧客户端兼容；标准素材图、分镜图的生图与逐图工具使用作品图片组，生成即保存，详见[图片组合同](image-groups.md)。

## 分镜与图片生成

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET / POST | `E/shots` | 列表默认100，query episode_number 默认1；新建 body 同名字段；需 Idempotency-Key，201/重放200 |
| GET / PATCH | `E/shots/{shot_id}` | 单镜详情/编辑；修改需行版本 |
| DELETE | `E/shots/{shot_id}` | `{row_version,storyboard_version}` → `{deleted_id,storyboard_version}`；软删除并移出活动列表 |
| PUT | `E/shots/order` | `{storyboard_version,episode_number,shot_ids}`，必须完整包含该集活动镜头 |
| POST | `E/storyboard-results/{generation_id}/apply` | 将候选追加或替换到本项目 |

列表包含 `project_id/storyboard_version/items/total/offset/limit`。单镜读取/新建/编辑返回 `{shot,storyboard_version}`。shot 含 id、episode_number、position、title、shot_size、script、details、duration_ms、source_excerpt、row_version、asset_ids、image_settings、context_hash、image、deleted_at，以及下文的视频字段。

新建需 storyboard_version；编辑需 row_version。可编辑 title（≤255 字符，默认空）、shot_size、script、details、duration_ms（1000–3600000 整数毫秒且必须整秒，默认3000）、asset_ids 和 image_settings。`details` 完整替换，仅含 `camera_angle/camera_movement/dialogue_note/sound` 字符串，每项最多 4000 字符；对白设想不改变已审核的原生对白。shot_size 可空，非空值固定为 `full_shot/medium_shot/close_up/extreme_close_up/wide_shot/two_shot`。名称、景别和资料纳入生成上下文及内容 hash。素材关联为完整集合替换；image_settings 若提供必须包含全部字段：`resolution=1K|2K|4K`、`aspect=null|16:9|9:16|1:1|4:3|3:4`、`layout=single|four|five|nine`。source_excerpt 为生成来源，不通过普通编辑伪造。

每次受理镜头编辑均推进行版本，包括内容未变化的保存；仅有效修改推进集合版本，无变化保存保留内容 hash。每集活动分镜最多500个；集号只在创建时指定，镜头编辑不跨集移动。排序、上下移动和删除压紧均只作用于镜头所属集；集合版本仍是作品级共享。助手的同一 `reorder_shots` 动作只能包含同集镜头，混集返回 422 `assistant_cross_episode_reorder`；删除和撤销按镜头实际所属集处理。删除同时核验行版本和集合版本，冲突分别返回 409 `shot_version_conflict/storyboard_version_conflict`；删除后提升两个版本并解绑素材，将剩余活动镜头压紧为连续序号，序号变化的镜头递增 `row_version`，集合版本只提升一次。序号不进入图片或视频内容 hash，已有采用媒体保持有效。删除保留历史媒体与已入轨剪辑，成片按既有规则显示来源已归档，需要明确处理同步变化；不会自动移除剪辑或取消已发出的生成任务，也不再允许编辑、生成或采用到已删除镜头。重复删除返回 404。

分镜候选采用请求：

```json
{"mode":"append","content_version":"4","storyboard_version":"1","confirm_replace":false}
```

replace需confirm_replace=true；只归档任务冻结的 episode_number 内旧镜头，新镜头整批写入同集，append 同样只追加到任务所属集。服务端剧本来源需符合任务保存的来源策略且内容 hash 一致；本机正文来源使用冻结快照，不比对服务端整篇正文。生成记录列表支持 episode_number 查询过滤，历史未带集号的任务归第 1 集。重复同模式采用返回原shot_ids及already_applied=true，不重复写入；换模式冲突。

已保存分镜生图使用 `/ai/generations/image`：

```json
{
  "source": {
    "scene": "shot_image", "shot_id": "360000000000000003",
    "layout": "single", "context_mode": "saved", "row_version": "2",
    "context_hash": "0000000000000000000000000000000000000000000000000000000000000000"
  },
  "input": {"prompt": "突出人物眼神", "reference_media_ids": []},
  "parameters": {"aspect": "16:9", "resolution": "2K", "count": 1}
}
```

示例 hash 需替换为读取的真实 context_hash。无私人草稿引用时，参数需匹配已保存设置，不支持 inherit；空画幅使用模型默认值；引用草稿时按上文“本人创作草稿”冻结本次可见参数。两种请求的隐藏 layout 均需匹配保存值。已确认关联素材图片由服务端自动加入参考图；旧请求额外图片限生成资产或当前已确认素材；草稿中的本人私人参考图单独校验权限，两类合并去重后最多 16 张。saved 模式 prompt 仅为补充要求，最长 4000 字符，允许空。

图片组与逐图工具独立使用[图片组 API](image-groups.md)。创作模式与无限画布继续共用 `AIGenerationService`、生成执行、适配器和归档服务，两套 HTTP 入口各自保留。

## 媒体资产与采用

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/media-library/items` | 本人 AI 图片/视频/音频，可选媒体类型、工作台、名称、来源、项目与时间筛选 |
| GET / PATCH | `/media-library/items/{asset_id}` | 详情、重命名 `{name,row_version}` |
| POST | `/media-library/items/{asset_id}/apply` | 明确采用到素材图片、分镜图片或视频 |

`media_type` 可省略或为 `image/video/audio`；`workspace_mode` 可省略或为 `standard/infinite_canvas`，其他值返回 422。省略工作台条件时包含无项目来源的本人历史生成；指定时按生成任务所属项目模式过滤。`name` 仅匹配资产名称。所有条件先过滤再计算 `total` 与 `offset/limit`，按资产 `created_at DESC, id DESC` 排序；不收录手动上传的输入媒体。主页每页请求 24 项。

> 2026-10-28：主页资产库已改为纯预览，打开时重新 GET 详情获取签名地址；不再展示重命名、采用或任务跳转。PATCH/apply 继续兼容原创作场景，下述采用契约仍有效。独立任务管理页面已退役，后台生成及批次接口保留。

采用公共字段：`target:{type,id}`、`expected_media_id`、`parameters`。target.type为asset_image/shot_image/shot_video。不同目标的版本与参数校验范围不同，不能把分镜图片采用的保证推广到所有类型。

- asset_image：必须带expected_row_version；会添加候选并执行素材确认逻辑，不使用parameters中的生成参数。
- shot_image：必须带expected_row_version和expected_context_hash，并核对expected_media_id；历史生成记录可在核对当前目标后采用，acknowledge_stale_source保留兼容，不能跳过当前并发版本检查。parameters可补layout/aspect/resolution，但不得与已有生成记录中的值冲突。分镜候选页面省略parameters，采用原生成记录中的参数；当前图片设置不同不应被传成历史图片参数。
- shot_video：明确采用视频候选须带 expected_row_version 和 expected_context_hash（来自分镜的 video_context_hash），并比较 expected_media_id。分镜视频候选必须属于该镜头；来源内容或所选素材主图已变化时须明确传 `acknowledge_stale_source:true`，该确认不能绕过当前版本冲突。生成参数不得与冻结记录冲突；同一已采用且来源未变的视频允许重复采用请求返回当前状态。

生成输出不会因未采用而自动删除；替换旧分镜媒体保留回收记录。HTTP 当前未提供物理媒体删除或自动清理接口。签名URL过期后应重新读取详情。

## 依赖检查

`GET /test` 返回服务可达；`GET /test/db` 检查数据库；`GET /test/minio` 检查配置的两个bucket。它们不执行生成。部署和测试命令用 `scripts/test.mjs` 与 `backend/scripts/start_generation.ps1`。


## 生成参考图与分页分镜

- `GET /generation-references/{kind}/{owner_id}`：kind 为 asset 或 shot，返回 `{row_version,items:[{media_id,name,url,width,height}]}`。
- `POST` 同路径：multipart `file` 上传，`If-Match` 为所属素材/分镜当前 row_version。支持 PNG/JPEG/WebP、20 MiB、4000 万像素，最多 16 张；重复内容去重，不创建候选或自动采用。
- `DELETE /generation-references/{kind}/{owner_id}/{media_id}`：同样需要 `If-Match`；仅解除关联，保留历史生成所需文件。
- 参考图变化推进所属行版本，分镜同时推进集合版本及上下文摘要；旧版本返回 409 `reference_version_conflict`。保存图会与关联素材的确认图合并用于生成，不支持参考图的模型明确报错。
- `GET E/storyboard-results/{generation_id}/shots?offset=0&limit=20`：分页返回 `{generation_id,items,total,total_duration_ms,offset,limit,applied}`，只读取本人、本项目成功分镜任务。每项包含 `{position,title,shot_size,script,duration_ms,asset_ids,assets,source_excerpt,story_beat}`；`assets` 为 `{id,kind,name,available,snapshot_missing}`，名称和类别来自生成时冻结的素材快照，`available` 表示当前仍属于本项目，旧快照缺失时明确标记而不冒充当前名称。`total_duration_ms` 为整批计划时长，与分页无关。`applied` 为 `null` 或 `{mode,shot_ids,applied_at,storyboard_version}`，数据库 ID/版本均为十进制字符串。采用仍是整批操作，不限当前加载的页；预览不执行采用或自动生成。
- `POST E/shots/{shot_id}/move`：`{storyboard_version,direction}`，direction 为 -1 或 1。服务端交换相邻活动镜头，返回新集合版本，客户端无需加载整集排序 ID。

旧数据库须先执行 [参考图增量迁移](../database/migrations/2026-09-24-generation-references/README.md)。

## 分镜视频生成

旧库还需执行 [分镜视频迁移](../database/migrations/2026-09-28-shot-video/README.md)。分镜视频文本统一编辑 `script`；新任务忽略旧 `video_prompt` 与私人视频 `input_text`，正文只进入提示词一次。`video_settings:{resolution}` 支持480p/720p/1080p。GET 保留 `video_default_prompt`、`video_system_prompt`、`video_context_hash` 及 `video`（播放 URL、时长、清晰度和 is_stale）。图片按保存的生成 context_hash 与当前上下文比较；无生成 hash 的手动图片不标过期。视频优先比对真实生成快照与当前正文、参考、设置；来源变化时 is_stale=true，历史快照和媒体保留。历史 `first_frame_media_id` 字段保留；全能参考任务不填该字段，参考信息保存在生成记录中。

`POST /ai/generations/video` 支持以下业务来源，保留通用 `input` 请求；业务来源与客户端 `input` 互斥：

```json
{
  "config_id": "123",
  "source": {
    "scene": "shot_video", "shot_id": "456", "row_version": "3",
    "context_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    "reference_media_id": "789"
  }
}
```

ID、版本及 hash 必须替换为实际读取值。`reference_media_id` 可省略；无参考使用文生视频。引用 `source.draft_id/draft_version` 时，实际参考取已保存草稿：素材解析当前主图，分镜图使用明确选择的媒体。服务端校验镜头版本、上下文、权限及模型能力，并冻结媒体和输入；不能同时传通用 input。ModelHub 有参考时使用 `omni_reference`，不使用首尾帧字段。生成历史与媒体库支持 `source_scene=shot_video&source_id=<shot_id>`。

模型能力返回可选 `video_input:{first_frame,reference_images,duration_seconds,resolutions}`。有图片参考时需要模型支持参考图片；无参考使用文本路径。通用视频仍保留原首尾帧输入，另支持 reference_media_ids（最多 9 张），两种方式不可混用。数组为 NULL 表示尚无该模型的完整本地约束，不等于已验证全部参数；整数秒等协议规则仍由服务端校验。

视频时长统一读取 `shot.duration_ms`，生成参数与提示词使用同一时长。旧共享／私人 `video_settings.duration_ms` 可以保留在历史存储和快照中，新任务忽略该字段。实际生成仍校验模型能力，当前 ModelHub Mini 支持 4–15 秒；超出模型范围的镜头须先调整镜头时长或选择支持的模型。

标准 `source.scene=shot_video` 任务成功归档后自动写入镜头视频槽，替换原视频并保留历史；晚到的旧任务不覆盖更新的结果。成片继续读取当前视频；已有成片草稿仍须显式同步来源。原生音轨必须通过技术检查才能写入。

# 成片功能补充

[成片合成与导出 API](episode-assembly.md)：草稿、同步、检测、导出、取消、重试、下载与当前成片。

## 无限画布项目

创建项目增加默认 standard 的 workspace_mode，无限画布使用独立前端与画布资源合同。[无限画布接口](canvases.md)记录当前已接通的持久化、历史、账号保护和模型偏好能力。
