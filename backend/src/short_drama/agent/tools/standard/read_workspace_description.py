from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取任务冻结工作台的原生设置、故事、分集、主体、素材、镜头和本人生成设置。",
    when_to_use="创作前核对目录和版本，或读取已授权对象正文与生成参数时调用。",
    avoid=(
        "不接受表名、路径或任意查询；图片像素用 read_image_group/read_image_content；"
        "不要自行猜测 ID。"
    ),
    prerequisites=(
        "project_id/workspace_id 来自 describe_creation_target 的冻结 target。query.kind 仅可为 "
        "workspace_context、episodes、episode、subjects、subject、assets、asset、shots、shot、generation_settings。"
        "单项带对应 ID，shots/shot 还需 episode_id；generation_settings 带 "
        "purpose(asset_image/storyboard_image/storyboard_video)和 object_ids，1–20项。"
        "多个同用途对象一次读，不逐项重复调用；保存回执已有的最新设置版本可直接用于提交。"
        "subjects 用 subject_kind/archived，assets 用 asset_kind/subject_id/q 筛选；"
        "目录用 offset/limit。"
    ),
    effect="只读；只把实际读到的对象加入当前执行范围，不扩大精确选入或子任务边界，不创建生成草稿。",
    returns=(
        "原生稳定 ID、row_version、episodes_version/shots_version；目录只含摘要和 next_offset。"
        "正文按 character_offset/character_limit 分页，每段 text_pages 返回下一偏移。"
        "generation_settings 按对象 ID 索引，每项含 settings_version/source_version；"
        "未保存返回可编辑默认值和空版本。"
    ),
    recovery="按原响应的目录或正文游标续读；越界时核对任务选入范围，不能改用当前页面工作台。长结果按工具回执分页读取。",
    example='{"project_id":"101","workspace_id":"201","query":{"kind":"episodes","offset":0,"limit":20}}',
).render()
