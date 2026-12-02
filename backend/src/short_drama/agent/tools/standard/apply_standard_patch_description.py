from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="将工作台设置、故事、分集、主体、资产、分镜和本人图片生成设置保存为原生内容。",
    when_to_use="用户要求编辑当前获准创作工作台，且已读取相应内容、版本和归属时调用。",
    avoid=(
        "不要写入画布、声音或成片；不要把生成提示词写进镜头 script 或复制 script 作为提示词。"
        "图片生成、图片组读取与采用使用已有媒体工具，"
        "不得用此工具注入媒体或猜测模型、media_id。"
    ),
    prerequisites=(
        "新增或重排分集前，用 runtime__describe_creation_target 核对冻结范围。"
        "如果 target 有 episode_id，不可新增或重排分集。请用户切到剧本页的「全部剧集」后重新发起；"
        "计划剧集设置不增删实际分集。"
        "不要为得不到授权的写入登记 delivery，不能省掉请求里的 episode_id 来绕过限制。"
        "首次新建或修改剧本、素材、分镜及提示词前，"
        "先单独调用 runtime__update_plan 登记本轮 delivery，"
        "等登记成功回执后再调用本工具，不并行提交。"
        "project_id/workspace_id 必须是当前任务的可信目标。actions 按顺序执行，限1–50项、总计1MiB；"
        "每批最多新建3镜，连同必要提示词一起保存；"
        "同一分集的结构批次串行，沿回执拿新的 shots_version。"
        "新建对象 key 在批内唯一，后续用 $key 引用，禁止向前引用。"
        "18个动作：save_workspace_settings(values)、update_story_document(patch)、create_episode(key,values)、"
        "update_episode(episode_id,patch)、delete_episode(episode_id,row_version)、reorder_episodes(episode_ids)、"
        "create_subject(key,values)、update_subject(subject,patch)、create_asset(key,values)、"
        "update_asset(asset,patch)、delete_asset(asset,row_version)、create_shot(key,values)、"
        "update_shot(shot,patch)、delete_shot(shot,row_version)、reorder_shots(shot_ids)、"
        "set_shot_assets(shot,row_version,asset_ids)、save_generation_settings(purpose,object,values)、"
        "clear_current_image(target_kind,target,row_version)。"
        "save_workspace_settings 只传本次修改的字段，不回传未改的正文或历史设置。"
        "各values/patch使用原生字段，带当前row_version；分集新增/删除/排序在外层带episodes_version，"
        "镜头新增/删除/排序在外层带shots_version，所有镜头动作须带episode_id；排序提交完整有序ID列表。"
        "create_shot支持title/script/source_excerpt/shot_size/details/duration_ms/asset_ids，省略title保存未命名分镜；"
        "3秒传values.duration_ms=3000。源文本拆镜时，"
        "每镜保留连续原文 source_excerpt，绑定已确认的素材 ID。"
        "分别用 asset_image/storyboard_image/storyboard_video "
        "保存素材图、分镜图、分镜视频的 values.input_text；"
        "描述和 script 不是提示词。只更新用户要求的字段，默认保留已有非空提示词。"
        "用户要求逐字保存时直接沿用原文和标点；已经读回一致的内容不再写一遍。"
        "重做时能沿用原 ID 就更新，不先删除。确需替换时先准备新内容；"
        "归档旧素材/分镜的批次必须使交付清单全部达标，否则整批回滚，旧内容保留。"
        "values沿原生保存类型，"
        "首次row_version=null，已有记录必须匹配；settings_version是内容版本，不能替代row_version。"
        "model_config_id和reference_media_ids须来自本人可用目录，图片count仅1/2/4。"
    ),
    effect="在同一事务内顺序保存全部动作；失败整批回滚。清除当前图仅解除采用，保留图片组及历史来源。",
    returns=(
        "返回temporary_ids、collection_versions、原生result_refs及不含正文的workbench_change；"
        "完整before/after保存在操作回执。"
    ),
    recovery=(
        "范围拒绝（business_subject_scope、business_workspace_scope）不会因刷新版本消失；"
        "停止重试同一个写入，明确说出未写入及怎样重新选范围。"
        "版本冲突先重新读取目标和版本并保留用户输入；结果未知时核对原操作回执。"
    ),
    example='{"project_id":"101","workspace_id":"201","episode_id":"301","shots_version":"1","actions":[{"action":"create_shot","key":"arrival","values":{"script":"她走进旧站","duration_ms":3000}},{"action":"save_generation_settings","purpose":"storyboard_image","object":"$arrival","values":{"row_version":null,"input_text":"雨夜，旧站入口，远景","image_settings":{"count":2}}}]}',
).render()
