from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="将工作台设置、故事、分集、主体、资产、分镜和本人图片生成设置保存为原生内容。",
    when_to_use="用户要求编辑当前获准创作工作台，且已读取相应内容、版本和归属时调用。",
    avoid=(
        "不要写入画布、声音或成片；不要把图片提示词写进镜头 script。"
        "图片生成、图片组读取与采用使用已有媒体工具，"
        "不得用此工具注入媒体或猜测模型、media_id。"
    ),
    prerequisites=(
        "project_id/workspace_id 必须是当前任务的可信目标。actions 按顺序执行，限1–50项、总计1MiB；"
        "新建对象 key 在批内唯一，后续用 $key 引用，禁止向前引用。"
        "18个动作：save_workspace_settings(values)、update_story_document(patch)、create_episode(key,values)、"
        "update_episode(episode_id,patch)、delete_episode(episode_id,row_version)、reorder_episodes(episode_ids)、"
        "create_subject(key,values)、update_subject(subject,patch)、create_asset(key,values)、"
        "update_asset(asset,patch)、delete_asset(asset,row_version)、create_shot(key,values)、"
        "update_shot(shot,patch)、delete_shot(shot,row_version)、reorder_shots(shot_ids)、"
        "set_shot_assets(shot,row_version,asset_ids)、save_generation_settings(purpose,object,values)、"
        "clear_current_image(target_kind,target,row_version)。"
        "各values/patch使用原生字段，带当前row_version；分集新增/删除/排序在外层带episodes_version，"
        "镜头新增/删除/排序在外层带shots_version，所有镜头动作须带episode_id；排序提交完整有序ID列表。"
        "create_shot支持title/script/shot_size/details/duration_ms/asset_ids，省略title保存未命名分镜；"
        "3秒传duration_ms=3000。生成设置purpose仅asset_image/storyboard_image，values沿原生保存类型，"
        "首次row_version=null，已有记录必须匹配；settings_version是内容版本，不能替代row_version。"
        "model_config_id和reference_media_ids须来自本人可用目录，图片count仅1/2/4。"
    ),
    effect="在同一事务内顺序保存全部动作；失败整批回滚。清除当前图仅解除采用，保留图片组及历史来源。",
    returns=(
        "返回temporary_ids、collection_versions、原生result_refs及不含正文的workbench_change；"
        "完整before/after保存在操作回执。"
    ),
    recovery="冲突先重新读取目标和版本并保留用户输入；结果未知时核对原操作回执，勿换内容盲目重试。",
    example='{"project_id":"101","workspace_id":"201","episode_id":"301","shots_version":"1","actions":[{"action":"create_shot","key":"arrival","values":{"script":"她走进旧站","duration_ms":3000}},{"action":"save_generation_settings","purpose":"storyboard_image","object":"$arrival","values":{"row_version":null,"input_text":"雨夜，旧站入口，远景","image_settings":{"count":2}}}]}',
).render()
