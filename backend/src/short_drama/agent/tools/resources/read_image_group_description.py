from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取标准项目素材或分镜的图片组目录、图位状态与并发版本。",
    usage="挑选、核对或采用生成图片前先查图组目录；不返回像素，看画面请调用 read_image_content。",
    recovery=(
        "返回 primary_version、item_version、target_version 与下一步 read_content_args；"
        "图位尚在 generating 时改用状态查询或等待工具。"
    ),
    example=(
        '{"project_id":"375104027219726336","target_kind":"shot",'
        '"target_id":"375104027219726500","view":"current","offset":0,"limit":5}'
    ),
).render()
