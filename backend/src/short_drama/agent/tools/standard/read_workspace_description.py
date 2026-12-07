from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取短剧工作台的设置、故事、分集、主体、素材、分镜和本人生成设置。",
    usage=(
        "创作或修改前先核对目录与版本；同类对象 generation_settings 批量一次读取，"
        "不逐项重复调用。查看图片像素请改用图组与看图工具，不要猜 ID。"
    ),
    recovery=(
        "返回稳定 ID、row_version、集合版本与分页游标；长正文按 character_offset 续读，"
        "超大结果按回执工具分页。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201",'
        '"query":{"kind":"episodes","offset":0,"limit":20}}'
    ),
).render()
