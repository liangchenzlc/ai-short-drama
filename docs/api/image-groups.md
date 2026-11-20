# 标准图片组与逐图工具

素材图和分镜图生成完成后直接写入作品主图；即使作品尚无主图，也会把最新生成结果设为主图。
单次与批量生成遵守同一规则。标准界面提供 1／2／4 张；公共生成接口及画布入口继续共用生成服务、协议适配、任务执行和归档。
所有 ID、版本使用十进制字符串，时间为 UTC。

## 共享图片组

手工图片的目标 `T` 为 `/projects/{project_id}/workspaces/{workspace_id}/assets/{asset_id}`
或 `/projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots/{shot_id}`。

| 方法 | 路径（前缀 `/api/v1`） | 返回／用途 |
| --- | --- | --- |
| POST | `T/images` | multipart 重复字段 `files`，返回 201 ImageGroupRead |
| GET | `T/images?offset=0&limit=20` | 当前与历史组分页，limit 1–100 |
| PUT | `T/current-image` | `{group_id,item_id,expected_target_version,expected_primary_version,expected_item_version}` |
| DELETE | `T/current-image?row_version=...` | 204，撤下当前图并保留历史 |

无需选择模型。每组 1–25 张，每张最多 20 MiB、4000 万像素，按真实文件识别 PNG/JPEG/WebP。
第二张或任意文件无效时整批返回 422，超限返回 413，不建立部分组。探测和存储在项目锁外；
最后在项目短事务内登记全部文件、媒体资产、组与图位。失败后经独立持久引用核验，只补偿本次准确对象版本；
不能确认是否已持久登记时保留文件，不承诺存储与数据库整体事务。

上传返回 `kind=upload/status=completed/task_id=null`，全部图位为 ready，初始不是当前组，也没有主图选择。
它不创建任务、生成记录或旧素材候选。手工媒体资产的 `record_id/generation_id/source` 为 null。
旧素材图片候选表及其读取、关联、单图上传接口已退役；当前与历史图片统一由组和图位保存。
镜头当前图片的 `layout/resolution/prompt` 可空，没有 state；不伪填请求参数。
选用后统一维护当前组与素材／镜头的媒体投影。路径目标、组、图位不匹配返回 404，三个版本冲突返回 409。
归档工作台只读，内容写入返回 409 workspace_archived；丢弃工作台及删除目标的组、历史和内容读取返回 404。

撤下会清空素材 media_id 并更新角色制作快照，或删除镜头当前图片投影，同时解除 active_slot。
目标 row_version 递增一次，分集集合版本不变；组内主图选择、primary_version、图位与 item_version 保留。
当前图已撤下时，携带当前 row_version 再次撤下不产生变更。没有从媒体投影反推旧图片组的读取回退。

| 方法 | 路径（前缀 `/api/v1`） | 返回／用途 |
| --- | --- | --- |
| GET | `/image-groups/current/{asset\|shot}/{target_id}` | 最新活动组或 null；生成受理后为新生成组 |
| GET | `/image-groups/history/{asset\|shot}/{target_id}?offset=0&limit=20` | 当前与历史组分页，limit 1–100 |
| GET | `/image-groups/{group_id}` | 图片组详情 |
| PUT | `/image-groups/{group_id}/primary` | 设置主图，返回更新后的组 |
| GET | `/image-groups/media/{media_id}/content` | 授权同源图片字节，private/no-store |

组包含 `id/kind/status/is_current/target_kind/target_id/expected_count/primary_index/primary_version/target_version/notice/created_at/task_id/items`。
状态为 `generating/completed/partial/failed`；图位包含 `id/output_index/media_id/url/width/height/item_version/status/error/prompt/history`，
图位状态为 `generating/ready/failed`。`history` 项为 `{media_id,url,width,height}`，URL 每次读取现签。

图位按 `output_index` 固定，不按完成顺序重排；部分成功时，成功项仍是候选，不自动设为主图。
生成期间或完成后来源资料发生变化时，当前候选组的 `notice` 提醒用户核对。
作品当前主图仍通过素材／分镜读取；原主图所在组保留在 `history`，可预览并重新选择。
`current` 返回最新候选组，历史接口返回当前及旧组；选择历史组主图后，可继续从历史中读取并选择其他候选组。
只改下一次张数不会清空当前组；公共图片生成回执的 `image_group_id` 标识受理后建立的新组。

主图请求体如下，值须使用当前实际读取结果：

```json
{
  "item_id": "620501",
  "expected_item_version": "2",
  "expected_primary_version": "1",
  "expected_target_version": "7"
}
```

