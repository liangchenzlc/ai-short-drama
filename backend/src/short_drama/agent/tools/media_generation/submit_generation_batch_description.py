from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="批量受理获准项目或画布的图片、视频或音频生成请求（可能产生费用）。",
    usage=(
        "仅在用户明确要求生成媒体且核对实时策略、模型与版本后调用。"
        "严格区分 target_kind：短剧素材图用 asset、分镜图用 shot（仅生成图片，先经 "
        "save_generation_settings 保存）；分镜视频必须用 target_kind='shot_video'"
        "（绝不可误用 shot），先经 save_generation_settings(purpose='storyboard_video') "
        "保存提示词与模型后，直接传 expected_settings_version 复用已保存设置，无需重写提示词。"
        "视频支持两条互斥通道：首帧/首尾帧像素锁定（first_frame_media_id / "
        "last_frame_media_id，画布对应 image_to_video）或 @图片N 多参考"
        "（reference_media_ids，画布对应 reference_to_video）。"
        "成功仅代表已受理，不代表已完成。停止后继续须先核对原回执复用成功成果，只重试失败项。"
    ),
    recovery=(
        "返回 generation_id、target_kind、media_kind 与受理状态；后续用 wait_generation 等待或 "
        "get_generation_status 查询。受理状态未知时按原回执核对，绝不换身份盲目重发。"
    ),
    example=(
        '{"project_id":"375104027219726336","requests":[{"target_kind":"shot_video",'
        '"target_id":"375104027219726401","row_version":"1","expected_settings_version":"1",'
        '"reference_media_ids":["375104027219726500"]}]}'
    ),
).render()
