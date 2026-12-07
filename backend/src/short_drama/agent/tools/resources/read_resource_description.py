from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按当前任务附件目录中的 ref_id 读取授权文本、图片或媒体资源。",
    usage=(
        "读取用户附件或已获准资源时调用；不传宿主机路径、对象存储 key 或 Skill 内部路径"
        "（Skill 资料请用 read_skill_resource）。目录含 more_files 时沿其 ref_id 和 offset 翻页。"
    ),
    recovery="只读并返回正文或受控媒体引用；资源不可用时先核对当前任务资源目录。",
    example=(
        '{"ref_id":"375104027219726700","purpose":"核对用户提供的场景参考","offset":0,"limit":4000}'
    ),
).render()
