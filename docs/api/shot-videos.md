# 镜头视频历史

`T=/projects/{project_id}/workspaces/{workspace_id}/episodes/{episode_id}/shots/{shot_id}`，统一前缀 `/api/v1`。

| 方法 | 路径 | 请求与响应 |
| --- | --- | --- |
| POST | `T/videos` | multipart `file`；201 返回 ShotVideoRead，不自动选用 |
| GET | `T/videos` | `offset=0&limit=20`，limit 1–100；返回 `{items,total,offset,limit}` |
| PUT | `T/current-video` | `{row_version,video_id}`；200 返回含最新 row_version 的 ShotRead |
| DELETE | `T/current-video` | query `row_version`；204 无 body，只撤下当前槽 |

ShotVideoRead 包含 `id/project_id/shot_id/media_id/is_current/media/url/record_id/request_duration_ms` 和审计字段。`media` 为真实 MediaFile 元数据，包含 `width/height/duration_ms/video_metadata`。URL 为临时签名，稳定身份始终使用 ID。所有 ID 和行版本输出为十进制字符串。

手工上传无须分镜图、模型或 AI 记录，`record_id/request_duration_ms` 均为空。文件按内容识别 MP4、MOV、WebM，复用已有 v2 视频探测；声明 MIME、扩展名不能替代探测。损坏、不支持或无有效画面/时长返回 422，超过已有 `render_max_source_bytes`（默认 2 GiB）返回 413。探测与存储在 Project 锁外，最终短事务重新核对目标后登记 MediaFile、MediaAsset 和视频历史；失败沿现有精确对象版本补偿，上传成功未选用仍保留。

一个镜头最多一条 `active_slot=1`，其余历史为 NULL。替换和撤下不删除历史、文件或回写旧回收站。选择当前同一结果、已无当前结果时重复撤下不推进版本，但仍核验请求 row_version。实际切换仅推进 Shot.row_version，不改变 Episode.shots_version；历史行更新 updated_at/updated_by。

播放时长只读 MediaFile.duration_ms；Shot.duration_ms 是镜头预期时长。供应商请求时长只读冻结 `ai_generation_records.request_data.parameters.duration_ms`，不接受采用时覆盖参数。ShotRead.video 增加历史 `id`，清晰度从可空的生成请求快照读取，手工结果为空；不存在从旧结果列补造请求参数的逻辑。

其他镜头的 video_id、错误嵌套、已删除镜头/分集、已丢弃工作台返回 404。过期 row_version 返回 409 shot_version_conflict；归档工作台可读历史，所有内容修改返回 409 workspace_archived。删除所有者保留最后当前槽和历史，普通入口先核对所有者可用性。

媒体库 `POST /media-library/items/{id}/apply` 的视频分支复用同一历史登记与选择能力，允许无 record 的手工媒体，仍核验预期当前媒体、Shot.row_version 和上下文。生成自动采用保留原来源检查和新旧任务顺序检查；来源变化时不替换当前视频，有效目标的生成结果保留为未选用历史。目标归档、丢弃或删除时不回写视频历史，原始生成与文件保持成功保存。

旧视频回收写入/恢复返回 422 video_history_required，旧助手视频撤销返回 409 video_undo_deferred，不再覆盖视频结果行。新助手回执/撤销契约及旧回收模型最终退役由后续工作台适配任务完成。
