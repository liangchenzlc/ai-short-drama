from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="从获准的分镜视频或无限画布视频节点中精准提取尾帧、首帧或指定毫秒画面，存为当前项目可复用的图片资源。",
    usage=(
        "在需要用上一镜视频尾帧作为下一镜首帧或参考图衔接时调用。"
        "标准工作台传 source_kind='shot_video' 与 shot_id；"
        "无限画布传 source_kind='canvas_node'、canvas_id 与 node_id。"
        "frame_position 默认 'last' 并自动回退 offset_ms=80ms 避开片尾模糊，"
        "若用 workbench__read_image_content 发现画面糊或穿帮可增大 offset_ms 重提。"
        "无限画布默认 create_canvas_node=true，会自动在原视频节点右侧生成并连线图片节点。"
    ),
    recovery=(
        "成功返回新图片 media_id、宽高、extracted_at_ms 及画布模式下的新节点版本与画布版本。"
        "随后可用 workbench__read_image_content（project_media 或 canvas_node）实检像素，"
        "并将该 media_id 传入 submit_generation_batch 的首尾帧/多参考字段"
        "或 save_generation_settings。"
    ),
    example=(
        '{"project_id":"1001","source_kind":"shot_video","shot_id":"2001",'
        '"frame_position":"last","offset_ms":80}'
    ),
).render()