三类版本均校验，冲突返回 409，不自动覆盖。手动选择历史图可恢复该组为当前组；
原组仍保留历史。素材信息已修改时，可重新生成或将核对后的当前图片设为主图。
分镜主图沿用图片原有布局、画幅和分辨率，手动设置时更新当前引用上下文，不改下一次生成设置。

原图历史仍位于同组、同图位的 history 中。先采用历史组，再以该图位 ID、最新 expected_item_version
创建 `operation_type=replace, restore_media_id=<历史 media_id>` 并 execute，可恢复原图。
媒体必须属于这个图位的历史；恢复主图时同时更新当前媒体投影。不能仅凭媒体 ID 推断图位。
旧 `/assets/{asset_id}/confirm` 已退役；媒体库 apply 的图片请求返回 422 image_group_adoption_required，
图片统一使用这里的组、图位和三个版本采用。

项目成员可读整组、全部图位和原图历史；他人的 `task_id/prompt` 为 null，无法读取其任务和操作。
个人素材组仅本人可访问。content API 只允许属于可访问组或其原图历史的媒体，不能据此读取任意媒体。
校验沿图片组的资产／镜头所属工作台进行；同项目其他有效组仍可引用同一文件，不把 MediaFile 推断为仅属于一个工作台。
原始成功生成记录与个人输出保留各自的读取权限，不因这里的组被丢弃而全局隐藏文件。

## 私人处理记录

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/image-operations` | 建立操作，必须带 `Idempotency-Key`，返回 201 |
| GET | `/image-operations/{id}` | 仅本人读取执行状态 |
| POST | `/image-operations/{id}/execute` | multipart，可选 `file`；本地处理或准备 AI 输入 |

创建请求为 `{item_id,expected_item_version,operation_type,parameters,restore_media_id?}`。
同人同键同内容返回原回执，不同内容冲突；仅当前组可创建操作。记录冻结源媒体、图位版本及来源摘要。
回执包含 `id/item_id/operation_type/status/task_id/result_media_id/result_group_id/mask_media_id`，
状态为 `pending/prepared/running/completed/conflict/failed`。

| operation_type | 主要 parameters / file | 行为 |
| --- | --- | --- |
| `replace` | 上传 file，或 `restore_media_id` | 上传替换；历史 ID 必须属于该图位 |
| `crop` | `x/y/width/height`，0–1 的图片内选区 | 自由裁切，保存真实像素尺寸 |
| `annotation` | file | 已合成 PNG，尺寸须与原图一致；前端支持画笔／矩形／文字及撤销重做 |
| `resize` | `output_width/output_height/interpolation` | 两边 1–4096；nearest/bilinear/high；不调用模型 |
| `split` | `rows/columns`，各 1–5，乘积至少 2 | 新组最多 25 张，行优先排序，第一张主图，旧组保留 |
| `mask` | `instructions`、file | 与原图同尺寸、带透明编辑区域的 PNG 蒙版 |
| `emotion` | 人脸选区、`preset/instructions` | 裁切／身份参考；按能力使用蒙版，服务端最终羽化融合 |
| `texture/angle/lighting` | `instructions` 及对应角度／灯光参数 | 使用当前图为参考的单图编辑 |
| `reverse_prompt` | 可选 `instructions` | 文字任务，返回反推提示词，不修改图片 |

本地处理直接进入 completed。单图结果替换原图位，旧媒体保留在该位置历史，编辑非主图不改变主图。
宫格切分产生新组。AI 结果保存时重新检查原图和来源；过期结果保存在非当前历史组，操作为 conflict。
分镜在生成期间归档时仍保存结果，不恢复镜头或更新主图。

AI 操作 execute 得到 prepared 后，再使用公共生成 API：

```json
{
  "config_id": "201",
  "source": {"scene": "image_operation", "operation_id": "70001"},
  "input": {"prompt": "", "reference_media_ids": []},
  "parameters": {"count": 1}
}
```

图片工具使用 `/ai/generations/image`，仅生成一张；反推使用 `/ai/generations/text`，省略图片 input。
服务端从操作记录装配真实提示词、参考图、蒙版和来源，不信任客户端构造的媒体快照。
能力不足在调用前拒绝，不自动移除参考图或降级为无蒙版重绘。
反推当前仅接入声明图片理解能力的 OpenAI Chat Completions／Responses 协议，
校验实际图片字节数及提示词上限；不按模型名推测视觉能力。

操作和生成分别保存原幂等键。生成受理不明时只用 `/ai/generations/by-idempotency-key`
查原请求，返回 null 不代表允许自动再发付费 POST。恢复归档仅保存原任务结果。
本地存储及供应商错误保留原图；页面提供就近错误、读取重试和原请求核对。

预览、下载、复制本人提示词、加入私人参考图为前端入口。私人参考图写入本人创作草稿，
不改变共享图片组。全景和视频加工不属于本次图片工具合同。
