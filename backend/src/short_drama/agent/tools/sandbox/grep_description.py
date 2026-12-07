from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前沙箱工作区文件内容中检索逐字文本。",
    usage="pattern 按字面字符串匹配而非正则；查文件名用 glob，复杂正则用 execute 跑 rg。",
    recovery="只读按 output_mode 返回匹配路径、行或计数；结果截断时缩小 path/glob。",
    example='{"pattern":"storyboard","path":"/workspace","glob":"*.py","output_mode":"content"}',
).render()
