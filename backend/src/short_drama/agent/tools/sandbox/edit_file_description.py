from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前沙箱工作区文件中执行精确文本替换。",
    usage=(
        "先读文件再编辑，不猜缩进也不把 read_file 状态头带入；old_string 默认须唯一匹配，"
        "仅明确要全部替换时设 replace_all=true。"
    ),
    recovery="返回匹配替换数量；未匹配或非唯一时重读文件补充上下文，勿盲改全局替换。",
    example='{"file_path":"/workspace/outline.md","old_string":"旧句","new_string":"新句"}',
).render()
