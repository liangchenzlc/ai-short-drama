from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="批量保存短剧素材图、分镜图或分镜视频的生成提示词与参数设置。",
    usage=(
        "已有非空提示词默认受保护，仅在用户明确要求改写时设 overwrite_prompt=true。"
        "四视图是一张四格图、count 仍为 1；reference_asset_ids 追加主图后，提示词用 "
        "@图片N 对齐附件顺序。不猜测 model_config_id，不把剧本原文照搬为提示词。"
        "保存 purpose='storyboard_video' 后，提交生视频必须调用 "
        "submit_generation_batch(target_kind='shot_video', expected_settings_version=...)，"
        "严禁使用 target_kind='shot'（那是分镜图）。"
    ),
    recovery=(
        "同事务保存但不触发实际生成。遇 409 提示词保护先核对返回的 current_prompt；"
        "版本冲突重读 generation_settings 后重试。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201","episode_id":"301",'
        '"items":[{"purpose":"storyboard_image","object_id":"401",'
        '"values":{"row_version":null,"input_text":"雨夜旧站入口，电影远景",'
        '"image_settings":{"count":1}}}]}'
    ),
).render()
