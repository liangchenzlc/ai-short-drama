from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取已获准图位、画布节点图片或提取的视频帧（project_media）像素内容供视觉判断。",
    usage=(
        "需比较构图、检查细节、核对抽出尾帧或依据画面判断时调用；素材/分镜可复制 "
        "read_image_group 返回的 read_content_args 再补 purpose，抽帧结果传 "
        "target_kind='project_media' 与 target_id=media_id。默认先用 low 细节，"
        "仅细节不足时再用 crop/high/original；不传 URL 或猜测 media_id。"
    ),
    recovery="只读水合像素，不采用图片；引用过期或无权时先重读图组或画布节点目录。",
    example=(
        '{"project_id":"375104027219726336","target_kind":"shot","target_id":"375104027219726500",'
        '"group_id":"375104027219726510","item_id":"375104027219726520",'
        '"media_id":"375104027219726530","purpose":"核对人物位置和画面文字","detail":"high"}'
    ),
).render()
